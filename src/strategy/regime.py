from __future__ import annotations

import pandas as pd


def compute_drawdown(equity: pd.Series) -> pd.Series:
    peak = equity.cummax().replace(0, pd.NA)
    dd = equity / peak - 1.0
    return dd.fillna(0.0)


def calculate_regime(series: pd.Series, ma_window: int = 200) -> dict[str, float | bool]:
    s = series.dropna()
    if len(s) < ma_window:
        return {
            "on": False,
            "close": float(s.iloc[-1]) if len(s) else 0.0,
            "ma": float("nan"),
            "reason": "insufficient_history",
        }

    close = float(s.iloc[-1])
    ma = float(s.rolling(ma_window).mean().iloc[-1])
    on = close > ma
    return {
        "on": bool(on),
        "close": close,
        "ma": ma,
        "reason": "close_above_ma200" if on else "close_below_ma200",
    }


def compute_market_regimes(us_proxy: pd.Series, kr_proxy: pd.Series) -> dict[str, dict[str, float | bool]]:
    return {
        "US": calculate_regime(us_proxy, ma_window=200),
        "KR": calculate_regime(kr_proxy, ma_window=200),
    }


def evaluate_defense_mode(equity_curve: pd.Series, risk_mode: str = "neutral") -> dict[str, float | str]:
    if equity_curve.empty:
        return {
            "status": "normal",
            "current_drawdown": 0.0,
            "max_drawdown": 0.0,
            "exposure_scale": 1.0,
        }

    dd = compute_drawdown(equity_curve)
    current_dd = float(dd.iloc[-1])
    max_dd = float(dd.min())

    settings = {
        "conservative": {"soft": -0.10, "hard": -0.15},
        "neutral": {"soft": -0.15, "hard": -0.20},
        "aggressive": {"soft": -0.20, "hard": -0.25},
    }
    cfg = settings.get(risk_mode, settings["neutral"])

    if current_dd <= cfg["hard"]:
        status = "risk_off"
        exposure = 0.0
    elif current_dd <= cfg["soft"]:
        status = "defense"
        exposure = 0.5
    else:
        status = "normal"
        exposure = 1.0

    return {
        "status": status,
        "current_drawdown": current_dd,
        "max_drawdown": max_dd,
        "exposure_scale": exposure,
    }
