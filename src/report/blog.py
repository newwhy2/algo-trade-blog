from __future__ import annotations

import datetime as dt
import os
from pathlib import Path

import pandas as pd
import requests

_BLOGGER_REQUIRED_ENV = [
    "GOOGLE_CLIENT_ID",
    "GOOGLE_CLIENT_SECRET",
    "GOOGLE_REFRESH_TOKEN",
    "BLOGGER_BLOG_ID",
]


def _style_block() -> str:
    return """
<style>
body { font-family: Arial, sans-serif; color: #222; line-height: 1.5; }
.container { max-width: 1080px; margin: 0 auto; padding: 12px; }
.card { border: 1px solid #ddd; border-radius: 10px; padding: 12px; margin: 12px 0; background: #fff; }
.table-wrap { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-size: 13px; }
th, td { border: 1px solid #ddd; padding: 6px 8px; text-align: right; white-space: nowrap; }
th { background: #f2f5f8; text-align: center; }
td.left { text-align: left; }
.small { color: #666; font-size: 12px; }
.good { color: #0a7f2e; }
.bad { color: #b32020; }
</style>
"""


def _regime_line(regimes: dict) -> str:
    chunks = []
    for market in ["US", "KR"]:
        info = regimes.get(market, {})
        on = bool(info.get("on", False))
        cls = "good" if on else "bad"
        chunks.append(f"<li><strong>{market}</strong>: <span class='{cls}'>{'ON' if on else 'OFF'}</span> ({info.get('reason', '-')})</li>")
    return "<ul>" + "".join(chunks) + "</ul>"


def build_daily_brief_html(
    as_of: str,
    us_scores: pd.DataFrame,
    kr_scores: pd.DataFrame,
    regimes: dict,
    defense_state: dict,
    source_log: dict[str, str],
) -> tuple[str, str]:
    title = f"{as_of} Daily Market Brief (US+KR)"

    us_top = us_scores.head(10).copy()
    kr_top = kr_scores.head(10).copy()

    if not us_top.empty:
        us_top = us_top[["rank", "ticker", "final_score", "momentum_score", "trend_score", "quality_score", "risk_score"]]
    if not kr_top.empty:
        kr_top = kr_top[["rank", "ticker", "final_score", "momentum_score", "trend_score", "quality_score", "risk_score"]]

    us_html = us_top.to_html(index=False, border=1, justify="center") if not us_top.empty else "<p>No US candidates.</p>"
    kr_html = kr_top.to_html(index=False, border=1, justify="center") if not kr_top.empty else "<p>No KR candidates.</p>"

    source_items = "".join([f"<li>{k}: {v}</li>" for k, v in source_log.items()])

    body = f"""
{_style_block()}
<div class="container">
  <h2>{title}</h2>
  <div class="card">
    <h3>Regime</h3>
    {_regime_line(regimes)}
    <p>Defense status: <strong>{defense_state.get('status', 'normal')}</strong>, exposure scale: {float(defense_state.get('exposure_scale', 1.0)):.2f}</p>
  </div>
  <div class="card">
    <h3>US Top Signals</h3>
    <div class="table-wrap">{us_html}</div>
  </div>
  <div class="card">
    <h3>KR Top Signals</h3>
    <div class="table-wrap">{kr_html}</div>
  </div>
  <div class="card">
    <h3>Data Sources</h3>
    <ul>{source_items}</ul>
  </div>
  <p class="small">Not investment advice. For research and education only. Time basis: KST {as_of}.</p>
</div>
"""
    return title, body


def build_weekly_rebalance_html(
    as_of: str,
    targets: pd.DataFrame,
    orders: pd.DataFrame,
    regimes: dict,
    defense_state: dict,
    source_log: dict[str, str],
) -> tuple[str, str]:
    title = f"{as_of} Weekly Rebalance Plan (US+KR)"

    tdf = targets.copy()
    if not tdf.empty:
        tdf = tdf[["as_of", "market", "ticker", "target_weight", "reason"]]
    odf = orders.copy()
    if not odf.empty:
        odf = odf[["as_of", "broker", "market", "ticker", "side", "target_weight", "current_weight", "weight_diff", "ref_price", "order_qty"]]

    targets_html = tdf.to_html(index=False, border=1, justify="center") if not tdf.empty else "<p>No targets (risk-off or no valid data).</p>"
    orders_html = odf.to_html(index=False, border=1, justify="center") if not odf.empty else "<p>No order changes above threshold.</p>"

    source_items = "".join([f"<li>{k}: {v}</li>" for k, v in source_log.items()])

    body = f"""
{_style_block()}
<div class="container">
  <h2>{title}</h2>
  <div class="card">
    <h3>Regime and Risk State</h3>
    {_regime_line(regimes)}
    <p>Defense status: <strong>{defense_state.get('status', 'normal')}</strong>, exposure scale: {float(defense_state.get('exposure_scale', 1.0)):.2f}</p>
  </div>
  <div class="card">
    <h3>Model Portfolio Targets</h3>
    <div class="table-wrap">{targets_html}</div>
  </div>
  <div class="card">
    <h3>Order Proposal (Manual Execution)</h3>
    <div class="table-wrap">{orders_html}</div>
  </div>
  <div class="card">
    <h3>Data Sources</h3>
    <ul>{source_items}</ul>
  </div>
  <p class="small">Not investment advice. For research and education only. Time basis: KST {as_of}.</p>
</div>
"""
    return title, body


