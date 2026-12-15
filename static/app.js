const pageLabels = {
  ringkasan: "Dashboard",
  monitoring: "Table Monitoring",
  rekonsiliasi: "Reconciliation",
  alerts: "Alert Center",
  pipeline: "Pipeline & Sources",
  aturan: "Rules & Notifications",
  accounts: "Monitoring Accounts",
};

let data = null;
let currentPage = "ringkasan";
let selectedTable = "tabel_01";
let activeWorkspace = "all";
let toastTimer;
let accountsData = { users: [], activities: [], loading: false, error: "" };
let telegramStatus = { loaded: false, configured: false, postgres_active: false, poll_interval_seconds: 60 };

const $ = (selector, root = document) => root.querySelector(selector);
const escapeHtml = (value) => String(value ?? "—").replace(/[&<>"']/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[char]));
const numberId = (value) => value == null ? "—" : new Intl.NumberFormat("id-ID").format(value);
const hasNonZeroDelta = (...values) => values.some((value) => value != null && value !== 0);
function workspaceTables() {
  if (!data) return [];
  if (activeWorkspace === "server") return data.tables.filter((table) => table.server.status !== "Sesuai");
  if (activeWorkspace === "ctl-anr") return data.tables.filter((table) => hasNonZeroDelta(table.delta_ctl_anr_files, table.delta_ctl_anr_records));
  if (activeWorkspace === "anr-base") return data.tables.filter((table) => hasNonZeroDelta(table.delta_anr_base_files, table.delta_anr_base_records));
  if (activeWorkspace === "pending-base") return data.tables.filter((table) => table.status === "Menunggu BASE");
  return data.tables;
}

function workspaceOptionsMarkup() {
  const all = data.tables;
  const options = [
    ["all", "All tables", all],
    ["server", "Server issues", all.filter((table) => table.server.status !== "Sesuai")],
    ["ctl-anr", "CTL-ANR variance", all.filter((table) => hasNonZeroDelta(table.delta_ctl_anr_files, table.delta_ctl_anr_records))],
    ["anr-base", "ANR-BASE variance", all.filter((table) => hasNonZeroDelta(table.delta_anr_base_files, table.delta_anr_base_records))],
    ["pending-base", "Waiting for BASE", all.filter((table) => table.status === "Menunggu BASE")],
  ];
  return options.map(([value, label, tables]) => `<option value="${value}">${label} · ${tables.length}</option>`).join("");
}

function workspaceIncidents() {
  const names = new Set(workspaceTables().map((table) => table.name));
  return data.incidents.filter((incident) => names.has(incident.table));
}

function workspaceChecks() {
  const names = new Set(workspaceTables().map((table) => table.name));
  return data.checks.filter((check) => names.has(check.table));
}

function workspaceMetrics() {
  const tables = workspaceTables();
  const incidents = workspaceIncidents();
  const completed = tables.filter((table) => ["Sesuai", "Selisih"].includes(table.status));
  const active = incidents.filter((incident) => !["Selesai", "Ditunda"].includes(incident.status));
  return {
    totalTables: tables.length,
    comparedTables: completed.length,
    matchingTables: tables.filter((table) => table.status === "Sesuai").length,
    issueTables: tables.filter((table) => table.status === "Selisih").length,
    activeAlerts: active.length,
    criticalAlerts: active.filter((incident) => incident.severity === "Kritis").length,
    serverIssueTables: tables.filter((table) => table.server.status !== "Sesuai").length,
    missingServerFiles: tables.reduce((sum, table) => sum + table.server.missing_files, 0),
    duplicateServerFiles: tables.reduce((sum, table) => sum + table.server.duplicate_files, 0),
    sizeIssueTables: tables.filter((table) => table.server.issues.includes("Ukuran file berbeda")).length,
    periodIssueTables: tables.filter((table) => table.server.issues.includes("Periode data berbeda")).length,
    lateFeeds: tables.filter((table) => table.server.issues.includes("File terlambat")).length,
    baseDuplicateRecords: tables.reduce((sum, table) => sum + table.base_quality.duplicate_records, 0),
    ctlFiles: tables.reduce((sum, table) => sum + table.ctl_files, 0),
    ctlRecords: tables.reduce((sum, table) => sum + table.ctl_records, 0),
  };
}

const activeIncidents = () => workspaceIncidents().filter((item) => !["Selesai", "Ditunda"].includes(item.status));
const selected = () => workspaceTables().find((item) => item.name === selectedTable) || workspaceTables()[0] || data?.tables?.[0];

function badge(status) {
  const kind = status === "Sesuai" || status === "Selesai" ? "success" : status === "Selisih" || status === "Anomali" || status === "Baru" ? "danger" : status === "Dalam penanganan" || status === "Peringatan" ? "warning" : status === "Diakui" ? "info" : "neutral";
  return `<span class="badge ${kind}">${escapeHtml(status)}</span>`;
}

function severityBadge(severity) {
  return `<span class="badge ${severity === "Kritis" ? "critical" : "warning"}">${escapeHtml(severity)}</span>`;
}

function countPair(files, records) {
  if (files == null && records == null) return "Belum tersedia";
  return `${numberId(files)} file · ${numberId(records)} record`;
}

function deltaText(value, pendingText = "Menunggu BASE") {
  if (value == null) return pendingText;
  if (value === 0) return "0";
  return `${value > 0 ? "+" : "−"}${numberId(Math.abs(value))}`;
}

function deltaCell(value, pendingText = "Menunggu BASE") {
  const kind = value == null ? "pending" : value === 0 ? "zero" : "nonzero";
  return `<span class="delta-value ${kind}">${deltaText(value, pendingText)}</span>`;
}

function heading(title, description, actions = "") {
  return `<div class="page-heading"><div><h1>${title}</h1><p>${description}</p></div><div class="heading-actions">${actions}</div></div>`;
}

function metric(label, value, note, color = "") {
  return `<article class="metric-card ${color}"><div class="metric-label">${label}</div><div class="metric-value">${value}</div><div class="metric-note">${note}</div></article>`;
}

function refreshButton(label = "Periksa ulang") {
  return `<button class="button primary" data-action="check"><span>⟳</span>${label}</button>`;
}

function pipelineMarkup(table = selected()) {
  const baseReady = table.base_files != null && table.base_records != null;
  const anrReady = table.anr_files != null && table.anr_records != null;
  const server = table.server;
  const stages = [
    ["Server", "File · ukuran · waktu · periode", `${server.found_files}/${server.expected_files} file · ${server.actual_size_mb}/${server.expected_size_mb} MB`, server.status !== "Sesuai"],
    ["CTL", "Total file & record acuan", countPair(table.ctl_files, table.ctl_records), false],
    ["ANR", "Metadata & delta CTL-ANR", anrReady ? `${countPair(table.anr_files, table.anr_records)} · Δ ${deltaText(table.delta_ctl_anr_records, "menunggu")}` : "Menunggu ANR", !anrReady || table.delta_ctl_anr_files !== 0 || table.delta_ctl_anr_records !== 0],
    ["BASE (Hive)", "Delta ANR-BASE", baseReady ? `${countPair(table.base_files, table.base_records)} · Δ ${deltaText(table.delta_anr_base_records)}` : "Menunggu BASE", !baseReady || table.delta_anr_base_files !== 0 || table.delta_anr_base_records !== 0],
  ];
  return `<div class="pipeline-row">${stages.map((stage, index) => `${index ? '<div class="pipeline-arrow">›</div>' : ""}<div class="pipeline-stage ${stage[3] ? "alert" : ""}"><strong>${stage[0]}</strong><small>${stage[1]}</small><em>${stage[2]}</em></div>`).join("")}</div>`;
}

function pipelinePanel(table = selected()) {
  return `<section class="panel pipeline-panel"><div class="panel-head"><div><h2>Alur validasi per tabel</h2><p>${escapeHtml(table.name)} · CTL-ANR lebih dulu, lalu ANR-BASE (Hive)</p></div><a class="panel-link" data-page="pipeline">Lihat pipeline →</a></div>${pipelineMarkup(table)}</section>`;
}

function tableRows(tables) {
  if (!tables.length) return '<tr><td colspan="10" class="empty-note">Tabel tidak ditemukan.</td></tr>';
  return tables.map((table) => `<tr class="monitor-row ${selectedTable === table.name ? "selected" : ""}" data-select-table="${escapeHtml(table.name)}">
    <td><span class="table-name">${escapeHtml(table.name)}</span><span class="sub-cell">${escapeHtml(table.domain)}</span></td>
    <td>${badge(table.server.status)}<span class="sub-cell">${table.server.found_files}/${table.server.expected_files} file · ${escapeHtml(table.server.arrival_time)}</span></td>
    <td>${countPair(table.ctl_files, table.ctl_records)}</td><td>${countPair(table.anr_files, table.anr_records)}</td><td>${countPair(table.base_files, table.base_records)}</td>
    <td>${deltaCell(table.delta_ctl_anr_files, "Menunggu ANR")}</td><td>${deltaCell(table.delta_ctl_anr_records, "Menunggu ANR")}</td><td>${deltaCell(table.delta_anr_base_files)}</td><td>${deltaCell(table.delta_anr_base_records)}</td>
    <td>${badge(table.status)}<span class="sub-cell">${escapeHtml(table.checked)}</span></td>
  </tr>`).join("");
}

function serverInspectionRows(tables, limit = 5) {
  return tables.slice(0, limit).map((table) => `<tr><td><span class="table-name">${escapeHtml(table.name)}</span></td><td>${table.server.found_files} / ${table.server.expected_files}</td><td>${table.server.actual_size_mb} / ${table.server.expected_size_mb} MB</td><td>${escapeHtml(table.server.arrival_time)} <span class="sub-cell">jadwal ${escapeHtml(table.server.expected_arrival)}</span></td><td>${table.server.duplicate_files}</td><td>${escapeHtml(table.server.period)}</td><td>${badge(table.server.checksum_match === false ? "Berbeda" : "Sesuai")}</td><td>${badge(table.server.status)}<span class="sub-cell">${escapeHtml(table.server.issues.join(", ") || "Pemeriksaan lolos")}</span></td></tr>`).join("");
}

function checkRows() {
  return workspaceChecks().slice(0, 4).map((item) => `<tr><td><span class="table-name">${escapeHtml(item.table)}</span></td><td>${badge(item.server_status)}</td><td>${deltaCell(item.delta_ctl_anr_files, "Menunggu ANR")}</td><td>${deltaCell(item.delta_ctl_anr_records, "Menunggu ANR")}</td><td>${deltaCell(item.delta_anr_base_files)}</td><td>${deltaCell(item.delta_anr_base_records)}</td><td>${badge(item.result)}</td><td>${escapeHtml(item.time)}</td></tr>`).join("");
}

function incidentRows(items) {
  if (!items.length) return '<tr><td colspan="8" class="empty-note">Tidak ada insiden yang cocok dengan filter.</td></tr>';
  return items.map((item) => `<tr>
    <td><button class="table-link table-name" data-open-incident="${escapeHtml(item.id)}">${escapeHtml(item.id)}</button><span class="sub-cell">${escapeHtml(item.table)}</span></td>
    <td>${escapeHtml(item.issue)}<span class="sub-cell">${escapeHtml(item.detail)}</span></td>
    <td>${severityBadge(item.severity)}</td><td>${escapeHtml(item.detected)}</td><td>${escapeHtml(item.owner)}</td><td>${badge(item.status)}</td><td>${item.events} event</td>
    <td><button class="button small" data-open-incident="${escapeHtml(item.id)}">Detail</button></td>
  </tr>`).join("");
}

function comparisonBars() {
  const attention = workspaceTables().filter((table) => table.status !== "Sesuai").slice(0, 5);
  if (!attention.length) return '<div class="empty-note">All monitored tables match across the available stages.</div>';
  return attention.map((table) => `<div class="compare-row"><div class="compare-label"><strong>${escapeHtml(table.name)}</strong>${badge(table.status)}</div><div class="delta-grid"><span>Δ files CTL-ANR <b>${deltaText(table.delta_ctl_anr_files, "Waiting for ANR")}</b></span><span>Δ records CTL-ANR <b>${deltaText(table.delta_ctl_anr_records, "Waiting for ANR")}</b></span><span>Δ files ANR-BASE <b>${deltaText(table.delta_anr_base_files)}</b></span><span>Δ records ANR-BASE <b>${deltaText(table.delta_anr_base_records)}</b></span></div></div>`).join("");
}

function dashboardView() {
  const critical = activeIncidents().find((item) => item.severity === "Kritis");
  const others = activeIncidents().filter((item) => item !== critical).slice(0, 2);
  const metrics = workspaceMetrics();
  return `${heading("Data Observability Dashboard", "Monitor server files, CTL metadata, ANR output, and BASE (Hive) reconciliation.", `<span class="dashboard-chip">PostgreSQL</span><span class="dashboard-chip">▦ <span id="period-indicator">Loading period…</span></span>${refreshButton("Refresh checks")}`)}
    <section class="cards">${metric("Monitored tables", metrics.totalTables, "Tracked by table name")}${metric("CTL file total", `${numberId(metrics.ctlFiles)} files`, `${numberId(metrics.ctlRecords)} records`)}${metric("Server issues", metrics.serverIssueTables, `${metrics.missingServerFiles} missing · ${metrics.duplicateServerFiles} duplicates`, "orange")}${metric("Active alerts", metrics.activeAlerts, `${metrics.issueTables} tables with non-zero deltas`, "red")}</section>
    <div class="info-banner"><span class="info-symbol">ⓘ</span><div><strong>Validation order: Server → CTL → ANR → BASE (Hive)</strong>Dashboard overview, server file inspection, latest comparisons, and priority alerts.</div></div>
    ${pipelinePanel()}
    <section class="panel checks-card server-inspection-card"><div class="panel-head"><div><h2>Server File Inspection</h2><p>Availability, size, arrival time, duplicates, checksum, and period</p></div><a class="panel-link" data-page="pipeline">View all checks →</a></div><div class="table-wrap"><table><thead><tr><th>Table</th><th>Files found / expected</th><th>Actual / expected size</th><th>Arrival / schedule</th><th>Duplicates</th><th>Period</th><th>Checksum</th><th>Status &amp; findings</th></tr></thead><tbody>${serverInspectionRows(workspaceTables().slice(0, 5))}</tbody></table></div></section>
    <div class="dashboard-grid"><div class="left-stack">
      <section class="panel compare-panel"><div class="panel-head"><div><h2>Tables to Review</h2><p>Non-zero deltas and stages awaiting data</p></div><a class="panel-link" data-page="monitoring">Open Table Monitoring →</a></div><div class="compare-list">${comparisonBars()}</div></section>
      <section class="panel checks-card"><div class="panel-head"><div><h2>Latest Comparisons</h2><p>Server state and four file/record deltas</p></div><a class="panel-link" data-page="rekonsiliasi">Open history →</a></div><div class="table-wrap"><table><thead><tr><th>Table</th><th>Server</th><th>Δ files CTL-ANR</th><th>Δ records CTL-ANR</th><th>Δ files ANR-BASE</th><th>Δ records ANR-BASE</th><th>Result</th><th>Time</th></tr></thead><tbody>${checkRows()}</tbody></table></div></section>
    </div><div class="right-stack"><section class="panel alert-panel"><div class="panel-head"><div><h2>Priority Alerts</h2><p>${activeIncidents().length} active · grouped by table</p></div><a class="panel-link" data-page="alerts">Open Alert Center →</a></div>
      ${critical ? `<article class="alert-row"><div class="alert-meta">${severityBadge(critical.severity)}${badge(critical.status)}</div><p><span class="table-name">${escapeHtml(critical.table)}</span><br>${escapeHtml(critical.issue)}</p><small>${escapeHtml(critical.id)} · ${escapeHtml(critical.detected)} WIB</small><div style="margin-top:9px"><button class="button primary small" data-open-incident="${escapeHtml(critical.id)}">Review incident</button></div></article>` : '<div class="empty-note">No critical alerts are active.</div>'}
      ${others.map((item) => `<article class="alert-row"><div class="alert-meta"><strong>${escapeHtml(item.table)}</strong>${severityBadge(item.severity)}</div><p>${escapeHtml(item.issue)}</p><small>${escapeHtml(item.id)} · ${escapeHtml(item.status)}</small></article>`).join("")}
    </section><section class="panel"><div class="panel-head"><div><h2>Validation Status</h2><p>Latest stored inspection</p></div><a class="panel-link" data-page="pipeline">Pipeline details →</a></div><div class="panel-body"><div class="detail-line"><span>Tables with server issues</span><b class="text-red">${metrics.serverIssueTables}</b></div><div class="detail-line"><span>CTL metadata available</span><b>${workspaceTables().filter((table) => table.control_file.parsed).length}</b></div><div class="detail-line"><span>ANR tables available</span><b>${workspaceTables().filter((table) => table.anr_metadata.parsed).length}</b></div><div class="detail-line"><span>BASE (Hive) tables available</span><b class="text-green">${workspaceTables().filter((table) => table.base_files != null).length}</b></div><div class="detail-line"><span>Check schedule</span><b>${escapeHtml(data.schedule)}</b></div></div></section></div></div>`;
}
function monitoringView() {
  const table = selected();
  const baseReady = table.base_files != null;
  const period = data.tables[0]?.server?.expected_period;
  const periodLabel = period ? new Date(`${period}T00:00:00`).toLocaleDateString("id-ID", { day: "2-digit", month: "short", year: "numeric" }) : "Periode belum tersedia";
  return `${heading("Table Monitoring", "Review server findings, CTL/ANR metadata, BASE (Hive), and four deltas per table.", `<button class="button" data-action="export-tables">⇩ Export report</button>${refreshButton("Refresh checks")}`)}
    <div class="info-banner"><span class="info-symbol">ⓘ</span><div><strong>Urutan tahap: CTL → ANR → BASE (Hive)</strong>Delta dihitung sebagai CTL−ANR dan ANR−BASE. Nilai positif atau negatif menunjukkan arah selisih; 0 berarti sama.</div></div>
    <div class="kpi-strip">${metric("Tabel terpantau", workspaceTables().length, "Berdasarkan nama tabel")}${metric("File server anomali", workspaceMetrics().serverIssueTables, `${workspaceMetrics().missingServerFiles} file hilang · ${workspaceMetrics().duplicateServerFiles} duplikat`, "orange")}${metric("BASE (Hive) tersedia", workspaceTables().filter((item) => item.base_files != null).length, "Tahap sesudah ANR", "green")}${metric("Komparasi selisih", workspaceMetrics().issueTables, "Salah satu delta tidak nol", "orange")}</div>
    <div class="content-grid"><section class="panel table-card"><div class="panel-head"><div><h2>Daftar tabel <span class="muted-inline">${workspaceTables().length}</span></h2><p>Total file dan record per tahap</p></div><span class="muted-inline">${escapeHtml(periodLabel)}</span></div>
      <div class="toolbar"><input class="field search-field" id="table-search" type="search" placeholder="⌕  Cari nama tabel…"><select class="field" id="table-status"><option value="">Semua status</option><option>Sesuai</option><option>Selisih</option><option>Menunggu ANR</option><option>Menunggu BASE</option></select><select class="field" id="table-domain"><option value="">Semua domain</option>${[...new Set(workspaceTables().map((item) => item.domain))].map((domain) => `<option>${escapeHtml(domain)}</option>`).join("")}</select></div>
      <div class="table-wrap"><table id="monitor-table"><thead><tr><th>Nama tabel</th><th>Inspeksi server</th><th>CTL · file / record</th><th>ANR · file / record</th><th>BASE (Hive) · file / record</th><th>Δ file CTL-ANR</th><th>Δ record CTL-ANR</th><th>Δ file ANR-BASE</th><th>Δ record ANR-BASE</th><th>Status delta</th></tr></thead><tbody>${tableRows(workspaceTables())}</tbody></table></div>
      <div class="table-foot"><span>Menampilkan ${workspaceTables().length} dari ${workspaceTables().length} tabel</span><span>Δ = nilai di kiri dikurangi nilai di kanan</span></div>
    </section><aside class="panel side-detail"><div class="panel-head" style="padding:0 0 11px"><div><span class="eyebrow">DETAIL TABEL</span><h3 id="detail-name">${escapeHtml(table.name)}</h3><p class="detail-sub">Domain ${escapeHtml(table.domain)} · CTL sebagai acuan</p></div><span class="close-mark">↗</span></div>
      <div class="metadata-box"><div class="metadata-title">SERVER</div><div class="detail-line"><span>File ditemukan</span><b>${table.server.found_files} / ${table.server.expected_files}</b></div><div class="detail-line"><span>Ukuran aktual / acuan</span><b>${table.server.actual_size_mb} / ${table.server.expected_size_mb} MB</b></div><div class="detail-line"><span>Tiba / jadwal</span><b>${escapeHtml(table.server.arrival_time)} / ${escapeHtml(table.server.expected_arrival)}</b></div><div class="detail-line"><span>Duplikat · checksum</span><b>${table.server.duplicate_files} · ${table.server.checksum_match === false ? "Berbeda" : "Sesuai"}</b></div><div class="detail-line"><span>Periode</span><b>${escapeHtml(table.server.period)}</b></div><p class="muted-copy">${escapeHtml(table.server.issues.join("; ") || "Tidak ada temuan file.")}</p></div>
      <div class="metadata-box"><div class="metadata-title">CONTROL FILE / CTL</div><div class="detail-line"><span>Nama file</span><b>${escapeHtml(table.control_file.name)}</b></div><div class="detail-line"><span>Total file / record</span><b>${countPair(table.control_file.file_count, table.control_file.record_count)}</b></div><div class="detail-line"><span>Periode · checksum</span><b>${escapeHtml(table.control_file.period)} · ${escapeHtml(table.control_file.checksum)}</b></div><div class="detail-line"><span>Parser</span>${badge(table.control_file.parsed ? "Terbaca" : "Gagal")}</div></div>
      <div class="detail-stat"><div class="detail-caption">ANR · FILE / RECORD</div><p>${countPair(table.anr_files, table.anr_records)}</p><div class="detail-line"><span>Periode · checksum</span><b>${escapeHtml(table.anr_metadata.period)} · ${escapeHtml(table.anr_metadata.checksum)}</b></div><div class="detail-caption" style="margin-top:10px">BASE (HIVE) · FILE / RECORD</div><p>${countPair(table.base_files, table.base_records)}</p><div class="detail-line"><span>Periode · duplikat record</span><b>${escapeHtml(table.base_quality.period)} · ${table.base_quality.duplicate_records}</b></div></div>
      <div class="detail-line"><span>Δ file CTL-ANR</span>${deltaCell(table.delta_ctl_anr_files, "Menunggu ANR")}</div><div class="detail-line"><span>Δ record CTL-ANR</span>${deltaCell(table.delta_ctl_anr_records, "Menunggu ANR")}</div><div class="detail-line"><span>Δ file ANR-BASE</span>${deltaCell(table.delta_anr_base_files)}</div><div class="detail-line"><span>Δ record ANR-BASE</span>${deltaCell(table.delta_anr_base_records)}</div><div class="detail-line"><span>Status</span>${badge(table.status)}</div>
      <p class="muted-copy" style="margin-top:13px">${baseReady ? "Kedua pasang delta tersedia untuk diperiksa." : "Delta ANR-BASE menunggu hasil BASE (Hive)."}</p><button class="button primary small" data-page="rekonsiliasi">Buka rekonsiliasi</button>
    </aside></div>`;
}

function alertsView() {
  const active = activeIncidents();
  return `${heading("Alert Center", "Review file and record deltas across CTL-ANR and ANR-BASE.", `<button class="button" data-action="export-alerts">⇩ Export incidents</button><button class="button" data-page="aturan">☷ Notification rules</button>`)}
    <section class="cards">${metric("Kritis aktif", workspaceIncidents().filter((item) => item.severity === "Kritis" && !["Selesai", "Ditunda"].includes(item.status)).length, "Komparasi CTL dan ANR", "red")}${metric("Alert aktif", active.length, "Dikelompokkan per tabel", "orange")}${metric("Selesai hari ini", workspaceIncidents().filter((item) => item.status === "Selesai").length, "Ditutup setelah komparasi ulang", "green")}${metric("Event digabung", workspaceIncidents().reduce((sum, item) => sum + item.events, 0), "Dedup per tabel + aturan")}</section>
    <div class="info-banner"><span class="info-symbol">ⓘ</span><div><strong>CTL-ANR lebih dulu, ANR-BASE setelah BASE tersedia</strong>Alert per tabel menampilkan empat delta: file dan record untuk kedua pasangan komparasi. Delta ANR-BASE menunggu jika data BASE belum tersedia.</div></div>
    <section class="panel table-card"><div class="panel-head"><div><h2>Daftar insiden</h2><p>${workspaceIncidents().length} insiden · ${active.length} aktif</p></div><span class="badge info">Aliran data aktif</span></div>
      <div class="tabs"><button class="tab active" data-alert-tab="Semua">Semua (${workspaceIncidents().length})</button><button class="tab" data-alert-tab="Aktif">Aktif (${active.length})</button><button class="tab" data-alert-tab="Diakui">Diakui (${workspaceIncidents().filter((item) => item.status === "Diakui").length})</button><button class="tab" data-alert-tab="Selesai">Selesai (${workspaceIncidents().filter((item) => item.status === "Selesai").length})</button></div>
      <div class="toolbar"><input class="field search-field" id="alert-search" type="search" placeholder="⌕  Cari insiden atau nama tabel…"><select class="field" id="alert-status"><option value="">Semua status</option><option>Baru</option><option>Diakui</option><option>Dalam penanganan</option><option>Selesai</option><option>Ditunda</option></select><select class="field" id="alert-severity"><option value="">Semua severity</option><option>Kritis</option><option>Peringatan</option></select><select class="field" id="alert-owner"><option value="">Semua owner</option><option>Data Operation Engineer</option><option>Data Engineer</option><option>System Administrator</option></select></div>
      <div class="table-wrap"><table id="incident-table"><thead><tr><th>Insiden &amp; tabel</th><th>Pemicu &amp; dampak</th><th>Severity</th><th>Terdeteksi WIB</th><th>Penanggung jawab</th><th>Status</th><th>Event</th><th></th></tr></thead><tbody>${incidentRows(workspaceIncidents())}</tbody></table></div><div class="table-foot"><span>Menampilkan ${workspaceIncidents().length} dari ${workspaceIncidents().length} insiden</span><span>Urut berdasarkan severity dan waktu</span></div>
    </section><div class="dashboard-grid"><section class="panel"><div class="panel-head"><div><h2>Rute notifikasi</h2><p>Email SMTP + webhook Telegram/Slack</p></div><span class="badge info">2 jenis kanal</span></div><div class="panel-body"><div class="detail-line"><span>Pasangan delta</span><b>CTL-ANR · ANR-BASE</b></div><p class="muted-copy">Belum terhubung ke gateway pengiriman.</p></div></section><section class="panel"><div class="panel-head"><div><h2>Tabel menunggu BASE</h2><p>Delta ANR-BASE belum tersedia</p></div></div><div class="panel-body">${workspaceTables().filter((item) => item.status === "Menunggu BASE").map((item) => `<div class="detail-line"><span>${escapeHtml(item.name)}</span>${badge(item.status)}</div>`).join("") || '<span class="muted-copy">Tidak ada tabel menunggu.</span>'}</div></section></div>`;
}

function pipelineView() {
  const table = selected();
  return `${heading("Inspeksi server & pipeline", "Validasi file fisik, baca Control File (CTL), lalu bandingkan ANR dengan tabel BASE (Hive).", `<button class="button" data-page="monitoring">Lihat tabel</button>${refreshButton("Jalankan pemeriksaan")}`)}
    <div class="kpi-strip four">${metric("Anomali server", workspaceMetrics().serverIssueTables, `${workspaceMetrics().missingServerFiles} file hilang`, "orange")}${metric("Control File terbaca", workspaceTables().filter((item) => item.control_file.parsed).length, "CTL · record, checksum, periode", "green")}${metric("ANR tersedia", workspaceTables().filter((item) => item.anr_metadata.parsed).length, "Metadata ANR diekstrak", "green")}${metric("BASE (Hive) tersedia", workspaceTables().filter((item) => item.base_files != null).length, `${workspaceMetrics().baseDuplicateRecords} record duplikat`, "")}</div>
    <section class="panel content-panel"><div class="panel-head"><div><h2>Alur validasi · ${escapeHtml(table.name)}</h2><p>Server → Control File / CTL → ANR → BASE (Hive)</p></div><select class="field" id="pipeline-table">${workspaceTables().map((item) => `<option value="${escapeHtml(item.name)}" ${item.name === table.name ? "selected" : ""}>${escapeHtml(item.name)}</option>`).join("")}</select></div>${pipelineMarkup(table)}</section>
    <div class="source-detail-grid"><section class="panel source-detail"><div class="panel-head"><div><h2>Inspeksi server</h2><p>File kedatangan dan integritas fisik</p></div>${badge(table.server.status)}</div><div class="panel-body"><div class="detail-line"><span>File ditemukan / diharapkan</span><b>${table.server.found_files} / ${table.server.expected_files}</b></div><div class="detail-line"><span>Ukuran aktual / acuan</span><b>${table.server.actual_size_mb} / ${table.server.expected_size_mb} MB</b></div><div class="detail-line"><span>Waktu tiba / jadwal</span><b>${escapeHtml(table.server.arrival_time)} / ${escapeHtml(table.server.expected_arrival)}</b></div><div class="detail-line"><span>File duplikat</span><b>${table.server.duplicate_files}</b></div><div class="detail-line"><span>Checksum file</span><b>${table.server.checksum_match === false ? "Berbeda" : "Sesuai"}</b></div><div class="detail-line"><span>Periode aktual / target</span><b>${escapeHtml(table.server.period)} / ${escapeHtml(table.server.expected_period)}</b></div><p class="muted-copy">${escapeHtml(table.server.issues.join("; ") || "Tidak ada anomali pada file server.")}</p></div></section>
      <section class="panel source-detail"><div class="panel-head"><div><h2>Control File / CTL</h2><p>Parser metadata dari control file ANR</p></div>${badge(table.control_file.parsed ? "Terbaca" : "Gagal")}</div><div class="panel-body"><div class="detail-line"><span>Nama file</span><b>${escapeHtml(table.control_file.name)}</b></div><div class="detail-line"><span>Total file CTL</span><b>${numberId(table.control_file.file_count)}</b></div><div class="detail-line"><span>Total record CTL</span><b>${numberId(table.control_file.record_count)}</b></div><div class="detail-line"><span>Periode</span><b>${escapeHtml(table.control_file.period)}</b></div><div class="detail-line"><span>Checksum CTL</span><b>${escapeHtml(table.control_file.checksum)}</b></div></div></section>
      <section class="panel source-detail"><div class="panel-head"><div><h2>ANR</h2><p>Metadata dan hasil setelah CTL</p></div>${badge(table.anr_metadata.parsed ? "Tersedia" : "Menunggu ANR")}</div><div class="panel-body"><div class="detail-line"><span>File / record</span><b>${countPair(table.anr_files, table.anr_records)}</b></div><div class="detail-line"><span>Periode ANR</span><b>${escapeHtml(table.anr_metadata.period)}</b></div><div class="detail-line"><span>Checksum ANR</span><b>${escapeHtml(table.anr_metadata.checksum)}</b></div><div class="detail-line"><span>Δ file CTL-ANR</span>${deltaCell(table.delta_ctl_anr_files, "Menunggu ANR")}</div><div class="detail-line"><span>Δ record CTL-ANR</span>${deltaCell(table.delta_ctl_anr_records, "Menunggu ANR")}</div></div></section>
      <section class="panel source-detail"><div class="panel-head"><div><h2>BASE (Hive)</h2><p>Validasi hasil loading setelah ANR</p></div>${badge(table.base_files == null ? "Menunggu BASE" : "Tersedia")}</div><div class="panel-body"><div class="detail-line"><span>File / record</span><b>${countPair(table.base_files, table.base_records)}</b></div><div class="detail-line"><span>Periode BASE</span><b>${escapeHtml(table.base_quality.period)}</b></div><div class="detail-line"><span>Record duplikat</span><b>${table.base_quality.duplicate_records}</b></div><div class="detail-line"><span>Δ file ANR-BASE</span>${deltaCell(table.delta_anr_base_files)}</div><div class="detail-line"><span>Δ record ANR-BASE</span>${deltaCell(table.delta_anr_base_records)}</div></div></section></div>
    <section class="panel table-card"><div class="panel-head"><div><h2>Log inspeksi file server</h2><p>Availability · file size · arrival timestamp · duplicate · checksum · data period</p></div><span class="badge info">Data PostgreSQL</span></div><div class="table-wrap"><table><thead><tr><th>Tabel</th><th>File ditemukan / diharapkan</th><th>Ukuran aktual / acuan</th><th>Tiba / jadwal</th><th>Duplikat</th><th>Periode</th><th>Checksum</th><th>Status &amp; temuan</th></tr></thead><tbody>${serverInspectionRows(workspaceTables(), workspaceTables().length)}</tbody></table></div></section>`;
}

function reconciliationView() {
  const table = selected();
  const anrReady = table.anr_files != null;
  const baseReady = table.base_files != null;
  return `${heading("Rekonsiliasi tabel", "Tinjau delta CTL-ANR lebih dulu, lalu delta ANR-BASE (Hive).", `<button class="button">⇩ Ekspor hasil</button>${refreshButton("Jalankan komparasi")}`)}
    <section class="panel content-panel"><div class="panel-head"><div><h2>Konfigurasi pemeriksaan</h2><p>Komparasi per tabel · nilai delta bertanda</p></div></div><div class="panel-body form-grid"><div class="form-row"><label>Nama tabel</label><select id="reconcile-table">${workspaceTables().map((item) => `<option value="${escapeHtml(item.name)}" ${item.name === table.name ? "selected" : ""}>${escapeHtml(item.name)}</option>`).join("")}</select></div><div class="form-row"><label>Urutan komparasi</label><select><option>CTL → ANR → BASE (Hive)</option></select></div><div class="form-row"><label>Delta tahap 1</label><select><option>File dan record: CTL − ANR</option></select></div><div class="form-row"><label>Delta tahap 2</label><select><option>File dan record: ANR − BASE (Hive)</option></select></div></div><div class="tag-row"><span class="badge info">Δ file CTL-ANR</span><span class="badge info">Δ record CTL-ANR</span><span class="badge info">Δ file ANR-BASE</span><span class="badge info">Δ record ANR-BASE</span></div></section>
    <div class="kpi-strip four">${metric("Δ file CTL-ANR", deltaText(table.delta_ctl_anr_files, "Menunggu ANR"), "CTL file − ANR file")}${metric("Δ record CTL-ANR", deltaText(table.delta_ctl_anr_records, "Menunggu ANR"), "CTL record − ANR record")}${metric("Δ file ANR-BASE", deltaText(table.delta_anr_base_files), "ANR file − BASE file")}${metric("Δ record ANR-BASE", deltaText(table.delta_anr_base_records), "ANR record − BASE record")}</div>
    <div class="content-grid"><section class="panel table-card"><div class="panel-head"><div><h2>Hasil per tahap</h2><p>${anrReady ? "CTL-ANR tersedia" : "Menunggu ANR"} · ${baseReady ? "ANR-BASE tersedia" : "ANR-BASE menunggu BASE (Hive)"}</p></div>${badge(table.status)}</div><div class="table-wrap"><table><thead><tr><th>Tahap</th><th>Total file</th><th>Total record</th><th>Pasangan delta</th><th>Δ file</th><th>Δ record</th><th>Status</th></tr></thead><tbody>
      <tr><td><span class="table-name">CTL</span></td><td>${numberId(table.ctl_files)}</td><td>${numberId(table.ctl_records)}</td><td>Nilai acuan</td><td>—</td><td>—</td><td>${badge("Tercatat")}</td></tr>
      <tr><td><span class="table-name">ANR</span></td><td>${numberId(table.anr_files)}</td><td>${numberId(table.anr_records)}</td><td>CTL − ANR</td><td>${deltaCell(table.delta_ctl_anr_files, "Menunggu ANR")}</td><td>${deltaCell(table.delta_ctl_anr_records, "Menunggu ANR")}</td><td>${badge(anrReady ? "Tersedia" : "Menunggu ANR")}</td></tr>
      <tr><td><span class="table-name">BASE (Hive)</span></td><td>${numberId(table.base_files)}</td><td>${numberId(table.base_records)}</td><td>ANR − BASE</td><td>${deltaCell(table.delta_anr_base_files)}</td><td>${deltaCell(table.delta_anr_base_records)}</td><td>${badge(baseReady ? (table.delta_anr_base_files === 0 && table.delta_anr_base_records === 0 ? "Sesuai" : "Selisih") : "Menunggu BASE")}</td></tr>
      </tbody></table></div><div class="panel-head"><div><h2>Catatan komparasi</h2><p>Delta = nilai di kiri dikurangi nilai di kanan</p></div></div><div class="panel-body muted-copy">Positif berarti nilai kiri lebih besar; negatif berarti nilai kanan lebih besar; 0 berarti sama. ${baseReady ? "Keempat delta sudah dapat ditinjau." : "Delta ANR-BASE menunggu hasil BASE (Hive)."}</div></section>
      <aside class="panel side-detail"><h3>${escapeHtml(table.name)}</h3><p class="detail-sub">Urutan CTL → ANR → BASE (Hive)</p><div class="detail-stat"><div class="detail-caption">CTL · FILE / RECORD</div><p>${countPair(table.ctl_files, table.ctl_records)}</p><div class="detail-caption" style="margin-top:10px">ANR · FILE / RECORD</div><p>${countPair(table.anr_files, table.anr_records)}</p><div class="detail-caption" style="margin-top:10px">BASE (HIVE) · FILE / RECORD</div><p>${countPair(table.base_files, table.base_records)}</p></div><div style="margin-top:13px">${badge(table.status)}</div></aside></div>`;
}

function rulesView() {
  const actions = '<button class="button" type="button" data-action="telegram-test">Test notification</button><button class="button primary" data-action="save-rules">Save rules</button>';
  const content = '<div class="content-grid"><div><section class="panel content-panel"><div class="panel-head"><div><h2>Table comparison &middot; four deltas</h2><p>Validation sequence: CTL &rarr; ANR &rarr; BASE (Hive)</p></div><a class="panel-link">Rule details</a></div><div class="panel-body form-grid"><div class="form-row"><label>Monitoring scope</label><select><option>Per table</option></select></div><div class="form-row"><label>CTL-ANR file delta</label><select><option>CTL files &minus; ANR files</option></select></div><div class="form-row"><label>CTL-ANR record delta</label><select><option>CTL records &minus; ANR records</option></select></div><div class="form-row"><label>ANR-BASE file delta</label><select><option>ANR files &minus; BASE files</option></select></div><div class="form-row"><label>ANR-BASE record delta</label><select><option>ANR records &minus; BASE records</option></select></div><div class="form-row"><label>Healthy condition</label><select><option>All four deltas equal zero</option></select></div></div><div class="tag-row"><span class="badge info">&check; CTL-ANR file delta</span><span class="badge info">&check; CTL-ANR record delta</span><span class="badge info">&check; ANR-BASE file delta</span><span class="badge info">&check; ANR-BASE record delta</span></div></section><section class="panel content-panel"><div class="panel-head"><div><h2>Deduplication &amp; maintenance</h2><p>One alert per table and comparison condition</p></div></div><div class="panel-body form-grid"><div class="form-row"><label>Deduplication key</label><select><option>Table name + comparison rule</option></select></div><div class="form-row"><label>Cooldown</label><select><option>15 minutes</option><option>30 minutes</option></select></div><div class="form-row"><label>Maintenance window (WIB)</label><select><option>Not configured</option></select></div><div class="form-row"><label>Audit retention</label><select><option>90 days</option></select></div></div></section></div><aside><section class="panel content-panel"><div class="panel-head"><div><h2>Telegram alerts</h2><p>Receive monitoring updates in your private Telegram chat.</p></div><span id="telegram-status-badge" class="badge">Checking...</span></div><div class="panel-body"><div class="detail-line"><span>Delivery status</span><b id="telegram-status">Checking configuration...</b></div><p class="muted-copy">Set TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in Railway Variables, then redeploy. In Telegram, open a private chat with your bot and send /start.</p><p class="muted-copy">The background worker checks the database at the configured interval while the Python server is running. It sends a report when a new data period arrives or a table&#39;s status or delta changes. A recovery notice is sent once all checks return to normal.</p><p class="muted-copy">Use Test notification above to confirm delivery.</p><button class="button primary" type="button" data-action="telegram-current">Send report image now</button></div></section><section class="panel"><div class="panel-head"><div><h2>Report contents</h2><p>Includes up to 17 recent periods</p></div></div><div class="panel-body"><p class="muted-copy">Reports show CTL, ANR, and BASE file and record totals, all four deltas, and completion rates for up to 17 periods.</p><span class="badge info">No repeat alerts while a status remains unchanged</span></div></section></aside></div>';
  return heading("Rules & Notifications", "Set thresholds for the four file and record deltas between CTL-ANR and ANR-BASE (Hive).", actions) + content;
}
function accountActivityLabel(action) {
  return ({
    login: "Login",
    logout: "Logout",
    dashboard_opened: "Membuka dashboard",
    overview_opened: "Membuka ringkasan",
    tables_opened: "Membuka monitoring tabel",
    alerts_opened: "Membuka pusat alert",
    manual_refresh: "Memperbarui tampilan",
    table_selected: "Memilih tabel",
  })[action] || action;
}

function accountActivityRows() {
  if (accountsData.loading) return '<tr><td colspan="4" class="empty-note">Memuat aktivitas akun…</td></tr>';
  if (accountsData.error) return `<tr><td colspan="4" class="empty-note">${escapeHtml(accountsData.error)}</td></tr>`;
  if (!accountsData.activities.length) return '<tr><td colspan="4" class="empty-note">Belum ada aktivitas Monitoring yang tercatat.</td></tr>';
  return accountsData.activities.map((item) => {
    const detail = item.details?.table ? `Tabel ${item.details.table}` : "—";
    const time = new Date(item.occurred_at).toLocaleString("id-ID", { dateStyle: "short", timeStyle: "short" });
    return `<tr><td>${escapeHtml(time)}</td><td><strong>${escapeHtml(item.username)}</strong></td><td>${escapeHtml(accountActivityLabel(item.action))}</td><td>${escapeHtml(detail)}</td></tr>`;
  }).join("");
}

function accountCardsMarkup() {
  if (accountsData.loading) return '<div class="empty-note">Memuat akun Monitoring…</div>';
  if (accountsData.error) return `<div class="empty-note">${escapeHtml(accountsData.error)}</div>`;
  if (!accountsData.users.length) return '<div class="empty-note">Belum ada akun Monitoring.</div>';
  return accountsData.users.map((user) => `<article class="account-card">
    <div class="account-card-head"><div><strong>${escapeHtml(user.username)}</strong><small>Dibuat ${escapeHtml(new Date(user.created_at).toLocaleDateString("id-ID"))}</small></div><span class="badge ${user.is_active ? "success" : "neutral"}">${user.is_active ? "Aktif" : "Nonaktif"}</span><button class="button small danger-button" data-action="delete-monitor-account" data-id="${user.id}" data-username="${escapeHtml(user.username)}">Hapus</button></div>
    <form class="account-edit-form" data-id="${user.id}">
      <div class="form-row"><label>Username</label><input name="username" required minlength="3" maxlength="32" pattern="[a-zA-Z0-9][a-zA-Z0-9._-]{2,31}" value="${escapeHtml(user.username)}"></div>
      <div class="form-row"><label>Password baru</label><input name="password" type="password" minlength="10" maxlength="128" autocomplete="new-password" placeholder="Kosongkan jika tetap"></div>
      <div class="form-row"><label>Status akun</label><select name="is_active"><option value="true" ${user.is_active ? "selected" : ""}>Aktif</option><option value="false" ${user.is_active ? "" : "selected"}>Nonaktif</option></select></div>
      <div class="form-actions"><button class="button primary" type="submit">Simpan perubahan</button></div>
    </form>
  </article>`).join("");
}

function accountsView() {
  return `${heading("Akun Monitoring", "Buat dan kelola akses Monitoring, lalu tinjau aktivitas akun yang tercatat.", `<button class="button" data-action="refresh-monitor-accounts">⟳ Perbarui daftar</button>`)}
    <div class="account-layout">
      <section class="panel content-panel"><div class="panel-head"><div><h2>Tambah akun Monitoring</h2><p>Akun baru hanya mendapat akses dashboard baca-saja.</p></div></div>
        <form id="monitor-account-create" class="panel-body account-create-form">
          <div class="form-row"><label>Username</label><input name="username" required minlength="3" maxlength="32" pattern="[a-zA-Z0-9][a-zA-Z0-9._-]{2,31}" placeholder="contoh: monitor.tim"></div>
          <div class="form-row"><label>Password awal</label><input name="password" type="password" required minlength="10" maxlength="128" autocomplete="new-password" placeholder="Minimal 10 karakter"></div>
          <div class="form-actions"><button class="button primary" type="submit">Tambah akun</button></div>
        </form>
      </section>
      <section class="panel content-panel"><div class="panel-head"><div><h2>Daftar akun</h2><p>${accountsData.users.filter((item) => item.is_active).length} aktif · ${accountsData.users.length} total</p></div></div>
        <div class="account-list">${accountCardsMarkup()}</div>
      </section>
    </div>
    <section class="panel table-card activity-panel"><div class="panel-head"><div><h2>Aktivitas akun Monitoring</h2><p>Login, logout, bagian dashboard yang dibuka, dan tabel yang dipilih · terbaru lebih dulu</p></div><span class="badge info">${accountsData.activities.length} catatan</span></div>
      <div class="table-wrap"><table><thead><tr><th>Waktu</th><th>Akun</th><th>Kegiatan</th><th>Detail</th></tr></thead><tbody>${accountActivityRows()}</tbody></table></div>
      <div class="table-foot"><span>Menampilkan hingga 200 aktivitas terbaru</span><span>Riwayat tersimpan di PostgreSQL</span></div>
    </section>`;
}

function noSourceDataView() {
  return `${heading("Menunggu data sumber", "Belum ada snapshot operasional yang diterima.")}
    <section class="panel content-panel"><div class="panel-body"><span class="badge info">${escapeHtml(data.mode)}</span><h2 style="margin-top:14px">Dashboard siap menerima data</h2><p class="muted-copy">Minta administrator menghubungkan sumber CTL, ANR, dan BASE (Hive) yang telah mendapat izin akses. Data akan muncul setelah konektor mengirim snapshot.</p><p class="muted-copy">Terakhir diterima: ${escapeHtml(data.updated || "Belum ada snapshot")}</p></div></section>`;
}

function render() {
  if (!data) return;
  const workspaceSelect = $("#workspace-select");
  if (workspaceSelect) {
    workspaceSelect.innerHTML = workspaceOptionsMarkup();
    workspaceSelect.value = activeWorkspace;
  }
  $("#breadcrumb-current").textContent = pageLabels[currentPage] || pageLabels.ringkasan;
  $("#updated-time").textContent = data.updated;
  $("#data-mode").textContent = data.mode;
  const period = data.tables[0]?.server?.expected_period;
  const periodDate = period ? new Date(`${period}T00:00:00`) : null;
  const periodLabel = periodDate && !Number.isNaN(periodDate.valueOf())
    ? periodDate.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric" })
    : "Period unavailable";
  const footerMode = document.querySelector(".page-footer span:last-child");
  if (footerMode) footerMode.textContent = data.mode;
  $("#nav-alert-count").textContent = activeIncidents().length;
  document.querySelectorAll(".nav-item").forEach((button) => button.classList.toggle("active", button.dataset.page === currentPage));
  const views = { ringkasan: dashboardView, monitoring: monitoringView, alerts: alertsView, pipeline: pipelineView, rekonsiliasi: reconciliationView, aturan: rulesView, accounts: accountsView };
  const hasNoSourceData = !data.tables.length && !["aturan", "accounts"].includes(currentPage);
  $("#page-content").innerHTML = hasNoSourceData ? noSourceDataView() : (views[currentPage] || dashboardView)();
  const periodIndicator = $("#period-indicator");
  if (periodIndicator) periodIndicator.textContent = periodLabel;
  const telegramStatusText = $("#telegram-status");
  const telegramStatusBadge = $("#telegram-status-badge");
  const telegramActive = telegramStatus.loaded && telegramStatus.configured && telegramStatus.postgres_active;
  if (telegramStatusText) {
    const pollMinutes = Math.max(1, Math.round(telegramStatus.poll_interval_seconds / 60));
    telegramStatusText.textContent = !telegramStatus.loaded
      ? "Checking configuration..."
      : !telegramStatus.configured
        ? "Bot credentials are not configured."
        : !telegramStatus.postgres_active
          ? "The database connection is unavailable."
          : "Checks run every " + pollMinutes + " minute" + (pollMinutes === 1 ? "" : "s") + " while the server is online.";
  }
  if (telegramStatusBadge) {
    telegramStatusBadge.textContent = !telegramStatus.loaded
      ? "Checking..."
      : !telegramStatus.configured
        ? "Setup required"
        : !telegramStatus.postgres_active
          ? "Database unavailable"
          : "Active";
    telegramStatusBadge.className = "badge " + (telegramActive ? "success" : "neutral");
  }
  document.querySelectorAll('[data-action="telegram-test"]').forEach((button) => { button.disabled = !telegramStatus.loaded || !telegramStatus.configured; });
  document.querySelectorAll('[data-action="telegram-current"]').forEach((button) => { button.disabled = !telegramStatus.loaded || !telegramStatus.configured || !telegramStatus.postgres_active; });
}

async function loadTelegramStatus() {
  try {
    const response = await fetch("/api/admin/telegram/status", { cache: "no-store" });
    if (response.status === 401) { location.replace("/login"); return; }
    if (response.status === 403) { location.replace("/monitor"); return; }
    const result = await response.json();
    if (!response.ok) throw new Error(result.message || "Telegram status unavailable.");
    telegramStatus = { ...result, loaded: true };
  } catch (_error) {
    telegramStatus = { loaded: true, configured: false, postgres_active: false, poll_interval_seconds: 60 };
  }
  if (currentPage === "aturan") render();
}

async function loadAccounts() {
  accountsData.loading = true;
  accountsData.error = "";
  if (currentPage === "accounts") render();
  try {
    const [usersResponse, activityResponse] = await Promise.all([
      fetch("/api/admin/users", { cache: "no-store" }),
      fetch("/api/admin/monitoring-activity", { cache: "no-store" }),
    ]);
    if (usersResponse.status === 401 || activityResponse.status === 401) { location.replace("/login"); return; }
    if (usersResponse.status === 403 || activityResponse.status === 403) { location.replace("/monitor"); return; }
    const usersResult = await usersResponse.json();
    const activityResult = await activityResponse.json();
    if (!usersResponse.ok) throw new Error(usersResult.message || "Daftar akun tidak dapat dimuat.");
    if (!activityResponse.ok) throw new Error(activityResult.message || "Aktivitas akun tidak dapat dimuat.");
    accountsData.users = usersResult.users;
    accountsData.activities = activityResult.activities;
  } catch (error) {
    accountsData.error = error.message;
  } finally {
    accountsData.loading = false;
    if (currentPage === "accounts") render();
  }
}

async function accountMutation(url, method, payload) {
  const options = { method };
  if (payload != null) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(payload);
  }
  const response = await fetch(url, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.message || "Perubahan akun gagal.");
  return result;
}

async function loadData() {
  try {
    const response = await fetch("/api/admin/data", { cache: "no-store" });
    if (response.status === 401) { location.replace("/login"); return; }
    if (response.status === 403) { location.replace("/monitor"); return; }
    if (!response.ok) throw new Error("Data monitoring tidak dapat dimuat.");
    data = await response.json();
    render();
  } catch (error) {
    $("#page-content").innerHTML = `<section class="panel error-panel"><h2>Tidak dapat memuat data</h2><p>${escapeHtml(error.message)} Pastikan server Python tetap berjalan.</p><button class="button primary" data-action="reload">Coba lagi</button></section>`;
  }
}

async function loadCurrentUser() {
  try {
    const response = await fetch("/api/auth/me", { cache: "no-store" });
    if (response.status === 401) { location.replace("/login"); return; }
    if (!response.ok) throw new Error("Profil pengguna tidak dapat dimuat.");
    const result = await response.json();
    const username = result.user.username;
    const initials = username.slice(0, 2).toUpperCase();
    const name = document.querySelector(".user-card strong");
    const role = document.querySelector(".user-card small");
    const avatar = document.querySelector(".user-card .avatar");
    const topAvatar = document.querySelector(".top-avatar");
    if (name) name.textContent = username;
    if (role) role.textContent = "Admin · Server data";
    if (avatar) avatar.textContent = initials;
    if (topAvatar) topAvatar.textContent = initials;
  } catch (error) {
    const content = document.querySelector("#page-content");
    if (content) content.innerHTML = `<section class="panel error-panel"><h2>Sesi Admin tidak dapat dimuat</h2><p>${escapeHtml(error.message)}</p><a class="button primary" href="/login">Ke halaman login</a></section>`;
  }
}

function notify(message) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("show"), 2800);
}

