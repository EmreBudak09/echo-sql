(() => {
  const NL_PROMPTS = [
    { label: "🇹🇷 En çok iptal edilen 5 şehir", question: "En çok iptal edilen 5 şehir hangisi?" },
    { label: "🇹🇷 Taşıyıcıya göre geciken kargolar", question: "Geciken kargoları taşıyıcıya göre sayıp en çok gecikenden aza sırala." },
    { label: "🇬🇧 Top 10 products by profit", question: "Show the top 10 products by estimated profit excluding cancelled orders." },
    { label: "🇬🇧 Monthly revenue trend", question: "Show total monthly revenue by order month excluding cancelled orders." },
  ];

  const DB_GEN_TEMPLATES = [
    {
      label: "🇹🇷 Spor Salonu",
      name: "gym_tracker",
      prompt: "Spor salonu üyelik, antrenör, ders programı ve aylık ödeme takip veritabanı oluştur.",
    },
    {
      label: "🇬🇧 Library System",
      name: "library_db",
      prompt: "Create a library database tracking books, authors, members, and book loans with due dates and return statuses.",
    },
    {
      label: "🇹🇷 Veteriner Kliniği",
      name: "vet_clinic",
      prompt: "Veteriner kliniği için evcil hayvan sahipleri, hayvanlar, veterinerler, randevular ve aşı kayıtlarını tutan bir veritabanı oluştur.",
    },
  ];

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

  const CHART_COLORS = [
    "#38bdf8", "#a78bfa", "#34d399", "#fbbf24", "#f87171",
    "#fb923c", "#2dd4bf", "#e879f9", "#60a5fa", "#4ade80",
  ];

  const state = {
    columns: [],
    rows: [],
    sortCol: null,
    sortAsc: true,
    chartInstance: null,
    chartType: "bar",
    chartLabelIdx: 0,
    chartValueIdx: 1,
    databases: [],
    activeDb: null,
    selectedUploadFile: null,
  };

  // DOM refs
  const dbStatusBadge = document.getElementById("dbStatusBadge");
  const dbSelect = document.getElementById("dbSelect");
  const deleteDbBtn = document.getElementById("deleteDbBtn");
  const openDbManagerBtn = document.getElementById("openDbManagerBtn");
  const schemaSummary = document.getElementById("schemaSummary");
  const schemaList = document.getElementById("schemaList");
  const refreshSchemaBtn = document.getElementById("refreshSchemaBtn");

  // NL refs
  const nlForm = document.getElementById("nlForm");
  const nlInput = document.getElementById("nlInput");
  const askRunBtn = document.getElementById("askRunBtn");
  const nlChips = document.getElementById("nlChips");
  const ollamaStatusDot = document.getElementById("ollamaStatusDot");
  const ollamaStatusLabel = document.getElementById("ollamaStatusLabel");
  const modelSelect = document.getElementById("modelSelect");
  const refreshLlmBtn = document.getElementById("refreshLlmBtn");

  // Editor refs
  const sampleButtons = document.getElementById("sampleButtons");
  const sqlEditor = document.getElementById("sqlEditor");
  const runQueryBtn = document.getElementById("runQueryBtn");
  const clearBtn = document.getElementById("clearBtn");
  const attemptBadge = document.getElementById("attemptBadge");
  const execTimeBadge = document.getElementById("execTimeBadge");
  const rowCountBadge = document.getElementById("rowCountBadge");
  const alertBanner = document.getElementById("alertBanner");

  // Output refs
  const resultsTabCount = document.getElementById("resultsTabCount");
  const chartTabHint = document.getElementById("chartTabHint");
  const planTabCount = document.getElementById("planTabCount");
  const advisorWarnCount = document.getElementById("advisorWarnCount");
  const truncatedNote = document.getElementById("truncatedNote");
  const exportCsvBtn = document.getElementById("exportCsvBtn");

  const resultsEmpty = document.getElementById("resultsEmpty");
  const resultsTableWrap = document.getElementById("resultsTableWrap");
  const resultsThead = document.getElementById("resultsThead");
  const resultsTbody = document.getElementById("resultsTbody");

  const chartEmpty = document.getElementById("chartEmpty");
  const chartContent = document.getElementById("chartContent");
  const chartLabelSelect = document.getElementById("chartLabelSelect");
  const chartValueSelect = document.getElementById("chartValueSelect");
  const resultsChartCanvas = document.getElementById("resultsChart");

  const planEmpty = document.getElementById("planEmpty");
  const planContent = document.getElementById("planContent");
  const advisorSummaryBadge = document.getElementById("advisorSummaryBadge");
  const advisorList = document.getElementById("advisorList");
  const planSteps = document.getElementById("planSteps");
  const rawPlanPre = document.getElementById("rawPlanPre");

  // Modal refs
  const dbModalBackdrop = document.getElementById("dbModalBackdrop");
  const closeDbModalBtn = document.getElementById("closeDbModalBtn");
  const modalAlert = document.getElementById("modalAlert");
  const aiDbForm = document.getElementById("aiDbForm");
  const aiDbName = document.getElementById("aiDbName");
  const aiDbPrompt = document.getElementById("aiDbPrompt");
  const dbGenChips = document.getElementById("dbGenChips");
  const generateDbBtn = document.getElementById("generateDbBtn");
  const dropZone = document.getElementById("dropZone");
  const sqliteFileInput = document.getElementById("sqliteFileInput");
  const browseFileBtn = document.getElementById("browseFileBtn");
  const selectedFileLabel = document.getElementById("selectedFileLabel");
  const uploadDbBtn = document.getElementById("uploadDbBtn");
  const mssqlForm = document.getElementById("mssqlForm");
  const connectMssqlBtn = document.getElementById("connectMssqlBtn");

  function showAlert(message, isSuccess = false) {
    alertBanner.textContent = message;
    alertBanner.classList.toggle("alert-success", isSuccess);
    alertBanner.classList.remove("hidden");
  }

  function clearAlert() {
    alertBanner.textContent = "";
    alertBanner.classList.remove("alert-success");
    alertBanner.classList.add("hidden");
  }

  function showModalAlert(message) {
    modalAlert.textContent = message;
    modalAlert.classList.remove("hidden");
  }

  function clearModalAlert() {
    modalAlert.textContent = "";
    modalAlert.classList.add("hidden");
  }

  function formatNumber(val) {
    return Number(val).toLocaleString("en-US");
  }

  function clearOutputs() {
    state.columns = [];
    state.rows = [];
    state.sortCol = null;
    resultsThead.innerHTML = "";
    resultsTbody.innerHTML = "";
    resultsEmpty.classList.remove("hidden");
    resultsTableWrap.classList.add("hidden");
    exportCsvBtn.classList.add("hidden");
    resultsTabCount.classList.add("hidden");
    execTimeBadge.classList.add("hidden");
    rowCountBadge.classList.add("hidden");
    attemptBadge.classList.add("hidden");
    truncatedNote.classList.add("hidden");
    chartTabHint.classList.add("hidden");
    planTabCount.classList.add("hidden");
    advisorWarnCount.classList.add("hidden");
    chartEmpty.classList.remove("hidden");
    chartContent.classList.add("hidden");
    planEmpty.classList.remove("hidden");
    planContent.classList.add("hidden");
    if (state.chartInstance) {
      state.chartInstance.destroy();
      state.chartInstance = null;
    }
    clearAlert();
  }

  function switchTab(targetId) {
    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.tab === targetId);
    });
    document.querySelectorAll(".tab-panel").forEach((p) => {
      p.classList.toggle("active", p.id === targetId);
    });
    if (targetId === "chartTab" && state.chartInstance) {
      state.chartInstance.resize();
    }
  }

  function initTabs() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });
    document.querySelectorAll(".modal-tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        clearModalAlert();
        const target = btn.dataset.modalTab;
        document.querySelectorAll(".modal-tab-btn").forEach((b) => b.classList.toggle("active", b === btn));
        document.querySelectorAll(".modal-tab-panel").forEach((p) => p.classList.toggle("active", p.id === target));
      });
    });
  }

  function openDbModal(tabId = "modalTabAi") {
    clearModalAlert();
    dbModalBackdrop.classList.remove("hidden");
    document.querySelectorAll(".modal-tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.modalTab === tabId));
    document.querySelectorAll(".modal-tab-panel").forEach((p) => p.classList.toggle("active", p.id === tabId));
  }

  function closeDbModal() {
    dbModalBackdrop.classList.add("hidden");
    clearModalAlert();
  }

  function renderNlChips() {
    nlChips.innerHTML = "";
    NL_PROMPTS.forEach((chip) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "nl-chip";
      btn.textContent = chip.label;
      btn.title = chip.question;
      btn.addEventListener("click", () => {
        nlInput.value = chip.question;
        nlInput.focus();
      });
      nlChips.appendChild(btn);
    });
  }

  function renderDbGenChips() {
    dbGenChips.innerHTML = "";
    DB_GEN_TEMPLATES.forEach((tpl) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "nl-chip";
      btn.textContent = tpl.label;
      btn.addEventListener("click", () => {
        aiDbName.value = tpl.name;
        aiDbPrompt.value = tpl.prompt;
      });
      dbGenChips.appendChild(btn);
    });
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
        attemptBadge.classList.add("hidden");
        sqlEditor.focus();
        runQuery();
      });
      sampleButtons.appendChild(btn);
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
    } catch (_err) {
      dbStatusBadge.textContent = "API Offline";
      dbStatusBadge.className = "status-pill status-error";
    }
  }

  async function loadDatabases() {
    try {
      const res = await fetch("/api/databases");
      if (!res.ok) return;
      const data = await res.json();
      state.databases = data.databases || [];
      state.activeDb = data.active;

      dbSelect.innerHTML = "";
      let activeEntry = null;
      state.databases.forEach((dbItem) => {
        const opt = document.createElement("option");
        opt.value = dbItem.name;
        const badge = dbItem.source === "generated" ? "AI" : dbItem.source === "mssql" ? "MSSQL" : dbItem.source === "uploaded" ? "UP" : "SAMPLE";
        const tblInfo = dbItem.table_count !== null && dbItem.table_count !== undefined ? ` (${dbItem.table_count}t)` : "";
        opt.textContent = `[${badge}] ${dbItem.name}${tblInfo}`;
        if (dbItem.is_active) {
          opt.selected = true;
          activeEntry = dbItem;
        }
        dbSelect.appendChild(opt);
      });

      deleteDbBtn.classList.toggle("hidden", !(activeEntry && activeEntry.deletable));
    } catch (_err) {
      // Ignore transient errors
    }
  }

  async function switchActiveDatabase(name) {
    clearAlert();
    try {
      const res = await fetch("/api/databases/switch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      });
      const data = await res.json();
      if (!res.ok) {
        showAlert(data.detail || `Failed to switch database.`);
        await loadDatabases();
        return;
      }
      clearOutputs();
      await loadHealth();
      await loadDatabases();
      renderSchemaObject(data.schema);
      const firstTable = data.schema.tables && data.schema.tables[0];
      sqlEditor.value = firstTable
        ? `SELECT * FROM "${firstTable.name.replace(/"/g, '""')}" LIMIT 25;`
        : "SELECT 1;";
      showAlert(`Switched active database to '${data.active}'.`, true);
    } catch (err) {
      showAlert(`Network error switching database: ${err.message}`);
    }
  }

  async function deleteActiveDatabase() {
    if (!state.activeDb) return;
    const confirmed = window.confirm(`Delete database '${state.activeDb}' permanently?`);
    if (!confirmed) return;

    try {
      const res = await fetch(`/api/databases/${encodeURIComponent(state.activeDb)}`, { method: "DELETE" });
      const data = await res.json();
      if (!res.ok) {
        showAlert(data.detail || "Failed to delete database.");
        return;
      }
      clearOutputs();
      await loadHealth();
      await loadDatabases();
      await loadSchema();
      showAlert(`Deleted '${data.deleted}'. Active database is now '${data.switched_to}'.`, true);
    } catch (err) {
      showAlert(`Network error deleting database: ${err.message}`);
    }
  }

  async function loadLlmStatus() {
    ollamaStatusDot.className = "status-dot dot-loading";
    ollamaStatusLabel.textContent = "Checking Ollama...";
    try {
      const res = await fetch("/api/llm/status");
      const data = await res.json();
      const previous = modelSelect.value;

      if (data.reachable) {
        ollamaStatusDot.className = "status-dot dot-online";
        const count = (data.models || []).length;
        ollamaStatusLabel.textContent = count > 0 ? `Ollama online (${count})` : "Ollama online (no models)";
        ollamaStatusDot.title = `Connected to ${data.url}`;

        modelSelect.innerHTML = "";
        if (count > 0) {
          data.models.forEach((m) => {
            const opt = document.createElement("option");
            opt.value = m.name;
            opt.textContent = m.parameter_size ? `${m.name} (${m.parameter_size})` : m.name;
            modelSelect.appendChild(opt);
          });
          if (data.models.some((m) => m.name === previous)) {
            modelSelect.value = previous;
          } else if (data.models.some((m) => m.name === data.default_model)) {
            modelSelect.value = data.default_model;
          }
        } else {
          const opt = document.createElement("option");
          opt.value = data.default_model || "llama3";
          opt.textContent = `${data.default_model || "llama3"} (pull needed)`;
          modelSelect.appendChild(opt);
        }
      } else {
        ollamaStatusDot.className = "status-dot dot-offline";
        ollamaStatusDot.title = data.error || "Ollama unreachable";
        ollamaStatusLabel.textContent = "Ollama offline";
      }
    } catch (_err) {
      ollamaStatusDot.className = "status-dot dot-offline";
      ollamaStatusLabel.textContent = "Ollama offline";
    }
  }

  function renderSchemaObject(schema) {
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
      toggle.addEventListener("click", () => card.classList.toggle("open"));

      const colsWrap = document.createElement("div");
      colsWrap.className = "table-columns";

      const previewBtn = document.createElement("button");
      previewBtn.type = "button";
      previewBtn.className = "quick-preview-btn";
      previewBtn.textContent = schema.dialect === "mssql" ? "SELECT TOP 25 *" : "SELECT * LIMIT 25";
      previewBtn.addEventListener("click", () => {
        if (schema.dialect === "mssql") {
          const quoted = `[${table.name.replace(/]/g, "]]")}]`;
          sqlEditor.value = `SELECT TOP (25) * FROM ${quoted};`;
        } else {
          const quoted = `"${table.name.replace(/"/g, '""')}"`;
          sqlEditor.value = `SELECT * FROM ${quoted} LIMIT 25;`;
        }
        attemptBadge.classList.add("hidden");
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
  }

  async function loadSchema() {
    schemaSummary.textContent = "Loading tables...";
    try {
      const res = await fetch("/api/schema?include_samples=false");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const schema = await res.json();
      renderSchemaObject(schema);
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

  function findNumericColumnIndices() {
    const indices = [];
    for (let i = 0; i < state.columns.length; i += 1) {
      const nonNull = state.rows.map((r) => r[i]).filter((v) => v !== null && v !== undefined);
      if (nonNull.length > 0 && nonNull.every((v) => typeof v === "number")) {
        indices.push(i);
      }
    }
    return indices;
  }

  function renderChart(suggestion) {
    const numericCols = findNumericColumnIndices();
    if (suggestion && suggestion !== "none") {
      chartTabHint.textContent = suggestion;
      chartTabHint.classList.remove("hidden");
    } else {
      chartTabHint.classList.add("hidden");
    }

    if (typeof Chart === "undefined" || state.columns.length < 2 || state.rows.length < 1 || numericCols.length === 0) {
      chartEmpty.classList.remove("hidden");
      chartContent.classList.add("hidden");
      if (state.chartInstance) {
        state.chartInstance.destroy();
        state.chartInstance = null;
      }
      return;
    }

    chartLabelSelect.innerHTML = "";
    chartValueSelect.innerHTML = "";
    state.columns.forEach((col, i) => {
      const opt = document.createElement("option");
      opt.value = String(i);
      opt.textContent = col;
      chartLabelSelect.appendChild(opt);
    });
    numericCols.forEach((i) => {
      const opt = document.createElement("option");
      opt.value = String(i);
      opt.textContent = state.columns[i];
      chartValueSelect.appendChild(opt);
    });

    const preferredValueIdx = numericCols.find((i) => i !== 0) ?? numericCols[0];
    state.chartLabelIdx = 0;
    state.chartValueIdx = preferredValueIdx;
    chartLabelSelect.value = String(state.chartLabelIdx);
    chartValueSelect.value = String(state.chartValueIdx);

    if (suggestion === "pie") {
      state.chartType = "doughnut";
    } else if (suggestion === "line") {
      state.chartType = "line";
    } else {
      state.chartType = "bar";
    }

    document.querySelectorAll(".chart-type-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.chartType === state.chartType);
    });

    chartEmpty.classList.add("hidden");
    chartContent.classList.remove("hidden");
    drawChart();
  }

  function drawChart() {
    if (typeof Chart === "undefined" || !state.columns.length || !state.rows.length) return;
    if (state.chartInstance) {
      state.chartInstance.destroy();
      state.chartInstance = null;
    }

    const slice = state.rows.slice(0, 30);
    const labels = slice.map((r) => (r[state.chartLabelIdx] === null ? "NULL" : String(r[state.chartLabelIdx])));
    const values = slice.map((r) => Number(r[state.chartValueIdx] ?? 0));
    const valueLabel = state.columns[state.chartValueIdx];
    const isDoughnut = state.chartType === "doughnut";

    state.chartInstance = new Chart(resultsChartCanvas.getContext("2d"), {
      type: state.chartType,
      data: {
        labels,
        datasets: [
          {
            label: valueLabel,
            data: values,
            backgroundColor: isDoughnut
              ? labels.map((_, i) => CHART_COLORS[i % CHART_COLORS.length])
              : state.chartType === "line"
                ? "rgba(56, 189, 248, 0.2)"
                : "rgba(56, 189, 248, 0.72)",
            borderColor: isDoughnut ? "#0b0f17" : "#38bdf8",
            borderWidth: 2,
            tension: 0.3,
            fill: state.chartType === "line",
            borderRadius: state.chartType === "bar" ? 5 : 0,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: {
            display: isDoughnut,
            position: "right",
            labels: { color: "#cbd5e1", font: { size: 12 } },
          },
          tooltip: {
            backgroundColor: "#111827",
            titleColor: "#f8fafc",
            bodyColor: "#38bdf8",
            borderColor: "#334155",
            borderWidth: 1,
          },
        },
        scales: isDoughnut
          ? {}
          : {
              x: { ticks: { color: "#94a3b8", maxRotation: 40, autoSkip: true }, grid: { color: "rgba(36, 48, 68, 0.45)" } },
              y: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(36, 48, 68, 0.45)" } },
            },
      },
    });
  }

  function renderAdvisor(insights) {
    advisorList.innerHTML = "";
    const items = Array.isArray(insights) ? insights : [];
    const warnCount = items.filter((i) => i.severity === "warning" || i.severity === "critical").length;

    if (warnCount > 0) {
      advisorWarnCount.textContent = `${warnCount}!`;
      advisorWarnCount.classList.remove("hidden");
    } else {
      advisorWarnCount.classList.add("hidden");
    }

    advisorSummaryBadge.textContent = `${items.length} ${items.length === 1 ? "insight" : "insights"}`;
    advisorSummaryBadge.classList.remove("hidden");

    if (items.length === 0) {
      advisorList.innerHTML = `<div class="empty-muted">No advisor insights for this query.</div>`;
      return;
    }

    items.forEach((item) => {
      const sev = item.severity || "info";
      const card = document.createElement("div");
      card.className = `advisor-card severity-${sev}`;

      const head = document.createElement("div");
      head.className = "advisor-card-head";

      const badge = document.createElement("span");
      badge.className = `sev-badge sev-${sev}`;
      badge.textContent = sev;

      const title = document.createElement("span");
      title.className = "advisor-title";
      title.textContent = item.title || "Performance Insight";

      head.appendChild(badge);
      head.appendChild(title);
      card.appendChild(head);

      const msg = document.createElement("p");
      msg.className = "advisor-msg";
      msg.textContent = item.message || "";
      card.appendChild(msg);

      if (item.suggested_sql) {
        const sqlRow = document.createElement("div");
        sqlRow.className = "index-sql-row";

        const code = document.createElement("code");
        code.textContent = item.suggested_sql;

        const copyBtn = document.createElement("button");
        copyBtn.type = "button";
        copyBtn.className = "copy-btn";
        copyBtn.textContent = "Copy SQL";
        copyBtn.addEventListener("click", async () => {
          try {
            await navigator.clipboard.writeText(item.suggested_sql);
            copyBtn.textContent = "Copied!";
            setTimeout(() => (copyBtn.textContent = "Copy SQL"), 1500);
          } catch (_err) {
            copyBtn.textContent = "Failed";
          }
        });

        sqlRow.appendChild(code);
        sqlRow.appendChild(copyBtn);
        card.appendChild(sqlRow);
      }

      advisorList.appendChild(card);
    });
  }

  function renderQueryPlan(planRows, rawPlan, advisorInsights) {
    planEmpty.classList.add("hidden");
    planContent.classList.remove("hidden");
    renderAdvisor(advisorInsights);

    planSteps.innerHTML = "";
    if (planRows && planRows.length > 0) {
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
      planTabCount.textContent = String(planRows.length);
    } else {
      planSteps.innerHTML = `<div class="empty-muted">No plan steps returned.</div>`;
      planTabCount.textContent = "0";
    }

    rawPlanPre.textContent = rawPlan || "No query plan available.";
    planTabCount.classList.remove("hidden");
  }

  function applyQueryPayload(data) {
    state.columns = data.columns || [];
    state.rows = data.rows || [];
    state.sortCol = null;
    state.sortAsc = true;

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
    renderChart(data.chart_suggestion);
    renderQueryPlan(data.query_plan, data.raw_plan, data.advisor_insights);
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
      applyQueryPayload(data);
    } catch (err) {
      showAlert(`Network error: ${err.message}`);
    } finally {
      runQueryBtn.disabled = false;
      runQueryBtn.querySelector("span").textContent = origLabel;
    }
  }

  async function runNlQuery(event) {
    event.preventDefault();
    const question = nlInput.value.trim();
    clearAlert();
    if (!question) {
      showAlert("Please type a question in Turkish or English first.");
      return;
    }

    askRunBtn.disabled = true;
    const span = askRunBtn.querySelector("span");
    const origText = span.textContent;
    span.textContent = "Thinking...";

    try {
      const res = await fetch("/api/query/nl", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question,
          model: modelSelect.value || undefined,
        }),
      });
      const data = await res.json();

      if (data.generated_sql) {
        sqlEditor.value = data.generated_sql;
      }

      if (!res.ok) {
        if (data.attempts) {
          attemptBadge.textContent = `Failed (${data.attempts} attempts)`;
          attemptBadge.classList.remove("hidden");
        }
        showAlert(data.detail || `NL2SQL failed (HTTP ${res.status})`);
        return;
      }

      attemptBadge.textContent =
        data.attempts > 1 ? `Self-healed (${data.attempts} attempts)` : "AI • Attempt 1";
      attemptBadge.classList.remove("hidden");

      applyQueryPayload(data);
    } catch (err) {
      showAlert(`Network error: ${err.message}`);
    } finally {
      askRunBtn.disabled = false;
      span.textContent = origText;
    }
  }

  async function handleGenerateDb(event) {
    event.preventDefault();
    clearModalAlert();
    const name = aiDbName.value.trim();
    const prompt = aiDbPrompt.value.trim();
    if (!name || !prompt) {
      showModalAlert("Please provide both a database name and a description.");
      return;
    }

    generateDbBtn.disabled = true;
    const span = generateDbBtn.querySelector("span");
    const orig = span.textContent;
    span.textContent = "Generating DB via Ollama...";

    try {
      const res = await fetch("/api/databases/generate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name,
          prompt,
          model: modelSelect.value || undefined,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        showModalAlert(data.detail || `Generation failed (HTTP ${res.status}).`);
        return;
      }
      closeDbModal();
      clearOutputs();
      await loadHealth();
      await loadDatabases();
      renderSchemaObject(data.schema);
      const firstTable = data.schema.tables && data.schema.tables[0];
      if (firstTable) {
        sqlEditor.value = `SELECT * FROM "${firstTable.name.replace(/"/g, '""')}" LIMIT 25;`;
      }
      showAlert(
        `AI created '${data.name}' (${data.table_count} tables, ${formatNumber(data.total_rows)} rows, attempt ${data.attempts}).`,
        true
      );
      aiDbName.value = "";
      aiDbPrompt.value = "";
    } catch (err) {
      showModalAlert(`Network error: ${err.message}`);
    } finally {
      generateDbBtn.disabled = false;
      span.textContent = orig;
    }
  }

  function setSelectedUploadFile(file) {
    state.selectedUploadFile = file || null;
    if (file) {
      selectedFileLabel.textContent = `${file.name} (${Math.round(file.size / 1024)} KB)`;
      selectedFileLabel.classList.remove("hidden");
      uploadDbBtn.disabled = false;
    } else {
      selectedFileLabel.classList.add("hidden");
      uploadDbBtn.disabled = true;
    }
  }

  async function handleUploadDb() {
    if (!state.selectedUploadFile) return;
    clearModalAlert();
    uploadDbBtn.disabled = true;
    uploadDbBtn.textContent = "Uploading...";

    const formData = new FormData();
    formData.append("file", state.selectedUploadFile);

    try {
      const res = await fetch("/api/databases/upload", {
        method: "POST",
        body: formData,
      });
      const data = await res.json();
      if (!res.ok) {
        showModalAlert(data.detail || `Upload failed (HTTP ${res.status}).`);
        return;
      }
      closeDbModal();
      clearOutputs();
      await loadHealth();
      await loadDatabases();
      renderSchemaObject(data.schema);
      const firstTable = data.schema.tables && data.schema.tables[0];
      if (firstTable) {
        sqlEditor.value = `SELECT * FROM "${firstTable.name.replace(/"/g, '""')}" LIMIT 25;`;
      }
      showAlert(`Uploaded and activated '${data.active}'.`, true);
      setSelectedUploadFile(null);
      sqliteFileInput.value = "";
    } catch (err) {
      showModalAlert(`Network error: ${err.message}`);
    } finally {
      uploadDbBtn.textContent = "Upload & Activate";
      uploadDbBtn.disabled = !state.selectedUploadFile;
    }
  }

  async function handleConnectMssql(event) {
    event.preventDefault();
    clearModalAlert();
    connectMssqlBtn.disabled = true;
    connectMssqlBtn.textContent = "Connecting...";

    const payload = {
      server: document.getElementById("mssqlServer").value.trim() || null,
      port: document.getElementById("mssqlPort").value ? Number(document.getElementById("mssqlPort").value) : null,
      database: document.getElementById("mssqlDatabase").value.trim() || null,
      driver: document.getElementById("mssqlDriver").value.trim() || null,
      username: document.getElementById("mssqlUser").value.trim() || null,
      password: document.getElementById("mssqlPassword").value || null,
      connection_string: document.getElementById("mssqlConnStr").value.trim() || null,
    };

    try {
      const res = await fetch("/api/databases/connect-mssql", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) {
        showModalAlert(data.detail || `Connection failed (HTTP ${res.status}).`);
        return;
      }
      closeDbModal();
      clearOutputs();
      await loadHealth();
      await loadDatabases();
      renderSchemaObject(data.schema);
      showAlert(`Connected to MSSQL database '${data.active}'.`, true);
    } catch (err) {
      showModalAlert(`Network error: ${err.message}`);
    } finally {
      connectMssqlBtn.disabled = false;
      connectMssqlBtn.textContent = "Test & Connect";
    }
  }

  function exportCsv() {
    if (!state.columns.length) return;
    const escapeCsv = (val) => {
      if (val === null || val === undefined) return "";
      const str = String(val);
      return /[",\n\r]/.test(str) ? `"${str.replace(/"/g, '""')}"` : str;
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
  dbSelect.addEventListener("change", () => switchActiveDatabase(dbSelect.value));
  deleteDbBtn.addEventListener("click", deleteActiveDatabase);
  openDbManagerBtn.addEventListener("click", () => openDbModal("modalTabAi"));
  closeDbModalBtn.addEventListener("click", closeDbModal);
  dbModalBackdrop.addEventListener("click", (e) => {
    if (e.target === dbModalBackdrop) closeDbModal();
  });

  aiDbForm.addEventListener("submit", handleGenerateDb);
  browseFileBtn.addEventListener("click", () => sqliteFileInput.click());
  sqliteFileInput.addEventListener("change", () => setSelectedUploadFile(sqliteFileInput.files[0]));
  uploadDbBtn.addEventListener("click", handleUploadDb);
  mssqlForm.addEventListener("submit", handleConnectMssql);

  dropZone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropZone.classList.add("dragover");
  });
  dropZone.addEventListener("dragleave", () => dropZone.classList.remove("dragover"));
  dropZone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropZone.classList.remove("dragover");
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      setSelectedUploadFile(e.dataTransfer.files[0]);
    }
  });

  nlForm.addEventListener("submit", runNlQuery);
  refreshLlmBtn.addEventListener("click", loadLlmStatus);
  runQueryBtn.addEventListener("click", () => {
    attemptBadge.classList.add("hidden");
    runQuery();
  });
  clearBtn.addEventListener("click", () => {
    sqlEditor.value = "";
    attemptBadge.classList.add("hidden");
    clearAlert();
    sqlEditor.focus();
  });
  refreshSchemaBtn.addEventListener("click", loadSchema);
  exportCsvBtn.addEventListener("click", exportCsv);

  document.querySelectorAll(".chart-type-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.chartType = btn.dataset.chartType;
      document.querySelectorAll(".chart-type-btn").forEach((b) => {
        b.classList.toggle("active", b === btn);
      });
      drawChart();
    });
  });

  chartLabelSelect.addEventListener("change", () => {
    state.chartLabelIdx = Number(chartLabelSelect.value);
    drawChart();
  });
  chartValueSelect.addEventListener("change", () => {
    state.chartValueIdx = Number(chartValueSelect.value);
    drawChart();
  });

  sqlEditor.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      attemptBadge.classList.add("hidden");
      runQuery();
    }
  });

  // Boot
  initTabs();
  renderNlChips();
  renderDbGenChips();
  renderSampleButtons();
  sqlEditor.value = SAMPLE_QUERIES[0].sql;
  loadHealth();
  loadDatabases();
  loadLlmStatus();
  loadSchema();
})();
