# Employer FSA Tracker

Automated FSA (Flexible Spending Account) card transaction tracking.  
Fetches data from **Tableau Cloud**, reconciles payments, detects anomalies,
and **auto-fills an Excel sheet** — all locally, no cloud infrastructure needed.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                        AUTOMATION PIPELINE                         │
│                                                                     │
│  ┌──────────────┐    ┌──────────────┐    ┌───────────────────────┐  │
│  │              │    │              │    │                       │  │
│  │  TABLEAU     │───→│   DuckDB     │───→│   RECONCILIATION     │  │
│  │  CLOUD       │    │  (local DB)  │    │   ENGINE             │  │
│  │              │    │              │    │                       │  │
│  │  Sheet1 data │    │  Dedup via   │    │  Match FSA → Paid    │  │
│  │  via REST API│    │  SHA-256     │    │  Detect 6 anomalies  │  │
│  │              │    │  hash        │    │  Compute balance     │  │
│  └──────────────┘    └──────────────┘    └──────────┬────────────┘  │
│                                                      │              │
│                                                      ▼              │
│                                          ┌───────────────────────┐  │
│                                          │                       │  │
│                                          │   EXCEL AUTO-FILL     │  │
│                                          │   (Sheet2)            │  │
│                                          │                       │  │
│                                          │  Color-coded rows:    │  │
│                                          │  🟡 Amber = Overpaid  │  │
│                                          │  🔴 Red = Underpaid   │  │
│                                          │  🟠 Orange = Delayed  │  │
│                                          │  🩷 Pink = Double Paid│  │
│                                          │                       │  │
│                                          │  Updates SAME file    │  │
│                                          │  each run             │  │
│                                          └───────────────────────┘  │
│                                                                     │
│  Trigger via: API call, script, or manual upload                    │
└─────────────────────────────────────────────────────────────────────┘
```

### How Each Layer Works

| Layer | What it does | File |
|-------|-------------|------|
| **1. Data Ingestion** | Connects to Tableau Cloud REST API, downloads Sheet1 CSV, parses amounts/dates, inserts into DuckDB with dedup | `services/ingestion.py` + `services/tableau_client.py` |
| **2. Storage** | DuckDB local file (`data/fsa_tracker.duckdb`) — 4 tables: employers, transactions, reconciliations, employer_balances | `core/database.py` |
| **3. Reconciliation** | For each FSA_requested row, finds matching Paid row (date ≥ FSA date, amount within 5%). Flags 6 anomaly types. Computes running balance. | `services/reconciliation.py` |
| **4. Excel Auto-Fill** | Opens/creates `exports/employer_{id}_sheet2.xlsx`, clears data, writes reconciled rows with color-coded status, saves in-place | `services/excel_export.py` |
| **5. API** | FastAPI endpoints to trigger pipeline, view data, download Excel | `api/routes/` |

---

## Quick Start (3 steps)

### 1. Install dependencies
```bash
cd backend
pip install -r requirements.txt
```

### 2. Run with sample data (no Tableau needed)
```bash
python -m scripts.seed_data
```
This inserts the sample transactions, runs reconciliation, and generates the Excel file.  
**Open `exports/employer_1_sheet2.xlsx`** to see the result.

### 3. Start API server (optional)
```bash
uvicorn app.main:app --reload --port 8000
```
Open http://localhost:8000/docs for the interactive API.

---

## API Endpoints

All endpoints work **without authentication** for personal use.

| Method | URL | What it does |
|--------|-----|-------------|
| `POST` | `/api/v1/transactions/run-pipeline` | **★ Main endpoint** — full Tableau → DB → Reconcile → Excel |
| `POST` | `/api/v1/transactions/sync-from-tableau` | Just pull data from Tableau |
| `POST` | `/api/v1/transactions/upload` | Upload Excel file manually |
| `POST` | `/api/v1/transactions/{id}/reconcile` | Re-run reconciliation + Excel |
| `GET`  | `/api/v1/transactions/{id}` | List transactions |
| `GET`  | `/api/v1/employer/{id}/summary` | Balance + anomaly summary |
| `GET`  | `/api/v1/employer/{id}/reconciliation` | View reconciliation details |
| `GET`  | `/api/v1/exports/{id}/download` | Download the Excel file |
| `GET`  | `/health` | Health check |

### Example: Run full pipeline
```bash
curl -X POST http://localhost:8000/api/v1/transactions/run-pipeline \
  -H "Content-Type: application/json" \
  -d '{"employer_id": 1}'
```

### Example: Upload Excel manually
```bash
curl -X POST "http://localhost:8000/api/v1/transactions/upload?employer_id=1" \
  -F "file=@my_sheet1_data.xlsx"
