
# Watch Ads & Earn — Telegram Bot (Python, SQLite)

A copy‑paste ready Telegram bot: watch ads → claim rewards → withdraw (admin approval). 24/7 hosting via Railway supported.

## Quick Start
1) Install deps
```bash
pip install -r requirements.txt
```
2) Create `.env` (copy from example) and set your values.
3) Run
```bash
python main.py
```
4) Deploy 24/7 on Railway
- Push repo to GitHub
- Railway → New Project → Deploy from GitHub
- Add variables: `BOT_TOKEN`, `ADMIN_IDS`, `WEBSITE_URL` (+ optional: `COOLDOWN_SECONDS`, `REWARD_PER_AD`)
- Deploy

## Commands
- `/start` — menu with **Watch Ad / Balance / Withdraw / Website**
- `/withdraw <amount>` — user creates request
- Admin:
  - `/pending`
  - `/approve <withdraw_id>`
  - `/reject <withdraw_id> <reason>`

## Files
- `main.py` — bot code
- `ads.json` — your ads
- `.env.example` — environment template
- `requirements.txt`, `Procfile`, `runtime.txt`
