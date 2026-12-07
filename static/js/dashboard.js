/* ══════════════════════════════════════════════════════════════
   DataPulse: screens, navigation and actions
   ══════════════════════════════════════════════════════════════ */
const byId = id => document.getElementById(id);
const DIMENSIONS = ["completeness", "accuracy", "consistency", "uniqueness", "freshness"];
const LOW_SCORE = 90;
const REFRESH_MS = 15000;

let currentSourceId = null; // null = every dataset
let sourcesList = [];
let view3d = null, view3dKey = ""; // the 3D scene on screen and the data it shows
let visit = 0; // grows on every navigation, so late answers of the previous screen are ignored
let revenueChart = null;

// ── Formatting ────────────────────────────────────────────────
function locale() { return { pt: "pt-BR", en: "en-US", es: "es-ES" }[currentLang]; }
function full(n, digits = 0) { return Number(n || 0).toLocaleString(locale(), { maximumFractionDigits: digits, useGrouping: "always" }); }
function money(n, digits = 2) { return Number(n || 0).toLocaleString(locale(), { style: "currency", currency: "BRL", minimumFractionDigits: digits, maximumFractionDigits: digits }); }
/** Scores round down, so 89.9 never looks like a 90 */
function score(n) { return full(Math.floor(n || 0)); }
/** "2025-05-10 04:52:41.000000" → "2025-05-10 04:52:41" */
function tidyDate(value) { return typeof value === "string" ? value.replace(/^(\d{4}-\d\d-\d\d)( 00:00:00| \d\d:\d\d:\d\d)?(\.0+)?$/, (m, day, time) => day + (time && time !== " 00:00:00" ? time : "")) : value; }
function compact(n) { return Number(n || 0).toLocaleString(locale(), { notation: "compact", maximumFractionDigits: 1 }); }
function dateTime(iso) { return iso ? parseUtc(iso).toLocaleString(locale(), { dateStyle: "short", timeStyle: "short" }) : ""; }
// The server sends UTC times without the "Z"
function parseUtc(iso) { return new Date(iso + "Z"); }
function timeAgo(iso) {
  const seconds = Math.max(0, (Date.now() - parseUtc(iso)) / 1000);
  if (!(seconds >= 60)) return new Intl.RelativeTimeFormat(locale(), { numeric: "auto" }).format(0, "second"); // "agora"
  const [size, unit] = [[86400, "day"], [3600, "hour"], [60, "minute"]].find(([size]) => seconds >= size);
  return new Intl.RelativeTimeFormat(locale()).format(-Math.floor(seconds / size), unit);
}
function plainName(table) { return (table || "").replace(/^(bronze|silver|gold)_/, ""); }
function escapeHtml(value) { return value == null ? "" : String(value).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`); }
function icon(name) { return `<svg class="icon" aria-hidden="true"><use href="#i-${name}"/></svg>`; }

/** A colour token as "rgb(r, g, b)", which Chart.js and Three.js understand */
function cssColor(token) {
  const ctx = Object.assign(document.createElement("canvas"), { width: 1, height: 1 }).getContext("2d");
  ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(token);
  ctx.fillRect(0, 0, 1, 1);
  return `rgb(${[...ctx.getImageData(0, 0, 1, 1).data].slice(0, 3).join(", ")})`;
}

// ── Server ────────────────────────────────────────────────────
async function api(url, options) { return (await fetch(url, options)).json(); }
/** Same as api(), limited to the dataset picked in the selector */
function scopedApi(url) { return api(currentSourceId ? `${url}?source_id=${currentSourceId}` : url); }

// ── Building blocks ───────────────────────────────────────────
/** columns: [{title, quiet, num, cell(row) → safe HTML}]; quiet hides the title on screen. On a phone every row becomes a labelled block. */
function table(columns, rows) {
  const cls = c => (c.num ? ' class="num"' : "");
  return `<table class="table">
    <thead><tr>${columns.map(c => `<th scope="col"${cls(c)}>${c.quiet ? `<span class="visually-hidden">${c.title}</span>` : c.title}</th>`).join("")}</tr></thead>
    <tbody>${rows.map(row => `<tr>${columns.map(c => `<td${cls(c)} data-label="${c.quiet ? "" : c.title}">${c.cell(row)}</td>`).join("")}</tr>`).join("")}</tbody>
  </table>`;
}
/** Rows straight from the database: any number of columns, scrolls sideways */
function rawTable(columns, rows, cell = escapeHtml) {
  return `<div class="scroll" tabindex="0"><table class="table table--raw">
    <thead><tr>${columns.map(c => `<th scope="col">${escapeHtml(c)}</th>`).join("")}</tr></thead>
    <tbody>${rows.map(row => `<tr>${row.map((value, i) => `<td>${cell(value, i)}</td>`).join("")}</tr>`).join("")}</tbody>
  </table></div>`;
}
/** Only long names may break, so they do not push columns off the screen */
function nameHtml(name) {
  return name.length > 26 ? `<span class="long-name">${escapeHtml(name).replaceAll("_", "_<wbr>")}</span>` : escapeHtml(name);
}
function tableLink(name, label = plainName(name)) {
  return `<button type="button" class="link" data-table="${escapeHtml(name)}" onclick="openTableDetail(this.dataset.table)">${nameHtml(label)}</button>`;
}
/** items: [{label, value, text}]. The length is the only thing to compare, so one colour is enough. */
function bars(items, max = Math.max(...items.map(i => i.value), 1)) {
  return `<dl class="bars">${items.map(i => `<div>
    <dt>${i.label}</dt><dd>${i.text}</dd>
    <span class="bars__track" aria-hidden="true"><span style="transform:scaleX(${Math.max(0, i.value / max)})"></span></span>
  </div>`).join("")}</dl>`;
}
function emptyNote(key) { return `<p class="empty-note">${t(key)}</p>`; }
function allClear(key) { return `<p class="empty-note state state--good">${icon("check")}${t(key)}</p>`; }
function scoreState(value) {
  const level = value >= LOW_SCORE ? "good" : value >= 75 ? "fair" : "bad";
  return `<span class="state state--${level}">${icon(level === "good" ? "check" : "alert")}${t(`score.${level}`)}</span>`;
}

function showToast(message, type = "info") {
  const toast = document.createElement("div");
  toast.className = `toast toast--${type}`;
  toast.textContent = message;
  byId("toast-container").append(toast);
  setTimeout(() => toast.remove(), type === "error" ? 9000 : 4000);
}

/** Runs a slow action behind the "working" dialog and reports any failure */
async function withBusy(message, action) {
  const dialog = byId("loading-overlay");
  byId("loading-text").textContent = message;
  dialog.showModal();
  try {
    const result = await action();
    if (result.success) return result;
    showToast(t("error.generic", { msg: result.error }), "error");
  } catch (e) {
    console.error(e);
    showToast(t("error.server"), "error");
  } finally {
    dialog.close();
  }
  return null;
}

// ── Dataset selector ──────────────────────────────────────────
async function loadSources() {
  sourcesList = await api("/api/sources");
  byId("dataset-selector").hidden = !sourcesList.length;
}

function renderSourceDropdown() {
  const total = sourcesList.reduce((sum, s) => sum + s.row_count, 0);
  const options = [{ id: null, name: t("ds.all"), row_count: total }, ...sourcesList];
  byId("dataset-name").textContent = options.find(s => s.id === currentSourceId).name;
  byId("dataset-dropdown").innerHTML = options.map(s => `
    <button type="button" ${s.id === currentSourceId ? 'aria-current="true"' : ""} onclick="selectSource(${s.id})">
      <span>${escapeHtml(s.name)}</span><span class="num">${t("ds.rows", { n: full(s.row_count) })}</span>
    </button>`).join("");
}

function setDropdown(open) {
  byId("dataset-dropdown").hidden = !open;
  byId("dataset-current").setAttribute("aria-expanded", open);
}
function toggleDatasetDropdown() { setDropdown(byId("dataset-dropdown").hidden); }
function setMenu(open) {
  byId("topbar").classList.toggle("topbar--open", open);
  byId("menu-toggle").setAttribute("aria-expanded", open);
}
function selectSource(id) {
  setDropdown(false);
  navigate(currentPage(), id);
  byId("dataset-current").focus();
}
document.addEventListener("click", e => { if (!byId("dataset-selector").contains(e.target)) setDropdown(false); });
document.addEventListener("keydown", e => {
  if (e.key !== "Escape") return;
  if (!byId("dataset-dropdown").hidden) { setDropdown(false); byId("dataset-current").focus(); }
  setMenu(false);
});

// ── Router: "#page" or "#page/dataset", so links, reload and the back button work ──
const PAGES = {
  dashboard: loadDashboard, lineage: loadLineagePage, quality: loadQualityPage, alerts: loadAlertsPage,
  bronze: () => loadLayerPage("bronze"), silver: () => loadLayerPage("silver"), gold: () => loadLayerPage("gold"),
  sql: () => {}, runs: loadRuns, upload: () => {},
};
function routeHash(page, sourceId) { return `#${page}${sourceId ? `/${sourceId}` : ""}`; }
function currentPage() {
  const page = location.hash.slice(1).split("/")[0];
  return Object.hasOwn(PAGES, page) ? page : "dashboard";
}
function navigate(page, sourceId = currentSourceId) {
  const hash = routeHash(page, sourceId);
  if (location.hash === hash) showRoute(); else location.hash = hash;
}

async function showRoute() {
  const page = currentPage();
  const sourceId = Number(location.hash.split("/")[1]);
  currentSourceId = sourcesList.some(s => s.id === sourceId) ? sourceId : null;
  visit++;
  close3d();
  setMenu(false);
  renderSourceDropdown();
  document.querySelectorAll("[data-number]").forEach(el => { el.textContent = full(el.dataset.number); });

  const group = byId(`page-${page}`).dataset.group;
  document.querySelectorAll(".page").forEach(el => { el.hidden = el.id !== `page-${page}`; });
  byId("tables-head").hidden = group !== "tables";
  document.querySelectorAll("a[data-page]").forEach(link => {
    link.href = routeHash(link.dataset.page, currentSourceId);
    const current = link.dataset.page === page || (group && link.dataset.group === group);
    if (current) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
  });

  try {
    await Promise.all([PAGES[page](), page === "alerts" || page === "dashboard" ? null : loadAlerts()]);
  } catch (e) {
    console.error(e);
    showToast(t("error.server"), "error");
  }
}
window.addEventListener("hashchange", () => { window.scrollTo(0, 0); showRoute(); });

// ── Overview ──────────────────────────────────────────────────
async function loadDashboard() {
  const started = visit;
  const ov = await scopedApi("/api/overview");
  if (started !== visit) return;
  byId("dashboard-loading").hidden = true;
  byId("empty-state").hidden = ov.has_data;
  byId("dashboard-content").hidden = !ov.has_data;
  if (!ov.has_data) return renderWelcomeScene();

  renderVerdict(ov);
  renderFindings(ov);
  await Promise.all([
    renderOverviewScene(ov),
    loadSales(new Set(ov.tables), started),
    loadAlerts().then(alerts => {
      if (started === visit) byId("dashboard-alerts").innerHTML = alerts.length ? alertTable(alerts.slice(0, 4)) : allClear("alerts.none");
    }),
  ]);
}

function renderVerdict(ov) {
  const received = ov.layer_counts.bronze.rows, ready = ov.layer_counts.silver.rows - ov.suspicious;
  const pct = received ? Math.floor((ready / received) * 1000) / 10 : 100; // never rounds up to 100
  const ago = ov.loaded_at ? timeAgo(ov.loaded_at) : "";
  byId("verdict-title").textContent = ov.needs_reprocess ? t("verdict.old") : pct === 100 ? t("verdict.all") : t("verdict.pct", { n: full(pct, 1) });
  byId("verdict-note").textContent = ov.needs_reprocess ? t("verdict.oldNote") : ago && t(ov.freshness_score < 50 ? "verdict.stale" : "verdict.age", { ago });
  byId("btn-rerun").classList.toggle("button--primary", ov.needs_reprocess);

  byId("score").hidden = ov.quality_score == null || ov.needs_reprocess;
  byId("kpi-quality").textContent = score(ov.quality_score);
  byId("kpi-quality-note").innerHTML = scoreState(ov.quality_score);

  const unknown = t("none");
  byId("kpi-rows").textContent = full(received);
  byId("kpi-duplicates").textContent = full(ov.duplicates);
  byId("kpi-suspicious").textContent = ov.needs_reprocess ? unknown : full(ov.suspicious);
  byId("kpi-ready").textContent = ov.needs_reprocess ? unknown : full(ready);
}

function renderFindings(ov) {
  byId("found-section").hidden = ov.needs_reprocess;
  byId("found-issues").innerHTML = ov.issues.length
    ? table([
      { title: t("found.problem"), cell: i => issueParts(i.issue).text },
      { title: t("found.column"), cell: i => `<code>${escapeHtml(issueParts(i.issue).column)}</code>` },
      { title: t("found.table"), cell: i => tableLink(i.table) },
      { title: t("found.rows"), num: true, cell: i => full(i.rows) },
    ], ov.issues) + `<p class="note">${t("found.note")}</p>`
    : allClear("found.none");
  byId("empty-columns").innerHTML = ov.empty_columns.length
    ? `<p class="note">${t("emptyCols.note")}</p>` + bars(ov.empty_columns.map(c => ({
      label: `<code>${escapeHtml(c.column)}</code> ${currentSourceId ? "" : `<span class="note">${escapeHtml(plainName(c.table))}</span>`}`,
      value: c.pct, text: `${full(c.pct, 2)}%`,
    })), 100)
    : allClear("emptyCols.none");
}

/** "negative unit_price" → {text: "Negative value", column: "unit_price"} */
function issueParts(issue) {
  const space = issue.indexOf(" ");
  return { text: t(`issue.${issue.slice(0, space)}`), column: issue.slice(space + 1) };
}
function describeIssue(issue) {
  const { text, column } = issueParts(issue);
  return t("issue.in", { issue: text, col: column });
}

/** Every dataset added up as one path */
/** No data yet: the same drawing shows what will happen to a file. It has no numbers to show. */
function renderWelcomeScene() {
  const step = { rows: 25, duplicates: 2, suspicious: 2 };
  const nodes = ["source", "bronze", "silver", "gold"].map(layer => ({ id: layer, layer, ...step }));
  return show3d(byId("welcome-stage"), { nodes, links: linkSteps(nodes) }, { overview: true, example: true, onSelect: () => {} });
}
function linkSteps(nodes) { return nodes.slice(1).map((node, i) => ({ source: nodes[i].id, target: node.id })); }

function renderOverviewScene(ov) {
  const { bronze, silver, gold } = ov.layer_counts;
  const nodes = [
    { id: "source", layer: "source", rows: bronze.rows, duplicates: ov.duplicates, suspicious: ov.suspicious },
    { id: "bronze", layer: "bronze", rows: bronze.rows, duplicates: ov.duplicates, suspicious: ov.suspicious },
    { id: "silver", layer: "silver", rows: silver.rows, duplicates: ov.duplicates, suspicious: ov.suspicious },
    ...(gold.tables ? [{ id: "gold", layer: "gold", rows: gold.rows }] : []),
  ];
  return show3d(byId("overview-stage"), { nodes, links: linkSteps(nodes) }, { overview: true, onSelect: node => node && navigate(node.layer === "source" ? "lineage" : node.layer) });
}

// ── Sales (Gold tables of the e-commerce dataset) ─────────────
async function loadSales(tables, started) {
  const parts = [
    ["gold_sales_summary", "sales-kpis", renderSalesKpis],
    ["gold_daily_revenue", "card-revenue", renderRevenue],
    ["gold_product_performance", "card-products", renderProducts],
    ["gold_customer_segments", "card-segments", renderSegments],
    ["gold_payment_analysis", "card-payments", renderPayments],
  ];
  const loaded = await Promise.all(parts.map(([name]) => (tables.has(name) ? goldRows(name) : null)));
  if (started !== visit) return;
  byId("sales-section").hidden = !loaded.some(Boolean);
  parts.forEach(([, id, render], i) => {
    byId(id).hidden = !loaded[i];
    if (loaded[i]) render(loaded[i]);
  });
}

/** Rows of a Gold table as objects, or null when it cannot be read */
async function goldRows(name) {
  const d = await api(`/api/explore/${name}?limit=90`);
  return d.error || !d.rows.length ? null : d.rows.map(r => Object.fromEntries(d.columns.map((c, i) => [c, r[i]])));
}

function sumBy(rows, key, value) {
  const totals = {};
  rows.forEach(r => { totals[r[key]] = (totals[r[key]] || 0) + Number(r[value] || 0); });
  return Object.entries(totals).sort((a, b) => b[1] - a[1]);
}

function renderSalesKpis([s]) {
  byId("kpi-revenue").textContent = money(s.revenue, 0);
  byId("kpi-aov").textContent = money(s.avg_order_value);
  byId("kpi-orders").textContent = full(s.total_orders);
  byId("kpi-customers").textContent = full(s.unique_customers);
}

function renderRevenue(rows) {
  const days = rows.slice().reverse();
  const labels = days.map(r => r.date), values = days.map(r => Number(r.revenue));
  if (revenueChart) {
    revenueChart.data.labels = labels;
    revenueChart.data.datasets[0].data = values;
    revenueChart.update("none");
    return;
  }
  const accent = cssColor("--color-accent"), rule = cssColor("--color-rule");
  const day = value => new Date(`${value}T00:00`).toLocaleDateString(locale(), { day: "numeric", month: "short" });
  Chart.defaults.font = { family: getComputedStyle(document.body).fontFamily, size: 13 };
  Chart.defaults.color = cssColor("--color-muted");
  revenueChart = new Chart(byId("chart-revenue"), {
    type: "line",
    data: { labels, datasets: [{ data: values, borderColor: accent, borderWidth: 2, pointRadius: 0, pointHoverRadius: 5, pointHoverBackgroundColor: accent }] },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false,
      interaction: { mode: "index", intersect: false },
      plugins: {
        legend: { display: false },
        tooltip: { displayColors: false, backgroundColor: cssColor("--color-graphite"), padding: 12, callbacks: { title: ([item]) => day(item.label), label: item => money(item.raw) } },
      },
      scales: {
        x: { grid: { display: false }, border: { color: rule }, ticks: { maxTicksLimit: 6, maxRotation: 0, callback(value) { return day(this.getLabelForValue(value)); } } },
        y: { beginAtZero: true, grid: { color: rule }, border: { display: false }, ticks: { maxTicksLimit: 5, callback: compact } },
      },
    },
  });
}

