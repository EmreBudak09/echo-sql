(() => {
  const SAMPLE_QUERIES = [
    {
      label: "Delayed Shipments",
      sql: `SELECT
    s.shipment_id,
    o.order_id,
    c.full_name AS customer,
    ci.name AS destination_city,
    s.carrier,
    s.delay_days,
    s.delay_reason
FROM shipments s
JOIN orders o ON o.order_id = s.order_id
JOIN customers c ON c.customer_id = o.customer_id
JOIN cities ci ON ci.city_id = s.destination_city_id
WHERE s.status = 'delayed'
ORDER BY s.delay_days DESC, o.order_id DESC
LIMIT 50;`,
    },
    {
      label: "Cancelled by Reason",
      sql: `SELECT
    COALESCE(cancel_reason, 'Unspecified') AS cancel_reason,
    COUNT(*) AS cancelled_orders,
    ROUND(SUM(total_amount), 2) AS lost_revenue
FROM orders
WHERE status = 'cancelled'
GROUP BY cancel_reason
ORDER BY lost_revenue DESC;`,
    },
    {
      label: "Top Revenue Cities",
      sql: `SELECT
    ci.name AS city,
    ci.region,
    ci.hub_tier,
    COUNT(DISTINCT o.order_id) AS total_orders,
    ROUND(SUM(o.total_amount), 2) AS revenue
FROM orders o
JOIN customers c ON c.customer_id = o.customer_id
JOIN cities ci ON ci.city_id = c.city_id
WHERE o.status != 'cancelled'
GROUP BY ci.city_id, ci.name, ci.region, ci.hub_tier
ORDER BY revenue DESC;`,
    },
    {
      label: "Product Margins",
      sql: `SELECT
    p.sku,
    p.name AS product_name,
    p.category,
    SUM(oi.quantity) AS units_sold,
    ROUND(SUM(oi.line_total), 2) AS gross_revenue,
    ROUND(SUM(oi.line_total - (p.unit_cost * oi.quantity)), 2) AS est_profit
FROM order_items oi
JOIN products p ON p.product_id = oi.product_id
JOIN orders o ON o.order_id = oi.order_id
WHERE o.status != 'cancelled'
GROUP BY p.product_id, p.sku, p.name, p.category
ORDER BY est_profit DESC
LIMIT 20;`,
    },
  ];

  const state = {
    columns: [],
    rows: [],
    sortCol: null,
    sortAsc: true,
    lastResult: null,
  };

  // DOM refs
  const dbStatusBadge = document.getElementById("dbStatusBadge");
  const schemaSummary = document.getElementById("schemaSummary");
  const schemaList = document.getElementById("schemaList");
  const refreshSchemaBtn = document.getElementById("refreshSchemaBtn");
  const sampleButtons = document.getElementById("sampleButtons");
  const sqlEditor = document.getElementById("sqlEditor");
  const runQueryBtn = document.getElementById("runQueryBtn");
  const clearBtn = document.getElementById("clearBtn");
  const execTimeBadge = document.getElementById("execTimeBadge");
  const rowCountBadge = document.getElementById("rowCountBadge");
  const alertBanner = document.getElementById("alertBanner");
  const resultsTabCount = document.getElementById("resultsTabCount");
  const planTabCount = document.getElementById("planTabCount");
  const truncatedNote = document.getElementById("truncatedNote");
  const exportCsvBtn = document.getElementById("exportCsvBtn");
  const resultsEmpty = document.getElementById("resultsEmpty");
  const resultsTableWrap = document.getElementById("resultsTableWrap");
  const resultsThead = document.getElementById("resultsThead");
  const resultsTbody = document.getElementById("resultsTbody");
  const planEmpty = document.getElementById("planEmpty");
  const planContent = document.getElementById("planContent");
  const planSteps = document.getElementById("planSteps");
  const rawPlanPre = document.getElementById("rawPlanPre");

  function showAlert(message) {
    alertBanner.textContent = message;
    alertBanner.classList.remove("hidden");
  }

  function clearAlert() {
    alertBanner.textContent = "";
    alertBanner.classList.add("hidden");
  }

  function formatNumber(val) {
    return Number(val).toLocaleString("en-US");
  }

  function renderSampleButtons() {
    sampleButtons.innerHTML = "";
    SAMPLE_QUERIES.forEach((sample) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "sample-btn";
      btn.textContent = sample.label;
      btn.addEventListener("click", () => {
        sqlEditor.value = sample.sql;
        sqlEditor.focus();
        runQuery();
      });
      sampleButtons.appendChild(btn);
    });
  }

  function initTabs() {
    const tabBtns = document.querySelectorAll(".tab-btn");
    const panels = document.querySelectorAll(".tab-panel");
    tabBtns.forEach((btn) => {
      btn.addEventListener("click", () => {
        const targetId = btn.dataset.tab;
        tabBtns.forEach((b) => b.classList.remove("active"));
        panels.forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");
        document.getElementById(targetId).classList.add("active");
      });
    });
  }

  async function loadHealth() {
    try {
      const res = await fetch("/api/health");
      const data = await res.json();
      if (data.database && data.database.connected) {
        dbStatusBadge.textContent = `${data.database.dialect.toUpperCase()} • ${data.database.name}`;
        dbStatusBadge.className = "status-pill status-ok";
      } else {
        dbStatusBadge.textContent = "DB Disconnected";
        dbStatusBadge.className = "status-pill status-error";
      }
    } catch (err) {
      dbStatusBadge.textContent = "API Offline";
      dbStatusBadge.className = "status-pill status-error";
    }
  }

  async function loadSchema() {
    schemaSummary.textContent = "Loading tables...";
    try {
      const res = await fetch("/api/schema?include_samples=false");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const schema = await res.json();

      schemaSummary.textContent = `${schema.table_count} tables • ${formatNumber(schema.total_rows)} total rows`;
      schemaList.innerHTML = "";

      if (!schema.tables || schema.tables.length === 0) {
        schemaList.innerHTML = `<div class="empty-muted">No tables found.</div>`;
        return;
      }

      schema.tables.forEach((table, idx) => {
        const card = document.createElement("div");
        card.className = idx === 0 ? "table-card open" : "table-card";

        const toggle = document.createElement("button");
        toggle.type = "button";
        toggle.className = "table-toggle";
        toggle.innerHTML = `
          <span class="table-name-wrap">
            <span class="chevron">&#9654;</span>
            <span class="table-name"></span>
          </span>
          <span class="row-count-pill">${formatNumber(table.row_count)}</span>
        `;
        toggle.querySelector(".table-name").textContent = table.name;
        toggle.addEventListener("click", () => {
          card.classList.toggle("open");
        });

        const colsWrap = document.createElement("div");
        colsWrap.className = "table-columns";

        const previewBtn = document.createElement("button");
        previewBtn.type = "button";
        previewBtn.className = "quick-preview-btn";
        previewBtn.textContent = `SELECT * LIMIT 25`;
        previewBtn.addEventListener("click", () => {
          const quoted = `"${table.name.replace(/"/g, '""')}"`;
          sqlEditor.value = `SELECT * FROM ${quoted} LIMIT 25;`;
          runQuery();
        });
        colsWrap.appendChild(previewBtn);

        table.columns.forEach((col) => {
          const row = document.createElement("div");
          row.className = "col-row";

          const left = document.createElement("div");
          left.className = "col-left";

          const colName = document.createElement("span");
          colName.className = "col-name";
          colName.textContent = col.name;
          left.appendChild(colName);

          if (col.is_pk) {
            const pk = document.createElement("span");
            pk.className = "badge-pk";
            pk.textContent = "PK";
            pk.title = "Primary Key";
            left.appendChild(pk);
          }
          if (col.is_fk) {
            const fk = document.createElement("span");
            fk.className = "badge-fk";
            fk.textContent = "FK";
            if (col.references) {
              fk.title = `References ${col.references.table}.${col.references.column}`;
            }
            left.appendChild(fk);
          }

          const typeEl = document.createElement("span");
          typeEl.className = "col-type";
          typeEl.textContent = col.type;

          row.appendChild(left);
          row.appendChild(typeEl);
          colsWrap.appendChild(row);
        });

        card.appendChild(toggle);
        card.appendChild(colsWrap);
        schemaList.appendChild(card);
      });
    } catch (err) {
      schemaSummary.textContent = "Failed to load schema";
      schemaList.innerHTML = `<div class="empty-muted">Error: ${err.message}</div>`;
    }
  }

  function compareCells(a, b) {
    if (a === null || a === undefined) return 1;
    if (b === null || b === undefined) return -1;
    if (typeof a === "number" && typeof b === "number") return a - b;
    return String(a).localeCompare(String(b), undefined, { numeric: true, sensitivity: "base" });
  }

  function renderResultsTable() {
    resultsThead.innerHTML = "";
    resultsTbody.innerHTML = "";

    if (state.columns.length === 0) {
      resultsEmpty.classList.remove("hidden");
      resultsTableWrap.classList.add("hidden");
      exportCsvBtn.classList.add("hidden");
      return;
    }

    resultsEmpty.classList.add("hidden");
    resultsTableWrap.classList.remove("hidden");
    exportCsvBtn.classList.remove("hidden");

    const headerTr = document.createElement("tr");
    state.columns.forEach((col, colIdx) => {
      const th = document.createElement("th");
      th.textContent = col;
      if (state.sortCol === colIdx) {
        const indicator = document.createElement("span");
        indicator.className = "sort-indicator";
        indicator.textContent = state.sortAsc ? "▲" : "▼";
        th.appendChild(indicator);
      }
      th.addEventListener("click", () => {
        if (state.sortCol === colIdx) {
          state.sortAsc = !state.sortAsc;
        } else {
          state.sortCol = colIdx;
          state.sortAsc = true;
        }
        renderResultsTable();
      });
      headerTr.appendChild(th);
    });
    resultsThead.appendChild(headerTr);

    const rowsToRender = [...state.rows];
    if (state.sortCol !== null) {
      const idx = state.sortCol;
      const factor = state.sortAsc ? 1 : -1;
      rowsToRender.sort((r1, r2) => compareCells(r1[idx], r2[idx]) * factor);
    }

    const fragment = document.createDocumentFragment();
    rowsToRender.forEach((row) => {
      const tr = document.createElement("tr");
      row.forEach((cell) => {
        const td = document.createElement("td");
        if (cell === null || cell === undefined) {
          td.textContent = "NULL";
          td.className = "cell-null";
        } else if (typeof cell === "number") {
          td.textContent = String(cell);
          td.className = "cell-num";
        } else {
          td.textContent = String(cell);
          td.title = String(cell);
        }
        tr.appendChild(td);
      });
      fragment.appendChild(tr);
    });
    resultsTbody.appendChild(fragment);
  }

  function renderQueryPlan(planRows, rawPlan) {
    if (!planRows || planRows.length === 0) {
      planEmpty.classList.add("hidden");
      planContent.classList.remove("hidden");
      planSteps.innerHTML = "";
      rawPlanPre.textContent = rawPlan || "No query plan available.";
      planTabCount.textContent = "0";
      planTabCount.classList.remove("hidden");
      return;
    }

    planEmpty.classList.add("hidden");
    planContent.classList.remove("hidden");
    planSteps.innerHTML = "";

    planRows.forEach((step) => {
      const detail = String(step.detail || JSON.stringify(step));
      const card = document.createElement("div");
      card.className = "plan-step-card";

      const left = document.createElement("div");
      left.className = "plan-step-left";

      const idSpan = document.createElement("span");
      idSpan.className = "plan-id";
      idSpan.textContent = step.id !== undefined ? `#${step.id}` : "•";

      const tag = document.createElement("span");
      const upper = detail.toUpperCase();
      if (upper.startsWith("SEARCH")) {
        tag.className = "plan-tag plan-tag-search";
        tag.textContent = "SEARCH";
      } else if (upper.startsWith("SCAN")) {
        tag.className = "plan-tag plan-tag-scan";
        tag.textContent = "SCAN";
      } else {
        tag.className = "plan-tag plan-tag-other";
        tag.textContent = "STEP";
      }

      const detailSpan = document.createElement("span");
      detailSpan.textContent = detail;

      left.appendChild(idSpan);
      left.appendChild(tag);
      left.appendChild(detailSpan);
      card.appendChild(left);
      planSteps.appendChild(card);
    });

    rawPlanPre.textContent = rawPlan || "";
    planTabCount.textContent = String(planRows.length);
    planTabCount.classList.remove("hidden");
  }

  async function runQuery() {
    const sql = sqlEditor.value.trim();
    clearAlert();
    if (!sql) {
      showAlert("Please enter a read-only SELECT query before running.");
      return;
    }

    runQueryBtn.disabled = true;
    const origLabel = runQueryBtn.querySelector("span").textContent;
    runQueryBtn.querySelector("span").textContent = "Running...";

    try {
      const res = await fetch("/api/query/execute", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sql }),
      });

      const data = await res.json();
      if (!res.ok) {
        showAlert(data.detail || `Query failed (HTTP ${res.status})`);
        return;
      }

      state.columns = data.columns || [];
      state.rows = data.rows || [];
      state.sortCol = null;
      state.sortAsc = true;
      state.lastResult = data;

      execTimeBadge.textContent = `${data.execution_time_ms.toFixed(2)} ms`;
      execTimeBadge.classList.remove("hidden");

      rowCountBadge.textContent = `${formatNumber(data.row_count)} ${data.row_count === 1 ? "row" : "rows"}`;
      rowCountBadge.classList.remove("hidden");

      resultsTabCount.textContent = formatNumber(data.row_count);
      resultsTabCount.classList.remove("hidden");

      if (data.truncated) {
        truncatedNote.textContent = `Showing first ${formatNumber(data.max_rows)} rows`;
        truncatedNote.classList.remove("hidden");
      } else {
        truncatedNote.classList.add("hidden");
      }

      renderResultsTable();
      renderQueryPlan(data.query_plan, data.raw_plan);
    } catch (err) {
      showAlert(`Network error: ${err.message}`);
    } finally {
      runQueryBtn.disabled = false;
      runQueryBtn.querySelector("span").textContent = origLabel;
    }
  }

  function exportCsv() {
    if (!state.columns.length) return;
    const escapeCsv = (val) => {
      if (val === null || val === undefined) return "";
      const str = String(val);
      if (/[",\n\r]/.test(str)) {
        return `"${str.replace(/"/g, '""')}"`;
      }
      return str;
    };

    const lines = [
      state.columns.map(escapeCsv).join(","),
      ...state.rows.map((row) => row.map(escapeCsv).join(",")),
    ];
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "echosql_results.csv";
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  // Event listeners
  runQueryBtn.addEventListener("click", runQuery);
  clearBtn.addEventListener("click", () => {
    sqlEditor.value = "";
    clearAlert();
    sqlEditor.focus();
  });
  refreshSchemaBtn.addEventListener("click", loadSchema);
  exportCsvBtn.addEventListener("click", exportCsv);

  sqlEditor.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      runQuery();
    }
  });

  // Boot
  initTabs();
  renderSampleButtons();
  sqlEditor.value = SAMPLE_QUERIES[0].sql;
  loadHealth();
  loadSchema();
})();
