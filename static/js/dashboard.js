/* ══════════════════════════════════════════════════════════════
   DataPulse — Dashboard Controller
   Fetches data, renders charts, auto-refreshes every 5s
   ══════════════════════════════════════════════════════════════ */

// ── Chart.js Global Config ────────────────────────────────────
Chart.defaults.font.family = "'JetBrains Mono', monospace";
Chart.defaults.font.size = 10;
Chart.defaults.color = "#7a8ba3";
Chart.defaults.plugins.legend.labels.boxWidth = 10;
Chart.defaults.plugins.legend.labels.padding = 12;
Chart.defaults.plugins.legend.labels.usePointStyle = true;
Chart.defaults.elements.point.radius = 0;
Chart.defaults.elements.point.hoverRadius = 4;
Chart.defaults.elements.line.tension = 0.35;

const COLORS = {
  cyan:   "#00e5c8",
  blue:   "#3b82f6",
  green:  "#10b981",
  amber:  "#f59e0b",
  red:    "#ef4444",
  purple: "#a78bfa",
  gold:   "#fbbf24",
  silver: "#94a3b8",
  bronze: "#d97706",
  grid:   "#1a2332",
  bg:     "#0d1117",
};

let throughputChart = null;
let qualityChart = null;
let volumeChart = null;

// ── Utilities ─────────────────────────────────────────────────
function fmt(n) {
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(1) + "M";
  if (n >= 1_000) return (n / 1_000).toFixed(1) + "K";
  return n.toString();
}

function updateClock() {
  const now = new Date();
  const str = now.toLocaleTimeString("en-US", { hour12: false }) +
    " · " + now.toLocaleDateString("en-US", { weekday: "short", day: "2-digit", month: "short" });
  document.getElementById("clock").textContent = str;
}

// ── API Fetchers ──────────────────────────────────────────────
async function fetchJSON(url) {
  const res = await fetch(url);
  return res.json();
}

// ── Overview Metrics ──────────────────────────────────────────
async function loadOverview() {
  const d = await fetchJSON("/api/overview");
  setMetric("m-success", d.success_rate + "%");
  setMetric("m-latency", d.avg_latency_sec + "s");
  setMetric("m-runs", d.total_runs_today);
  setMetric("m-alerts", d.active_alerts);
  setMetric("m-tables", d.total_tables);
  setMetric("m-uptime", d.uptime_pct + "%");
  setMetric("m-processed", d.data_processed_gb + " GB");
  document.getElementById("freshness-badge").textContent = "FRESHNESS " + d.freshness_score + "/100";
}

function setMetric(id, value) {
  const el = document.getElementById(id);
  if (el && el.textContent !== String(value)) {
    el.textContent = value;
    el.classList.remove("value-updated");
    void el.offsetWidth; // reflow
    el.classList.add("value-updated");
  }
}

// ── Layer Status ──────────────────────────────────────────────
async function loadLayers() {
  const d = await fetchJSON("/api/layers");
  const stack = document.getElementById("layer-stack");
  const flowRows = { bronze: 0, silver: 0, gold: 0 };

  let html = "";
  for (const [layer, tables] of Object.entries(d)) {
    let totalRows = 0;
    let worstStatus = "healthy";
    for (const t of tables) {
      totalRows += t.rows;
      if (t.status === "error") worstStatus = "error";
      else if (t.status === "warning" && worstStatus !== "error") worstStatus = "warning";
    }
    flowRows[layer] = totalRows;

    html += `
      <div class="layer-item">
        <div class="layer-item__left">
          <span class="layer-dot layer-dot--${layer}"></span>
          <span class="layer-item__name">${layer.toUpperCase()}</span>
          <span class="layer-item__count">${fmt(totalRows)} rows</span>
        </div>
        <span class="layer-item__badge badge--${worstStatus}">${worstStatus.toUpperCase()}</span>
      </div>`;
  }
  stack.innerHTML = html;

  // Update flow nodes
  document.getElementById("flow-bronze-rows").textContent = fmt(flowRows.bronze);
  document.getElementById("flow-silver-rows").textContent = fmt(flowRows.silver);
  document.getElementById("flow-gold-rows").textContent = fmt(flowRows.gold);

  for (const layer of ["bronze", "silver", "gold"]) {
    const statusEl = document.getElementById(`flow-${layer}-status`);
    const tables = d[layer];
    const hasError = tables.some(t => t.status === "error");
    const hasWarn = tables.some(t => t.status === "warning");
    statusEl.textContent = "●";
    statusEl.style.color = hasError ? COLORS.red : hasWarn ? COLORS.amber : COLORS.green;
  }
}

