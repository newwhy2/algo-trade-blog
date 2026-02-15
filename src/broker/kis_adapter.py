from __future__ import annotations

import math

import pandas as pd

from src.data.kr_kis import KISAPIError, KISClient


class KISAdapter:
    def __init__(self, strict: bool = False):
        self.strict = strict
        self._client: KISClient | None = None

    @property
    def client(self) -> KISClient:
        if self._client is None:
            self._client = KISClient.from_env()
        return self._client

    def get_positions(self) -> pd.DataFrame:
        try:
            df = self.client.get_positions()
            if df.empty:
                return pd.DataFrame(columns=["ticker", "qty", "market"])
            cols = ["ticker", "qty", "market"]
            for col in cols:
                if col not in df.columns:
                    df[col] = 0 if col == "qty" else ""
            return df[cols]
        except Exception as exc:
            if self.strict:
                raise
            return pd.DataFrame(columns=["ticker", "qty", "market"])

    def get_cash(self) -> float:
        try:
            return float(self.client.get_cash())
        except Exception:
            if self.strict:
                raise
            return 0.0

    def normalize_ticker(self, ticker: str) -> str:
        value = str(ticker).strip().upper()
        if value.endswith(".KS") or value.endswith(".KQ"):
            value = value.split(".")[0]
        if value.isdigit():
            value = value.zfill(6)
        return value

    def estimate_qty(self, delta_value: float, ref_price: float) -> int:
        if ref_price <= 0:
            return 0
        return int(math.floor(abs(delta_value) / ref_price))

    def is_available(self) -> bool:
        try:
            _ = self.client
            return True
        except KISAPIError:
            return False