async function post(path, payload = null) {
  const response = await fetch(path, {
    method: "POST",
    headers: payload ? { "Content-Type": "application/json" } : {},
    body: payload ? JSON.stringify(payload) : undefined,
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.message || "Aksi gagal.");
  data = result.data || data;
  render();
  return result;
}

function exportCsv(kind) {
  const rows = kind === "alerts" ? workspaceIncidents() : workspaceTables().map((table) => ({
    "Nama tabel": table.name,
    "Status server": table.server.status,
    "File server ditemukan": table.server.found_files,
    "File server diharapkan": table.server.expected_files,
    "Ukuran aktual (MB)": table.server.actual_size_mb,
    "Ukuran acuan (MB)": table.server.expected_size_mb,
    "Waktu tiba": table.server.arrival_time,
    "Jadwal feed": table.server.expected_arrival,
    "File duplikat": table.server.duplicate_files,
    "Checksum server": table.server.checksum_match ? "Sesuai" : "Berbeda",
    "Periode server": table.server.period,
    "Total file CTL": table.ctl_files,
    "Total record CTL": table.ctl_records,
    "Checksum CTL": table.control_file.checksum,
    "Total file ANR": table.anr_files,
    "Total record ANR": table.anr_records,
    "Checksum ANR": table.anr_metadata.checksum,
    "Total file BASE Hive": table.base_files,
    "Total record BASE Hive": table.base_records,
    "Record duplikat BASE Hive": table.base_quality.duplicate_records,
    "Delta file CTL-ANR": table.delta_ctl_anr_files,
    "Delta record CTL-ANR": table.delta_ctl_anr_records,
    "Delta file ANR-BASE": table.delta_anr_base_files,
    "Delta record ANR-BASE": table.delta_anr_base_records,
    "Status delta": table.status,
  }));
  if (!rows.length) return;
  const headers = Object.keys(rows[0]);
  const csv = [headers, ...rows.map((row) => headers.map((key) => row[key] ?? ""))]
    .map((row) => row.map((cell) => `"${String(cell).replaceAll('"', '""')}"`).join(",")).join("\r\n");
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8" }));
  link.download = kind === "alerts" ? "daftar-insiden.csv" : "monitoring-tabel.csv";
  link.click();
  URL.revokeObjectURL(link.href);
  notify("Laporan berhasil diekspor.");
}

function showIncident(id) {
  const item = workspaceIncidents().find((incident) => incident.id === id);
  if (!item) return;
  $("#modal-root")?.remove();
  const root = document.createElement("div");
  root.id = "modal-root";
  root.innerHTML = `<div class="modal-backdrop" data-close-modal><section class="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title"><div class="modal-top"><div><span class="eyebrow">INSIDEN · ${escapeHtml(item.id)}</span><h2 id="modal-title">${escapeHtml(item.table)} · komparasi ${escapeHtml(item.status.toLowerCase())}</h2><p>Terdeteksi ${escapeHtml(item.detected)} WIB · ${item.events} event digabung · pemilik ${escapeHtml(item.owner)}</p></div><button class="modal-close" data-close-modal aria-label="Tutup">×</button></div><div class="modal-facts">${severityBadge(item.severity)} ${badge(item.status)}<div class="detail-line"><span>Pemicu</span><b>${escapeHtml(item.issue)}</b></div><div class="detail-line"><span>Detail</span><b>${escapeHtml(item.detail)}</b></div><div class="detail-line"><span>Urutan</span><b>CTL → ANR → BASE (Hive)</b></div></div><div class="modal-actions"><button class="button primary" data-action="ack" data-id="${escapeHtml(item.id)}">✓ Akui insiden</button><button class="button" data-action="snooze" data-id="${escapeHtml(item.id)}">◷ Tunda 15 menit</button><button class="button" data-page="rekonsiliasi" data-table="${escapeHtml(item.table)}">Buka rekonsiliasi</button></div></section></div>`;
  document.body.append(root);
}

function filterTableRows() {
  const query = $("#table-search")?.value.toLowerCase() || "";
  const status = $("#table-status")?.value || "";
  const domain = $("#table-domain")?.value || "";
  const rows = workspaceTables().filter((item) => item.name.toLowerCase().includes(query) && (!status || item.status === status) && (!domain || item.domain === domain));
  const tbody = $("#monitor-table tbody");
  if (tbody) tbody.innerHTML = tableRows(rows);
  const count = document.querySelector(".table-foot span");
  if (count) count.textContent = `Menampilkan ${rows.length} dari ${workspaceTables().length} tabel`;
}

function filterIncidentRows(tab = "") {
  const query = $("#alert-search")?.value.toLowerCase() || "";
  const status = $("#alert-status")?.value || "";
  const severity = $("#alert-severity")?.value || "";
  const owner = $("#alert-owner")?.value || "";
  let rows = workspaceIncidents().filter((item) => `${item.id} ${item.table} ${item.issue} ${item.owner}`.toLowerCase().includes(query) && (!status || item.status === status) && (!severity || item.severity === severity) && (!owner || item.owner === owner));
  if (tab === "Aktif") rows = rows.filter((item) => !["Selesai", "Ditunda"].includes(item.status));
  if (tab === "Diakui") rows = rows.filter((item) => item.status === "Diakui");
  if (tab === "Selesai") rows = rows.filter((item) => item.status === "Selesai");
  const tbody = $("#incident-table tbody");
  if (tbody) tbody.innerHTML = incidentRows(rows);
  const count = document.querySelector(".table-foot span");
  if (count) count.textContent = `Menampilkan ${rows.length} dari ${workspaceIncidents().length} insiden`;
}

document.addEventListener("click", async (event) => {
  if (event.target.closest("#logout-button")) {
    try { await fetch("/api/auth/logout", { method: "POST" }); }
    finally { location.replace("/login"); }
    return;
  }
  const pageButton = event.target.closest("[data-page]");
  if (pageButton) {
    event.preventDefault();
    currentPage = pageButton.dataset.page;
    if (pageButton.dataset.table) selectedTable = pageButton.dataset.table;
    $("#modal-root")?.remove();
    render();
    if (currentPage === "accounts") loadAccounts();
    if (currentPage === "aturan" && !telegramStatus.loaded) loadTelegramStatus();
    window.scrollTo({ top: 0, behavior: "smooth" });
    return;
  }
  const incident = event.target.closest("[data-open-incident]");
  if (incident) { showIncident(incident.dataset.openIncident); return; }
  const table = event.target.closest("[data-select-table]");
  if (table) { selectedTable = table.dataset.selectTable; render(); return; }
  const tab = event.target.closest("[data-alert-tab]");
  if (tab) {
    document.querySelectorAll("[data-alert-tab]").forEach((button) => button.classList.toggle("active", button === tab));
    filterIncidentRows(tab.dataset.alertTab);
    return;
  }
  if ((event.target.matches("[data-close-modal]") && !event.target.closest(".modal")) || event.target.closest(".modal-close")) { $("#modal-root")?.remove(); return; }
  const action = event.target.closest("[data-action]");
  if (!action) return;
  try {
    if (action.dataset.action === "delete-monitor-account") {
      const username = action.dataset.username;
      if (!window.confirm(`Hapus akun Monitoring “${username}”? Riwayat aktivitasnya akan tetap tersimpan.`)) return;
      const result = await accountMutation(`/api/admin/users/${action.dataset.id}`, "DELETE", null);
      await loadAccounts();
      notify(result.message);
    } else if (action.dataset.action === "refresh-monitor-accounts") {
      await loadAccounts();
      notify("Daftar akun dan aktivitas diperbarui.");
    } else if (action.dataset.action === "check") {
      action.disabled = true;
      const result = await post("/api/admin/check");
      notify(`${result.message}; status server dan seluruh komparasi diperbarui.`);
    } else if (action.dataset.action === "telegram-test") {
      action.disabled = true;
      try {
        const result = await post("/api/admin/telegram/test");
        notify(result.message);
      } finally {
        action.disabled = !telegramStatus.configured;
      }
    } else if (action.dataset.action === "telegram-current") {
      action.disabled = true;
      try {
        const result = await post("/api/admin/telegram/current");
        notify(result.message);
      } finally {
        action.disabled = !telegramStatus.configured;
      }
    } else if (action.dataset.action === "ack") {
      const id = action.dataset.id;
      await post(`/api/admin/alerts/${encodeURIComponent(id)}/ack`);
      $("#modal-root")?.remove();
      notify(`${id} diakui dan tercatat.`);
    } else if (action.dataset.action === "snooze") {
      const id = action.dataset.id;
      await post(`/api/admin/alerts/${encodeURIComponent(id)}/snooze`);
      $("#modal-root")?.remove();
      notify(`${id} ditunda selama 15 menit.`);
    } else if (action.dataset.action === "export-alerts") exportCsv("alerts");
    else if (action.dataset.action === "export-tables") exportCsv("tables");
    else if (action.dataset.action === "save-rules") {
      const settings = {
        validation_rules: {
          comparisons: ["ctl_files - anr_files", "ctl_records - anr_records", "anr_files - base_files", "anr_records - base_records"],
          pass_condition: "all_deltas_zero",
        },
        alert_policy: { deduplication_key: "workspace + table + condition", cooldown_minutes: 15 },
        notification_routes: { email_smtp_configured: false, telegram_configured: telegramStatus.configured },
      };
      const result = await post("/api/admin/settings", settings);
      notify(result.message);
    } else if (action.dataset.action === "reload") loadData();
  } catch (error) { notify(error.message); }
});

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (form.id !== "monitor-account-create" && !form.matches(".account-edit-form")) return;
  event.preventDefault();
  try {
    const values = Object.fromEntries(new FormData(form));
    let result;
    if (form.id === "monitor-account-create") {
      result = await accountMutation("/api/admin/users", "POST", values);
      form.reset();
    } else {
      values.is_active = values.is_active === "true";
      result = await accountMutation(`/api/admin/users/${form.dataset.id}`, "PUT", values);
    }
    await loadAccounts();
    notify(result.message);
  } catch (error) {
    notify(error.message);
  }
});

document.addEventListener("input", (event) => {
  if (event.target.id === "table-search") filterTableRows();
  if (event.target.id === "alert-search") filterIncidentRows($("[data-alert-tab].active")?.dataset.alertTab || "");
});

document.addEventListener("change", (event) => {
  if (event.target.id === "workspace-select") {
    activeWorkspace = event.target.value;
    selectedTable = workspaceTables()[0]?.name || selectedTable;
    if (activeWorkspace === "all") currentPage = "ringkasan";
    else if (activeWorkspace === "server") currentPage = "pipeline";
    else if (["ctl-anr", "anr-base"].includes(activeWorkspace)) currentPage = "rekonsiliasi";
    else if (activeWorkspace === "pending-base") currentPage = "monitoring";
    render();
    return;
  }
  if (["table-status", "table-domain"].includes(event.target.id)) filterTableRows();
  if (["alert-status", "alert-severity", "alert-owner"].includes(event.target.id)) filterIncidentRows($("[data-alert-tab].active")?.dataset.alertTab || "");
  if (["reconcile-table", "pipeline-table"].includes(event.target.id)) {
    selectedTable = event.target.value;
    render();
  }
});

loadCurrentUser();
loadData();
loadTelegramStatus();
