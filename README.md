# EchoSQL

A local **Natural Language to SQL & Database Detective** web application built with **Python**, **FastAPI**, **SQLAlchemy**, and local **Ollama** LLMs.

Ask questions in **Turkish or English**, inspect live schemas, enforce strict read-only SQL execution, auto-visualize results with **Chart.js**, and diagnose slow queries with an automated **Performance & Index Advisor**.

---

## Screenshots

### Natural Language Detective, Schema Explorer & Results Table
![EchoSQL Results Overview](docs/screenshots/01-results-overview.png)

### Interactive Chart Visualization (Bar)
![EchoSQL Bar Chart](docs/screenshots/02-chart-bar.png)

### Categorical Breakdown (Doughnut Chart)
![EchoSQL Doughnut Chart](docs/screenshots/03-chart-doughnut.png)

### Query Plan & Performance Advisor (`CREATE INDEX` Suggestions)
![EchoSQL Query Plan and Performance Advisor](docs/screenshots/04-query-plan-advisor.png)

---

## Key Features

### Phase 1 — Core Database Detective
- **Auto-Seeded Sample Database (`data/echosql_sample.db`)**: Realistic e-commerce & logistics SQLite database created automatically on first startup (**6 tables, 3,846 rows**) including cancelled and delayed orders.
- **SQLAlchemy Connector (SQLite First, MSSQL Ready)**: Clean abstraction in `app/db/connector.py` that can switch to SQL Server (`mssql+pyodbc://...`) via `DATABASE_URL`.
- **Automatic Schema Inspector**: Reflects tables, column types, primary keys, foreign keys, indexes, row counts, and sample rows (`app/db/inspector.py`).
- **Strict Read-Only SQL Validator**: Blocks `DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, `CREATE`, `PRAGMA`, `INTO`, unclosed comments, and multi-statement injection (`app/core/validator.py`).
- **Query Executor & Timing**: Measures execution time in milliseconds and captures SQLite `EXPLAIN QUERY PLAN` output (`app/core/executor.py`).
- **Dark-Mode Developer UI**: Interactive Schema Explorer (PK/FK badges + one-click preview), SQL Editor (`Ctrl+Enter`), sortable Results table, CSV export, and quick SQL presets.

### Phase 2 — Local AI, Visualization & Advisor
- **Local Ollama NL2SQL Engine (`app/core/nl2sql.py`)**:
  - Connects asynchronously via `httpx` to your local Ollama HTTP API (`OLLAMA_URL`, `OLLAMA_MODEL`).
  - Injects the live database schema (tables, columns, types, PK/FK, and **2 sample rows per table**) into a strict system prompt supporting both **Turkish and English**.
  - Strips markdown code fences (` ```sql ... ``` `) and extracts only clean SQL.
  - **Self-Healing Retry (max 2 retries)**: Automatically sends validation or execution errors back to Ollama so it repairs failed queries up to 3 total attempts.
  - Gracefully handles Ollama being offline/unreachable with a clean JSON `503` error.
- **Query Performance & Index Advisor (`app/core/advisor.py`)**:
  - Parses SQLite `EXPLAIN QUERY PLAN` to detect full table scans (`SCAN`), automatic transient indexes, and temp B-trees (`USE TEMP B-TREE`).
  - Returns severity-tagged insights (`info`, `warning`, `critical`) and copyable `CREATE INDEX` statements.
- **Auto-Visualization Chart Tab**:
  - Powered by **Chart.js** with auto-detected chart recommendations (`bar`, `line`, `pie`/`doughnut`, or `none`).
  - Manual toggle between **Bar**, **Line**, and **Doughnut**, plus interactive Label/Value column selectors.
- **Natural Language Detective Bar**:
  - Live Ollama status dot & installed model selector dropdown, TR/EN prompt input, quick-click prompt chips, and auto-population of the SQL editor with the generated query.

---

## Sample Database Schema

`data/echosql_sample.db` is auto-generated on first run (and git-ignored):

| Table | Rows | Description |
|-------|-----:|-------------|
| `cities` | 16 | Regional hubs, transit tiers (`Primary`, `Secondary`, `Remote`), and average transit days |
| `customers` | 260 | Customer profiles across `Consumer`, `SMB`, and `Enterprise` segments |
| `products` | 30 | SKU catalog with categories, unit price, unit cost, stock, and weight |
| `orders` | 900 | Orders with statuses (`delivered`, `shipped`, `processing`, `delayed`, `cancelled`) and cancel reasons |
| `order_items` | 1,814 | Order line items with quantity, discount percentage, and line totals |
| `shipments` | 826 | Carrier tracking records, delay days, delay reasons, and shipping costs |

---

## Project Structure

```text
echo-sql/
├── app/
│   ├── __init__.py
│   ├── main.py              # FastAPI app, REST endpoints, static file serving
│   ├── config.py            # Environment settings (DB URL, OLLAMA_URL, OLLAMA_MODEL)
│   ├── db/
│   │   ├── __init__.py
│   │   ├── connector.py     # SQLAlchemy engine/session wrapper (SQLite + MSSQL ready)
│   │   ├── inspector.py     # Automatic schema & sample-row extractor
│   │   └── seed.py          # Realistic e-commerce/logistics SQLite DB seeder
│   ├── core/
│   │   ├── __init__.py
│   │   ├── validator.py     # Strict read-only SQL guard
│   │   ├── executor.py      # Validated SELECT runner + EXPLAIN QUERY PLAN
│   │   ├── nl2sql.py        # Ollama NL2SQL engine + self-healing retry + chart hint
│   │   └── advisor.py       # EXPLAIN QUERY PLAN analyzer & CREATE INDEX advisor
│   └── static/
│       ├── index.html       # Dark-mode developer UI
│       ├── style.css
│       └── app.js
├── data/                    # Auto-created folder for sample SQLite DB (git-ignored)
├── docs/
│   └── screenshots/         # UI screenshots used in this README
├── .gitignore
├── requirements.txt
└── README.md
```

---

## Setup & Run (Windows PowerShell)

1. **Create and activate the Python virtual environment**

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
```

