# EchoSQL — Phase 1

A local **Natural Language to SQL & Database Detective** web application built with **Python**, **FastAPI**, and **SQLAlchemy**.

Phase 1 delivers the core database detective foundation:
- Automatic sample e-commerce & logistics SQLite database seeding (`data/echosql_sample.db`, 2,000+ rows including cancelled and delayed orders)
- SQLAlchemy connector structured for SQLite first and ready for MSSQL plug-in later
- Automatic schema inspector (tables, columns, types, PK/FK metadata, row counts, sample rows)
- Strict read-only SQL validator (blocks `DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, multi-statement injection, and dangerous functions/pragmas)
- Query executor with execution timing (ms) and SQLite `EXPLAIN QUERY PLAN` output
- Dark-mode developer web UI with interactive Schema Explorer, SQL Editor (`Ctrl+Enter`), sortable Results table, Query Plan panel, and quick-click sample queries

> **Phase 2 Ready:** Configuration and architecture already include Ollama endpoint/model settings and language metadata (`en` / `tr`) for upcoming Turkish & English natural language-to-SQL support.

---

## Project Structure

```text
echo-sql/
├── app/
│   ├── __init__.py
│   ├── main.py              # FastAPI app, routes, static files serving
│   ├── config.py            # Settings (DB URL, Ollama endpoint, default model)
│   ├── db/
│   │   ├── __init__.py
│   │   ├── connector.py     # SQLAlchemy engine/session wrapper (SQLite + MSSQL ready)
│   │   ├── inspector.py     # Automatic schema extractor (tables, columns, types, PK/FK, row counts, sample rows)
│   │   └── seed.py          # Generates realistic sample e-commerce/logistics SQLite DB
│   ├── core/
│   │   ├── __init__.py
│   │   ├── validator.py     # Strict read-only SQL guard
│   │   └── executor.py      # Executes validated SELECT queries + EXPLAIN QUERY PLAN
│   └── static/
│       ├── index.html       # Dark-mode developer UI
│       ├── style.css
│       └── app.js
├── data/                    # Auto-created folder for sample SQLite DB (git-ignored)
├── .gitignore
├── requirements.txt
└── README.md
```

---

## Setup & Run (Windows PowerShell)

1. **Create a Python virtual environment**

```powershell
python -m venv venv
```

2. **Activate the virtual environment**

```powershell
.\venv\Scripts\Activate.ps1
```

> If PowerShell blocks script execution, run this once in the current session:
> ```powershell
> Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
> ```

3. **Install dependencies**

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

4. **Start the development server**

```powershell
uvicorn app.main:app --reload
```

5. **Open in your browser**

Navigate to [http://127.0.0.1:8000](http://127.0.0.1:8000).

On first startup, EchoSQL automatically creates `data/echosql_sample.db` and seeds it with realistic e-commerce & logistics data.

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/health` | Service status, database dialect, and connection check |
| `GET` | `/api/schema` | Full structured schema (tables, columns, types, PK/FK, row counts, sample rows) |
| `POST` | `/api/query/execute` | Validates read-only SQL, runs it, returns columns, rows, `execution_time_ms`, and `query_plan` |

### Example Request (`POST /api/query/execute`)

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/api/query/execute" `
  -ContentType "application/json" `
  -Body '{"sql": "SELECT status, COUNT(*) AS order_count FROM orders GROUP BY status;"}'
```

---

## Environment Variables (Optional)

Create a `.env` file in the project root (ignored by git) to override defaults:

```env
DATABASE_URL=sqlite:///./data/echosql_sample.db
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_DEFAULT_MODEL=qwen2.5-coder:7b
DEFAULT_LANGUAGE=en
QUERY_MAX_ROWS=1000
QUERY_TIMEOUT_SECONDS=10
```

### Future MSSQL Plug-in

The connector layer supports switching dialects by setting `DATABASE_URL` to a SQLAlchemy MSSQL URL, for example:

```env
DATABASE_URL=mssql+pyodbc://user:password@localhost:1433/MyDatabase?driver=ODBC+Driver+17+for+SQL+Server
```