function renderBars(id, totals, format) {
  byId(id).innerHTML = bars(totals.map(([label, value]) => ({ label: escapeHtml(label), value, text: format(value) })));
}
function renderProducts(rows) { renderBars("chart-products", sumBy(rows, "category", "revenue"), v => money(v, 0)); }
function renderSegments(rows) { renderBars("chart-segments", sumBy(rows, "segmento", "customer_count"), full); }
function renderPayments(rows) { renderBars("chart-payments", sumBy(rows.filter(r => r.status === "approved"), "method", "total_amount"), v => money(v, 0)); }

// ── Tables by layer ───────────────────────────────────────────
async function loadLayerPage(layer) {
  const started = visit;
  const [layers, runs] = await Promise.all([scopedApi("/api/layers"), layer === "silver" ? scopedApi("/api/runs") : []]);
  if (started !== visit) return;
  const tables = layers[layer] || [];
  byId(`${layer}-tables`).innerHTML = tables.length
    ? table([
      { title: t("col.name"), cell: row => tableLink(row.name, row.display_name) },
      { title: t("col.rows"), num: true, cell: row => full(row.rows) },
      { title: t("col.columns"), num: true, cell: row => full(row.columns) },
      { title: t("col.score"), num: true, cell: row => (row.quality_score ? score(row.quality_score) : t("none")) },
      { title: "CSV", num: true, cell: row => `<a class="icon-button" href="/api/export/${encodeURIComponent(row.name)}" aria-label="${t("col.download")}: ${escapeHtml(row.display_name)}" title="${t("col.download")}">${icon("download")}</a>` },
    ], tables)
    : emptyNote(layer === "gold" && (layers.silver || []).length ? "layer.emptyGold" : "layer.empty");
  if (layer !== "silver") return;

  // Runs come newest first: keep the last cleaning of each table
  const latest = new Map();
  runs.filter(r => r.layer_to === "silver" && r.status === "success").forEach(r => { if (!latest.has(r.target)) latest.set(r.target, r.transforms || []); });
  const cleaned = [...latest].filter(([, transforms]) => transforms.length);
  byId("silver-transforms-card").hidden = !cleaned.length;
  byId("silver-transforms").innerHTML = cleaned.map(([target, transforms]) =>
    `<div><dt>${escapeHtml(plainName(target))}</dt>${transforms.map(line => `<dd>${escapeHtml(describeTransform(line))}</dd>`).join("")}</div>`).join("");
}

