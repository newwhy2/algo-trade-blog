from __future__ import annotations

from typing import Protocol

import pandas as pd


class BrokerAdapter(Protocol):
    def get_positions(self) -> pd.DataFrame:
        """Return DataFrame with at least ticker, qty, market columns."""

    def get_cash(self) -> float:
        """Return available cash amount in account currency."""

    def normalize_ticker(self, ticker: str) -> str:
        """Normalize broker-specific ticker format."""

    def estimate_qty(self, delta_value: float, ref_price: float) -> int:
        """Estimate integer order quantity from value delta and reference price."""
