# algo-trade-blog

Independent project for mixed US+KR signal generation, weekly rebalance planning, backtesting, and Blogger publishing.

## Scope
- Signal generation (US + KR)
- Weekly model portfolio rebalance plan (manual execution)
- Absolute-return backtest with transaction cost and slippage
- Daily/weekly HTML report generation and optional Blogger posting

## CLI
```bash
python -m src.cli daily-brief --date 2026-02-15
python -m src.cli weekly-rebalance --date 2026-02-15
python -m src.cli backtest --from 2023-01-01 --to 2026-02-15
python -m src.cli publish --target blogger --input "output/*.html"
```

## Setup
```bash
pip install -r requirements.txt
copy .env.example .env
```

## Secrets
- GOOGLE_CLIENT_ID
- GOOGLE_CLIENT_SECRET
- GOOGLE_REFRESH_TOKEN
- BLOGGER_BLOG_ID
- KIS_APP_KEY
- KIS_APP_SECRET
- KIS_ACCOUNT_ID

## Notes
- This project does not execute live orders.
- Weekly output includes order proposal CSV for manual broker input.
- For educational/research use only.
