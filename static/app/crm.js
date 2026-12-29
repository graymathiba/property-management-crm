/* Property CRM — Enterprise console.
  Covers: dashboard, properties/units, tenants, leases, invoices, payments,
  maintenance, appointments, chat, notifications, reports — with full editing. */
(function () {
  var API = "/api/v1";
  var token = localStorage.getItem("pm_token");
  var me = null;
  var users = null, properties = null, units = null;
  var view = "dashboard";
  var chat = { room: null, peer: null, timer: null, convs: [] };

  function $(sel, root) { return (root || document).querySelector(sel); }
  function esc(v) {
  return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) {
  return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
  });
  }
  function money(v) {
  var n = parseFloat(v); if (isNaN(n)) return "—";
  return "$" + n.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  function fdate(v) {
  if (!v) return "—";
  var s = String(v);
  return s.length > 10 ? s.slice(0, 16).replace("T", " ") : s;
  }
  function pill(v, overrides) {
  var keys = overrides || {};
  return '<span class="pill ' + (keys[v] || "info") + '">' + esc(String(v).replace(/_/g, " ")) + "</span>";
  }
  function toast(msg, kind) {
  var t = $("#toast");
  t.textContent = msg;
  t.className = "toast show" + (kind === "err" ? " bad" : kind === "ok" ? " good" : "");
  clearTimeout(t._h);
  t._h = setTimeout(function () { t.className = "toast"; }, 2600);
  }
  function listItems(data) {
  if (!data) return [];
  if (Array.isArray(data)) return data;
  return data.results || [];
  }
  function qs(p) {
  if (!p) return "";
  return (p[0] === "?" ? "" : "?") + p;
  }
  async function api(path, opts) {
  opts = opts || {};
  opts.headers = opts.headers || {};
  if (token) opts.headers["Authorization"] = "Bearer " + token;
  if (opts.body && typeof opts.body === "object") {
  opts.headers["Content-Type"] = "application/json";
  opts.body = JSON.stringify(opts.body);
  }
  var csrf = (document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/) || [])[1];
  if (csrf) opts.headers["X-CSRFToken"] = csrf;
  var res;
  try { res = await fetch(API + path, opts); }
  catch (e) { return { success: false, error: "Network error: " + e.message }; }
  var json = null;
  try { json = await res.json(); } catch (e) { json = {}; }
  json = json || {};
  if (res.status === 401 && !path.includes("/auth/login/")) {
  localStorage.removeItem("pm_token"); token = null; me = null;
  showAuth();
  return json;
  }
  return json;
  }
  function detail(res) { return (res && res.data) || {}; }
  function errText(res) {
  if (!res) return "Request failed";
  if (res.error) {
  var e = res.error;
  if (typeof e === "string") return e;
  var k = Object.keys(e || {})[0];
  if (k) return k + ": " + (Array.isArray(e[k]) ? e[k].join(", ") : e[k]);
  return JSON.stringify(e);
  }
  return "Backend error (" + (res.status || "") + ")";
  }

  /* ---------------- auth ---------------- */
  function showAuth() {
  $("#auth").classList.remove("hidden");
  $("#shell").classList.add("hidden");
  stopChat();
  }
  function showApp() {
  $("#auth").classList.add("hidden");
  $("#shell").classList.remove("hidden");
  }
  $("#loginForm").addEventListener("submit", async function (e) {
  e.preventDefault();
  var btn = $("#loginBtn");
  btn.disabled = true; btn.textContent = "Signing in…";
  $("#loginErr").textContent = "";
  var res = await api("/auth/login/", {
  method: "POST",
  body: { email: $("#email").value.trim(), password: $("#password").value }
  });
  btn.disabled = false; btn.textContent = "Sign in";
  if (res.success) {
  token = res.data.tokens.access;
  localStorage.setItem("pm_token", token);
  me = res.data.user;
  showApp();
  boot();
  } else {
  $("#loginErr").textContent = errText(res) || "Login failed";
  }
  });
  $("#logoutBtn").addEventListener("click", function () {
  localStorage.removeItem("pm_token"); token = null; me = null;
  stopChat(); showAuth();
  });

  /* ---------------- theme ---------------- */
  function applyBody() {
  document.body.classList.toggle("light", localStorage.getItem("pm_theme") === "light");
  $("#themeBtn").textContent = localStorage.getItem("pm_theme") === "light" ? "Dark" : "Light";
  }
  $("#themeBtn").addEventListener("click", function () {
  localStorage.setItem("pm_theme", localStorage.getItem("pm_theme") === "light" ? "dark" : "light");
  applyBody();
  });

  /* ---------------- navigation ---------------- */
  var TITLES = {
  dashboard: ["Dashboard", "Portfolio overview"],
  properties: ["Properties", "Portfolio & buildings"],
  units: ["Units", "Rentable units"],
  tenants: ["Tenants & Users", "People directory"],
  leases: ["Leases", "Agreements"],
  invoices: ["Invoices", "Billing"],
  payments: ["Payments", "Collections"],
  maintenance: ["Maintenance", "Work orders"],
  appointments: ["Appointments", "Schedule"],
  chat: ["Chat", "Instant messaging"],
  notifications: ["Notifications", "Inbox"],
  reports: ["Reports", "Analytics"]
  };
  var CAN_CREATE = { properties: "property", units: "unit", leases: "lease", maintenance: "ticket", appointments: "appointment", invoices: null };
  var NAV = ["dashboard", "properties", "units", "tenants", "leases", "invoices", "payments", "maintenance", "appointments", "chat", "notifications", "reports"];
  document.querySelectorAll(".nav[data-view]").forEach(function (el) {
  el.addEventListener("click", function () { goto(el.getAttribute("data-view")); });
  });
  function goto(v) {
  if (NAV.indexOf(v) < 0) return;
  view = v;
  document.querySelectorAll(".nav").forEach(function (n) { n.classList.toggle("active", n.getAttribute("data-view") === v); });
  $("#viewTitle").textContent = TITLES[v][0];
  $("#viewSub").textContent = TITLES[v][1];
  var nc = CAN_CREATE[v];
  var nb = $("#newBtn");
  nb.style.display = nc ? "inline-block" : "none";
  nb.textContent = "New " + nc;
  if (v !== "chat") stopChat();
  load();
  }
  async function load() {
  var v = view;
  var fn = {
  dashboard: renderDashboard, properties: renderProperties, units: renderUnits,
  tenants: renderTenants, leases: renderLeases, invoices: renderInvoices,
  payments: renderPayments, maintenance: renderMaintenance, appointments: renderAppointments,
  chat: renderChat, notifications: renderNotifications, reports: renderReports
  }[v];
  if (!fn) return;
  $("#view").innerHTML = '<div style="padding:40px;color:var(--muted)">Loading ' + esc(TITLES[v][0]) + "…</div>";
  await fn();
  }
  $("#refreshBtn").addEventListener("click", function () { refreshData(); });
  function refreshData() {
  users = null; properties = null; units = null;
  load();
  }
  $("#newBtn").addEventListener("click", function () { newFor(view); });

  /* ---------------- data ---------------- */
  async function getUsers() {
  if (users) return users;
  var res = await api("/users/?page_size=300&ordering=name");
  users = listItems(detail(res));
  return users;
  }
  async function getProperties() {
  if (properties) return properties;
  var res = await api("/properties/?page_size=200&ordering=name");
  properties = listItems(detail(res));
  return properties;
  }
  async function getUnits() {
  if (units) return units;
  var res = await api("/units/?page_size=500&ordering=unit_number");
  units = listItems(detail(res));
  return units;
  }
  function byRole(items, names) {
  var map = {};
  (items || []).forEach(function (u) { map[u.id] = u; });
  return (items || []).filter(function (u) {
  var r = String(u.role_name || "").toLowerCase();
  return names.some(function (n) { return r === n; });
  });
  }
  function displayRole(u) { return u.role_name || u.role || "user"; }

  /* ---------------- dashboard ---------------- */
  async function renderDashboard() {
  var res = await api("/reports/dashboard/");
  var d = detail(res);
  var occ = d.occupancy || {};
  var inv = d.invoices || {};
  var mt = d.maintenance || {};
  $("#view").innerHTML = `
  <div class="grid grid3">
  ${kpi("Properties", d.properties ?? "—", "")}
  ${kpi("Units", d.units ?? "—", "")}
  ${kpi("Tenants", d.tenants ?? "—", "")}
  ${kpi("Collected (total)", money(d.collected_total), "")}
  ${kpi("Collected (month)", money(d.collected_this_month), "")}
  ${kpi("Outstanding", money(inv.outstanding), "")}
  ${kpi("Occupied units", occ.occupied + " / " + (occ.total_units || 0) + " (" + Math.round((occ.occupancy_rate || 0) * 100) + "%)", "")}
  ${kpi("Maintenance open", mt.open ?? "—", "")}
  ${kpi("Urgent tickets", mt.urgent_open ?? "—", "")}
  </div>
  <div class="panel" style="margin-top:12px">
  <div class="panel-head"><b>Leases by status</b></div>
  <div class="panel-body" style="display:flex;gap:8px;flex-wrap:wrap">${statusPills(d.leases)}</div>
  </div>
  <div class="panel" style="margin-top:12px">
  <div class="panel-head"><b>Actions</b></div>
  <div class="panel-body row">
  <button class="btn ghost" data-cmd="nav" data-view="properties">Manage properties</button>
  <button class="btn ghost" data-cmd="nav" data-view="maintenance">Open tickets</button>
  <button class="btn ghost" data-cmd="nav" data-view="chat">Open chat</button>
  <button class="btn ghost" data-cmd="nav" data-view="reports">Run reports</button>
  </div>
  </div>`;
  }
  function kpi(label, value, icon) {
  return `<div class="kpi"><div style="font-size:18px">${icon}</div><div class="k">${esc(label)}</div><div class="v">${value}</div></div>`;
  }
  function statusPills(counts) {
  if (!counts) return "";
  var out = [];
  Object.keys(counts).forEach(function (k) { out.push(pill(k) + " <b>" + counts[k] + "</b>"); });
  return out.join("&nbsp; ") || "—";
  }

  /* ---------------- records (tables) ---------------- */
  function table(headers, rows, empty) {
  if (!rows.length) {
  return '<div class="panel"><div class="panel-body" style="color:var(--muted)">' + esc(empty || "No records") + "</div></div>";
  }
  var th = headers.map(function (h) { return "<th>" + esc(h.label) + "</th>"; }).join("");
  var tr = rows.map(function (r) {
  return "<tr>" + headers.map(function (h) { return "<td>" + (h.html ? h.html(r) : esc(r[h.key])) + "</td>"; }).join("") + "</tr>";
  }).join("");
  return '<div class="panel"><div style="overflow:auto"><table><thead><tr>' + th + "</tr></thead><tbody>" + tr + "</tbody></table></div></div>";
  }

  /* ---------------- properties ---------------- */
  async function renderProperties() {
  var props = await getProperties();
  $("#view").innerHTML = table(
  [
  { label: "Name", html: function (p) { return `<b>${esc(p.name)}</b>`; } },
  { label: "Address", html: function (p) { return esc([p.city, p.state, p.country].filter(Boolean).join(", ") || p.address_line); } },
  { label: "Manager", html: function (p) { return esc(p.manager ? p.manager.name : "—"); } },
  { label: "Units", html: function (p) { return p.units_count ?? "—"; } },
  { label: "Actions", html: function (p) {
  return `<button class="btn ghost" data-cmd="edit" data-type="property" data-id="${esc(p.id)}">Edit</button> ` +
  `<button class="btn ghost" data-cmd="prop-units" data-id="${esc(p.id)}"> Units</button>`;
  } }
  ],
  props, "No properties yet — click New Property."
  );
  }
  function unitRowActions(u) {
  return `<button class="btn ghost" data-cmd="edit" data-type="unit" data-id="${esc(u.id)}">Edit</button>`;
  }

  /* ---------------- units ---------------- */
  async function renderUnits() {
  var us = await getUnits();
  $("#view").innerHTML = table(
  [
  { label: "Unit", html: function (u) { return `<b>${esc(u.unit_number)}</b>`; } },
  { label: "Property", html: function (u) { return esc(u.property_name); } },
  { label: "Rent", html: function (u) { return money(u.rent_amount); } },
  { label: "Status", html: function (u) { return pill(u.status, { occupied: "ok", vacant: "warn", maintenance: "danger" }); } },
  { label: "Beds/Baths", html: function (u) { return (u.bedrooms ?? "—") + " / " + (u.bathrooms ?? "—"); } },
  { label: "Area", html: function (u) { return u.area_sqft ? esc(u.area_sqft) + " sqft" : "—"; } },
  { label: "Actions", html: unitRowActions }
  ],
  us, "No units yet."
  );
  }

  /* ---------------- tenants ---------------- */
  async function renderTenants() {
  var us = await getUsers();
  var rows = (us || []).map(function (u) {
  return {
  name: u.name, email: u.email, role: displayRole(u), is_staff: u.is_staff
  };
  });
  var rowsHtml = rows.map(function (u) {
  return `<tr><td><b>${esc(u.name)}</b></td><td>${esc(u.email)}</td>` +
  `<td>${pill(u.role, { "property manager": "info", "tenant": "ok" })}</td></tr>`;
  }).join("");
  var agg = {};
  rows.forEach(function (r) { agg[r.role] = (agg[r.role] || 0) + 1; });
  var summary = Object.keys(agg).map(function (k) {
  return `<div class="kpi"><div class="k">${esc(k)}</div><div class="v">${agg[k]}</div></div>`;
  }).join("");
  $("#view").innerHTML = `
  <div class="grid grid3" style="margin-bottom:12px">${summary}</div>
  <div class="panel"><div style="overflow:auto"><table>
  <thead><tr><th>Name</th><th>Email</th><th>Role</th></tr></thead>
  <tbody>${rowsHtml}</tbody></table></div></div>`;
  }

  /* ---------------- leases ---------------- */
  async function renderLeases() {
  var res = await api("/leases/?page_size=200&ordering=start_date");
  var leases = listItems(detail(res));
  $("#view").innerHTML = table(
  [
  { label: "Tenant", html: function (l) { return esc(l.tenant && l.tenant.user ? l.tenant.user.name : (l.tenant ? l.tenant.name : "—")); } },
  { label: "Property / Unit", html: function (l) { return esc((l.property_name || "—") + " / " + (l.unit_number || "—")); } },
  { label: "Rent", html: function (l) { return money(l.rent_amount); } },
  { label: "Period", html: function (l) { return fdate(l.start_date).slice(0, 10) + " -> " + fdate(l.end_date).slice(0, 10); } },
  { label: "Status", html: function (l) { return pill(l.status, { active: "ok", draft: "warn", terminated: "danger", expired: "danger", renewed: "info" }); } },
  { label: "Actions", html: leaseActions }
  ],
  leases, "No leases yet."
  );
  }
  function leaseActions(l) {
  var b = `<button class="btn ghost" data-cmd="edit" data-type="lease" data-id="${esc(l.id)}">Edit</button>`;
  if (l.status === "draft") b += `<button class="btn" data-cmd="lease-activate" data-id="${esc(l.id)}">Activate</button>`;
  if (l.status === "active" || l.status === "draft") b += `<button class="btn ghost" data-cmd="lease-terminate" data-id="${esc(l.id)}">Terminate</button> `;
  return b;
  }

  /* ---------------- invoices ---------------- */
  async function renderInvoices() {
  var res = await api("/invoices/?page_size=200&ordering=-created_at");
  var invs = listItems(detail(res));
  $("#view").innerHTML = table(
  [
  { label: "Tenant", html: function (i) { return esc(i.tenant && i.tenant.user ? i.tenant.user.name : "—"); } },
  { label: "Amount", html: function (i) { return money(i.amount); } },
  { label: "Paid", html: function (i) { return money(i.amount_paid); } },
  { label: "Balance", html: function (i) { return money(i.balance); } },
  { label: "Due", html: function (i) { return fdate(i.due_date).slice(0, 10); } },
  { label: "Status", html: function (i) { return pill(i.status, { issued: "info", paid: "ok", overdue: "danger", draft: "warn" }); } },
  { label: "Actions", html: function (i) {
  var b = "";
  if (i.status === "draft") b += `<button class="btn" data-cmd="invoice-issue" data-id="${esc(i.id)}">Issue</button> `;
  if (i.status !== "paid") b += `<button class="btn ghost" data-cmd="invoice-pay" data-id="${esc(i.id)}">Record payment</button> `;
  if (i.status !== "paid") b += `<button class="btn ghost" data-cmd="invoice-checkout" data-id="${esc(i.id)}">Checkout</button> `;
  return b;
  } }
  ],
  invs, "No invoices yet — generate them from a lease."
  );
  }

  /* ---------------- payments ---------------- */
  async function renderPayments() {
  var res = await api("/payments/?page_size=200&ordering=-created_at");
  var pays = listItems(detail(res));
  $("#view").innerHTML = table(
  [
  { label: "Tenant", html: function (p) { return esc(p.tenant_name || "—"); } },
  { label: "Amount", html: function (p) { return money(p.amount); } },
  { label: "Date", html: function (p) { return fdate(p.payment_date).slice(0, 10); } },
  { label: "Method", html: function (p) { return esc(p.method || p.gateway || "—"); } },
  { label: "Reference", html: function (p) { return esc(p.reference || "—"); } },
  { label: "Status", html: function (p) { return pill(p.status, { success: "ok", pending: "warn", failed: "danger" }); } }
  ],
  pays, "No payments yet."
  );
  }

  /* ---------------- maintenance ---------------- */
  var TICKET_STATUS = ["open", "assigned", "in_progress", "resolved", "closed", "cancelled"];
  async function renderMaintenance() {
  var res = await api("/tickets/?page_size=200&ordering=-created_at");
  var tickets = listItems(detail(res));
  var assignees = byRole(await getUsers(), ["property manager", "support", "superadmin", "super admin"]);
  var assignMap = {};
  assignees.forEach(function (a) { assignMap[a.id] = a; });

  $("#view").innerHTML = table(
  [
  { label: "Ticket", html: function (t) { return `<b>${esc(t.title)}</b>`; } },
  { label: "Property / Unit", html: function (t) { return esc((t.property_name || "—") + " / " + (t.unit_number || "—")); } },
  { label: "Priority", html: function (t) { return pill(t.priority, { low: "info", medium: "", high: "warn", urgent: "danger" }); } },
  { label: "Assignee", html: function (t) { return esc(t.assigned_to ? t.assigned_to.name : "Unassigned"); } },
  { label: "Status", html: function (t) {
  var opts = TICKET_STATUS.map(function (s) {
  return `<option value="${s}" ${t.status === s ? "selected" : ""}>${s.replace(/_/g, " ")}</option>`;
  }).join("");
  return `<select class="tick-status" data-ticket="${esc(t.id)}" data-cmd="ticket-status">${opts}</select>`;
  } },
  { label: "Assign", html: function (t) {
  var opts = assignmentOptions(assignMap, t.assigned_to);
  return `<select class="tick-assign" data-ticket="${esc(t.id)}" data-cmd="ticket-assign">${opts}</select>`;
  } },
  { label: "Opened", html: function (t) { return fdate(t.created_at).slice(0, 10); } },
  { label: "Actions", html: function (t) {
  return `<button class="btn ghost" data-cmd="ticket-cancel" data-id="${esc(t.id)}">Cancel</button>`;
  } }
  ],
  tickets, "No maintenance tickets."
  );
  }
  function assignmentOptions(assignMap, current) {
  var opts = ['<option value="">— Unassigned —</option>'];
  Object.keys(assignMap).forEach(function (id) {
  var a = assignMap[id];
  opts.push(`<option value="${esc(id)}" ${current && current.id === id ? "selected" : ""}>${esc(a.name)}</option>`);
  });
  return opts.join("");
  }

  /* ---------------- appointments ---------------- */
  async function renderAppointments() {
  var res = await api("/appointments/?page_size=200&ordering=date");
  var apps = listItems(detail(res));
  $("#view").innerHTML = table(
  [
  { label: "Title", html: function (a) { return `<b>${esc(a.title)}</b>`; } },
  { label: "Type", html: function (a) { return pill(a.type, { viewing: "info", inspection: "", maintenance: "warn" }); } },
  { label: "When", html: function (a) { return fdate(a.date); } },
  { label: "Property / Unit", html: function (a) { return esc((a.property_name || "—") + " / " + (a.unit_number || "—")); } },
  { label: "Assigned", html: function (a) { return esc(a.assigned_to ? a.assigned_to.name : "—"); } },
  { label: "Status", html: function (a) { return pill(a.status, { scheduled: "", confirmed: "ok", completed: "info", cancelled: "danger" }); } }
  ],
  apps, "No appointments."
  );
  }

  /* ---------------- notifications ---------------- */
  async function renderNotifications() {
  var res = await api("/notifications/?page_size=100&ordering=-created_at");
  var notes = listItems(detail(res));
  var body = notes.map(function (n) {
  return `<div class="panel" style="margin-bottom:8px;${n.read_status ? "opacity:.6" : "border-color:var(--brand)"}">
  <div class="panel-body row" style="justify-content:space-between">
  <div>
  <div><b>${esc(n.title)}</b> ${pill(n.type || "info")}</div>
  <div style="color:var(--muted);font-size:12px">${esc(n.message || "")}</div>
  <div style="color:var(--muted);font-size:11px">${fdate(n.created_at)}</div>
  </div>
  <button class="btn ghost" data-cmd="note-read" data-id="${esc(n.id)}" ${n.read_status ? "disabled" : ""}>${n.read_status ? "Read" : "Mark read"}</button>
  </div></div>`;
  }).join("");
  $("#view").innerHTML = `
  <div class="panel"><div class="panel-head"><b>Notifications</b>
  <button class="btn ghost" data-cmd="note-readall">Mark all read</button></div>
  <div class="panel-body">${body || '<div style="color:var(--muted)">No notifications.</div>'}</div></div>`;
  }

  /* ---------------- reports ---------------- */
  async function renderReports() {
  var parts = [];
  var rev = await api("/reports/revenue/?interval=month");
  var rv = detail(rev);
  parts.push(`
  <div class="panel"><div class="panel-head"><b>Revenue (monthly)</b>
  <div class="row">
  <input id="repFrom" type="date" style="width:150px">
  <input id="repTo" type="date" style="width:150px">
  <select id="repInterval" style="width:120px">
  <option value="day">Day</option><option value="week">Week</option><option value="month" selected>Month</option>
  </select>
  <button class="btn" data-cmd="revenue-run">Apply</button>
  </div></div>
  <div class="panel-body">${revHtml(rv)}</div></div>`);
  var occ = await api("/reports/occupancy/");
  var od = detail(occ);
  if (od.items && od.items.length) {
  var occRows = od.items.map(function (i) {
  return `<tr><td><b>${esc(i.name)}</b></td><td>${i.total_units}</td><td>${i.occupied}</td><td>${i.vacant}</td><td>${Math.round((i.occupancy_rate || 0) * 100)}%</td></tr>`;
  }).join("");
  parts.push(`<div class="panel"><div class="panel-head"><b>Occupancy by property</b></div><div style="overflow:auto"><table><thead><tr><th>Property</th><th>Units</th><th>Occupied</th><th>Vacant</th><th>Rate</th></tr></thead><tbody>${occRows}</tbody></table></div></div>`);
  }
  var arr = await api("/reports/arrears/");
  var ad = detail(arr);
  if (ad.top_debtors && ad.top_debtors.length) {
  var dc = ad.top_debtors.map(function (r) {
  return `<tr><td>${esc(r.tenant_name)}</td><td>${money(r.outstanding)}</td></tr>`;
  }).join("");
  parts.push(`<div class="panel"><div class="panel-head"><b>Top debtors — total ${money(ad.total_outstanding)}</b></div><div style="overflow:auto"><table><thead><tr><th>Tenant</th><th>Outstanding</th></tr></thead><tbody>${dc}</tbody></table></div></div>`);
  }
  var mt = await api("/reports/maintenance/");
  var md = detail(mt);
  if (md && (md.status_counts || md.priority_counts)) {
  parts.push(`
  <div class="grid grid2">
  <div class="panel"><div class="panel-head"><b>Maintenance by status</b></div><div class="panel-body">${statusPills(md.status_counts)}</div></div>
  <div class="panel"><div class="panel-head"><b>By priority</b></div><div class="panel-body">${statusPills(md.priority_counts)}</div></div>
  </div>`);
  }
  $("#view").innerHTML = '<div class="grid">' + parts.join("") + "</div>";
  }
  function revHtml(rv) {
  if (!rv.points || !rv.points.length) return '<div style="color:var(--muted)">No revenue yet.</div>';
  var max = Math.max.apply(null, rv.points.map(function (p) { return p.amount || 0; })) || 1;
  var bars = rv.points.map(function (p) {
  var h = Math.max(6, Math.round(((p.amount || 0) / max) * 120));
  return `<div style="flex:1;display:flex;flex-direction:column;align-items:center;gap:4px">
  <div style="font-size:11px;color:var(--muted)">${money(p.amount)}</div>
  <div style="width:100%;max-width:46px;height:${h}px;background:linear-gradient(180deg,var(--brand),var(--brand2));border-radius:6px 6px 0 0"></div>
  <div style="font-size:11px;color:var(--muted)">${esc(String(p.period).slice(0, 10))}</div></div>`;
  }).join("");
  var methods = rv.by_method ? Object.keys(rv.by_method).map(function (m) {
  return pill(m, { cash: "ok", card: "info", mobile_money: "warn" }) + " " + money(rv.by_method[m]);
  }).join(" ") : "";
  return `<div style="display:flex;align-items:flex-end;gap:6px;min-height:150px;border-bottom:1px solid var(--line);padding-bottom:6px">${bars}</div>
  <div style="margin-top:10px" class="row"><b>Total:</b> ${money(rv.total)}</div>
  <div style="margin-top:6px" class="row">${methods}</div>`;
  }

  /* ---------------- chat ---------------- */
  async function renderChat() {
  stopChat();
  var res = await api("/chat/conversations/");
  chat.convs = detail(res) || [];
  var meId = me ? me.id : null;
  var items = chat.convs.map(function (c) {
  var p = c.peer || {};
  var last = c.lastMessage || {};
  var isMe = last.senderId === meId;
  var self = meId && c.roomId && chat.room && chat.room.roomId === c.roomId;
  return `<div class="chat-thread-item" data-cmd="chat-open" data-room="${esc(c.roomId)}" data-peer="${esc(p.id)}"
  style="padding:10px;border-bottom:1px solid var(--line);cursor:pointer;${self ? "background:var(--hover)" : ""}">
  <div class="row" style="justify-content:space-between">
  <b>${esc(p.name || "Unknown")}</b>
  ${c.unreadCount ? `<span class="pill danger">${c.unreadCount}</span>` : ""}
  </div>
  <div style="color:var(--muted);font-size:12px">${isMe ? "You: " : ""}${esc(last.content || "")}</div>
  <div style="color:var(--muted);font-size:11px">${fdate(last.timestamp)}</div>
  </div>`;
  }).join("") || '<div style="padding:14px;color:var(--muted)">No conversations. Start one below.</div>';
  $("#view").innerHTML = `
  <div class="panel chat-panel">
  <div class="panel-head"><b>Messages</b>
  <button class="btn" data-cmd="chat-new">+ New chat</button></div>
  <div style="display:grid;grid-template-columns:300px 1fr;min-height:440px">
  <div class="chat-list">${items}
  <div style="padding:10px"><input id="chatSearch" placeholder="Search people…" style="margin-bottom:6px">
  <button class="btn ghost" data-cmd="chat-search">Search</button></div>
  </div>
  <div id="chatThread" style="display:flex;flex-direction:column">
  <div class="panel-head" id="chatTitle" style="border-bottom:1px solid var(--line)">Select a conversation</div>
  <div id="chatMsgs" class="chat-thread"></div>
  <div class="chat-input" id="chatSendRow" style="display:none">
  <input id="chatMsg" placeholder="Type a message…">
  <button class="btn" data-cmd="chat-send">Send</button>
  </div>
  </div>
  </div>
  </div>`;
  if (chat.room && chat.room.roomId) openChat(chat.room.roomId, chat.room.peerId);
  }
  function stopChat() {
  if (chat.timer) { clearInterval(chat.timer); chat.timer = null; }
  }
  async function openChat(room, peerId) {
  chat.room = { roomId: room, peerId: peerId };
  stopChat();
  await loadChatThread();
  chat.timer = setInterval(loadChatThread, 3500);
  }
  async function loadChatThread() {
  var msgs = $("#chatMsgs"), title = $("#chatTitle");
  if (!msgs) { stopChat(); return; }
  var res = await api("/chat/rooms/" + chat.room.roomId + "/messages/?limit=60");
  var d = detail(res);
  var room = d.roomId || chat.room.roomId;
  var list = d.messages || [];
  var meId = me ? me.id : null;
  var peerName = chat.room.peerName;
  if (title) title.innerHTML = `<b>${esc(peerName || "Conversation")}</b>`;
  var html = list.map(function (m) {
  var mine = m.senderId === meId;
  return `<div class="msg ${mine ? "me" : ""}" style="width:fit-content">
  ${esc(m.content || "")}
  <div class="meta">${esc(m.sender ? m.sender.name : "?")}  ·  ${fdate(m.timestamp)}${m.reactions ? "  ·  " + esc(appJson(m.reactions)) : ""}</div>
  </div>`;
  }).join("") || '<div style="color:var(--muted);text-align:center;margin-top:40px">No messages yet.</div>';
  msgs.innerHTML = html;
  msgs.scrollTop = msgs.scrollHeight;
  if (room) api("/chat/rooms/" + room + "/read/", { method: "POST" });
  $("#chatSendRow").style.display = "flex";
  if (chat.room.peerName === undefined && chat.room.peerId) {
  var p = chat.convs.filter(function (c) { return String(c.peerId) === String(chat.room.peerId); })[0];
  chat.room.peerName = p && p.peer ? p.peer.name : "Peer";
  if (title) title.innerHTML = `<b>${esc(chat.room.peerName)}</b>`;
  }
  }
  function appJson(o) { try { return JSON.stringify(o); } catch (e) { return ""; } }

  /* ---------------- modal + forms ---------------- */
  function openModal(inner) {
  var root = $("#modalRoot");
  root.innerHTML = `<div class="modal-backdrop" data-cmd="modal-close"><div class="modal" data-cmd="no-close">${inner}</div></div>`;
  root.classList.remove("hidden");
  }
  function closeModal() { $("#modalRoot").innerHTML = ""; $("#modalRoot").classList.add("hidden"); }

  function formFields(spec) {
  return spec.map(function (f) {
  if (f.type === "select") {
  var opts = '<option value="">— select —</option>' + (f.options || []).map(function (o) {
  return `<option value="${esc(o.value)}" ${String(o.value) === String(f.value || "") ? "selected" : ""}>${esc(o.label)}</option>`;
  }).join("");
  return `<label>${esc(f.label)}</label><select name="${esc(f.name)}" ${f.required ? "required" : ""}>${opts}</select>`;
  }
  if (f.type === "textarea") {
  return `<label>${esc(f.label)}</label><textarea name="${esc(f.name)}" rows="3">${esc(f.value || "")}</textarea>`;
  }
  return `<label>${esc(f.label)}</label><input type="${f.type || "text"}" name="${esc(f.name)}" value="${esc(f.value || "")}" ${f.required ? "required" : ""}>`;
  }).join("");
  }
  function openForm(opts) {
  closeModal();
  var html = `
  <div class="panel-head"><b>${esc(opts.title)}</b><button class="iconbtn" data-cmd="modal-close">×</button></div>
  <form data-form="${esc(opts.target)}" data-method="${opts.method}" data-id="${esc(opts.id || "")}">
  <div class="panel-body">
  ${formFields(opts.fields)}
  <div class="row" style="margin-top:12px">
  <button class="btn" type="submit">Save</button>
  <button class="btn ghost" type="button" data-cmd="modal-close">Cancel</button>
  </div>
  <div class="form-err err"></div>
  </div></form>`;
  openModal(html);
  }

  /* ---------------- new record ---------------- */
  async function newFor(v) {
  if (v === "property") return propertyForm();
  if (v === "unit") return unitForm();
  if (v === "lease") return leaseForm();
  if (v === "maintenance") return ticketForm();
  if (v === "appointment") return appointmentForm();
  toast("Creating that isn’t wired in the API.", "err");
  }
  async function propertyForm(p) {
  var managers = byRole(await getUsers(), ["property manager", "superadmin", "super admin"]);
  var opts = p && openForm({
  title: "Edit Property", method: "PATCH", id: p.id, target: "property",
  fields: [
  { name: "name", label: "Name", value: p.name, required: true },
  { name: "address_line", label: "Address", value: p.address_line },
  { name: "city", label: "City", value: p.city },
  { name: "state", label: "State / Region", value: p.state },
  { name: "country", label: "Country", value: p.country },
  { name: "postal_code", label: "Postal code", value: p.postal_code },
  { name: "description", label: "Description", type: "textarea", value: p.description },
  { name: "manager_id", label: "Manager", type: "select", value: p.manager_id || "", options: managers.map(function (m) { return { value: m.id, label: m.name }; }) }
  ]
  });
  if (!p) openForm({
  title: "New Property", method: "POST", target: "property",
  fields: [
  { name: "name", label: "Name", required: true },
  { name: "address_line", label: "Address" },
  { name: "city", label: "City" },
  { name: "state", label: "State / Region" },
  { name: "country", label: "Country" },
  { name: "postal_code", label: "Postal code" },
  { name: "description", label: "Description", type: "textarea" },
  { name: "manager_id", label: "Manager", type: "select", options: managers.map(function (m) { return { value: m.id, label: m.name }; }) }
  ]
  });
  }
  async function unitForm(u) {
  var props = await getProperties();
  var pops = props.map(function (p) { return { value: p.id, label: p.name }; });
  if (u) {
  openForm({
  title: "Edit Unit", method: "PATCH", id: u.id, target: "unit",
  fields: [
  { name: "unit_number", label: "Unit number", value: u.unit_number, required: true },
  { name: "rent_amount", label: "Rent amount", type: "number", value: u.rent_amount, required: true },
  { name: "status", label: "Status", type: "select", value: u.status, options: ["vacant", "occupied", "maintenance"].map(function (s) { return { value: s, label: s }; }) },
  { name: "type", label: "Type", value: u.type },
  { name: "bedrooms", label: "Bedrooms", type: "number", value: u.bedrooms },
  { name: "bathrooms", label: "Bathrooms", type: "number", value: u.bathrooms },
  { name: "area_sqft", label: "Area (sqft)", type: "number", value: u.area_sqft }
  ]
  });
  return;
  }
  openForm({
  title: "New Unit", method: "POST", target: "unit",
  fields: [
  { name: "property_id", label: "Property", type: "select", required: true, options: pops },
  { name: "unit_number", label: "Unit number", required: true },
  { name: "rent_amount", label: "Rent amount", type: "number", required: true },
  { name: "status", label: "Status", type: "select", value: "vacant", options: ["vacant", "occupied", "maintenance"].map(function (s) { return { value: s, label: s }; }) },
  { name: "type", label: "Type" },
  { name: "bedrooms", label: "Bedrooms", type: "number" },
  { name: "bathrooms", label: "Bathrooms", type: "number" },
  { name: "area_sqft", label: "Area (sqft)", type: "number" }
  ]
  });
  }
  async function leaseForm(l) {
  var us = await getUsers();
  var tenants = us.filter(function (u) { return String(u.role_name || "").toLowerCase() === "tenant"; });
  var unitsU = await getUnits();
  var tOpts = tenants.map(function (u) { return { value: u.id, label: u.name + " (" + u.email + ")" }; });
  var uOpts = unitsU.map(function (x) { return { value: x.id, label: x.property_name + " — " + x.unit_number }; });
  var base = [
  { name: "tenant_id", label: "Tenant", type: "select", required: true, options: tOpts, value: l ? l.tenant_id || (l.tenant && l.tenant.user && l.tenant.user.id) : "" },
  { name: "unit_id", label: "Unit", type: "select", required: true, options: uOpts, value: l ? l.unit_id : "" },
  { name: "start_date", label: "Start date", type: "date", value: l ? (l.start_date || "").slice(0, 10) : "" },
  { name: "end_date", label: "End date", type: "date", value: l ? (l.end_date || "").slice(0, 10) : "" },
  { name: "rent_amount", label: "Rent amount", type: "number", value: l ? l.rent_amount : "", required: true },
  { name: "deposit_amount", label: "Deposit", type: "number", value: l ? l.deposit_amount : "" },
  { name: "terms", label: "Terms", type: "textarea", value: l ? l.terms : "" }
  ];
  openForm({
  title: l ? "Edit Lease" : "New Lease",
  method: l ? "PATCH" : "POST", id: l ? l.id : "", target: "lease",
  fields: base
  });
  }
  async function ticketForm(t) {
  var unitsU = await getUnits();
  var uOpts = unitsU.map(function (x) { return { value: x.id, label: x.property_name + " — " + x.unit_number }; });
  var opts = [
  { name: "unit_id", label: "Unit", type: "select", required: true, options: uOpts, value: t ? t.unit_id : "" },
  { name: "title", label: "Title", required: true, value: t ? t.title : "" },
  { name: "description", label: "Description", type: "textarea", required: true, value: t ? t.description : "" },
  { name: "priority", label: "Priority", type: "select", value: (t ? t.priority : "medium"), options: ["low", "medium", "high", "urgent"].map(function (s) { return { value: s, label: s }; }) }
  ];
  openForm({ title: "Open Maintenance Ticket", method: "POST", target: "ticket", fields: opts });
  }
  async function appointmentForm(a) {
  var us = await getUsers();
  var props = await getProperties();
  var staff = byRole(us, ["property manager", "support", "superadmin", "super admin"]);
  openForm({
  title: "New Appointment", method: "POST", target: "appointment",
  fields: [
  { name: "property_id", label: "Property", type: "select", required: true, options: props.map(function (p) { return { value: p.id, label: p.name }; }) },
  { name: "title", label: "Title", required: true },
  { name: "type", label: "Type", type: "select", value: "viewing", options: ["viewing", "inspection", "maintenance", "meeting"].map(function (s) { return { value: s, label: s }; }) },
  { name: "date", label: "Date & time", type: "datetime-local", required: true },
  { name: "duration_minutes", label: "Duration (min)", type: "number", value: 30 },
  { name: "assigned_to", label: "Assign to", type: "select", required: true, options: staff.map(function (u) { return { value: u.id, label: u.name }; }) },
  { name: "notes", label: "Notes", type: "textarea" }
  ]
  });
  }

  /* ---------------- form submit (all CRUD) ---------------- */
  document.addEventListener("submit", async function (e) {
  var form = e.target.closest("[data-form]");
  if (!form) return;
  var type = form.getAttribute("data-form");
  if (type === "invoice-pay" || type === "invoice-checkout") return;
  e.preventDefault();
  var type = form.getAttribute("data-form");
  var method = form.getAttribute("data-method") || "POST";
  var id = form.getAttribute("data-id");
  var body = {};
  var fd = new FormData(form);
  fd.forEach(function (v, k) { body[k] = v; });
  ["area_sqft", "bedrooms", "bathrooms", "duration_minutes"].forEach(function (n) {
  if (body[n] !== undefined && body[n] !== "") body[n] = Number(body[n]);
  });
  var res;
  var path;
  if (type === "property") path = method === "PATCH" ? "/properties/" + id + "/" : "/properties/";
  else if (type === "unit")
  path = method === "PATCH" ? "/units/" + id + "/" : "/properties/" + body.property_id + "/units/";
  else if (type === "lease") path = method === "PATCH" ? "/leases/" + id + "/" : "/leases/";
  else if (type === "ticket") path = "/tickets/";
  else if (type === "appointment") path = "/appointments/";
  else { toast("Unhandled form", "err"); return; }
  if (type === "ticket" && body.unit_id) delete body.unit_id;
  if (type === "unit") delete body.property_id;
  res = await api(path, { method: method === "PATCH" ? "PATCH" : "POST", body: body });
  if (res.success) {
  toast(method === "POST" ? "Created." : "Saved.", "ok");
  closeModal(); refreshData(); load();
  } else {
  var el = form.querySelector(".form-err");
  el.textContent = errText(res);
  }
  });

  /* ---------------- delegated actions ---------------- */
  document.addEventListener("click", async function (e) {
  var el = e.target.closest("[data-cmd]");
  if (!el) return;
  var cmd = el.getAttribute("data-cmd");
  var id = el.getAttribute("data-id");

  if (cmd === "modal-close") { closeModal(); return; }
  if (cmd === "nav") { goto(el.getAttribute("data-view")); return; }

  if (cmd === "edit" && id) {
  var type = el.getAttribute("data-type");
  if (type === "property") { refreshAll(); var p = (properties || []).find(function (x) { return x.id === id; }); propertyForm(p); }
  else if (type === "unit") { refreshAll(); var u = (units || []).find(function (x) { return x.id === id; }); unitForm(u); }
  else if (type === "lease") { refreshAll(); var lres = await api("/leases/" + id + "/"); leaseForm(detail(lres)); }
  }
  else if (cmd === "prop-units" && id) {
  var res = await api("/properties/" + id + "/units/");
  var list = listItems(detail(res));
  var u = list || [];
  var rows = u.map(function (x) {
  return `<tr><td><b>${esc(x.unit_number)}</b></td><td>${money(x.rent_amount)}</td><td>${pill(x.status, { occupied: "ok", vacant: "warn", maintenance: "danger" })}</td><td>${esc(x.type || "—")}</td></tr>`;
  }).join("") || '<tr><td colspan="4" style="color:var(--muted)">No units.</td></tr>';
  openModal(`<div class="panel-head"><b>Units</b><button class="iconbtn" data-cmd="modal-close">×</button></div>
  <div style="overflow:auto"><table><thead><tr><th>Unit</th><th>Rent</th><th>Status</th><th>Type</th></tr></thead><tbody>${rows}</tbody></table></div>`);
  }
  else if (cmd === "lease-activate" && id) { doAction("/leases/" + id + "/activate/", {}); }
  else if (cmd === "lease-terminate" && id) { doAction("/leases/" + id + "/terminate/", {}); }
  else if (cmd === "invoice-issue" && id) { doAction("/invoices/" + id + "/issue/", {}); }
  else if (cmd === "invoice-checkout" && id) {
  openModal(`<div class="panel-head"><b>Checkout</b><button class="iconbtn" data-cmd="modal-close">×</button></div>
  <form data-form="invoice-checkout" data-method="POST" data-id="${esc(id)}">
  <div class="panel-body">
  <label>Method</label>
  <select name="method"><option value="card">Card</option><option value="mpesa">M-Pesa</option><option value="bank">Bank</option><option value="cash">Cash</option></select>
  <div class="row" style="margin-top:12px"><button class="btn" type="submit">Initialize</button>
  <button class="btn ghost" type="button" data-cmd="modal-close">Cancel</button></div>
  <div class="form-err err"></div>
  </div></form>`);
  }
  else if (cmd === "invoice-pay" && id) {
  openModal(`<div class="panel-head"><b>Record Payment</b><button class="iconbtn" data-cmd="modal-close">×</button></div>
  <form data-form="invoice-pay" data-method="POST" data-id="${esc(id)}">
  <div class="panel-body">
  <label>Amount</label><input type="number" name="amount" step="0.01" required>
  <label>Method</label>
  <select name="method"><option value="cash">Cash</option><option value="card">Card</option><option value="bank_transfer">Bank transfer</option><option value="mobile_money">Mobile money</option><option value="other">Other</option></select>
  <label>Reference</label><input name="reference">
  <div class="row" style="margin-top:12px"><button class="btn" type="submit">Record</button>
  <button class="btn ghost" type="button" data-cmd="modal-close">Cancel</button></div>
  <div class="form-err err"></div>
  </div></form>`);
  }
  else if (cmd === "ticket-cancel" && id) { doAction("/tickets/" + id + "/cancel/", {}); }
  else if (cmd === "note-read" && id) { var r = await api("/notifications/" + id + "/", { method: "PATCH", body: { read_status: true } }); if (r.success) load(); }
  else if (cmd === "note-readall") { var rr = await api("/notifications/read_all/", { method: "POST" }); if (rr.success) toast("Marked all read", "ok"); load(); }
  else if (cmd === "revenue-run") {
  var from = $("#repFrom").value, to = $("#repTo").value, intv = $("#repInterval").value;
  var rr = await api("/reports/revenue/?interval=" + intv + (from ? "&from=" + from : "") + (to ? "&to=" + to : ""));
  var old = $("#view .panel:first-child") || $("#view");
  var d = detail(rr);
  var el = old.querySelector(".panel-body") || old;
  el.innerHTML = revHtml(d);
  }
  else if (cmd === "chat-open") {
  var room = el.getAttribute("data-room"), peer = el.getAttribute("data-peer");
  chat.room = { roomId: room, peerId: peer };
  var p = chat.convs.filter(function (c) { return String(c.peerId) === String(peer); })[0];
  if (p && p.peer) chat.room.peerName = p.peer.name;
  await openChat(room, peer);
  }
  else if (cmd === "chat-search") {
  var q = $("#chatSearch").value.trim();
  if (q.length < 2) { toast("Type at least 2 characters", "err"); return; }
  var r = await api("/chat/users/?q=" + encodeURIComponent(q));
  var list = detail(r) || [];
  var rowsB = list.map(function (u2) {
  return `<div class="chat-thread-item" data-cmd="chat-start" data-peer="${esc(u2.userId)}" style="padding:10px;border-bottom:1px solid var(--line);cursor:pointer">
  <b>${esc(u2.displayName)}</b> <span style="color:var(--muted)"> ·  ${esc(u2.email || "")}</span> ${pill(u2.role || "user")}
  <div style="color:var(--muted);font-size:11px"> ${esc(u2.shortCode || "")}</div></div>`;
  }).join("") || '<div style="padding:10px;color:var(--muted)">No results.</div>';
  openModal(`<div class="panel-head"><b>Start a chat</b><button class="iconbtn" data-cmd="modal-close">×</button></div><div>${rowsB}</div>`);
  }
  else if (cmd === "chat-start") {
  var peer = el.getAttribute("data-peer");
  var r = await api("/chat/rooms/with/" + peer + "/");
  var d = detail(r);
  if (d && d.roomId) {
  chat.room = { roomId: d.roomId, peerId: d.peerId };
  chat.room.peerName = el.querySelector("b").textContent;
  closeModal();
  load();
  }
  }
  else if (cmd === "chat-send") sendChat();
  else if (cmd === "modal-backdrop") closeModal();
  });

  document.addEventListener("change", async function (e) {
  if (e.target.classList.contains("tick-status")) {
  var id = e.target.dataset.ticket;
  var st = e.target.value;
  var r = await api("/tickets/" + id + "/status/", { method: "POST", body: { status: st } });
  if (!r.success) { toast(errText(r), "err"); }
  else { toast("Ticket -> " + st, "ok"); }
  load();
  }
  else if (e.target.classList.contains("tick-assign")) {
  var aId = e.target.dataset.ticket;
  var val = e.target.value;
  if (!val) { toast("Select an assignee", "err"); return; }
  var r = await api("/tickets/" + aId + "/assign/", { method: "POST", body: { assigned_to: val } });
  if (!r.success) { toast(errText(r), "err"); load(); }
  else toast("Assigned", "ok");
  }
  });

  document.addEventListener("keydown", function (e) {
  if (e.key === "Enter" && e.target.id === "chatMsg") { e.preventDefault(); sendChat(); }
  });
  async function sendChat() {
  var box = $("#chatMsg");
  var content = box.value.trim();
  if (!content || !chat.room || !chat.room.peerId) { toast("Type a message.", "err"); return; }
  var r = await api("/chat/messages/", { method: "POST", body: { receiverId: chat.room.peerId, content: content, clientId: "web-" + Date.now() } });
  if (r.success) {
  box.value = "";
  await loadChatThread();
  var cr = await api("/chat/conversations/");
  chat.convs = detail(cr) || [];
  } else toast(errText(r), "err");
  }
  async function doAction(path, body) {
  var r = await api(path, { method: "POST", body: body });
  r = r.success ? r : { success: false };
  if (r.success) { toast("Done", "ok"); refreshData(); load(); }
  else toast("Action failed", "err");
  }
  function refreshAll() { users = null; properties = null; units = null; }

  /* ---------------- form submit for pay/checkout ---------------- */
  document.addEventListener("submit", async function (e) {
  var form = e.target.closest("[data-form]");
  if (!form) return;
  var type = form.getAttribute("data-form");
  if (type !== "invoice-pay" && type !== "invoice-checkout") return;
  e.preventDefault();
  var id = form.getAttribute("data-id");
  var body = {};
  new FormData(form).forEach(function (v, k) { body[k] = v; if (k === "amount") body[k] = Number(v); });
  var path = type === "invoice-pay" ? "/invoices/" + id + "/payments/" : "/invoices/" + id + "/checkout/";
  var r = await api(path, { method: "POST", body: body });
  if (r.success) {
  var d = detail(r);
  if (type === "invoice-checkout") {
  toast("Checkout initialized", "ok");
  openModal(`<div class="panel-head"><b>Checkout result</b><button class="iconbtn" data-cmd="modal-close">×</button></div>
  <div class="panel-body"><pre style="white-space:pre-wrap;color:var(--muted)">${esc(JSON.stringify(d, null, 2))}</pre></div>`);
  } else {
  toast("Payment recorded", "ok");
  closeModal(); refreshData(); load();
  }
  } else {
  var el = form.querySelector(".form-err");
  if (el) el.textContent = errText(r);
  }
  });

  /* ---------------- boot ---------------- */
  async function boot() {
  applyBody();
  $("#whoName").textContent = me.name || me.email;
  $("#whoEmail").textContent = me.email;
  $("#whoRole").textContent = displayRole(me);
  $("#whoRole").textContent = displayRole(me);
  load();
  }
  $("#refreshBtn").addEventListener("click", function () { refreshData(); });

  applyBody();
  if (token) {
  showApp();
  (async function () {
  var r = await api("/auth/me/");
  if (r.success) { me = r.data; boot(); }
  else showAuth();
  })();
  } else {
  showAuth();
  }
})();