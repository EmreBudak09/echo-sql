# EchoSQL

A local **Natural Language to SQL, Multi-Database & AI Database Detective** web application built with **Python**, **FastAPI**, **SQLAlchemy**, and local **Ollama** LLMs.

Ask questions in **Turkish or English**, switch between databases, upload SQLite files, generate brand-new populated databases with AI, auto-visualize results with **Chart.js**, and diagnose slow queries with an automated **Performance & Index Advisor**.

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

### Database Manager — Create with AI (Turkish / English Prompt → SQLite DB)
![EchoSQL AI Database Generator](docs/screenshots/05-db-manager-ai.png)

### Database Manager — Upload External SQLite File
![EchoSQL Upload SQLite](docs/screenshots/06-db-manager-upload.png)

### Database Manager — Connect External MSSQL Database
![EchoSQL Connect MSSQL](docs/screenshots/07-db-manager-mssql.png)

---

## Key Features

### Phase 1 — Core Database Detective
- **Auto-Seeded Sample Database (`data/echosql_sample.db`)**: Realistic e-commerce & logistics SQLite database created automatically on first startup (**6 tables, 3,846 rows**) including cancelled and delayed orders.
- **SQLAlchemy Connector (SQLite First, MSSQL Ready)**: Clean abstraction in `app/db/connector.py`.
- **Automatic Schema Inspector**: Reflects tables, column types, primary keys, foreign keys, indexes, row counts, and sample rows.
- **Strict Read-Only SQL Validator**: Blocks `DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, `CREATE`, `PRAGMA`, `INTO`, unclosed comments, and multi-statement injection.
- **Query Executor & Timing**: Measures execution time (ms) and captures SQLite `EXPLAIN QUERY PLAN`.

### Phase 2 — Local AI, Visualization & Advisor
- **Local Ollama NL2SQL Engine (`app/core/nl2sql.py`)**: Live schema + 2 sample rows per table injected into a Turkish & English system prompt, markdown fence stripping, **Self-Healing Retry** (up to 2 retries), and graceful offline handling.
- **Query Performance & Index Advisor (`app/core/advisor.py`)**: Detects full table scans (`SCAN`), automatic transient indexes, and temp B-trees (`USE TEMP B-TREE`), returning severity badges and copyable `CREATE INDEX` statements.
- **Chart.js Auto-Visualization Tab**: Auto-detects `bar`, `line`, `pie` / `doughnut`, or `none`, with manual chart-type toggles and column pickers.

### Phase 3 — Multi-Database, Uploads, MSSQL & AI DB Generator
- **Multi-Database Manager (`app/db/manager.py`)**: Dynamically tracks and switches active database connections across `inspector.py`, `executor.py`, and `nl2sql.py`.
- **AI Database Generator (`app/core/db_generator.py`)**: Describe a database in Turkish or English (e.g., *"Spor salonu üyelik, antrenör ve aylık ödeme takip veritabanı oluştur"*), and Ollama generates normalized SQLite `CREATE TABLE` DDL + realistic `INSERT` rows (20–35+ rows per table) into an isolated `.db` file under `data/databases/` with **1 automatic self-healing retry**.
- **External SQLite Upload**: Upload existing `.db`, `.sqlite`, or `.sqlite3` files with extension, size, and `SQLite format 3` header validation.
- **External MSSQL Connection**: Connect via server/database/credentials or full SQLAlchemy URL (optional `pyodbc` driver handled gracefully with helpful install guidance if missing).
- **Database Manager Modal UI**: Sidebar switcher dropdown + **Manage / Create DB** modal with **Create with AI**, **Upload SQLite** (drag & drop), and **Connect MSSQL** tabs.

---

## Project Structure

```text
echo-sql/
├── app/
│   ├── __init__.py
│   ├── main.py              # FastAPI app, Phase 1–3 REST endpoints, static serving
│   ├── config.py            # Settings (DB URL, OLLAMA_URL, OLLAMA_MODEL)
│   ├── db/
│   │   ├── __init__.py
│   │   ├── connector.py     # SQLAlchemy engine/session wrapper (SQLite + MSSQL ready)
│   │   ├── manager.py       # Multi-DB switcher, upload validator, MSSQL connector
│   │   ├── inspector.py     # Automatic schema & sample-row extractor
│   │   └── seed.py          # Default e-commerce/logistics SQLite DB seeder
│   ├── core/
│   │   ├── __init__.py
│   │   ├── validator.py     # Strict read-only SQL guard
│   │   ├── executor.py      # Validated SELECT runner + EXPLAIN QUERY PLAN
│   │   ├── nl2sql.py        # Ollama NL2SQL engine + self-healing retry + chart hint
│   │   ├── advisor.py       # EXPLAIN QUERY PLAN analyzer & CREATE INDEX advisor
│   │   └── db_generator.py  # AI Database Generator (prompt -> new SQLite DB)
│   └── static/
│       ├── index.html       # Dark-mode UI + DB Manager Modal
│       ├── style.css
│       └── app.js
├── data/
│   ├── echosql_sample.db    # Auto-created default sample DB (git-ignored)
│   └── databases/           # Uploaded & AI-generated SQLite DBs (git-ignored)
├── docs/screenshots/        # UI screenshots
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

2. **Install dependencies**

```powershell
pip install -r requirements.txt
```

3. **(Optional) Install `pyodbc` for MSSQL Connections**

```powershell
pip install pyodbc
```

You also need **Microsoft ODBC Driver 17 or 18 for SQL Server** installed on Windows.

4. **(Optional) Start Ollama for NL2SQL & AI Database Generation**

```powershell
ollama pull llama3
ollama serve
```

5. **Start EchoSQL**

```powershell
uvicorn app.main:app --reload
```

Open **[http://127.0.0.1:8000](http://127.0.0.1:8000)**.

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/health` | Service health, active DB info, and Ollama config metadata |
| `GET` | `/api/schema` | Full structured schema for the currently active database |
| `GET` | `/api/llm/status` | Checks if local Ollama is reachable and lists installed models |
| `GET` | `/api/databases` | Lists sample, uploaded, and AI-generated DBs (+ active MSSQL) |
| `POST` | `/api/databases/switch` | Switches the active database and returns its schema |
| `POST` | `/api/databases/upload` | Uploads & validates a `.db` / `.sqlite` / `.sqlite3` file and activates it |
| `POST` | `/api/databases/connect-mssql` | Tests and activates an MSSQL connection (gracefully handles missing `pyodbc`) |
| `POST` | `/api/databases/generate` | Generates a brand-new SQLite DB from a TR/EN prompt via Ollama and activates it |
| `DELETE` | `/api/databases/{name}` | Safely deletes a user/AI DB (blocks deleting `echosql_sample.db`) |
| `POST` | `/api/query/execute` | Validates & executes read-only SQL on the active DB |
| `POST` | `/api/query/nl` | Converts TR/EN question via Ollama → SQL, executes with self-healing retry |

---

## Environment Variables (Optional)

Create a `.env` file in the project root (ignored by git):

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