```

### Example: Download result
```bash
curl -O http://localhost:8000/api/v1/exports/1/download
```

---

## Anomaly Detection (6 Types)

| # | Status | Condition | Excel Color |
|---|--------|-----------|-------------|
| 1 | `OVERPAID` | paid > fsa_requested (even $0.01) | 🟡 Amber |
| 2 | `UNDERPAID` | paid < fsa_requested | 🔴 Red |
| 3 | `DELAYED` | payment > 5 business days after request | 🟠 Orange |
| 4 | `DOUBLE_PAID` | same employer + amount within 3-day window | 🩷 Pink |
| 5 | `MISSING_FSA` | Paid row with no matching FSA request | ⬜ Gray |
| 6 | `PARTIAL` | multiple Paid rows sum to one FSA request | 🟡 Gold |
| — | `MATCHED` | exact match or within 5% tolerance | No fill |

---

## Excel Output (Sheet2)

The file `exports/employer_{id}_sheet2.xlsx` is **updated in-place** every run:

| Column | Description |
|--------|-------------|
| Date | FSA requested date |
| FSA Requested Amount | Amount from FSA request |
| Date Fund Received | When the matching payment arrived (blank if unmatched) |
| Amount Received | Payment amount (blank if unmatched) |
| Funding Received Balance | Cumulative (paid - requested) running total |
| Running Balance | Same as above — tracks over/under at each point |
| Status | MATCHED / OVERPAID / UNDERPAID / etc. |
| Notes | Plain-English explanation of each row |

---

## Sample Data

From the Excel screenshot:
```
Employer 1 | 1/4/2026  | $450.00   | Paid
Employer 1 | 5/4/2026  | $300.00   | FSA requested
Employer 1 | 5/4/2026  | $300.10   | Paid           → OVERPAID by $0.10
Employer 1 | 6/4/2026  | $1,000.10 | FSA requested
Employer 1 | 7/4/2026  | $1,000.10 | Paid           → MATCHED exactly
```

**Results:**
- FSA $300.00 matched to Paid $300.10 → `OVERPAID`, delta = `+$0.10`
- FSA $1000.10 matched to Paid $1000.10 → `MATCHED`, delta = `$0.00`
- Paid $450.00 on 1/4 has no FSA request → orphan (logged, not in Sheet2)
- **Running balance = +$0.10**

---

## Running Tests
```bash
cd backend
pytest -v
```

---

## 🔌 Tableau Cloud Setup Guide

### Step 1: Get your Tableau Cloud URL
Your URL looks like: `https://10ax.online.tableau.com` or `https://us-east-1.online.tableau.com`  
This goes in: `TABLEAU_SERVER_URL`

### Step 2: Find your Site ID
1. Log into Tableau Cloud
2. Look at the URL: `https://10ax.online.tableau.com/#/site/YOUR-SITE-ID/...`
3. The part after `/site/` is your Site ID  
This goes in: `TABLEAU_SITE_ID`

### Step 3: Create a Personal Access Token (PAT)
1. Click your avatar (top-right) → **My Account Settings**
2. Scroll to **Personal Access Tokens**
3. Click **Create a new token**
4. Give it a name (e.g., `fsa-tracker`)
5. **Copy the secret immediately** (shown only once!)

These go in:
- `TABLEAU_TOKEN_NAME` = the name you gave it (e.g., `fsa-tracker`)
- `TABLEAU_TOKEN_VALUE` = the secret you copied

### Step 4: Find your View ID
1. Open the dashboard/view that contains Sheet1 data
2. The URL looks like: `https://10ax.online.tableau.com/#/site/SITE/views/WORKBOOK/VIEW`
3. Use the REST API or Tableau Server Client to get the View ID:

```python
import tableauserverclient as TSC

auth = TSC.PersonalAccessTokenAuth("token-name", "token-secret", site_id="your-site")
server = TSC.Server("https://your-pod.online.tableau.com", use_server_version=True)

with server.auth.sign_in(auth):
    all_views, _ = server.views.get()
    for view in all_views:
        print(f"{view.name}: {view.id}")
```

The ID for your Sheet1 view goes in: `TABLEAU_VIEW_ID`

### Step 5: Set up your .env file

Copy `.env.example` to `.env` and fill in your values:

```bash
cp .env.example .env
```

Then edit `.env`:
```
TABLEAU_SERVER_URL=https://10ax.online.tableau.com
TABLEAU_SITE_ID=mycompanysite
TABLEAU_TOKEN_NAME=fsa-tracker
TABLEAU_TOKEN_VALUE=abc123secretXYZ
TABLEAU_VIEW_ID=a1b2c3d4-e5f6-7890-abcd-ef1234567890
```