def build_backtest_html(
    as_of: str,
    metrics: dict,
    curve: pd.DataFrame,
) -> tuple[str, str]:
    title = f"{as_of} Backtest Summary (Absolute Return)"

    metric_rows = pd.DataFrame(
        [
            {"metric": "CAGR", "value": f"{metrics.get('cagr', 0.0) * 100:.2f}%"},
            {"metric": "Max Drawdown", "value": f"{metrics.get('max_drawdown', 0.0) * 100:.2f}%"},
            {"metric": "Win Rate", "value": f"{metrics.get('win_rate', 0.0) * 100:.2f}%"},
            {"metric": "Total Return", "value": f"{metrics.get('total_return', 0.0) * 100:.2f}%"},
            {"metric": "Avg Turnover", "value": f"{metrics.get('avg_turnover', 0.0) * 100:.2f}%"},
        ]
    )
    metric_html = metric_rows.to_html(index=False, border=1, justify="center")

    tail = curve.tail(20).copy()
    tail["date"] = pd.to_datetime(tail["date"]).dt.strftime("%Y-%m-%d")
    tail_html = tail.to_html(index=False, border=1, justify="center") if not tail.empty else "<p>No curve data.</p>"

    body = f"""
{_style_block()}
<div class="container">
  <h2>{title}</h2>
  <div class="card">
    <h3>Metrics</h3>
    <div class="table-wrap">{metric_html}</div>
  </div>
  <div class="card">
    <h3>Equity Curve (Recent 20 rows)</h3>
    <div class="table-wrap">{tail_html}</div>
  </div>
  <p class="small">Not investment advice. For research and education only.</p>
</div>
"""
    return title, body


def get_blogger_access_token(client_id: str, client_secret: str, refresh_token: str) -> str:
    url = "https://oauth2.googleapis.com/token"
    payload = {
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }
    resp = requests.post(url, data=payload, timeout=30)
    if resp.status_code >= 300:
        raise RuntimeError(f"Blogger token request failed: {resp.status_code} {resp.text[:240]}")
    token = resp.json().get("access_token")
    if not token:
        raise RuntimeError("Blogger token response missing access_token")
    return token


def post_to_blogger(title: str, content_html: str) -> str:
    env = {key: os.getenv(key, "").strip() for key in _BLOGGER_REQUIRED_ENV}
    missing = [key for key, value in env.items() if not value]
    if missing:
        joined = ", ".join(missing)
        raise RuntimeError(
            "Missing Blogger credentials in environment. "
            f"Missing keys: {joined}. "
            "Create a .env file in project root (copy .env.example) or set env vars in current shell."
        )

    client_id = env["GOOGLE_CLIENT_ID"]
    client_secret = env["GOOGLE_CLIENT_SECRET"]
    refresh_token = env["GOOGLE_REFRESH_TOKEN"]
    blog_id = env["BLOGGER_BLOG_ID"]

    access_token = get_blogger_access_token(client_id, client_secret, refresh_token)
    url = f"https://www.googleapis.com/blogger/v3/blogs/{blog_id}/posts/"
    headers = {"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"}
    body = {
        "kind": "blogger#post",
        "blog": {"id": blog_id},
        "title": title,
        "content": content_html,
    }

    resp = requests.post(url, headers=headers, json=body, timeout=60)
    if resp.status_code >= 300:
        raise RuntimeError(f"Blogger post failed: {resp.status_code} {resp.text[:240]}")
    return resp.json().get("url", "")


def should_auto_post(config: dict) -> bool:
    conf = bool(config.get("publish", {}).get("auto_post", False))
    env = os.getenv("BLOGGER_AUTO_POST", "false").strip().lower() in {"1", "true", "yes", "on"}
    return conf or env
