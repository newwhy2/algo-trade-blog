from __future__ import annotations

from math import floor

import pandas as pd


def build_targets(
    us_scores: pd.DataFrame,
    kr_scores: pd.DataFrame,
    regimes: dict[str, dict[str, float | bool]],
    config: dict,
    as_of: str,
    defense_scale: float = 1.0,
) -> pd.DataFrame:
    p = config["portfolio"]
    total_slots = int(config["portfolio_size"])
    us_slots = int(p.get("us_slots", total_slots // 2))
    kr_slots = int(p.get("kr_slots", total_slots - us_slots))
    max_single = float(p.get("max_single_weight", 0.10))

    rows: list[dict] = []

    def add_rows(scores: pd.DataFrame, market: str, slots: int, budget: float, enabled: bool):
        if not enabled or slots <= 0:
            return
        top = scores.head(slots).copy()
        if top.empty:
            return

        # Respect per-stock max cap and leave unallocated budget in cash if capped.
        raw_w = budget / len(top)
        w = min(raw_w, max_single)
        for _, r in top.iterrows():
            rows.append(
                {
                    "as_of": as_of,
                    "ticker": str(r["ticker"]),
                    "market": market,
                    "target_weight": float(w) * float(defense_scale),
                    "reason": f"rank={int(r['rank'])}, score={float(r['final_score']):.2f}",
                }
            )

    us_on = bool(regimes.get("US", {}).get("on", False))
    kr_on = bool(regimes.get("KR", {}).get("on", False))

    add_rows(us_scores, "US", us_slots, us_slots / total_slots, us_on)
    add_rows(kr_scores, "KR", kr_slots, kr_slots / total_slots, kr_on)

    out = pd.DataFrame(rows, columns=["as_of", "ticker", "market", "target_weight", "reason"])
    if out.empty:
        return out

    out = out.sort_values(["market", "target_weight"], ascending=[True, False]).reset_index(drop=True)
    return out


def _build_current_weights(
    current_positions: pd.DataFrame,
    latest_prices: pd.Series,
    portfolio_value: float,
) -> pd.DataFrame:
    if current_positions is None or current_positions.empty:
        return pd.DataFrame(columns=["ticker", "current_weight", "current_value", "qty", "market"])

    df = current_positions.copy()
    df["ticker"] = df["ticker"].astype(str)
    df["qty"] = pd.to_numeric(df["qty"], errors="coerce").fillna(0.0)
    df["ref_price"] = df["ticker"].map(latest_prices.to_dict()).fillna(0.0)
    df["current_value"] = df["qty"] * df["ref_price"]
    if portfolio_value <= 0:
        portfolio_value = float(df["current_value"].sum())
    df["current_weight"] = df["current_value"] / max(portfolio_value, 1e-9)
    return df[["ticker", "market", "qty", "current_value", "current_weight"]]


def build_order_plan(
    targets: pd.DataFrame,
    current_positions: pd.DataFrame,
    latest_prices: pd.Series,
    portfolio_value: float,
    config: dict,
    broker: str = "KIS_MANUAL",
) -> pd.DataFrame:
    min_diff = float(config["portfolio"].get("min_rebalance_diff", 0.02))

    tgt = targets.copy() if targets is not None else pd.DataFrame(columns=["ticker", "market", "target_weight"])
    if tgt.empty:
        tgt = pd.DataFrame(columns=["ticker", "market", "target_weight"])

    cur = _build_current_weights(current_positions, latest_prices, portfolio_value)

    all_tickers = sorted(set(tgt.get("ticker", pd.Series(dtype=str)).astype(str).tolist()) | set(cur.get("ticker", pd.Series(dtype=str)).astype(str).tolist()))

    cur_map = cur.set_index("ticker") if not cur.empty else pd.DataFrame()
    tgt_map = tgt.set_index("ticker") if not tgt.empty else pd.DataFrame()

    rows = []
    for ticker in all_tickers:
        target_weight = float(tgt_map.loc[ticker, "target_weight"]) if ticker in tgt_map.index else 0.0

        if ticker in cur_map.index:
            current_weight = float(cur_map.loc[ticker, "current_weight"])
            qty = float(cur_map.loc[ticker, "qty"])
            market = str(cur_map.loc[ticker, "market"])
        else:
            current_weight = 0.0
            qty = 0.0
            market = str(tgt_map.loc[ticker, "market"]) if ticker in tgt_map.index else "KR"

        diff = target_weight - current_weight
        if abs(diff) < min_diff:
            continue

        ref_price = float(latest_prices.get(ticker, 0.0))
        if ref_price <= 0:
            continue

        delta_value = diff * portfolio_value
        order_qty = floor(abs(delta_value) / ref_price)
        if order_qty <= 0:
            continue

        rows.append(
            {
                "as_of": str(tgt["as_of"].iloc[0]) if not tgt.empty else "",
                "broker": broker,
                "market": market,
                "ticker": ticker,
                "side": "BUY" if diff > 0 else "SELL",
                "target_weight": round(target_weight, 6),
                "current_weight": round(current_weight, 6),
                "weight_diff": round(diff, 6),
                "ref_price": ref_price,
                "order_qty": int(order_qty),
            }
        )

    return pd.DataFrame(
        rows,
        columns=[
            "as_of",
            "broker",
            "market",
            "ticker",
            "side",
            "target_weight",
            "current_weight",
            "weight_diff",
            "ref_price",
            "order_qty",
        ],
    )