/** The engine logs its steps in English; unknown ones are shown as they are */
function describeTransform(line) {
  const rules = [
    [/^detected numbers\/dates in (.+)$/, m => t("tr.detected", { cols: m[1] })],
    [/^removed (\d+) duplicate rows$/, m => t("tr.removed", { n: full(m[1]) })],
    [/^lowercased (.+)$/, m => t("tr.lowercased", { cols: m[1] })],
    [/^flagged (\d+) suspicious rows/, m => t("tr.flagged", { n: full(m[1]) })],
  ];
  for (const [pattern, say] of rules) {
    const match = line.match(pattern);
    if (match) return say(match);
  }
  return line;
}

// ── History ───────────────────────────────────────────────────
async function loadRuns() {
  const started = visit;
  const runs = await scopedApi("/api/runs");
  if (started !== visit) return;
  const status = { success: ["good", "check"], failed: ["bad", "alert"], running: ["fair", "refresh"] };
  byId("runs-table").innerHTML = runs.length ? table([
    { title: t("runs.step"), cell: r => `<strong>${t(`runs.${r.layer_to}`)}</strong> ${nameHtml(plainName(r.target))}` },
    { title: t("runs.when"), cell: r => `<span class="nowrap">${dateTime(r.started_at)}</span>` },
    { title: t("runs.duration"), num: true, cell: r => (r.duration_sec == null ? "" : `${r.duration_sec < 0.1 ? "&lt; " : ""}${full(Math.max(0.1, r.duration_sec), 1)} s`) },
    { title: t("runs.in"), num: true, cell: r => (r.layer_to === "gold" ? "" : full(r.rows_in)) },
    { title: t("runs.out"), num: true, cell: r => full(r.rows_out) },
    { title: t("runs.dropped"), num: true, cell: r => full(r.rows_dropped) },
    { title: t("runs.status"), cell: r => {
      const [level, name] = status[r.status] || status.failed;
      return `<span class="state state--${level}">${icon(name)}${t(`runs.${status[r.status] ? r.status : "failed"}`)}</span>${r.error ? `<span class="note">${escapeHtml(r.error)}</span>` : ""}`;
    } },
  ], runs) : emptyNote("runs.empty");
}

