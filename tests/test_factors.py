from __future__ import annotations

import numpy as np
import pandas as pd

from src.strategy.factors import build_factor_scores


def _make_prices(n_days: int = 300) -> pd.DataFrame:
    idx = pd.bdate_range("2024-01-01", periods=n_days)
    data = {
        "AAA": np.linspace(100, 200, n_days),
        "BBB": np.linspace(120, 140, n_days),
        "CCC": np.linspace(80, 220, n_days),
        "DDD": np.linspace(90, 60, n_days),
    }
    return pd.DataFrame(data, index=idx)


def test_build_factor_scores_us_basic():
    prices = _make_prices()
    fundamentals = pd.DataFrame(
        {
            "ticker": ["AAA", "BBB", "CCC", "DDD"],
            "revenue_growth": [0.12, 0.03, 0.20, -0.01],
            "earnings_growth": [0.15, 0.02, 0.18, -0.03],
            "roe": [0.2, 0.1, 0.25, 0.05],
            "operating_margin": [0.18, 0.12, 0.2, 0.03],
            "debt_to_equity": [0.4, 0.8, 0.3, 1.5],
            "market_cap": [10e9, 8e9, 12e9, 2e9],
            "avg_dollar_volume": [1e8, 8e7, 1.2e8, 2e7],
        }
    )
    scores = build_factor_scores(prices, {"momentum": 0.55, "trend": 0.20, "quality": 0.15, "risk": 0.10}, "US", fundamentals)
    assert not scores.empty
    assert set(["ticker", "final_score", "rank"]).issubset(scores.columns)
    assert scores["final_score"].between(0, 100).all()
