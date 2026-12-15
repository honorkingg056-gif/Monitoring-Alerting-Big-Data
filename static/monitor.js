const esc = (value) => String(value ?? "—").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
const fmt = (value) => value == null ? "—" : new Intl.NumberFormat("id-ID").format(value);
const delta = (value) => value == null ? "—" : fmt(value);
const statusClass = (status) => status === "Sesuai" ? "good" : status === "Selisih" ? "bad" : "warn";
let monitorData = null;

const pageInfo = {
  dashboard: { title: "Data Observability", crumb: "Dashboard", description: "A live view of table quality across CTL, ANR, and BASE (Hive)." },
  tables: { title: "Table Monitoring", crumb: "Table Monitoring", description: "Review file and record totals with the four comparison deltas." },
  alerts: { title: "Alert Center", crumb: "Alert Center", description: "Review active and resolved incidents across monitored tables." },
};

function trackActivity(action, table = null) {
  fetch("/api/monitor/activity", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, ...(table ? { table } : {}) }),
  }).catch(() => {});
}

function setPage(page, log = true) {
  if (!pageInfo[page]) return;
  document.querySelectorAll("[data-view]").forEach((view) => view.classList.toggle("active", view.dataset.view === page));
  document.querySelectorAll("[data-page]").forEach((button) => button.classList.toggle("active", button.dataset.page === page));
  document.querySelector("#page-title").textContent = pageInfo[page].title;
  document.querySelector("#page-description").textContent = pageInfo[page].description;
  document.querySelector("#breadcrumb-title").textContent = pageInfo[page].crumb;
  if (log) trackActivity(({ dashboard: "overview_opened", tables: "tables_opened", alerts: "alerts_opened" })[page]);
}

function alertMarkup(item, compact = false) {
  const tone = item.severity === "Kritis" ? "bad" : "warn";
  const status = `<span class="status ${statusClass(item.status)}">${esc(item.status)}</span>`;
  return `<article class="alert-item ${compact ? "compact" : ""}"><div class="alert-top"><span class="alert-id">${esc(item.id)} · ${esc(item.table)}</span><span class="status ${tone}">${esc(item.severity)}</span></div><h3>${esc(item.issue)}</h3><p>${esc(item.detail)}</p><div class="alert-meta"><small>${esc(item.detected)} · ${fmt(item.events)} events</small>${status}</div></article>`;
}

function renderMonitorData(data) {
  monitorData = data;
  const metrics = data.metrics || {};
  const cards = [
    ["Monitored tables", fmt(metrics.totalTables), `${fmt(metrics.comparedTables)} compared`, ""],
    ["Matching tables", fmt(metrics.matchingTables), "All four deltas equal zero", "good"],
    ["Tables with variance", fmt(metrics.issueTables), "Require operational review", metrics.issueTables ? "warn" : "good"],
    ["Active alerts", fmt(metrics.activeAlerts), `${fmt(metrics.criticalAlerts)} critical`, metrics.criticalAlerts ? "bad" : ""],
  ];
  document.querySelector("#metrics").innerHTML = cards.map(([label, value, foot, tone]) => `<article class="metric-card ${tone}"><div class="metric-label">${label}</div><div class="metric-value">${value}</div><div class="metric-foot">${foot}</div></article>`).join("");

  const tables = data.tables || [];
  document.querySelector("#table-count").textContent = `${tables.length} tables`;
  document.querySelector("#tables-body").innerHTML = tables.map((table) => {
    const deltas = [table.delta_ctl_anr_files, table.delta_ctl_anr_records, table.delta_anr_base_files, table.delta_anr_base_records];
    const cells = deltas.map((value) => `<td class="${value == null ? "" : value === 0 ? "delta-zero" : "delta-nonzero"}">${delta(value)}</td>`).join("");
    return `<tr data-monitor-table="${esc(table.name)}"><td><span class="table-name">${esc(table.name)}</span><span class="table-domain">${esc(table.domain)}</span></td><td><span class="status ${statusClass(table.status)}">${esc(table.status)}</span></td><td>${fmt(table.ctl_files)} / ${fmt(table.ctl_records)}</td><td>${fmt(table.anr_files)} / ${fmt(table.anr_records)}</td><td>${fmt(table.base_files)} / ${fmt(table.base_records)}</td>${cells}</tr>`;
  }).join("") || `<tr><td colspan="9">No monitored tables found.</td></tr>`;

  const attentionTables = tables.filter((table) => table.status !== "Sesuai");
  document.querySelector("#attention-tables").innerHTML = attentionTables.slice(0, 6).map((table) => `<article class="attention-row"><div><strong>${esc(table.name)}</strong><small>${esc(table.domain)}</small></div><span class="status ${statusClass(table.status)}">${esc(table.status)}</span><span class="attention-delta">CTL−ANR ${delta(table.delta_ctl_anr_records)} · ANR−BASE ${delta(table.delta_anr_base_records)}</span></article>`).join("") || `<p class="empty-summary">All monitored tables match across the available stages.</p>`;

  const incidents = data.incidents || [];
  const active = incidents.filter((item) => !["Selesai", "Ditunda"].includes(item.status));
  document.querySelector("#alert-count").textContent = `${active.length} active · ${incidents.length} total`;
  document.querySelector("#dashboard-alerts").innerHTML = active.slice(0, 3).map((item) => alertMarkup(item, true)).join("") || `<p class="empty-summary">No active alerts.</p>`;
  document.querySelector("#alerts-list").innerHTML = incidents.map((item) => alertMarkup(item)).join("") || `<p class="empty-summary">No alerts have been recorded.</p>`;
}

async function loadMonitor() {
  const message = document.querySelector("#monitor-message");
  message.classList.add("hidden");
  try {
    const [meResponse, dataResponse] = await Promise.all([
      fetch("/api/auth/me", { cache: "no-store" }),
      fetch("/api/monitor/data", { cache: "no-store" }),
    ]);
    if (meResponse.status === 401 || dataResponse.status === 401) { location.replace("/login"); return; }
    if (dataResponse.status === 403) { location.replace("/admin"); return; }
    const me = await meResponse.json();
    const data = await dataResponse.json();
    if (!meResponse.ok) throw new Error(me.message || "Unable to load the account profile.");
    if (!dataResponse.ok) throw new Error(data.message || "Unable to load monitoring data.");
    document.querySelector("#monitor-username").textContent = me.user.username;
    document.querySelector("#monitor-avatar").textContent = me.user.username.slice(0, 2).toUpperCase();
    document.querySelector("#updated-at").textContent = `Updated ${data.updated || "—"}`;
    document.querySelector("#data-mode").textContent = data.mode || "PostgreSQL";
    renderMonitorData(data);
  } catch (error) {
    message.textContent = `${error.message} Check that the Python server and PostgreSQL are running.`;
    message.classList.remove("hidden");
  }
}

document.querySelectorAll("[data-page]").forEach((button) => button.addEventListener("click", () => setPage(button.dataset.page)));
document.querySelector("#refresh-button").addEventListener("click", () => {
  trackActivity("manual_refresh");
  loadMonitor();
});
document.querySelector("#tables-body").addEventListener("click", (event) => {
  const row = event.target.closest("[data-monitor-table]");
  if (!row) return;
  document.querySelectorAll("#tables-body tr").forEach((item) => item.classList.toggle("selected", item === row));
  trackActivity("table_selected", row.dataset.monitorTable);
});
document.querySelector("#logout-button").addEventListener("click", async () => {
  try { await fetch("/api/auth/logout", { method: "POST" }); }
  finally { location.replace("/login"); }
});
loadMonitor();
setInterval(loadMonitor, 60000);