// ── Quality ───────────────────────────────────────────────────
function scoreCell(value) {
  return value < LOW_SCORE ? `<strong class="low">${score(value)}</strong>` : score(value);
}
async function loadQualityPage() {
  const started = visit;
  const { by_table: tables } = await scopedApi("/api/quality");
  if (started !== visit) return;
  byId("quality-dashboard").innerHTML = ["silver", "bronze", "gold"].map(layer => {
    const rows = tables.filter(row => row.layer === layer);
    return rows.length ? `<section><h2>${t(`tables.${layer}`)}</h2>${table([
      { title: t("col.name"), cell: row => tableLink(row.table) },
      { title: t("q.overall"), num: true, cell: row => scoreCell(row.overall) },
      ...DIMENSIONS.map(dim => ({ title: t(`q.${dim}`), num: true, cell: row => scoreCell(row[dim]) })),
    ], rows)}</section>` : "";
  }).join("") || emptyNote("quality.empty");
}

// ── Alerts ────────────────────────────────────────────────────
/** Repeated alerts (same table, same message) count as one */
async function loadAlerts() {
  const started = visit;
  const grouped = new Map();
  for (const alert of await scopedApi("/api/alerts")) {
    const same = grouped.get(alert.message);
    if (same) same.ids.push(alert.id); else grouped.set(alert.message, { ...alert, ids: [alert.id] });
  }
  if (started === visit) byId("badge-alerts").textContent = grouped.size || "";
  return [...grouped.values()];
}

