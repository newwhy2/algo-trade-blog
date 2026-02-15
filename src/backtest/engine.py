from __future__ import annotations

import datetime as dt
from typing import Any

import numpy as np
import pandas as pd

from src.strategy.factors import build_factor_scores
from src.strategy.portfolio import build_targets
from src.strategy.regime import compute_drawdown, compute_market_regimes, evaluate_defense_mode


_DAY_TO_WEEKDAY = {
    "MON": 0,
    "TUE": 1,
    "WED": 2,
    "THU": 3,
    "FRI": 4,
}


def _sanitize_prices(df: pd.DataFrame, min_history: int = 253) -> pd.DataFrame:
    if df.empty:
        return df
    valid_cols = [c for c in df.columns if df[c].dropna().shape[0] >= min_history]
    if not valid_cols:
        return pd.DataFrame(index=df.index)
    return df[valid_cols].sort_index()


def _build_target_map(targets: pd.DataFrame) -> dict[str, float]:
    if targets is None or targets.empty:
        return {}
    out = {}
    for _, row in targets.iterrows():
        key = f"{row['market']}:{row['ticker']}"
        out[key] = float(row["target_weight"])
    return out


def _daily_weighted_return(weights: dict[str, float], date: pd.Timestamp, us_ret: pd.DataFrame, kr_ret: pd.DataFrame) -> float:
    total = 0.0
    for key, w in weights.items():
        market, ticker = key.split(":", 1)
        if market == "US":
            r = float(us_ret.at[date, ticker]) if ticker in us_ret.columns else 0.0
        else:
            r = float(kr_ret.at[date, ticker]) if ticker in kr_ret.columns else 0.0
        if np.isnan(r) or np.isinf(r):
            r = 0.0
        total += w * r
    return total


def _calc_metrics(equity_curve: pd.DataFrame) -> dict[str, Any]:
    if equity_curve.empty:
        return {
            "cagr": 0.0,
            "max_drawdown": 0.0,
            "win_rate": 0.0,
            "total_return": 0.0,
            "avg_turnover": 0.0,
        }

    first = float(equity_curve["equity"].iloc[0])
    last = float(equity_curve["equity"].iloc[-1])
    n_days = max(1, len(equity_curve) - 1)
    years = n_days / 252.0

    total_return = (last / first) - 1.0 if first > 0 else 0.0
    cagr = (last / first) ** (1.0 / years) - 1.0 if first > 0 and years > 0 else 0.0
    max_dd = float(equity_curve["drawdown"].min())

    daily_ret = equity_curve["daily_return"].dropna()
    win_rate = float((daily_ret > 0).mean()) if not daily_ret.empty else 0.0
    avg_turnover = float(equity_curve["turnover"].mean()) if "turnover" in equity_curve.columns else 0.0

    return {
        "cagr": float(cagr),
        "max_drawdown": float(max_dd),
        "win_rate": float(win_rate),
        "total_return": float(total_return),
        "avg_turnover": float(avg_turnover),
    }


def run_absolute_return_backtest(
    us_prices: pd.DataFrame,
    kr_prices: pd.DataFrame,
    config: dict,
    start: dt.date,
    end: dt.date,
    us_fundamentals: pd.DataFrame | None = None,
    kr_fundamentals: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    if us_prices.empty and kr_prices.empty:
        return pd.DataFrame(), _calc_metrics(pd.DataFrame())

    idx = pd.bdate_range(start=start, end=end)
    us_full = us_prices.reindex(idx).ffill()
    kr_full = kr_prices.reindex(idx).ffill()

    us_full = _sanitize_prices(us_full)
    kr_full = _sanitize_prices(kr_full)

    us_ret = us_full.pct_change(fill_method=None).replace([np.inf, -np.inf], np.nan).fillna(0.0)
    kr_ret = kr_full.pct_change(fill_method=None).replace([np.inf, -np.inf], np.nan).fillna(0.0)

    rebalance_weekday = _DAY_TO_WEEKDAY.get(str(config.get("rebalance_day", "FRI")).upper(), 4)
    tc = float(config["costs"].get("transaction_cost", 0.001))
    sl = float(config["costs"].get("slippage", 0.0005))

    weights: dict[str, float] = {}
    equity = float(config.get("initial_capital", 100_000_000))

    rows = []
    equity_hist = []

    for i, date in enumerate(idx):
        turnover = 0.0
        rebalance_cost = 0.0

        if i > 0:
            day_ret = _daily_weighted_return(weights, date, us_ret, kr_ret)
            equity *= (1.0 + day_ret)
        else:
            day_ret = 0.0

        # Weekly rebalance
        if date.weekday() == rebalance_weekday:
            us_hist = us_full.loc[:date]
            kr_hist = kr_full.loc[:date]
            us_hist_valid = us_hist.dropna(how="all")
            kr_hist_valid = kr_hist.dropna(how="all")

            if len(us_hist_valid) >= 253 or len(kr_hist_valid) >= 253:
                us_scores = (
                    build_factor_scores(us_hist_valid, config["weights"], market="US", fundamentals=us_fundamentals)
                    if len(us_hist_valid) >= 253 and not us_hist_valid.empty
                    else pd.DataFrame()
                )
                kr_scores = (
                    build_factor_scores(kr_hist_valid, config["weights"], market="KR", fundamentals=kr_fundamentals)
                    if len(kr_hist_valid) >= 253 and not kr_hist_valid.empty
                    else pd.DataFrame()
                )

                us_proxy = us_hist_valid.mean(axis=1) if not us_hist_valid.empty else pd.Series(dtype=float)
                kr_proxy = kr_hist_valid.mean(axis=1) if not kr_hist_valid.empty else pd.Series(dtype=float)
                regimes = compute_market_regimes(us_proxy=us_proxy, kr_proxy=kr_proxy)

                eq_series = pd.Series(equity_hist) if equity_hist else pd.Series([equity])
                defense = evaluate_defense_mode(eq_series, risk_mode=str(config.get("risk_mode", "neutral")))

                targets = build_targets(
                    us_scores=us_scores,
                    kr_scores=kr_scores,
                    regimes=regimes,
                    config=config,
                    as_of=date.strftime("%Y-%m-%d"),
                    defense_scale=float(defense["exposure_scale"]),
                )
                new_weights = _build_target_map(targets)

                keys = set(weights.keys()) | set(new_weights.keys())
                turnover = sum(abs(new_weights.get(k, 0.0) - weights.get(k, 0.0)) for k in keys)
                rebalance_cost = turnover * (tc + sl)

                equity *= max(0.0, 1.0 - rebalance_cost)
                weights = new_weights

        equity_hist.append(equity)
        rows.append(
            {
                "date": date,
                "equity": equity,
                "daily_return": day_ret,
                "turnover": turnover,
                "exposure": float(sum(weights.values())) if weights else 0.0,
                "rebalance_cost": rebalance_cost,
            }
        )

    curve = pd.DataFrame(rows)
    curve["drawdown"] = compute_drawdown(curve["equity"])
    metrics = _calc_metrics(curve)
    return curve, metrics

