from __future__ import annotations

import pandas as pd

from src.strategy.regime import calculate_regime, evaluate_defense_mode


def test_calculate_regime_on_when_close_above_ma():
    s = pd.Series([100 + i * 0.5 for i in range(260)])
    result = calculate_regime(s, ma_window=200)
    assert result["on"] is True


def test_calculate_regime_off_when_close_below_ma():
    base = [100 + i * 0.2 for i in range(259)] + [50]
    s = pd.Series(base)
    result = calculate_regime(s, ma_window=200)
    assert result["on"] is False


def test_evaluate_defense_mode_neutral_thresholds():
    equity = pd.Series([100, 105, 110, 95, 88])
    out = evaluate_defense_mode(equity, risk_mode="neutral")
    assert out["status"] in {"defense", "risk_off", "normal"}
    assert 0.0 <= out["exposure_scale"] <= 1.0
