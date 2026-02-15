from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv

from src.backtest.engine import run_absolute_return_backtest
from src.broker.kis_adapter import KISAdapter
from src.config import ensure_dirs, load_config
from src.data.kr_kis import KISAPIError, download_kr_prices_kis
from src.data.kr_pykrx import download_kr_prices, fetch_kr_liquidity_snapshot, load_kr_universe
from src.data.us_yf import download_us_prices, download_us_proxy, fetch_us_fundamentals, load_us_universe
from src.report.blog import (
    build_backtest_html,
    build_daily_brief_html,
    build_weekly_rebalance_html,
    post_to_blogger,
    should_auto_post,
)
from src.report.export import read_title_from_html, save_dataframe, save_html, save_json
from src.strategy.factors import build_factor_scores
from src.strategy.portfolio import build_order_plan, build_targets
from src.strategy.regime import compute_market_regimes, evaluate_defense_mode


def _parse_date(text: str) -> dt.date:
    return dt.datetime.strptime(text, "%Y-%m-%d").date()


def _today_kst() -> dt.date:
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()


def _history_start(as_of: dt.date, bars: int = 420) -> dt.date:
    return as_of - dt.timedelta(days=bars * 2)


def _filter_by_history(df: pd.DataFrame, min_bars: int = 253) -> pd.DataFrame:
    if df.empty:
        return df
    cols = [c for c in df.columns if df[c].dropna().shape[0] >= min_bars]
    return df[cols] if cols else pd.DataFrame(index=df.index)


def _load_equity_series(output_dir: Path) -> pd.Series:
    latest = output_dir / "backtest_equity_latest.csv"
    if not latest.exists():
        return pd.Series(dtype=float)
    try:
        df = pd.read_csv(latest)
        if "equity" not in df.columns:
            return pd.Series(dtype=float)
        return pd.to_numeric(df["equity"], errors="coerce").dropna()
    except Exception:
        return pd.Series(dtype=float)


def _get_market_data(as_of: dt.date, cfg: dict) -> tuple[dict, dict[str, str]]:
    source_log: dict[str, str] = {}

    start = _history_start(as_of)
    end_exclusive = as_of + dt.timedelta(days=1)

    # US
    us_universe = load_us_universe(max_tickers=int(cfg["data_source"]["us"].get("max_tickers", 300)))
    us_prices = download_us_prices(us_universe, start=start, end=end_exclusive)
    us_prices = us_prices.loc[:pd.Timestamp(as_of)]
    us_prices = _filter_by_history(us_prices, min_bars=253)
    us_fundamentals = fetch_us_fundamentals(list(us_prices.columns), max_tickers=min(len(us_prices.columns), 200))
    source_log["US prices"] = "yfinance"
    source_log["US fundamentals"] = "yfinance"

    # KR universe from pykrx (broad) then try KIS for price primary.
    kr_cfg = cfg["data_source"]["kr"]
    kr_universe = load_kr_universe(
        max_tickers=int(kr_cfg.get("max_tickers", 300)),
        min_traded_value_krw=float(kr_cfg.get("min_traded_value_krw", 2_000_000_000)),
        base_date=as_of,
    )

    kr_prices = pd.DataFrame()
    primary = str(kr_cfg.get("primary", "kis")).lower()
    fallback = str(kr_cfg.get("fallback", "pykrx")).lower()

    if primary == "kis":
        try:
            kr_prices = download_kr_prices_kis(kr_universe, start=start, end=as_of)
            source_log["KR prices"] = "kis"
        except Exception as exc:
            source_log["KR prices"] = f"kis_failed:{type(exc).__name__}->pykrx"

    if kr_prices.empty and fallback == "pykrx":
        kr_prices = download_kr_prices(kr_universe, start=start, end=as_of)
        source_log["KR prices"] = "pykrx"

    kr_prices = kr_prices.loc[:pd.Timestamp(as_of)]
    kr_prices = _filter_by_history(kr_prices, min_bars=253)
    kr_fundamentals = fetch_kr_liquidity_snapshot(list(kr_prices.columns), as_of=as_of) if not kr_prices.empty else pd.DataFrame()
    source_log["KR fundamentals"] = "pykrx"

    us_proxy = download_us_proxy(start=start, end=end_exclusive, symbol="SPY")
    if us_proxy.empty and not us_prices.empty:
        us_proxy = us_prices.mean(axis=1)
    kr_proxy = kr_prices.mean(axis=1) if not kr_prices.empty else pd.Series(dtype=float)

    data = {
        "us_prices": us_prices,
        "kr_prices": kr_prices,
        "us_fundamentals": us_fundamentals,
        "kr_fundamentals": kr_fundamentals,
        "us_proxy": us_proxy,
        "kr_proxy": kr_proxy,
    }
    return data, source_log