function describeAlert({ category, details, message }) {
  const d = details || {};
  if (category === "volume" && "previous" in d) return t("al.volume", { a: full(d.previous), b: full(d.current) });
  if (category === "pipeline_failure") return t("al.failed", { msg: d.error || message });
  if (category === "schema_drift") {
    const part = (key, cols) => (cols?.length ? ` ${t(key, { cols: cols.map(c => (typeof c === "string" ? c : c.column ?? c.name ?? "")).join(", ") })}` : "");
    return t("al.schema") + part("al.added", d.added) + part("al.removed", d.removed) + part("al.retyped", d.type_changed);
  }
  if (category === "quality") {
    if ("overall" in d) return t("al.score", { n: score(d.overall) });
    const dim = DIMENSIONS.find(name => name in d);
    if (dim) return t("al.dim", { dim: t(`q.${dim}`), n: full(d[dim], 1) });
    const issues = Object.entries(d).filter(([key]) => /^(negative|extreme|invalid) /.test(key));
    if (issues.length) return issues.map(([key, n]) => `${describeIssue(key)} (${full(n)})`).join(", ");
  }
  return message;
}

function alertTable(alerts, resolvable = false) {
  return table([
    { title: t("runs.status"), cell: a => `<span class="state state--${a.severity === "error" ? "bad" : "fair"}">${icon("alert")}${t(a.severity === "error" ? "sev.error" : "sev.warning")}</span>` },
    { title: t("found.problem"), cell: a => escapeHtml(describeAlert(a)) },
    { title: t("found.table"), cell: a => tableLink(a.table_name) },
    { title: t("runs.when"), cell: a => `<span class="nowrap">${a.time ? timeAgo(a.time) : ""}</span>` },
    ...(resolvable ? [{ title: t("alerts.resolve"), quiet: true, num: true, cell: a => `<button type="button" class="button button--small" onclick="resolveAlert(this, [${a.ids}])">${t("alerts.resolve")}</button>` }] : []),
  ], alerts);
}