> If PowerShell blocks script execution, run once in the current session:
> ```powershell
> Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
> ```

2. **Install dependencies**

```powershell
pip install -r requirements.txt
```

3. **(Optional) Start Ollama for Natural Language Queries**

Make sure [Ollama](https://ollama.com) is installed and running locally:

```powershell
ollama pull llama3
ollama serve
```

> EchoSQL works fully as a SQL Console, Charting Tool, and Performance Advisor even if Ollama is offline.

4. **Start the EchoSQL server**

```powershell
uvicorn app.main:app --reload
```

5. **Open in your browser**

Navigate to **[http://127.0.0.1:8000](http://127.0.0.1:8000)**.

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/health` | Service health, database dialect, and Ollama config metadata |
| `GET` | `/api/schema` | Full structured schema (tables, columns, types, PK/FK, indexes, row counts, sample rows) |
| `GET` | `/api/llm/status` | Checks if local Ollama is reachable and lists installed models |
| `POST` | `/api/query/execute` | Validates & executes read-only SQL; returns results, `query_plan`, `advisor_insights`, and `chart_suggestion` |
| `POST` | `/api/query/nl` | Converts Turkish/English question via Ollama → SQL, executes with self-healing retry (max 2 retries), returns results + plan + advisor + chart hint |

### Example Request (`POST /api/query/nl`)

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/query/nl" `
  -ContentType "application/json" `
  -Body '{"question": "En cok iptal edilen 5 sehir hangisi?", "model": "llama3"}'
```

---

## Environment Variables (Optional)

Create a `.env` file in the project root (ignored by git) to override defaults:

```env
DATABASE_URL=sqlite:///./data/echosql_sample.db
OLLAMA_URL=http://localhost:11434
OLLAMA_MODEL=llama3
OLLAMA_TIMEOUT_SECONDS=60
NL2SQL_MAX_RETRIES=2
DEFAULT_LANGUAGE=en
QUERY_MAX_ROWS=1000
QUERY_TIMEOUT_SECONDS=10
```

> Legacy aliases `OLLAMA_BASE_URL` and `OLLAMA_DEFAULT_MODEL` are also supported for backward compatibility.

### Future MSSQL Plug-in

Switch dialects by setting `DATABASE_URL` to a SQLAlchemy MSSQL URL:

```env
DATABASE_URL=mssql+pyodbc://user:password@localhost:1433/MyDatabase?driver=ODBC+Driver+17+for+SQL+Server
```