---

## .env File — What Each Line Does

```bash
# Your Tableau Cloud server URL (the base URL, no trailing slash)
TABLEAU_SERVER_URL=https://10ax.online.tableau.com

# Your site's content URL (from the URL after /site/)
TABLEAU_SITE_ID=mycompanysite

# Personal Access Token name (you created this in Tableau settings)
TABLEAU_TOKEN_NAME=fsa-tracker

# Personal Access Token secret (copied when you created the token)
TABLEAU_TOKEN_VALUE=abc123secretXYZ

# The unique ID of the Tableau view containing Sheet1 data
TABLEAU_VIEW_ID=a1b2c3d4-e5f6-7890-abcd-ef1234567890

# Where the local DuckDB database file is stored
# (auto-created on first run)
DB_PATH=./data/fsa_tracker.duckdb

# Where generated Excel files are saved
EXCEL_OUTPUT_DIR=./exports

# Where uploaded Excel files are saved
UPLOADS_DIR=./uploads

# JWT secret key (change this to any random string)
SECRET_KEY=my-local-dev-secret-key-change-me

# JWT algorithm (don't change)
ALGORITHM=HS256

# How long tokens last (minutes) — 480 = 8 hours
ACCESS_TOKEN_EXPIRE_MINUTES=480

# Logging level: DEBUG, INFO, WARNING, ERROR
LOG_LEVEL=INFO
```

---

## Project Structure

```
employer-fsa-tracker/
├── backend/
│   ├── app/
│   │   ├── api/routes/
│   │   │   ├── employers.py       # GET summary, reconciliation
│   │   │   └── transactions.py    # POST pipeline, sync, upload
│   │   ├── core/
│   │   │   ├── config.py          # Settings from .env
│   │   │   ├── security.py        # JWT (optional for personal use)
│   │   │   └── database.py        # DuckDB connection + schema
│   │   ├── schemas/               # Pydantic request/response models
│   │   ├── services/
│   │   │   ├── tableau_client.py  # Tableau Cloud REST API wrapper
│   │   │   ├── ingestion.py       # Parse + dedup + insert
│   │   │   ├── reconciliation.py  # Match engine + anomaly detection
│   │   │   └── excel_export.py    # Sheet2 auto-fill + colors
│   │   └── main.py               # FastAPI app
│   ├── tests/                     # Pytest suite
│   └── requirements.txt
├── scripts/
│   ├── seed_data.py               # Insert sample data + run pipeline
│   └── recalc_all.py              # Re-process all employers
├── data/                          # DuckDB file (auto-created)
├── exports/                       # Excel output files (auto-created)
├── .env.example                   # Template for your settings
└── README.md
```

---

## Pipeline Flow (What Happens When You Call /run-pipeline)

```
1. POST /api/v1/transactions/run-pipeline {"employer_id": 1}
   │
   ├─ Step 1: TABLEAU SYNC
   │   ├─ Connect to Tableau Cloud using Personal Access Token
   │   ├─ Download CSV from the Sheet1 view
   │   ├─ Parse each row: clean $amounts, normalize dates, validate types
   │   └─ Result: list of (employer_id, date, amount, type) tuples
   │
   ├─ Step 2: DATABASE UPSERT
   │   ├─ For each row, compute SHA-256 hash of (employer+date+amount+type)
   │   ├─ If hash exists in DB → skip (duplicate)
   │   ├─ If hash is new → insert into transactions table
   │   └─ Result: {synced: 5, skipped: 0}
   │
   ├─ Step 3: RECONCILIATION
   │   ├─ Load all FSA_requested rows (sorted by date)
   │   ├─ Load all Paid rows (sorted by date)
   │   ├─ For each FSA row, find best matching Paid row:
   │   │   ├─ Paid date must be >= FSA date
   │   │   └─ Amount within 5% tolerance
   │   ├─ Determine status: MATCHED/OVERPAID/UNDERPAID/DELAYED/etc.
   │   ├─ Generate plain-English narration for each match
   │   └─ Store in reconciliations table
   │
   ├─ Step 4: BALANCE
   │   ├─ Sum all deltas (paid - requested) across matches
   │   └─ Store in employer_balances table
   │
   └─ Step 5: EXCEL EXPORT
       ├─ Create/overwrite exports/employer_1_sheet2.xlsx
       ├─ Write headers (blue background, white text)
       ├─ For each reconciled row:
       │   ├─ Write: date, FSA amount, paid date, paid amount, balance
       │   └─ Apply color fill based on status
       └─ Save file (with lock to prevent corruption)
```
