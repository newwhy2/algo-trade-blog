from __future__ import annotations

import pandas as pd

from src.strategy.portfolio import build_order_plan, build_targets


def test_build_targets_respects_market_slots_and_regime():
    us_scores = pd.DataFrame(
        {
            "ticker": ["A", "B", "C"],
            "rank": [1, 2, 3],
            "final_score": [90, 80, 70],
        }
    )
    kr_scores = pd.DataFrame(
        {
            "ticker": ["005930", "000660", "035420"],
            "rank": [1, 2, 3],
            "final_score": [91, 85, 72],
        }
    )
    cfg = {
        "portfolio_size": 12,
        "portfolio": {"us_slots": 2, "kr_slots": 2, "max_single_weight": 0.1},
    }
    regimes = {"US": {"on": True}, "KR": {"on": False}}
    targets = build_targets(us_scores, kr_scores, regimes, cfg, as_of="2026-02-15", defense_scale=1.0)
    assert len(targets) == 2
    assert (targets["market"] == "US").all()


def test_build_order_plan_min_diff_filter():
    targets = pd.DataFrame(
        {
            "as_of": ["2026-02-15", "2026-02-15"],
            "ticker": ["A", "B"],
            "market": ["US", "US"],
            "target_weight": [0.10, 0.10],
            "reason": ["r1", "r2"],
        }
    )
    current = pd.DataFrame(
        {
            "ticker": ["A", "B"],
            "market": ["US", "US"],
            "qty": [100, 100],
        }
    )
    latest = pd.Series({"A": 100.0, "B": 100.0})
    cfg = {"portfolio": {"min_rebalance_diff": 0.02}}
    orders = build_order_plan(targets, current, latest, portfolio_value=20000.0, config=cfg, broker="TEST")
    # current weights are both 0.5, target 0.1 => both should generate SELL orders
    assert not orders.empty
    assert set(orders["side"]) == {"SELL"}