async function loadAlertsPage() {
  const started = visit;
  const alerts = await loadAlerts();
  if (started === visit) byId("alerts-full-list").innerHTML = alerts.length ? alertTable(alerts, true) : allClear("alerts.none");
}

async function resolveAlert(button, ids) {
  button.disabled = true;
  try {
    await Promise.all(ids.map(id => api(`/api/alerts/${id}/resolve`, { method: "POST" })));
    await loadAlertsPage();
  } catch (e) {
    console.error(e);
    button.disabled = false;
    showToast(t("error.server"), "error");
  }
}

// ── 3D path ───────────────────────────────────────────────────
function close3d() {
  view3d?.dispose();
  view3d = null;
  view3dKey = "";
}

/** Draws the scene, unless the same data is already on screen. The numbers stay readable in text if 3D fails. */
const phoneScreen = window.matchMedia("(max-width: 40rem)"); // same width as in style.css
phoneScreen.addEventListener("change", () => { if (view3dKey) showRoute(); });

async function show3d(container, data, options) {
  const key = JSON.stringify([container.id, data]);
  if (key === view3dKey) return;
  const started = visit;
  close3d();
  view3dKey = key;
  container.replaceChildren();
  try {
    const { createLineageView } = await import("/static/js/lineage3d.js");
    if (started !== visit || key !== view3dKey) return;
    view3d = createLineageView(container, data, { t, format: full, color: cssColor, icon, phone: phoneScreen.matches, ...options });
  } catch (e) {
    if (started !== visit) return;
    console.warn("3D path unavailable:", e);
    if (options.example) container.parentElement.hidden = true;
    else container.innerHTML = `<p class="stage__message">${t("lin.no3d")}</p>`;
  }
}