def _compute_scores(data: dict, cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    us_prices: pd.DataFrame = data["us_prices"]
    kr_prices: pd.DataFrame = data["kr_prices"]

    us_scores = (
        build_factor_scores(us_prices, cfg["weights"], market="US", fundamentals=data["us_fundamentals"]) if not us_prices.empty else pd.DataFrame()
    )
    kr_scores = (
        build_factor_scores(kr_prices, cfg["weights"], market="KR", fundamentals=data["kr_fundamentals"]) if not kr_prices.empty else pd.DataFrame()
    )

    regimes = compute_market_regimes(data["us_proxy"], data["kr_proxy"])
    return us_scores, kr_scores, regimes


def _signal_payload(as_of: str, us_scores: pd.DataFrame, kr_scores: pd.DataFrame, regimes: dict, cfg: dict) -> pd.DataFrame:
    rows = []
    slots_us = int(cfg["portfolio"].get("us_slots", cfg["portfolio_size"] // 2))
    slots_kr = int(cfg["portfolio"].get("kr_slots", cfg["portfolio_size"] - slots_us))

    for market, df, slots in [("US", us_scores, slots_us), ("KR", kr_scores, slots_kr)]:
        regime_on = bool(regimes.get(market, {}).get("on", False))
        if df.empty:
            continue
        for _, row in df.iterrows():
            rank = int(row["rank"])
            action = "WATCH"
            if regime_on and rank <= slots:
                action = "BUY_CANDIDATE"
            elif (not regime_on) and rank <= slots:
                action = "RISK_OFF_HOLD_CASH"

            rows.append(
                {
                    "date": as_of,
                    "market": market,
                    "ticker": str(row["ticker"]),
                    "final_score": round(float(row["final_score"]), 4),
                    "regime_flag": regime_on,
                    "rank": rank,
                    "action": action,
                }
            )
    return pd.DataFrame(rows)


def cmd_daily_brief(args: argparse.Namespace, cfg: dict, root: Path, output_dir: Path) -> None:
    as_of = _parse_date(args.date) if args.date else _today_kst()
    as_of_str = as_of.strftime("%Y-%m-%d")

    data, source_log = _get_market_data(as_of, cfg)
    us_scores, kr_scores, regimes = _compute_scores(data, cfg)

    equity_series = _load_equity_series(output_dir)
    defense_state = evaluate_defense_mode(equity_series, risk_mode=str(cfg.get("risk_mode", "neutral")))

    signal_df = _signal_payload(as_of_str, us_scores, kr_scores, regimes, cfg)
    signal_path = save_json(signal_df.to_dict(orient="records"), output_dir / f"{as_of_str}_signals.json")

    title, html = build_daily_brief_html(
        as_of=as_of_str,
        us_scores=us_scores,
        kr_scores=kr_scores,
        regimes=regimes,
        defense_state=defense_state,
        source_log=source_log,
    )
    html_path = save_html(title, html, output_dir / f"{as_of_str}_daily_brief.html")

    if should_auto_post(cfg):
        url = post_to_blogger(title, html)
        print(f"Blogger posted: {url}")

    print(f"Signals saved: {signal_path}")
    print(f"Daily brief saved: {html_path}")


def cmd_weekly_rebalance(args: argparse.Namespace, cfg: dict, root: Path, output_dir: Path) -> None:
    as_of = _parse_date(args.date) if args.date else _today_kst()
    as_of_str = as_of.strftime("%Y-%m-%d")

    data, source_log = _get_market_data(as_of, cfg)
    us_scores, kr_scores, regimes = _compute_scores(data, cfg)

    equity_series = _load_equity_series(output_dir)
    defense_state = evaluate_defense_mode(equity_series, risk_mode=str(cfg.get("risk_mode", "neutral")))

    targets = build_targets(
        us_scores=us_scores,
        kr_scores=kr_scores,
        regimes=regimes,
        config=cfg,
        as_of=as_of_str,
        defense_scale=float(defense_state.get("exposure_scale", 1.0)),
    )

    latest_us = data["us_prices"].iloc[-1] if not data["us_prices"].empty else pd.Series(dtype=float)
    latest_kr = data["kr_prices"].iloc[-1] if not data["kr_prices"].empty else pd.Series(dtype=float)
    latest_prices = pd.concat([latest_us, latest_kr], axis=0)
    latest_prices = latest_prices[~latest_prices.index.duplicated(keep="first")]

    adapter = KISAdapter(strict=False)
    if adapter.is_available():
        positions = adapter.get_positions()
        cash = adapter.get_cash()
        source_log["KR positions"] = "kis"
    else:
        positions = pd.DataFrame(columns=["ticker", "qty", "market"])
        cash = float(cfg.get("initial_capital", 100_000_000))
        source_log["KR positions"] = "unavailable(simulated)"

    if not positions.empty:
        pos = positions.copy()
        pos["ticker"] = pos["ticker"].astype(str)
        pos["ref_price"] = pos["ticker"].map(latest_prices.to_dict()).fillna(0.0)
        pos["value"] = pd.to_numeric(pos["qty"], errors="coerce").fillna(0.0) * pos["ref_price"]
        portfolio_value = float(pos["value"].sum() + cash)
    else:
        portfolio_value = float(cfg.get("initial_capital", 100_000_000))

    orders = build_order_plan(
        targets=targets,
        current_positions=positions,
        latest_prices=latest_prices,
        portfolio_value=portfolio_value,
        config=cfg,
        broker="KIS_MANUAL",
    )

    signal_df = _signal_payload(as_of_str, us_scores, kr_scores, regimes, cfg)

    target_path = save_dataframe(targets, output_dir / f"{as_of_str}_targets.csv")
    order_path = save_dataframe(orders, output_dir / f"{as_of_str}_order_plan.csv")
    signal_path = save_json(signal_df.to_dict(orient="records"), output_dir / f"{as_of_str}_signals.json")

    title, html = build_weekly_rebalance_html(
        as_of=as_of_str,
        targets=targets,
        orders=orders,
        regimes=regimes,
        defense_state=defense_state,
        source_log=source_log,
    )
    html_path = save_html(title, html, output_dir / f"{as_of_str}_weekly_rebalance.html")

    if should_auto_post(cfg):
        url = post_to_blogger(title, html)
        print(f"Blogger posted: {url}")

    print(f"Targets saved: {target_path}")
    print(f"Orders saved: {order_path}")
    print(f"Signals saved: {signal_path}")
    print(f"Weekly report saved: {html_path}")


def cmd_backtest(args: argparse.Namespace, cfg: dict, root: Path, output_dir: Path) -> None:
    if not args.start or not args.end:
        raise ValueError("backtest requires --from and --to")

    start = _parse_date(args.start)
    end = _parse_date(args.end)

    as_of = end.strftime("%Y-%m-%d")
    data, source_log = _get_market_data(end, cfg)

    # Restrict to requested range after loading enough lookback bars.
    us_prices = data["us_prices"].loc[pd.Timestamp(start) - pd.Timedelta(days=800): pd.Timestamp(end)]
    kr_prices = data["kr_prices"].loc[pd.Timestamp(start) - pd.Timedelta(days=800): pd.Timestamp(end)]

    curve, metrics = run_absolute_return_backtest(
        us_prices=us_prices,
        kr_prices=kr_prices,
        config=cfg,
        start=start,
        end=end,
        us_fundamentals=data["us_fundamentals"],
        kr_fundamentals=data["kr_fundamentals"],
    )

    curve_path = save_dataframe(curve, output_dir / f"{as_of}_backtest_equity.csv")
    latest_path = save_dataframe(curve, output_dir / "backtest_equity_latest.csv")
    metric_path = save_json(metrics, output_dir / f"{as_of}_backtest_metrics.json")

    title, html = build_backtest_html(as_of, metrics, curve)
    html_path = save_html(title, html, output_dir / f"{as_of}_backtest_summary.html")

    print(f"Backtest curve saved: {curve_path}")
    print(f"Backtest latest saved: {latest_path}")
    print(f"Backtest metrics saved: {metric_path}")
    print(f"Backtest HTML saved: {html_path}")
    print(json.dumps(metrics, indent=2))


def cmd_publish(args: argparse.Namespace, cfg: dict, root: Path, output_dir: Path) -> None:
    if args.target.lower() != "blogger":
        raise ValueError("Only --target blogger is supported in MVP")

    pattern = args.input_pattern
    files = sorted(Path(root).glob(pattern))
    if not files:
        raise FileNotFoundError(f"No files matched pattern: {pattern}")

    for file_path in files:
        title = read_title_from_html(file_path)
        with Path(file_path).open("r", encoding="utf-8") as f:
            lines = f.readlines()
        content = "".join(lines[1:]) if lines and lines[0].startswith("<!-- TITLE:") else "".join(lines)
        url = post_to_blogger(title, content)
        print(f"Published {file_path}: {url}")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="algo-trade-blog CLI")
    parser.add_argument("--config", default="configs/default.yaml", help="Path to YAML config")

    sub = parser.add_subparsers(dest="command", required=True)

    p_daily = sub.add_parser("daily-brief", help="Generate daily signal brief")
    p_daily.add_argument("--date", default="", help="As-of date YYYY-MM-DD")

    p_weekly = sub.add_parser("weekly-rebalance", help="Generate weekly target and order plan")
    p_weekly.add_argument("--date", default="", help="As-of date YYYY-MM-DD")

    p_bt = sub.add_parser("backtest", help="Run absolute-return backtest")
    p_bt.add_argument("--from", dest="start", required=True, help="Start date YYYY-MM-DD")
    p_bt.add_argument("--to", dest="end", required=True, help="End date YYYY-MM-DD")

    p_pub = sub.add_parser("publish", help="Publish existing HTML report(s)")
    p_pub.add_argument("--target", required=True, help="Publishing target, e.g. blogger")
    p_pub.add_argument("--input", dest="input_pattern", required=True, help="Glob pattern for HTML files")

    return parser


def main() -> None:
    load_dotenv()
    parser = build_parser()
    args = parser.parse_args()

    root = Path(__file__).resolve().parent.parent
    os.chdir(root)
    load_dotenv(dotenv_path=root / ".env", override=False)

    cfg = load_config(args.config)
    dirs = ensure_dirs(cfg, root)
    output_dir = dirs["output_dir"]

    if args.command == "daily-brief":
        cmd_daily_brief(args, cfg, root, output_dir)
    elif args.command == "weekly-rebalance":
        cmd_weekly_rebalance(args, cfg, root, output_dir)
    elif args.command == "backtest":
        cmd_backtest(args, cfg, root, output_dir)
    elif args.command == "publish":
        cmd_publish(args, cfg, root, output_dir)
    else:
        raise ValueError(f"Unsupported command: {args.command}")


if __name__ == "__main__":
    main()