// ── Throughput Chart ──────────────────────────────────────────
async function loadThroughput() {
  const d = await fetchJSON("/api/throughput");

  if (throughputChart) {
    throughputChart.data.labels = d.labels;
    throughputChart.data.datasets[0].data = d.bronze;
    throughputChart.data.datasets[1].data = d.silver;
    throughputChart.data.datasets[2].data = d.gold;
    throughputChart.update("none");
    return;
  }

  const ctx = document.getElementById("chart-throughput").getContext("2d");
  throughputChart = new Chart(ctx, {
    type: "line",
    data: {
      labels: d.labels,
      datasets: [
        {
          label: "Bronze",
          data: d.bronze,
          borderColor: COLORS.bronze,
          backgroundColor: hexToRGBA(COLORS.bronze, 0.08),
          borderWidth: 1.5,
          fill: true,
        },
        {
          label: "Silver",
          data: d.silver,
          borderColor: COLORS.silver,
          backgroundColor: hexToRGBA(COLORS.silver, 0.06),
          borderWidth: 1.5,
          fill: true,
        },
        {
          label: "Gold",
          data: d.gold,
          borderColor: COLORS.gold,
          backgroundColor: hexToRGBA(COLORS.gold, 0.06),
          borderWidth: 1.5,
          fill: true,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { position: "top", align: "end" },
        tooltip: {
          backgroundColor: "#111827",
          borderColor: "#1a2332",
          borderWidth: 1,
          titleFont: { family: "'JetBrains Mono'" },
          bodyFont: { family: "'JetBrains Mono'" },
          callbacks: { label: (ctx) => `  ${ctx.dataset.label}: ${fmt(ctx.parsed.y)} rows` },
        },
      },
      scales: {
        x: {
          grid: { color: COLORS.grid, drawBorder: false },
          ticks: { maxTicksLimit: 12 },
        },
        y: {
          grid: { color: COLORS.grid, drawBorder: false },
          ticks: { callback: (v) => fmt(v) },
        },
      },
    },
  });
}

// ── Quality Radar ─────────────────────────────────────────────
async function loadQuality() {
  const d = await fetchJSON("/api/quality");
  document.getElementById("quality-overall").textContent = d.overall;

  const labels = ["Completeness", "Accuracy", "Consistency", "Freshness", "Uniqueness"];
  const values = [d.completeness, d.accuracy, d.consistency, d.freshness, d.uniqueness];

  if (qualityChart) {
    qualityChart.data.datasets[0].data = values;
    qualityChart.update("none");
    return;
  }

  const ctx = document.getElementById("chart-quality").getContext("2d");
  qualityChart = new Chart(ctx, {
    type: "radar",
    data: {
      labels: labels,
      datasets: [{
        data: values,
        borderColor: COLORS.cyan,
        backgroundColor: hexToRGBA(COLORS.cyan, 0.12),
        borderWidth: 1.5,
        pointBackgroundColor: COLORS.cyan,
        pointRadius: 3,
        pointHoverRadius: 5,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: {
        r: {
          beginAtZero: false,
          min: 70,
          max: 100,
          grid: { color: COLORS.grid },
          angleLines: { color: COLORS.grid },
          pointLabels: { font: { size: 9 }, color: "#7a8ba3" },
          ticks: { display: false, stepSize: 10 },
        },
      },
    },
  });
}

// ── Volume Doughnut ───────────────────────────────────────────
async function loadVolume() {
  const d = await fetchJSON("/api/layers");
  const bronze = d.bronze.reduce((s, t) => s + t.rows, 0);
  const silver = d.silver.reduce((s, t) => s + t.rows, 0);
  const gold = d.gold.reduce((s, t) => s + t.rows, 0);

  if (volumeChart) {
    volumeChart.data.datasets[0].data = [bronze, silver, gold];
    volumeChart.update("none");
    return;
  }

  const ctx = document.getElementById("chart-volume").getContext("2d");
  volumeChart = new Chart(ctx, {
    type: "doughnut",
    data: {
      labels: ["Bronze", "Silver", "Gold"],
      datasets: [{
        data: [bronze, silver, gold],
        backgroundColor: [
          hexToRGBA(COLORS.bronze, 0.7),
          hexToRGBA(COLORS.silver, 0.7),
          hexToRGBA(COLORS.gold, 0.7),
        ],
        borderColor: [COLORS.bronze, COLORS.silver, COLORS.gold],
        borderWidth: 1,
        hoverOffset: 6,
      }],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      cutout: "65%",
      plugins: {
        legend: { position: "bottom" },
        tooltip: {
          backgroundColor: "#111827",
          borderColor: "#1a2332",
          borderWidth: 1,
          callbacks: { label: (ctx) => `  ${ctx.label}: ${fmt(ctx.parsed)} rows` },
        },
      },
    },
  });
}

// ── Pipeline Runs Table ───────────────────────────────────────
async function loadRuns() {
  const runs = await fetchJSON("/api/runs");
  const tbody = document.getElementById("runs-tbody");
  tbody.innerHTML = runs.map(r => `
    <tr>
      <td style="color:${COLORS.cyan}; font-weight:500">${r.pipeline}</td>
      <td>${r.started_at}</td>
      <td>${r.duration_sec}s</td>
      <td>${r.rows_processed > 0 ? fmt(r.rows_processed) : "—"}</td>
      <td><span class="status-pill status-pill--${r.status}">${r.status.toUpperCase()}</span></td>
    </tr>
  `).join("");
}

// ── Alerts Feed ───────────────────────────────────────────────
async function loadAlerts() {
  const alerts = await fetchJSON("/api/alerts");
  const feed = document.getElementById("alerts-feed");
  const icons = { warning: "⚠️", error: "🔴", info: "ℹ️" };
  feed.innerHTML = alerts.map(a => `
    <div class="alert-item alert-item--${a.severity}">
      <span class="alert-item__icon">${icons[a.severity] || "ℹ️"}</span>
      <div class="alert-item__content">
        <div class="alert-item__msg">${a.message}</div>
        <div class="alert-item__time">${a.table} · ${a.time}</div>
      </div>
    </div>
  `).join("");
}

// ── Helpers ───────────────────────────────────────────────────
function hexToRGBA(hex, alpha) {
  const r = parseInt(hex.slice(1, 3), 16);
  const g = parseInt(hex.slice(3, 5), 16);
  const b = parseInt(hex.slice(5, 7), 16);
  return `rgba(${r},${g},${b},${alpha})`;
}

// ── Init & Refresh Loop ──────────────────────────────────────
async function refreshAll() {
  try {
    await Promise.all([
      loadOverview(),
      loadLayers(),
      loadThroughput(),
      loadQuality(),
      loadVolume(),
      loadRuns(),
      loadAlerts(),
    ]);
  } catch (err) {
    console.warn("DataPulse refresh error:", err);
  }
}

// Boot
updateClock();
setInterval(updateClock, 1000);
refreshAll();
setInterval(refreshAll, 5000);