async function loadLineagePage() {
  const started = visit;
  const data = await scopedApi("/api/lineage");
  if (started !== visit) return;
  const hasData = data.nodes.length > 0;
  byId("lineage-legend").hidden = byId("lineage-info").hidden = !hasData;
  byId("lineage-summary").innerHTML = hasData ? table([
    { title: t("found.table"), cell: n => tableLink(n.id, n.name) },
    { title: t("path.received"), num: true, cell: n => full(n.rows + n.duplicates) },
    { title: t("lin.duplicate"), num: true, cell: n => full(n.duplicates) },
    { title: t("lin.suspicious"), num: true, cell: n => full(n.suspicious) },
    { title: t("path.ready"), num: true, cell: n => `<strong>${full(n.rows - n.suspicious)}</strong>` },
  ], data.nodes.filter(n => n.layer === "silver")) : "";
  if (!hasData) { byId("lineage-graph").innerHTML = `<p class="stage__message">${t("lineage.empty")}</p>`; return; }

  // The file and its copy carry the same problems that the cleaning step finds later
  const nodes = new Map(data.nodes.map(n => [n.id, n]));
  for (const layer of ["silver", "bronze"]) {
    data.links.filter(l => nodes.get(l.target).layer === layer).forEach(l => {
      const { duplicates, suspicious } = nodes.get(l.target);
      Object.assign(nodes.get(l.source), { duplicates, suspicious });
    });
  }
  describeStep(null);
  await show3d(byId("lineage-graph"), data, { onSelect: describeStep });
}

function describeStep(node) {
  if (!node) { byId("lineage-info").textContent = t("lin.hint"); return; }
  const about = `lin.about${node.layer[0].toUpperCase()}${node.layer.slice(1)}`;
  const grade = node.quality == null ? "" : ` ${t("lin.quality", { n: score(node.quality) })}`;
  byId("lineage-info").innerHTML = `<p><strong>${escapeHtml(node.name)}</strong> ${t(about, { n: full(node.rows), d: full(node.duplicates), s: full(node.suspicious) })}${grade}</p>
    ${node.layer === "source" ? "" : tableLink(node.id, t("lin.open"))}`;
}

// ── Table detail ──────────────────────────────────────────────
async function openTableDetail(name) {
  let data;
  try { data = await api(`/api/table/${encodeURIComponent(name)}/detail`); } catch (e) { console.error(e); showToast(t("error.server"), "error"); return; }
  if (data.error) { showToast(t("error.generic", { msg: data.error }), "error"); return; }
  byId("modal-title").textContent = data.display_name;
  byId("modal-size").textContent = `${t(`lin.${data.layer}`)}, ${t("modal.size", { rows: full(data.rows), cols: full(data.columns) })}`;

  const { columns = [], rows = [] } = data.sample || {};
  const issuesAt = columns.indexOf("_issues");
  const cell = (value, i) => {
    if (i === issuesAt) return value ? `<strong class="low">${escapeHtml(value.split("; ").map(describeIssue).join(", "))}</strong>` : "";
    return value == null || value === "" ? `<span class="blank">${t("modal.blank")}</span>` : escapeHtml(tidyDate(value));
  };
  byId("modal-data").innerHTML = rows.length ? rawTable(columns.map(c => (c === "_issues" ? t("modal.issue") : c)), rows.slice(0, 30), cell) : emptyNote("none");

  const typeName = type => (Object.hasOwn(TEXT, `type.${type}`) ? t(`type.${type}`) : escapeHtml(type));
  // For text columns the profile measures how long the values are
  const range = p => {
    if (p.min == null) return "";
    const isNumber = p.type === "integer" || p.type === "float" || p.type === "string";
    const [a, b] = [p.min, p.max].map(v => (isNumber && !isNaN(v) ? full(v, 2) : tidyDate(v)));
    if (p.type !== "string") return escapeHtml(t("modal.rangeTo", { a, b }));
    return escapeHtml(a === b ? t("modal.lengthOne", { a }) : t("modal.length", { a, b }));
  };
  byId("modal-columns").innerHTML = data.profiles?.length ? table([
    { title: t("found.column"), cell: p => `<code>${escapeHtml(p.column)}</code>` },
    { title: t("modal.type"), cell: p => typeName(p.type) },
    { title: t("modal.nulls"), num: true, cell: p => `${full(p.nulls, 1)}%` },
    { title: t("modal.uniques"), num: true, cell: p => `${full(p.uniques, 1)}%` },
    { title: t("modal.range"), cell: range },
  ], data.profiles) : emptyNote("none");

  byId("modal-quality").innerHTML = data.quality
    ? `<p class="dialog__score"><span class="score__number">${score(data.quality.overall)}</span> ${t("score.of")} ${scoreState(data.quality.overall)}</p>`
      + bars(DIMENSIONS.map(dim => ({ label: t(`q.${dim}`), value: data.quality[dim], text: full(data.quality[dim], 1) })), 100)
    : emptyNote("none");

  switchModalTab("data");
  byId("modal").showModal();
}

