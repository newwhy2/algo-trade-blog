from __future__ import annotations

import datetime as dt
from io import StringIO

import pandas as pd
import requests
import yfinance as yf


DEFAULT_US_FALLBACK = [
    "AAPL", "MSFT", "NVDA", "AMZN", "GOOGL", "META", "TSLA", "AVGO", "JPM", "LLY",
    "V", "WMT", "XOM", "JNJ", "PG", "MA", "COST", "HD", "ABBV", "KO",
    "MRK", "PEP", "BAC", "CRM", "NFLX", "AMD", "ORCL", "ADBE", "CSCO", "MCD",
]


_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0 Safari/537.36"
    )
}


def _normalize_ticker(ticker: str) -> str:
    return ticker.replace(".", "-").strip().upper()


def _extract_close(raw: pd.DataFrame) -> pd.DataFrame:
    if raw.empty:
        return pd.DataFrame()
    if isinstance(raw.columns, pd.MultiIndex):
        if "Close" in raw.columns.get_level_values(0):
            close = raw.xs("Close", axis=1, level=0)
        else:
            close = raw.xs(raw.columns.levels[0][0], axis=1, level=0)
    else:
        close = raw[["Close"]] if "Close" in raw.columns else raw

    close = close.dropna(how="all")
    close.index = pd.to_datetime(close.index)

    if isinstance(close, pd.Series):
        close = close.to_frame()
    if len(close.columns) == 1 and close.columns[0] == "Close":
        close.columns = ["SINGLE"]
    close.columns = [str(c).upper() for c in close.columns]
    return close


def _read_wikipedia_table(url: str) -> list[pd.DataFrame]:
    resp = requests.get(url, headers=_HEADERS, timeout=30)
    resp.raise_for_status()
    return pd.read_html(StringIO(resp.text))


def load_sp500_tickers() -> list[str]:
    try:
        tables = _read_wikipedia_table("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies")
        df = tables[0]
        out = [_normalize_ticker(x) for x in df["Symbol"].astype(str).tolist()]
        return sorted(set(out))
    except Exception:
        return []


def load_nasdaq100_tickers() -> list[str]:
    try:
        tables = _read_wikipedia_table("https://en.wikipedia.org/wiki/Nasdaq-100")
        for df in tables:
            cols = [str(c).lower() for c in df.columns]
            for idx, col in enumerate(cols):
                if "ticker" in col or "symbol" in col:
                    out = [_normalize_ticker(x) for x in df.iloc[:, idx].astype(str).tolist()]
                    out = [x for x in out if x and x != "NAN"]
                    return sorted(set(out))
    except Exception:
        pass
    return []


def load_us_universe(max_tickers: int = 300) -> list[str]:
    combined = sorted(set(load_sp500_tickers() + load_nasdaq100_tickers()))
    if not combined:
        combined = DEFAULT_US_FALLBACK.copy()
    if max_tickers > 0:
        return combined[:max_tickers]
    return combined


def download_us_prices(
    tickers: list[str],
    start: dt.date,
    end: dt.date,
) -> pd.DataFrame:
    if not tickers:
        return pd.DataFrame()
    raw = yf.download(
        tickers,
        start=start,
        end=end,
        auto_adjust=True,
        progress=False,
        group_by="column",
        threads=True,
    )
    close = _extract_close(raw)
    # Drop helper column name used only when a single ticker download returns "Close"
    if "SINGLE" in close.columns and len(tickers) == 1:
        close.columns = [tickers[0]]
    return close


def download_us_proxy(start: dt.date, end: dt.date, symbol: str = "SPY") -> pd.Series:
    raw = yf.download(symbol, start=start, end=end, auto_adjust=True, progress=False)
    close = _extract_close(raw)
    if close.empty:
        return pd.Series(dtype=float)
    if symbol in close.columns:
        out = close[symbol]
    else:
        out = close.iloc[:, 0]
    out.name = symbol
    return out


def fetch_us_fundamentals(tickers: list[str], max_tickers: int = 200) -> pd.DataFrame:
    rows: list[dict[str, float | str]] = []
    for ticker in tickers[:max_tickers]:
        row = {
            "ticker": ticker,
            "revenue_growth": float("nan"),
            "earnings_growth": float("nan"),
            "roe": float("nan"),
            "operating_margin": float("nan"),
            "debt_to_equity": float("nan"),
            "market_cap": float("nan"),
            "avg_dollar_volume": float("nan"),
        }
        try:
            tk = yf.Ticker(ticker)
            info = tk.get_info() or {}
            row["revenue_growth"] = info.get("revenueGrowth", float("nan"))
            row["earnings_growth"] = info.get("earningsGrowth", float("nan"))
            row["roe"] = info.get("returnOnEquity", float("nan"))
            row["operating_margin"] = info.get("operatingMargins", float("nan"))
            dte = info.get("debtToEquity", float("nan"))
            row["debt_to_equity"] = (dte / 100.0) if isinstance(dte, (int, float)) and dte > 10 else dte
            row["market_cap"] = info.get("marketCap", float("nan"))
            price = info.get("regularMarketPrice") or info.get("currentPrice") or float("nan")
            vol = info.get("averageDailyVolume10Day", float("nan"))
            row["avg_dollar_volume"] = (price * vol) if pd.notna(price) and pd.notna(vol) else float("nan")
        except Exception:
            pass
        rows.append(row)
    return pd.DataFrame(rows)
