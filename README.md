# OpsTriage: Automated Data Ingestion, Issue Triage & SLA Alerting System

OpsTriage is an end-to-end operational engineering platform built for Forward Deployed / Solutions Engineering workflows. It ingests messy ticket data from REST APIs and bulk CSV uploads, cleans and deduplicates records, automatically classifies category and priority, tracks Service Level Agreements (SLAs), triggers webhook alerts for urgent/overdue issues, and provides a live analytics dashboard.

## Architecture

```text
  CSV Upload / REST Client
             │
             ▼
   FastAPI Backend (app/main.py)
     ├── Cleaner & Deduplicator (app/services/cleaner.py)
     ├── Rule-Based Triage & SLA Engine (app/services/triage.py)
     ├── Webhook & Console Alerting (app/services/alerts.py)
     └── SQLAlchemy ORM -> SQLite / PostgreSQL (app/models.py)
             │
             ▼
   Streamlit Ops Dashboard (dashboard/app.py)
```

## Project Structure

```text
opstriage/
├── app/
│   ├── main.py              # FastAPI REST endpoints
│   ├── config.py            # Environment configuration
│   ├── database.py          # SQLAlchemy engine and session management
│   ├── models.py            # Ticket, IngestionLog, and AlertLog tables
│   ├── schemas.py           # Pydantic validation models
│   └── services/
│       ├── cleaner.py       # Normalization, date parsing, SHA-256 deduplication
│       ├── triage.py        # Automated category, priority, and SLA assignment
│       ├── alerts.py        # High-priority & SLA breach webhook alerts
│       └── ingestion.py     # Single-ticket and bulk CSV ingestion pipeline
├── dashboard/
│   └── app.py               # Streamlit live operations dashboard
├── data/
│   └── sample_messy_tickets.csv
├── tests/
│   └── test_opstriage.py    # Automated pytest test suite
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example
```

## Quick Start (Local)

1. **Create and activate a virtual environment:**
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # macOS / Linux:
   source .venv/bin/activate
   ```

2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

3. **Run the FastAPI backend:**
   ```bash
   uvicorn app.main:app --reload
   ```
   API docs will be available at `http://127.0.0.1:8000/docs`.

4. **Run the Streamlit dashboard (in a second terminal):**
   ```bash
   streamlit run dashboard/app.py
   ```
   Dashboard will open at `http://localhost:8501`.

5. **Run tests:**
   ```bash
   pytest -v
   ```

## Docker Setup

```bash
docker compose up --build
```
- FastAPI Backend: `http://localhost:8000/docs`
- Streamlit Dashboard: `http://localhost:8501`

## Webhook Alerts (Optional)

Copy `.env.example` to `.env` and set `WEBHOOK_URL` to a Discord or Slack incoming webhook URL. If `WEBHOOK_URL` is left blank, alerts are safely recorded in the `alert_logs` database table and printed to logs.
