from __future__ import annotations

import numpy as np
import pandas as pd


def _rank_score(series: pd.Series, higher_is_better: bool = True) -> pd.Series:
    s = pd.to_numeric(series, errors="coerce")
    if s.notna().sum() == 0:
        return pd.Series(50.0, index=s.index)

    base = s if higher_is_better else -s
    pct = base.rank(pct=True)
    return (pct * 100.0).clip(lower=0.0, upper=100.0)


def _safe_return(cur: pd.Series, prev: pd.Series) -> pd.Series:
    return cur / (prev.replace(0, np.nan)) - 1.0


def momentum_components(prices: pd.DataFrame) -> pd.DataFrame:
    clean = prices.dropna(how="all")
    if len(clean) < 253:
        raise ValueError("At least 253 rows are required for momentum components")

    c0 = clean.iloc[-1]
    c21 = clean.iloc[-21]
    c63 = clean.iloc[-63]
    c126 = clean.iloc[-126]
    c252 = clean.iloc[-252]

    r12_1 = _safe_return(c21, c252)
    r6_1 = _safe_return(c21, c126)
    r3_1 = _safe_return(c21, c63)
    r1 = _safe_return(c0, c21)

    return pd.DataFrame(
        {
            "r12_1": r12_1,
            "r6_1": r6_1,
            "r3_1": r3_1,
            "r1": r1,
        }
    )


def trend_score(prices: pd.DataFrame) -> pd.Series:
    close = prices.iloc[-1]
    ema20 = prices.ewm(span=20).mean().iloc[-1]
    ema60 = prices.ewm(span=60).mean().iloc[-1]
    ema120 = prices.ewm(span=120).mean().iloc[-1]

    score = pd.Series(0.0, index=prices.columns)
    score += (close > ema20).astype(float) * 25.0
    score += (ema20 > ema60).astype(float) * 25.0
    score += (ema60 > ema120).astype(float) * 25.0
    score += (close > ema120).astype(float) * 25.0
    return score


def risk_score(prices: pd.DataFrame) -> pd.Series:
    returns = prices.pct_change(fill_method=None).replace([np.inf, -np.inf], np.nan)
    vol60 = returns.tail(60).std() * np.sqrt(252)

    p120 = prices.tail(120)
    rolling_peak = p120.cummax().replace(0, np.nan)
    dd = p120 / rolling_peak - 1.0
    mdd120 = dd.min().abs()

    vol_score = _rank_score(vol60, higher_is_better=False)
    mdd_score = _rank_score(mdd120, higher_is_better=False)
    return (0.5 * vol_score + 0.5 * mdd_score).clip(lower=0, upper=100)


def quality_score_us(fundamentals: pd.DataFrame) -> pd.Series:
    if fundamentals is None or fundamentals.empty:
        return pd.Series(dtype=float)

    df = fundamentals.set_index("ticker")
    growth = (
        _rank_score(df.get("revenue_growth", pd.Series(dtype=float)), True) * 0.4
        + _rank_score(df.get("earnings_growth", pd.Series(dtype=float)), True) * 0.4
        + _rank_score(df.get("market_cap", pd.Series(dtype=float)), True) * 0.2
    )

    quality = (
        _rank_score(df.get("roe", pd.Series(dtype=float)), True) * 0.35
        + _rank_score(df.get("operating_margin", pd.Series(dtype=float)), True) * 0.25
        + _rank_score(df.get("debt_to_equity", pd.Series(dtype=float)), False) * 0.20
        + _rank_score(df.get("avg_dollar_volume", pd.Series(dtype=float)), True) * 0.20
    )

    out = (0.5 * growth + 0.5 * quality).clip(lower=0, upper=100)
    out.name = "quality_score"
    return out


def quality_score_kr(fundamentals: pd.DataFrame) -> pd.Series:
    if fundamentals is None or fundamentals.empty:
        return pd.Series(dtype=float)
    df = fundamentals.set_index("ticker")
    base = pd.to_numeric(df.get("quality_base", pd.Series(50.0, index=df.index)), errors="coerce").fillna(50.0)
    liq = _rank_score(df.get("traded_value_1d", pd.Series(dtype=float)), True)
    out = (0.7 * base + 0.3 * liq).clip(lower=0, upper=100)
    out.name = "quality_score"
    return out


def build_factor_scores(
    prices: pd.DataFrame,
    weights: dict[str, float],
    market: str,
    fundamentals: pd.DataFrame | None = None,
) -> pd.DataFrame:
    if prices.empty:
        return pd.DataFrame(columns=[
            "ticker", "momentum_score", "trend_score", "quality_score", "risk_score", "final_score", "market"
        ])

    mom = momentum_components(prices)
    mom_raw = 0.4 * mom["r12_1"] + 0.3 * mom["r6_1"] + 0.2 * mom["r3_1"] + 0.1 * mom["r1"]
    momentum = _rank_score(mom_raw, higher_is_better=True)
    trend = trend_score(prices)
    risk = risk_score(prices)

    if market.upper() == "US":
        q = quality_score_us(fundamentals)
    else:
        q = quality_score_kr(fundamentals)

    q = q.reindex(prices.columns).fillna(50.0)

    final = (
        float(weights["momentum"]) * momentum
        + float(weights["trend"]) * trend
        + float(weights["quality"]) * q
        + float(weights["risk"]) * risk
    )

    out = pd.DataFrame(
        {
            "ticker": prices.columns,
            "momentum_score": momentum.reindex(prices.columns).values,
            "trend_score": trend.reindex(prices.columns).values,
            "quality_score": q.reindex(prices.columns).values,
            "risk_score": risk.reindex(prices.columns).values,
            "final_score": final.reindex(prices.columns).values,
            "market": market.upper(),
        }
    )
    out = out.replace([np.inf, -np.inf], np.nan).dropna(subset=["final_score"])
    out = out.sort_values("final_score", ascending=False).reset_index(drop=True)
    out["rank"] = range(1, len(out) + 1)
    return out

