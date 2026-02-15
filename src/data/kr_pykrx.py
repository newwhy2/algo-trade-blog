from __future__ import annotations

import datetime as dt

import pandas as pd
from pykrx import stock


def _as_str(d: dt.date) -> str:
    return d.strftime("%Y%m%d")


def latest_trading_date(base_date: dt.date | None = None, lookback_days: int = 14) -> dt.date:
    cursor = base_date or dt.date.today()
    for _ in range(lookback_days):
        d = _as_str(cursor)
        try:
            probe = stock.get_market_ticker_list(date=d, market="KOSPI")
            if probe:
                return cursor
        except Exception:
            pass
        cursor -= dt.timedelta(days=1)
    raise RuntimeError("Could not resolve latest KRX trading date")


def _market_ohlcv_by_ticker(date_str: str, market: str = "ALL") -> pd.DataFrame:
    df = stock.get_market_ohlcv_by_ticker(date_str, market=market)
    if df is None or df.empty:
        return pd.DataFrame(columns=["ticker", "traded_value_1d"])

    df = df.rename_axis("ticker").reset_index()
    if "거래대금" in df.columns:
        traded = pd.to_numeric(df["거래대금"], errors="coerce")
    elif {"거래량", "종가"}.issubset(set(df.columns)):
        traded = pd.to_numeric(df["거래량"], errors="coerce") * pd.to_numeric(df["종가"], errors="coerce")
    else:
        traded = pd.Series([float("nan")] * len(df))

    out = pd.DataFrame({
        "ticker": df["ticker"].astype(str),
        "traded_value_1d": traded,
    })
    return out


def load_kr_universe(
    max_tickers: int = 300,
    min_traded_value_krw: float = 2_000_000_000,
    base_date: dt.date | None = None,
) -> list[str]:
    trade_date = latest_trading_date(base_date=base_date)
    date_str = _as_str(trade_date)

    try:
        tv = _market_ohlcv_by_ticker(date_str, market="ALL")
        tv = tv.dropna(subset=["traded_value_1d"])
        tv = tv[tv["traded_value_1d"] >= float(min_traded_value_krw)]
        tickers = tv.sort_values("traded_value_1d", ascending=False)["ticker"].astype(str).tolist()
    except Exception:
        kospi = stock.get_market_ticker_list(date_str, market="KOSPI")
        kosdaq = stock.get_market_ticker_list(date_str, market="KOSDAQ")
        tickers = sorted(set(kospi + kosdaq))

    if max_tickers > 0:
        return tickers[:max_tickers]
    return tickers


def download_kr_prices(tickers: list[str], start: dt.date, end: dt.date) -> pd.DataFrame:
    cols = []
    for ticker in tickers:
        try:
            df = stock.get_market_ohlcv_by_date(_as_str(start), _as_str(end), ticker)
        except Exception:
            continue
        if df is None or df.empty:
            continue
        close_col = "종가" if "종가" in df.columns else df.columns[0]
        close = pd.to_numeric(df[close_col], errors="coerce")
        close.index = pd.to_datetime(close.index)
        close.name = str(ticker).zfill(6)
        cols.append(close)

    if not cols:
        return pd.DataFrame()

    out = pd.concat(cols, axis=1)
    out = out.sort_index().dropna(how="all")
    return out


def fetch_kr_liquidity_snapshot(tickers: list[str], as_of: dt.date | None = None) -> pd.DataFrame:
    target_date = latest_trading_date(as_of)
    d = _as_str(target_date)

    cap = stock.get_market_cap_by_ticker(d, market="ALL")
    cap = cap.rename_axis("ticker").reset_index()
    cap_col = "시가총액" if "시가총액" in cap.columns else None

    tv = _market_ohlcv_by_ticker(d, market="ALL")

    if cap_col is None:
        cap = pd.DataFrame({"ticker": tv["ticker"], "market_cap": float("nan")})
    else:
        cap = cap[["ticker", cap_col]].rename(columns={cap_col: "market_cap"})

    merged = pd.merge(cap, tv, on="ticker", how="outer")
    merged["ticker"] = merged["ticker"].astype(str)
    merged = merged[merged["ticker"].isin([str(t) for t in tickers])]
    merged["market_cap"] = pd.to_numeric(merged["market_cap"], errors="coerce")
    merged["traded_value_1d"] = pd.to_numeric(merged["traded_value_1d"], errors="coerce")

    # Conservative baseline quality score for KR when statement data is limited.
    merged["quality_base"] = 50.0
    if merged["market_cap"].notna().any():
        merged["quality_base"] += (merged["market_cap"].rank(pct=True).fillna(0.5) - 0.5) * 20
    if merged["traded_value_1d"].notna().any():
        merged["quality_base"] += (merged["traded_value_1d"].rank(pct=True).fillna(0.5) - 0.5) * 20
    merged["quality_base"] = merged["quality_base"].clip(lower=20, upper=80)

    return merged[["ticker", "market_cap", "traded_value_1d", "quality_base"]]
