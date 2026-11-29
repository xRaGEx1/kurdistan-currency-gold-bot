# 🇮🇶 بۆتی نرخی دراو، زێڕ و زیو لە هەرێمی کوردستان و عێراق
### Kurdistan Region / Iraq Currency, Gold & Silver Price Monitor Telegram Bot

A complete, production-ready asynchronous Telegram bot in **Python 3.11+** built with `python-telegram-bot` (v21+), `FastAPI`, `Uvicorn`, `aiosqlite`, `httpx`, and `beautifulsoup4`, tailored specifically to the **Kurdistan Region & Iraq parallel market** (`100 USD` waraqa standard across 5 city markets, 16 traded currencies in real bazaar IQD, Global Gold & Silver Ounces, local `5g` Mithqal for `18K`, `21K`, `22K`, `24K` gold and silver, and a Weekly & Monthly Quantitative + Gemini AI Gold & Silver Forecast Engine).

---

## ✨ Features

1. **📊 Live Kurdistan & Iraq Parallel Market Prices (`📊 نرخی ئێستا`)**
   - Multi-source live local market scraper ([`bot/providers/iraq_market_provider.py`](file:///C:/Users/Soran%20Store/.gemini/antigravity/scratch/kurdistan-currency-gold-bot/bot/providers/iraq_market_provider.py)) fetching actual parallel-market rates from `iraqsm.com/en/fx`, `iraqsm.com/en/gold`, `t.me/s/BorsayKurdistan`, Yahoo Finance (`SI=F`), and global FX cross-rates across **5 city markets**, **16 currencies**, **5 gold items**, and **3 silver items**.
   - Inline tabs: `🏙️ بازاڕی شارەکان`, `💵 دراوە سەرەکییەکان`, `🌍 هەموو دراوەکان`, `🪙 زێڕ و زیو` (with live **Gold/Silver Ratio**), and `🔄 نوێکردنەوە`.

2. **🔮 Weekly (7-Day) & Monthly (30-Day) Gold & Silver Forecast (`🔮 پێشبینیی زێڕ و زیو`)**
   - Ingests 1-year daily OHLCV candles (`GC=F`, `SI=F`), macro indicators (`DX-Y.NYB`, `^TNX`, `CL=F`), and live Google News RSS headlines ([`bot/services/news_macro_service.py`](file:///C:/Users/Soran%20Store/.gemini/antigravity/scratch/kurdistan-currency-gold-bot/bot/services/news_macro_service.py)).
   - Computes strict Python quantitative ranges (`Bearish`, `Base`, `Bullish`) in USD Ounce and local Kurdistan IQD Mithqal/Gram, paired with anti-hallucination Gemini AI narrative analysis (and deterministic Sorani Kurdish fallback) ([`bot/services/precious_metals_forecast.py`](file:///C:/Users/Soran%20Store/.gemini/antigravity/scratch/kurdistan-currency-gold-bot/bot/services/precious_metals_forecast.py)).

3. **🔔 Custom Price Alerts (`🔔 ئاگادارکەرەوەی تایبەت`) & 🧮 Fast Calculator (`🧮 حاسیبەی خێرا`)**
   - Supports all 16 currencies, 5 city markets, gold karats, and silver in both Guided Mode and Smart Quick-Input chat mode.

---

## ☁️ 24/7 Free Cloud Deployment on Render.com + `cron-job.org`

### 1. Push to GitHub
The included [`.gitignore`](file:///C:/Users/Soran%20Store/.gemini/antigravity/scratch/kurdistan-currency-gold-bot/.gitignore) automatically excludes `.env`, `.venv/`, and `data/bot.db` so your secrets and local virtual environment are never committed.

```powershell
git init
git add .
git commit -m "Initial commit: Kurdistan Currency, Gold & Silver Telegram Bot"
git branch -M main
git remote add origin https://github.com/<your-username>/<your-repo>.git
git push -u origin main
```

### 2. Deploy on Render.com (Free Web Service)
1. Sign in to [Render.com](https://render.com) and click **New +** -> **Blueprint** (to use [`render.yaml`](file:///C:/Users/Soran%20Store/.gemini/antigravity/scratch/kurdistan-currency-gold-bot/render.yaml) automatically) or **Web Service**.
2. Connect your GitHub repository.
3. Verify the commands:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `uvicorn web:app --host 0.0.0.0 --port $PORT`
4. Set the Environment Variables in Render:
   - `BOT_TOKEN`: Your Telegram Bot Token from `@BotFather`.
   - `ADMIN_IDS`: Your numeric Telegram User ID (e.g., `1106689868`).
   - `WEBHOOK_SECRET`: A strong random secret string (e.g., `krd_webhook_9f8a7b6c`).
   - `CRON_SECRET`: A strong random secret string (e.g., `krd_cron_3d2e1f4a`).
   - `GEMINI_API_KEY`: *(Optional)* Your Google Gemini API key for AI news interpretation.
5. On startup, [`web.py`](file:///C:/Users/Soran%20Store/.gemini/antigravity/scratch/kurdistan-currency-gold-bot/web.py) reads Render's automatic `RENDER_EXTERNAL_URL` (or `WEBHOOK_BASE_URL`) and automatically registers your Telegram webhook to:
   `https://<your-service>.onrender.com/webhook/<WEBHOOK_SECRET>`

### 3. Keep Awake & Trigger Alerts 24/7 with `cron-job.org`
Render's free tier spins down after 15 minutes of inactivity. To keep the bot awake 24/7 and check live prices & user alerts every minute:
1. Create a free account at [cron-job.org](https://cron-job.org).
2. Create a new Cronjob with:
   - **URL:** `https://<your-service>.onrender.com/cron?key=<CRON_SECRET>`
   - **Execution Schedule:** Every **1 minute** (or **5 minutes**).
3. Each request to `/cron?key=<CRON_SECRET>` keeps the Render container awake, scrapes the latest live Kurdistan/Iraq market prices, evaluates all active alerts, and returns JSON:
   ```json
   {
     "status": "ok",
     "updated_assets_count": 29,
     "triggered_alerts_count": 0
   }
   ```
4. You can also monitor `/health` (`GET https://<your-service>.onrender.com/health`), which returns `200 OK` `{"status": "ok"}`.

---

## 💻 Local Polling Mode (`main.py`)

For local development using long-polling instead of webhooks:
```powershell
Copy-Item .env.example .env
.\.venv\Scripts\python.exe main.py
```

---

## 🧪 Running Unit Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```
