# Rational Alpha 📈

> **BIST Financial Analysis & Paper-Trading Simulation System**

A data-driven stock market analysis platform for Borsa Istanbul (BIST), combining real-time KAP disclosure monitoring, NLP sentiment analysis, quantitative financial models, and a realistic paper-trading engine.

---

## 🏗️ Architecture

| Layer | Technology | Purpose |
|-------|-----------|---------|
| Data Ingestion | Playwright, yfinance, Scrapy | KAP disclosures, prices, news |
| Processing | BERTurk (fine-tuned), Celery | NLP sentiment, entity matching |
| Analytics | Pandas, NumPy, XGBoost, LightGBM | RSI, MACD, DCF, Machine Learning, Rational Score |
| Presentation | FastAPI + Next.js | REST API, WebSockets, React UI |
| Storage | TimescaleDB + Redis | Time-series prices, event bus |

---

## 🚀 Quick Start

### Prerequisites
- Docker Desktop (Windows/Mac/Linux)
- Git

### 1. Clone & Configure
```bash
git clone <repo-url>
cd rational-alpha
cp .env.example .env
# Edit .env and set DB_PASSWORD and SECRET_KEY
```

### 2. Launch the Stack
```bash
docker compose up -d
```

### 3. Run Database Migrations
```bash
docker compose exec api alembic upgrade head
```

### 4. Seed Initial Data (BIST-30 stocks + 5-year price history)
```bash
docker compose exec worker celery -A workers.celery_app call workers.tasks.seed_initial_data
```

### 5. Access the Application
| Service | URL |
|---------|-----|
| Frontend | http://localhost:3000 |
| API (docs) | http://localhost:8000/docs |
| API (redoc) | http://localhost:8000/redoc |

---

## 📁 Project Structure

```
rational-alpha/
├── docker-compose.yml
├── .env.example
├── backend/           # FastAPI + Celery Python backend
│   ├── api/          # Route handlers by domain
│   ├── core/         # DB, security, event bus
│   ├── models/       # SQLAlchemy ORM models
│   ├── services/     # Business logic
│   ├── nlp/          # Sentiment analysis pipeline
│   ├── scrapers/     # KAP, news, price fetchers
│   └── workers/      # Celery tasks and schedules
└── frontend/          # Next.js React frontend
    ├── app/          # App Router pages
    ├── components/   # Reusable UI components
    ├── hooks/        # Custom React hooks
    └── lib/          # API client, types, utilities
```

---

## 🛠️ Development

### Backend (without Docker)
```bash
cd backend
python -m venv .venv
.venv\Scripts\activate  # Windows
pip install -e ".[dev]"
uvicorn main:app --reload
```

### Frontend (without Docker)
```bash
cd frontend
npm install
npm run dev
```

### Run Tests
```bash
cd backend
pytest tests/ -v
```

---

## 📊 Features (MVP — BIST-30)

- ✅ **Real-time price monitoring** — yfinance polling every 60s
- ✅ **KAP disclosure watcher** — New filings detected within 60s
- ✅ **NLP sentiment scoring** — Turkish financial news → Bullish/Neutral/Bearish
- ✅ **Technical analysis** — RSI, MACD, Bollinger Bands, SMA, ATR, OBV
- ✅ **Fundamental analysis** — P/E, P/B, Beta, Dividend Yield, DCF
- ✅ **Machine Learning** — XGBoost & LightGBM models for predictive analytics and fractional differentiation
- ✅ **Rational Score** — Ensemble signal combining technical + fundamental + sentiment + ML
- ✅ **Paper trading** — ₺1M virtual capital, commission-aware order execution
- ✅ **Live P&L tracking** — Real-time portfolio value via WebSocket
- ✅ **Interactive charts** — TradingView Lightweight Charts

---

## 📜 License

MIT
