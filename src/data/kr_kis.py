from __future__ import annotations

import datetime as dt
import os
from dataclasses import dataclass

import pandas as pd
import requests


class KISAPIError(RuntimeError):
    """Raised when KIS API request fails."""


@dataclass
class KISCredentials:
    app_key: str
    app_secret: str
    account_id: str
    base_url: str = "https://openapi.koreainvestment.com:9443"


def parse_account_id(account_id: str) -> tuple[str, str]:
    if "-" in account_id:
        cano, prdt = account_id.split("-", 1)
        return cano.strip(), prdt.strip()
    if len(account_id) >= 10:
        return account_id[:8], account_id[8:10]
    raise ValueError("KIS_ACCOUNT_ID must be in format CANO-ACNT_PRDT_CD, e.g. 12345678-01")


class KISClient:
    def __init__(self, creds: KISCredentials):
        self.creds = creds
        self._access_token: str | None = None

    @classmethod
    def from_env(cls) -> "KISClient":
        app_key = os.getenv("KIS_APP_KEY", "")
        app_secret = os.getenv("KIS_APP_SECRET", "")
        account_id = os.getenv("KIS_ACCOUNT_ID", "")
        base_url = os.getenv("KIS_BASE_URL", "https://openapi.koreainvestment.com:9443")
        if not (app_key and app_secret and account_id):
            raise KISAPIError("Missing KIS credentials in environment")
        return cls(KISCredentials(app_key=app_key, app_secret=app_secret, account_id=account_id, base_url=base_url))

    def _request_token(self) -> str:
        url = f"{self.creds.base_url}/oauth2/tokenP"
        payload = {
            "grant_type": "client_credentials",
            "appkey": self.creds.app_key,
            "appsecret": self.creds.app_secret,
        }
        resp = requests.post(url, json=payload, timeout=20)
        if resp.status_code >= 300:
            raise KISAPIError(f"Token request failed: {resp.status_code} {resp.text[:240]}")
        data = resp.json()
        token = data.get("access_token")
        if not token:
            raise KISAPIError("Token response did not include access_token")
        return token

    @property
    def access_token(self) -> str:
        if not self._access_token:
            self._access_token = self._request_token()
        return self._access_token

    def _headers(self, tr_id: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.access_token}",
            "appkey": self.creds.app_key,
            "appsecret": self.creds.app_secret,
            "tr_id": tr_id,
            "custtype": "P",
            "content-type": "application/json; charset=utf-8",
        }

    def get_positions(self) -> pd.DataFrame:
        cano, prdt = parse_account_id(self.creds.account_id)
        url = f"{self.creds.base_url}/uapi/domestic-stock/v1/trading/inquire-balance"
        params = {
            "CANO": cano,
            "ACNT_PRDT_CD": prdt,
            "AFHR_FLPR_YN": "N",
            "OFL_YN": "",
            "INQR_DVSN": "02",
            "UNPR_DVSN": "01",
            "FUND_STTL_ICLD_YN": "N",
            "FNCG_AMT_AUTO_RDPT_YN": "N",
            "PRCS_DVSN": "01",
            "CTX_AREA_FK100": "",
            "CTX_AREA_NK100": "",
        }
        resp = requests.get(url, headers=self._headers("TTTC8434R"), params=params, timeout=20)
        if resp.status_code >= 300:
            raise KISAPIError(f"Position request failed: {resp.status_code} {resp.text[:240]}")

        data = resp.json()
        rows = []
        for item in data.get("output1", []):
            ticker = str(item.get("pdno", "")).zfill(6)
            qty = float(item.get("hldg_qty", item.get("hold_qty", 0)) or 0)
            avg_price = float(item.get("pchs_avg_pric", item.get("pchs_pric", 0)) or 0)
            rows.append(
                {
                    "ticker": ticker,
                    "qty": qty,
                    "avg_price": avg_price,
                    "market": "KR",
                }
            )
        return pd.DataFrame(rows)

    def get_cash(self) -> float:
        cano, prdt = parse_account_id(self.creds.account_id)
        url = f"{self.creds.base_url}/uapi/domestic-stock/v1/trading/inquire-balance"
        params = {
            "CANO": cano,
            "ACNT_PRDT_CD": prdt,
            "AFHR_FLPR_YN": "N",
            "OFL_YN": "",
            "INQR_DVSN": "02",
            "UNPR_DVSN": "01",
            "FUND_STTL_ICLD_YN": "N",
            "FNCG_AMT_AUTO_RDPT_YN": "N",
            "PRCS_DVSN": "01",
            "CTX_AREA_FK100": "",
            "CTX_AREA_NK100": "",
        }
        resp = requests.get(url, headers=self._headers("TTTC8434R"), params=params, timeout=20)
        if resp.status_code >= 300:
            raise KISAPIError(f"Cash request failed: {resp.status_code} {resp.text[:240]}")

        data = resp.json()
        out2 = data.get("output2", [])
        if not out2:
            return 0.0
        record = out2[0]
        candidates = ["dnca_tot_amt", "prvs_rcdl_excc_amt", "tot_evlu_amt", "tot_evlu_pfls_amt"]
        for key in candidates:
            value = record.get(key)
            if value is not None:
                try:
                    return float(value)
                except (TypeError, ValueError):
                    continue
        return 0.0

    def get_daily_close(self, ticker: str, start: dt.date, end: dt.date) -> pd.Series:
        url = f"{self.creds.base_url}/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice"
        params = {
            "FID_COND_MRKT_DIV_CODE": "J",
            "FID_INPUT_ISCD": str(ticker).zfill(6),
            "FID_INPUT_DATE_1": start.strftime("%Y%m%d"),
            "FID_INPUT_DATE_2": end.strftime("%Y%m%d"),
            "FID_PERIOD_DIV_CODE": "D",
            "FID_ORG_ADJ_PRC": "1",
        }
        resp = requests.get(url, headers=self._headers("FHKST03010100"), params=params, timeout=20)
        if resp.status_code >= 300:
            raise KISAPIError(f"Price request failed for {ticker}: {resp.status_code} {resp.text[:180]}")
        data = resp.json()
        rows = data.get("output2", [])
        if not rows:
            return pd.Series(dtype=float)

        out: dict[pd.Timestamp, float] = {}
        for row in rows:
            try:
                d = pd.to_datetime(row.get("stck_bsop_date"))
                close = float(row.get("stck_clpr", 0))
                if close > 0:
                    out[d] = close
            except Exception:
                continue
        if not out:
            return pd.Series(dtype=float)
        series = pd.Series(out).sort_index()
        series.name = str(ticker).zfill(6)
        return series


def download_kr_prices_kis(tickers: list[str], start: dt.date, end: dt.date) -> pd.DataFrame:
    client = KISClient.from_env()
    columns = []
    for ticker in tickers:
        try:
            col = client.get_daily_close(ticker=ticker, start=start, end=end)
            if not col.empty:
                columns.append(col)
        except Exception:
            continue

    if not columns:
        raise KISAPIError("KIS did not return usable KR price data")

    df = pd.concat(columns, axis=1)
    df = df.sort_index().dropna(how="all")
    return df