function switchModalTab(name) {
  document.querySelectorAll("#modal [role=tab]").forEach(tab => {
    tab.setAttribute("aria-selected", tab.dataset.tab === name);
    tab.tabIndex = tab.dataset.tab === name ? 0 : -1;
    byId(`modal-${tab.dataset.tab}`).hidden = tab.dataset.tab !== name;
  });
}
document.querySelector("#modal [role=tablist]").addEventListener("keydown", e => {
  const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
  if (!step) return;
  const tabs = [...e.currentTarget.children];
  const next = tabs[(tabs.indexOf(document.activeElement) + step + tabs.length) % tabs.length];
  switchModalTab(next.dataset.tab);
  next.focus();
});

// ── Actions ───────────────────────────────────────────────────
async function handleUpload() {
  const input = byId("file-input"), file = input.files[0];
  if (!file) return;
  const form = new FormData();
  form.append("file", file);
  input.value = ""; // lets the same file be sent again
  const result = await withBusy(t("busy.upload", { name: file.name }), () => api("/api/upload", { method: "POST", body: form }));
  if (!result) return;
  showToast(t("upload.done", { n: full(result.rows) }), "success");
  await loadSources();
  navigate("dashboard", result.source_ids.length === 1 ? result.source_ids[0] : null);
}

async function loadDemo() {
  if (!await withBusy(t("busy.demo"), () => api("/api/demo/load", { method: "POST" }))) return;
  await loadSources();
  navigate("dashboard", null);
}

async function rerunPipeline() {
  const result = await withBusy(t("busy.rerun"), () => api("/api/pipeline/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }));
  if (result) showToast(t("rerun.done"), "success");
  navigate("dashboard");
}

async function runSQL() {
  const query = byId("sql-input").value.trim(), output = byId("sql-result");
  if (!query) { byId("sql-input").focus(); return; }
  output.innerHTML = `<p class="note">${t("sql.running")}</p>`;
  try {
    const d = await api("/api/sql", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ query }) });
    if (d.error) { output.innerHTML = `<p class="state state--bad">${icon("alert")}${escapeHtml(d.error)}</p>`; return; }
    const shown = d.rows.slice(0, 100);
    const cut = d.truncated || d.rows.length > shown.length;
    output.innerHTML = `<p class="note">${t(cut ? "sql.first" : "sql.rows", { n: full(shown.length) })}</p>${rawTable(d.columns, shown)}`;
  } catch (e) {
    console.error(e);
    output.innerHTML = `<p class="state state--bad">${icon("alert")}${t("error.server")}</p>`;
  }
}

const dropzone = byId("upload-zone");
const highlight = on => dropzone.classList.toggle("dropzone--over", on);
dropzone.addEventListener("dragover", e => { e.preventDefault(); highlight(true); });
dropzone.addEventListener("dragleave", () => highlight(false));
dropzone.addEventListener("drop", e => {
  e.preventDefault();
  highlight(false);
  const file = e.dataTransfer.files[0];
  if (!file) return;
  if (!/\.(csv|xlsx)$/i.test(file.name)) { showToast(t("upload.badType"), "error"); return; }
  const transfer = new DataTransfer();
  transfer.items.add(file);
  byId("file-input").files = transfer.files;
  handleUpload();
});

// ── Start ─────────────────────────────────────────────────────
applyTranslations();
loadSources().then(showRoute).catch(e => { console.error(e); showToast(t("error.server"), "error"); });
setInterval(() => {
  if (currentPage() === "dashboard" && !document.hidden) loadDashboard().catch(e => console.warn("Refresh failed:", e));
}, REFRESH_MS);
