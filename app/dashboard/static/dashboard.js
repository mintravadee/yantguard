"use strict";
// Yant Guard dashboard. All text from the server goes in through textContent, never as HTML markup.
const PALETTE = ["--s1", "--s2", "--s3", "--s4", "--s5", "--s6", "--s7", "--s8"];
const NS = "http://www.w3.org/2000/svg";
const $ = (id) => document.getElementById(id);

function el(tag, attrs, text) {
  const e = document.createElement(tag);
  for (const k in attrs || {}) e.setAttribute(k, attrs[k]);
  if (text !== undefined) e.textContent = text;
  return e;
}
function svg(tag, attrs, text) {
  const e = document.createElementNS(NS, tag);
  for (const k in attrs || {}) e.setAttribute(k, attrs[k]);
  if (text !== undefined) e.textContent = text;
  return e;
}
// API amounts are decimal strings. Sum trillionths before rounding the displayed total.
function usdUnits(value) {
  const text = typeof value === "number" ? value.toFixed(12) : String(value ?? 0);
  const [whole, part = ""] = text.split(".");
  return BigInt(whole + part.padEnd(12, "0"));
}
function money(value) {
  if (value == null) return "-";
  const units = typeof value === "bigint" ? value : usdUnits(value);
  const cents4 = units / 100000000n, remainder = units % 100000000n;
  const up = remainder > 50000000n || (remainder === 50000000n && cents4 % 2n === 1n);
  const digits = String(cents4 + (up ? 1n : 0n)).padStart(5, "0");
  return "$" + digits.slice(0, -4) + "." + digits.slice(-4);
}
const totalMoney = (rows, key) => rows.reduce((n, row) => n + usdUnits(row[key + "_exact"] ?? row[key]), 0n);
const int = (x) => x == null ? "-" : Number(x).toLocaleString();
const when = (iso) => { const d = new Date(iso); return isNaN(d) ? String(iso) : d.toLocaleString(); };
const compact = (x) => x == null ? "-" : x < 10000 ? int(x) : Number(x).toLocaleString("en", { notation: "compact", maximumFractionDigits: 1 });
const seconds = (ms) => ms == null ? "-" : (ms / 1000).toFixed(1) + " s";
function ago(iso) {               // "5 min ago"; anything older than a week shows its date
  const min = Math.floor((Date.now() - new Date(iso)) / 60000);
  if (isNaN(min)) return String(iso);
  if (min < 1) return "just now";
  if (min < 60) return min + " min ago";
  if (min < 1440) return plural(Math.floor(min / 60), "hour") + " ago";
  if (min < 10080) return plural(Math.floor(min / 1440), "day") + " ago";
  return new Date(iso).toLocaleDateString();
}
const plural = (n, word) => int(n) + " " + word + (n === 1 ? "" : "s");
const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// ---- line icons, drawn here so nothing is downloaded. They are decoration: the words next to them say the same.
const ICONS = {
  overview: "M4 4h7v7H4z M14 4h6v4h-6z M14 11h6v9h-6z M4 14h7v6H4z",
  usage: "M5 20v-8 M12 20V4 M19 20v-5",
  security: "M6 11h12v9H6z M9 11V8a3 3 0 0 1 6 0v3",
  log: "M9 6h11 M9 12h11 M9 18h11 M4 6h1 M4 12h1 M4 18h1",
  people: "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7z M3 20v-1a5 5 0 0 1 5-5h2a5 5 0 0 1 5 5v1 M16 4.3a3.5 3.5 0 0 1 0 6.4 M18 14.5a5 5 0 0 1 3 4.5v1",
  providers: "M9 3v5 M15 3v5 M6 8h12v3a6 6 0 0 1-12 0z M12 17v4",
  settings: "M4 7h9 M17 7h3 M4 17h3 M11 17h9 M15 9a2 2 0 1 0 0-4 2 2 0 0 0 0 4z M9 19a2 2 0 1 0 0-4 2 2 0 0 0 0 4z",
  shield: "M12 3l7 3v5c0 5-3 8-7 10-4-2-7-5-7-10V6z",
  chat: "M4 5h16v11H10l-5 4v-4H4z",
  external: "M14 4h6v6 M20 4l-9 9 M18 14v6H4V6h6",
  key: "M8 19a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M11 12l9-9 M16 7l3 3",
  leave: "M10 4H4v16h6 M15 8l4 4-4 4 M19 12H9",
  up: "M6 15l6-6 6 6",
  request: "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7z M3 20v-1a5 5 0 0 1 5-5h2a5 5 0 0 1 5 5v1 M19 8v6 M16 11h6",
  history: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M12 7v5l3 2",
  warning: "M12 4 2.8 20h18.4z M12 10v4 M12 17v.01",
  moon: "M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z",
  next: "M9 5l7 7-7 7",
  stop: "M8 3h8l5 5v8l-5 5H8l-5-5V8z M8 12h8",
  hide: "M4 4l16 16 M10 5.2A10 10 0 0 1 21 12a14 14 0 0 1-2.6 3.6 M6.4 6.8A14 14 0 0 0 3 12a10 10 0 0 0 13 5.6 M10 10a3 3 0 0 0 4 4",
  ok: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18z M8.5 12l2.5 2.5 4.5-5",
};
function icon(name, cls) {
  const s = svg("svg", { viewBox: "0 0 24 24", class: "icon" + (cls ? " " + cls : ""), "aria-hidden": "true" });
  s.appendChild(svg("path", { d: ICONS[name] })); return s;
}
document.querySelectorAll("[data-icon]").forEach((x) => x.replaceChildren(icon(x.dataset.icon)));

// ---- light / dark: "" means follow the system. The choice is remembered in this browser only.
const THEME_KEY = "yg_theme";
const systemDark = () => typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: dark)").matches;
const isDark = () => { const t = document.documentElement.getAttribute("data-theme"); return t ? t === "dark" : systemDark(); };
function applyTheme(t) {
  if (t) document.documentElement.setAttribute("data-theme", t); else document.documentElement.removeAttribute("data-theme");
  $("theme-toggle").setAttribute("aria-checked", String(isDark()));
}
(function () { let t = ""; try { t = localStorage.getItem(THEME_KEY) || ""; } catch (e) { /* no storage: follow the system */ } applyTheme(t === "dark" || t === "light" ? t : ""); })();
$("theme-toggle").addEventListener("click", () => {
  const next = isDark() ? "light" : "dark";
  try { localStorage.setItem(THEME_KEY, next); } catch (e) { /* remembered for this visit only */ }
  applyTheme(next); if (summaryData) render(summaryData);   // the charts take their colours at draw time
});

// ---- the account menu, at the bottom of the left menu
function toggleAccount(open) { $("account-menu").hidden = !open; $("account-button").setAttribute("aria-expanded", String(open)); }
$("account-button").addEventListener("click", () => toggleAccount($("account-menu").hidden));
document.addEventListener("click", (ev) => { if (!$("account").contains(ev.target)) toggleAccount(false); });
$("account").addEventListener("focusout", (ev) => { if (ev.relatedTarget && !$("account").contains(ev.relatedTarget)) toggleAccount(false); });
$("account").addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && !$("account-menu").hidden) { toggleAccount(false); $("account-button").focus(); return; }
  if (ev.key !== "ArrowDown" && ev.key !== "ArrowUp") return;
  ev.preventDefault(); toggleAccount(true);
  const items = [...$("account-menu").querySelectorAll("a, button")], at = items.indexOf(document.activeElement), step = ev.key === "ArrowDown" ? 1 : -1;
  items[at < 0 ? (step > 0 ? 0 : items.length - 1) : (at + step + items.length) % items.length].focus();
});
$("account-menu").querySelector("a").addEventListener("click", () => toggleAccount(false));

// ---- "?" hints: the explanation is there when someone wants it, not on the page all the time
document.querySelectorAll(".hint").forEach((b) => { b.title = b.dataset.hint; });
document.addEventListener("click", (ev) => {
  const b = ev.target.closest ? ev.target.closest(".hint") : null;
  const wasOpen = !!(b && b.nextElementSibling && b.nextElementSibling.classList.contains("hint-text"));
  document.querySelectorAll(".hint-text").forEach((x) => x.remove());
  if (b && !wasOpen) b.after(el("span", { class: "hint-text", role: "note" }, b.dataset.hint));
});

// ---- tooltip
const tip = $("tip");
function showTip(evt, text) {
  tip.textContent = text; tip.hidden = false;
  tip.style.left = Math.min(evt.clientX + 14, window.innerWidth - 270) + "px";
  tip.style.top = (evt.clientY + 14) + "px";
}
const hideTip = () => { tip.hidden = true; };

// ---- empty lists
function emptyState(text) { return typeof text === "object" && text ? text : el("div", { class: "empty-state" }, text || "Nothing to show yet."); }
function emptyAction(text, label, fn) {
  const box = el("div", { class: "empty-state" }, text + " "), b = el("button", { type: "button", class: "small add" }, label);
  b.addEventListener("click", fn); box.appendChild(b); return box;
}
// ---- headline numbers
let summaryData = null, manageData = null, providerData = null;
function kpiTile(label, value, sub, go) {
  const d = el(go ? "button" : "div", { class: "kpi" });
  if (go) { d.type = "button"; d.addEventListener("click", () => showTab(go)); }
  d.appendChild(el("div", { class: "label" }, label));
  d.appendChild(el("div", { class: "value" }, value));
  if (sub) d.appendChild(el("div", { class: "sub" }, sub));
  return d;
}
const utcToday = () => new Date().toISOString().slice(0, 10);
// Four tiles: money, activity, quality, safety. The details behind them are on the other pages.
function daysCovered(daily) {     // from the first day with requests until today, so a new install is not averaged over empty weeks
  if (!daily.length) return 0;
  const first = daily.reduce((d, r) => (r.day < d ? r.day : d), daily[0].day);
  return Math.max(1, Math.round((Date.parse(utcToday()) - Date.parse(first)) / 86400000) + 1);
}
function spendNote(list) {        // compare only departments that have a limit; money spent without one is named separately
  const limited = list.filter((b) => b.limit != null);
  if (!limited.length) return "No budgets set";
  const without = totalMoney(list.filter((b) => b.limit == null), "spent");
  return without > 0
    ? money(totalMoney(limited, "spent")) + " of " + money(totalMoney(limited, "limit")) + " budgeted, " + money(without) + " without a limit"
    : "of " + money(totalMoney(limited, "limit")) + " budgeted";
}
function renderTiles() {
  if (!summaryData) return;
  const k = summaryData.kpis, daily = summaryData.daily, budgets = summaryData.budgets, covered = daysCovered(daily);
  const today = daily.filter((r) => r.day === utcToday()).reduce((n, r) => n + r.requests, 0);
  const total = daily.reduce((n, r) => n + r.requests, 0);
  const period = "last " + summaryData.days + " days";
  const midnight = new Date(utcToday() + "T00:00:00Z").toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  $("tiles").replaceChildren(
    kpiTile("Spent this month", money(totalMoney(budgets, "spent")), spendNote(budgets)),
    kpiTile("Requests today", int(today), covered ? "since " + midnight + " · about " + int(Math.round(total / covered)) + " a day" : "None yet", "log"),
    kpiTile("Success rate", k.success_rate == null ? "-" : Math.round(k.success_rate) + "%", period, "usage"),
    kpiTile("Sensitive data caught", int(k.filter_masked + k.filter_blocked), int(k.filter_masked) + " hidden · " + int(k.filter_blocked) + " stopped · " + summaryData.days + " days", "security"));
}
// Three steps for a brand-new install. The card disappears once all three are done.
function renderSetup() {
  const box = $("setup"); if (!manageData || !providerData) return;
  const steps = [
    ["Add an AI provider", providerData.some((p) => p.configured), () => showTab("providers")],
    ["Add a department", manageData.departments.length > 0, () => { showTab("people"); openDeptDialog(); }],
    ["Add a user", manageData.users.length > 0, () => { showTab("people"); openUserDialog(); }]];
  box.replaceChildren(); box.hidden = steps.every((x) => x[1]); if (box.hidden) return;
  box.appendChild(el("strong", {}, "Get started"));
  let next = true;
  steps.forEach(([label, done, go], i) => {
    const row = el("div", { class: "setup-row" + (done ? " done" : "") });
    row.appendChild(el("span", {}, (done ? "✅ " : "⬜ ") + (i + 1) + ". " + label));
    if (!done) { const b = el("button", { type: "button", class: "small" + (next ? " add" : "") }, "Do it"); b.addEventListener("click", go); row.appendChild(b); next = false; }
    box.appendChild(row);
  });
}
// Everything that needs the admin, each with the button that solves it. Sign-ups can be approved right here.
const MAX_SIGNUP_ROWS = 5;
const signupChoice = {};          // sign-up id -> chosen department, kept when the list is drawn again
function attentionRow(iconName, name, text, ...actions) {
  const row = el("div", { class: "row" }), words = el("div", { class: "row-main" });
  words.append(el("strong", {}, name), document.createTextNode(" " + text));
  row.append(icon(iconName, iconName === "warning" ? "warn" : "info"), words, ...actions); return row;
}
function signupRow(s) {
  const names = manageData.departments.map((d) => d.name), text = "wants an account (" + s.email + ")";
  if (!names.length) return attentionRow("request", s.name, text, button("Add department", openDeptDialog));
  const sel = el("select", { "aria-label": "Department for " + s.name });
  if (names.length > 1) sel.appendChild(el("option", { value: "" }, "Department ..."));
  names.forEach((n) => sel.appendChild(el("option", { value: n }, n)));
  if (names.includes(signupChoice[s.id])) sel.value = signupChoice[s.id];
  sel.addEventListener("change", () => { signupChoice[s.id] = sel.value; });
  return attentionRow("request", s.name, text, sel, button("Approve", async (ev) => {
    if (!sel.value) { notify("Choose a department for " + s.name + " first.", false); sel.focus(); return; }
    const b = ev.currentTarget; b.disabled = true;          // a double click must not send it twice
    await act(() => post("/signups/" + s.id + "/approve", { department: sel.value }), s.name + " approved. They can sign in now.");
    b.disabled = false;
  }, "add"));
}
function renderTodo() {
  const signups = manageData ? manageData.signups : [], budgets = summaryData ? summaryData.budgets : [];
  const noProvider = !!providerData && !providerData.some((p) => p.configured);
  $("badge-people").textContent = signups.length; $("badge-people").hidden = !signups.length;
  $("signup-count").textContent = signups.length; $("signup-count").hidden = !signups.length;
  const troubled = (providerData || []).map((p) => [p, providerState(p)]).filter(([, state]) => state[0] === "failed" || state[0] === "refused");
  const prices = priceTodo();
  $("badge-providers").textContent = "!"; $("badge-providers").hidden = !noProvider && !troubled.length && !prices.length;
  renderSetup();                  // the first-run card already asks for a missing provider, so it is not repeated below

  const box = $("todo"), active = document.activeElement;
  if (active && active.tagName === "SELECT" && box.contains(active)) return;     // do not close a list someone is choosing from
  const rows = signups.slice(0, MAX_SIGNUP_ROWS).map(signupRow);
  if (signups.length > MAX_SIGNUP_ROWS) rows.push(attentionRow("request", plural(signups.length - MAX_SIGNUP_ROWS, "more request"), "waiting", button("Open People", () => showTab("people"))));
  if (summaryData && !summaryData.filter_on) rows.unshift(attentionRow("warning", "The security filter", "is off, so nothing is being checked", button("How to fix", () => showTab("security"))));
  budgets.filter((b) => b.state === "exceeded" || b.state === "warning").sort((a, b) => b.percent - a.percent).forEach((b) => {
    const text = b.state === "exceeded" ? "has used up its budget, so its requests are refused" : "has used " + Math.floor(b.percent) + "% of its budget";
    rows.push(attentionRow("warning", b.department, text, button("Change limit", () => openLimitDialog(b.department, b.limit_exact ?? b.limit))));
  });
  troubled.forEach(([p, [kind, words]]) => rows.push(attentionRow("warning", p.label, kind === "failed" ? "is not working: " + words.toLowerCase() : words === "No key" ? "has no key" : "has no price, so its requests are blocked",
    button("Open", () => { openProvider = p.name; showTab("providers"); }))));
  rows.push(...prices);
  const known = manageData && providerData && summaryData, open = rows.length + Math.max(0, signups.length - MAX_SIGNUP_ROWS - 1);
  box.replaceChildren(); box.classList.toggle("calm", !rows.length);
  box.hidden = !rows.length && (!known || !$("setup").hidden);      // never say "all good" before everything has loaded
  if (box.hidden) return;
  if (!rows.length) { box.append(icon("ok", "good"), el("span", {}, "All good. Nothing needs your attention.")); return; }
  const h = el("h2", {}, "Needs attention "); h.appendChild(el("span", { class: "count" }, int(open)));
  box.append(h, ...rows);
}
// ---- usage page: who uses it, which AI, and did it work
const MAX_USAGE_ROWS = 10;
const usage = { view: "departments", department: "", noDepartment: false, sort: "cost_usd", all: false, rows: null, limit: 100, ask: 0 };
const USAGE_FORMAT = { cost_usd: money, requests: int, tokens: compact };
function exactTile(label, value, exact, sub) { const t = kpiTile(label, value, sub); if (exact) t.title = exact; return t; }
function compareMetric(a, b, key) {
  if (key === "cost_usd") {
    const diff = usdUnits(b.cost_usd_exact ?? b.cost_usd) - usdUnits(a.cost_usd_exact ?? a.cost_usd);
    return diff > 0n ? 1 : diff < 0n ? -1 : b.requests - a.requests;
  }
  return b[key] - a[key];
}
function barPercent(row, top, key) {
  if (key === "cost_usd") {
    const max = usdUnits(top.cost_usd_exact ?? top.cost_usd);
    return max > 0n ? Number(usdUnits(row.cost_usd_exact ?? row.cost_usd) * 10000n / max) / 100 : 0;
  }
  return top[key] > 0 ? row[key] / top[key] * 100 : 0;
}
function departmentLabel(name, isNone) { return isNone ? "(no department)" : name; }
function breakdownText(row) {
  const list = row.departments && row.departments.length ? row.departments
    : [{ department: row.department, no_department: false, cost_usd: row.cost_usd, cost_usd_exact: row.cost_usd_exact }];
  return list.map((d) => departmentLabel(d.department, d.no_department) + " " + money(d.cost_usd_exact ?? d.cost_usd)).join(" · ");
}
async function loadUsageUsers() {
  const ask = ++usage.ask;
  const q = new URLSearchParams({ days: $("days").value, department: usage.department });
  if (usage.noDepartment) q.set("no_department", "true");
  try {
    const r = await fetch("/dashboard/api/usage/users?" + q, { cache: "no-store" });
    if (r.status === 401) { location.replace("/dashboard/login"); return; }
    if (!r.ok) throw new Error("The server answered HTTP " + r.status + ".");
    const d = await r.json();
    if (ask !== usage.ask) return;
    usage.rows = d.users; usage.limit = d.user_limit;
    renderUsageList();
  } catch (e) { if (ask === usage.ask) notify("Could not load users for this department: " + e.message, false); }
}
function showUsage(view, department, noDepartment) {
  usage.view = view; usage.department = department || ""; usage.noDepartment = !!noDepartment; usage.all = false; usage.rows = null;
  if (usage.view === "users" && (usage.department || usage.noDepartment)) { renderUsageList(); loadUsageUsers(); return; }
  ++usage.ask; renderUsageList();
}
function renderUsageList() {
  if (!summaryData) return;
  const users = usage.view === "users", filtered = !!(usage.department || usage.noDepartment), key = usage.sort, box = $("usage-list"), chip = $("usage-filter");
  ["departments", "users"].forEach((v) => $("show-" + v).setAttribute("aria-pressed", String(v === usage.view)));
  const label = departmentLabel(usage.department, usage.noDepartment);
  chip.hidden = !filtered; chip.textContent = label + " ✕"; chip.setAttribute("aria-label", "Show the users of every department, not only " + label);
  if (users && filtered && usage.rows === null) { box.replaceChildren(emptyState("Loading ...")); return; }
  const source = users ? (filtered ? usage.rows : summaryData.by_user) : summaryData.by_department;
  const rows = source.slice().sort((a, b) => compareMetric(a, b, key));
  box.replaceChildren();
  if (!rows.length) { box.appendChild(emptyState("No requests in this period.")); return; }
  const top = rows[0];
  rows.slice(0, usage.all ? rows.length : MAX_USAGE_ROWS).forEach((r) => {
    const name = users ? r.user : departmentLabel(r.department, r.no_department), bar = el("span", { class: "bar" }), fill = el("span");
    fill.style.width = barPercent(r, top, key) + "%"; bar.appendChild(fill);
    const words = el("span", { class: "name" }, name);
    if (users && !filtered) words.appendChild(el("small", {}, breakdownText(r)));
    const row = el("button", { type: "button", class: "row usage-row", title: money(r.cost_usd_exact ?? r.cost_usd) + " · " + plural(r.requests, "request") + " · " + plural(r.tokens, "token") });
    row.append(words, bar, el("span", { class: "amount" }, USAGE_FORMAT[key](r[key + "_exact"] ?? r[key])), icon("next"));
    row.addEventListener("click", () => {
      if (users) openRequests(filtered ? { user: r.user, department: usage.department, noDepartment: usage.noDepartment } : { user: r.user });
      else showUsage("users", r.no_department ? "" : r.department, !!r.no_department);
    });
    box.appendChild(row);
  });
  const more = el("div", { class: "more" });
  if (rows.length > MAX_USAGE_ROWS) more.appendChild(button(usage.all ? "Show fewer" : "Show all " + rows.length, () => { usage.all = !usage.all; renderUsageList(); }));
  const limit = filtered ? usage.limit : summaryData.user_limit;
  if (users && source.length >= limit) more.appendChild(el("span", { class: "muted" }, "Only the " + limit + " users with the highest cost are listed."));
  if (more.childNodes.length) box.appendChild(more);
}
function renderModels(list) {
  const box = $("usage-models"); box.replaceChildren();
  if (!list.length) { box.appendChild(emptyState("No answers in this period.")); return; }
  list.slice().sort((a, b) => b.cost_usd - a.cost_usd || b.requests - a.requests).forEach((m) => {
    const known = (providerData || []).find((p) => p.name === m.provider), row = el("div", { class: "row stat-row" }), words = el("span", { class: "name" }, m.model);
    words.appendChild(el("small", {}, (known ? known.label : m.provider) + ", " + plural(m.requests, "request")));
    row.append(words, el("span", { class: "amount" }, money(m.cost_usd_exact ?? m.cost_usd)), el("span", { class: "amount muted", title: "Average time to answer" }, seconds(m.avg_latency_ms)));
    box.appendChild(row);
  });
}
// green = answered, amber = refused by our own rules, red = something went wrong at the provider
function resultKind(r) { return r.status_code === 200 ? "good" : r.over_budget || [400, 401, 403, 422].includes(r.status_code) ? "refused" : "failed"; }
function share(n, total) { const p = n / total * 100; return p > 0 && p < 1 ? "<1%" : p > 99 && p < 100 ? ">99%" : Math.round(p) + "%"; }
function renderResults(list) {
  const box = $("usage-results"), total = list.reduce((n, r) => n + r.requests, 0); box.replaceChildren();
  if (!total) { box.appendChild(emptyState("No requests in this period.")); return; }
  const order = { good: 0, refused: 1, failed: 2 }, sorted = list.slice().sort((a, b) => order[resultKind(a)] - order[resultKind(b)] || b.requests - a.requests);
  const strip = el("div", { class: "strip", "aria-hidden": "true" });
  sorted.forEach((r) => { const part = el("span", { class: resultKind(r) }); part.style.flexGrow = r.requests; strip.appendChild(part); });
  box.appendChild(strip);
  sorted.forEach((r) => {
    const kind = resultKind(r), go = r.status_code === 400 ? () => showTab("security") : kind === "good" ? null : () => openRequests({ outcome: r.outcome_key, outcomeName: r.outcome });
    const row = el(go ? "button" : "div", { class: "row stat-row result-row", title: "HTTP " + r.status_code }), words = el("span", { class: "name plain-name" });
    if (go) { row.type = "button"; row.addEventListener("click", go); }
    words.append(el("i", { class: "dot " + kind, "aria-hidden": "true" }), document.createTextNode(r.outcome));
    row.append(words, el("span", { class: "amount" }, int(r.requests)), el("span", { class: "amount muted" }, share(r.requests, total)), go ? icon("next") : el("span"));
    box.appendChild(row);
  });
}
function renderUsage(d) {
  const k = d.kpis;
  $("kpis").replaceChildren(
    exactTile("Cost", money(k.cost_usd_exact ?? k.cost_usd), "", "at list prices"),
    exactTile("Requests", compact(k.requests), int(k.requests), "last " + d.days + " days"),
    exactTile("Tokens", compact(k.tokens), int(k.tokens), "last " + d.days + " days"),
    exactTile("Answer time", seconds(k.avg_latency_ms), k.avg_latency_ms == null ? "" : Math.round(k.avg_latency_ms) + " ms", "average"));
  if (usage.noDepartment && !d.by_department.some((x) => x.no_department)) { usage.noDepartment = false; usage.rows = null; }
  if (usage.department && !d.by_department.some((x) => !x.no_department && x.department === usage.department)) { usage.department = ""; usage.rows = null; }
  if (usage.view === "users" && (usage.department || usage.noDepartment)) loadUsageUsers();
  else renderUsageList();
  renderModels(d.by_model); renderResults(d.outcomes);
}
$("show-departments").addEventListener("click", () => showUsage("departments"));
$("show-users").addEventListener("click", () => showUsage("users"));
$("usage-filter").addEventListener("click", () => showUsage("users"));
$("usage-sort").addEventListener("change", () => { usage.sort = $("usage-sort").value; renderUsageList(); });

// ---- security page
// [name, name for one, example]. A rule that is not listed here is shown by its own name.
const RULE_TEXT = {
  api_key: ["API keys", "API key", "sk-..., AIza..., gsk_..."],
  password: ["Passwords", "password", "password: ..."],
  credit_card: ["Credit cards", "credit card number", "valid card numbers only"],
  thai_id: ["Thai ID numbers", "Thai ID number", "valid 13-digit numbers only"],
  email: ["Emails", "email", "name@company.com"],
  phone: ["Phone numbers", "phone number", "081 234 5678"],
  // ready-made: listed only after an admin added them
  private_key: ["Private keys", "private key", "-----BEGIN PRIVATE KEY-----"],
  login_token: ["Login tokens", "login token", "JWT, eyJ..."],
  database_url: ["Database addresses", "database address", "postgres://user:password@..."],
  iban: ["IBANs", "IBAN", "valid international bank accounts only"],
  ip_address: ["IP addresses", "IP address", "192.168.1.20"],
};
const READY_ACTION = { private_key: "block", login_token: "block", database_url: "block" };      // the others start as "mask"
const ruleOrder = (rules) => Object.keys(RULE_TEXT).filter((r) => r in rules).concat(Object.keys(rules).filter((r) => !(r in RULE_TEXT)));   // fixed, so a row never jumps when it is changed
const ruleText = (rule) => RULE_TEXT[rule] || [rule, rule, ""];
const RULE_ACTIONS = [["mask", "Hide"], ["block", "Stop"], ["off", "Off"]];
const STRENGTH = { off: 0, mask: 1, block: 2 };
const MAX_ACTIVITY_ROWS = 6;
let allActivity = false;
// Saves at once when protection gets stronger; asks first when it gets weaker for the whole company.
async function changeRule(name, from, to, path, body) {
  if (from === to) return;
  if (STRENGTH[to] < STRENGTH[from]) {
    const question = to === "off" ? "Stop checking for " + name + "? They will be sent to the AI as typed."
      : "Hide " + name + " instead of stopping the message? The rest of the message will be sent to the AI.";
    if (!await sure(question, to === "off" ? "Turn off" : "Change to Hide")) return;
  }
  await act(() => post(path, body), name + ": " + RULE_ACTIONS.find((a) => a[0] === to)[1] + ".");
  await load();
}
function ruleRow(id, name, example, now, caught, change, edit) {
  const row = el("div", { class: "row rule-row" }), words = el("span", { class: "name row-main" }, name), seg = el("div", { class: "seg", role: "group", "aria-label": name });
  words.appendChild(el("small", {}, example));
  RULE_ACTIONS.forEach(([action, label]) => {
    const b = el("button", { type: "button", id: "rule-" + id + "-" + action, class: action, "aria-pressed": String(action === now) }, label);
    b.addEventListener("click", () => change(action)); seg.appendChild(b);
  });
  row.append(words);
  if (edit) { const b = button("Edit", edit); b.setAttribute("aria-label", "Edit " + name); row.append(b); }
  row.append(el("span", { class: "muted" }, caught ? int(caught) + " caught" : "none caught"), seg); return row;
}
function wordsPreview(words) { return words.slice(0, 3).join(", ") + (words.length > 3 ? " and " + (words.length - 3) + " more" : ""); }
function renderRules(d) {
  const box = $("m-rules"), caught = {}, focused = document.activeElement && box.contains(document.activeElement) ? document.activeElement.id : "";
  d.security.forEach((r) => { caught[r.rule] = (caught[r.rule] || 0) + r.matches; });
  const listed = ruleOrder(d.rules).filter((r) => d.rules[r] !== "off" || !d.optional_rules.includes(r));      // the rest wait behind "+ Add"
  box.replaceChildren(...listed.map((rule) => {
    const [name, , example] = ruleText(rule), now = d.rules[rule];
    return ruleRow(rule, name, example, now, caught[rule], (to) => changeRule(name, now, to, "/rules", { rule: rule, action: to }));
  }), ...d.custom_rules.map((r) => ruleRow("own" + r.id, r.name, wordsPreview(r.words), r.action, caught[r.name],
    (to) => changeRule(r.name, r.action, to, "/rules/custom/" + r.id + "/action", { action: to }), () => openRuleDialog(r))));
  if (focused && $(focused)) $(focused).focus();       // keyboard users stay where they were
}

// ---- "+ Add" and "Edit"
let editedRule = null, foundAction = "mask";
function setFound(action) { foundAction = action; ["mask", "block"].forEach((a) => $("found-" + a).setAttribute("aria-pressed", String(a === action))); }
function renderReady() {
  const box = $("rule-ready"), waiting = editedRule ? [] : summaryData.optional_rules.filter((r) => summaryData.rules[r] === "off"); box.replaceChildren();
  $("rule-ready-box").open = false; $("rule-ready-box").hidden = !waiting.length;
  waiting.forEach((rule) => {
    const [name, , example] = ruleText(rule), row = el("div", { class: "row" }), words = el("span", { class: "name row-main" }, name);
    words.appendChild(el("small", {}, example));
    const b = button("Add", async () => {
      try { await post("/rules", { rule: rule, action: READY_ACTION[rule] || "mask" }); closeDialog($("rule-dialog")); notify(name + " added.", true); await load(); }
      catch (e) { dialogError($("rule-error"), e); }
    });
    b.setAttribute("aria-label", "Add " + name); row.append(words, b); box.appendChild(row);
  });
}
function openRuleDialog(rule) {
  if (!summaryData) return;
  editedRule = rule || null; renderReady();
  openDialog($("rule-dialog"), $("form-rule"), $("rule-error")); $("rule-result").replaceChildren();
  $("rule-title").textContent = rule ? "Edit " + rule.name : "Your own words or codes"; $("rule-delete").hidden = !rule;
  $("rule-name").value = rule ? rule.name : ""; $("rule-words").value = rule ? rule.words.join("\n") : "";
  setFound(rule && rule.action === "block" ? "block" : "mask"); $("rule-found").hidden = !!rule && rule.action === "off";      // Off stays off while its words are edited
  $("rule-name").focus();
}
const ruleDraft = () => ({ name: $("rule-name").value.trim(), words: $("rule-words").value.split("\n"), action: foundAction });
function showTryResult(box, r) {
  const names = [...new Set(r.blocked)].map((x) => ruleText(x)[0]).join(", ");
  box.replaceChildren();
  if (r.blocked.length) box.append(icon("stop", "bad"), el("span", {}, "The whole message would be stopped: " + names + "."));
  else if (r.findings.length) box.append(icon("hide", "info"), el("span", {}, "The AI would get:"), el("p", { class: "sample" }, r.text));
  else box.append(icon("warning", "warn"), el("span", {}, "Nothing found. The AI would get this message as it is."));
  if (!summaryData.filter_on) box.append(el("p", { class: "muted" }, "The filter is off right now, so real messages are not checked."));
}
$("add-rule").addEventListener("click", () => openRuleDialog(null));
["mask", "block"].forEach((a) => $("found-" + a).addEventListener("click", () => setFound(a)));
async function tryDraft() {
  const text = $("rule-sample").value; $("rule-error").hidden = true; $("rule-result").replaceChildren();
  if (!text.trim()) { $("rule-sample").focus(); return; }
  try { showTryResult($("rule-result"), await post("/rules/try", { text: text, draft: ruleDraft(), draft_id: editedRule ? editedRule.id : null })); }
  catch (e) { dialogError($("rule-error"), e); }
}
$("rule-try").addEventListener("click", tryDraft);
$("rule-sample").addEventListener("keydown", (ev) => { if (ev.key === "Enter") { ev.preventDefault(); tryDraft(); } });      // Enter here tries, it does not save
$("form-rule").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const draft = ruleDraft();
  if (editedRule && editedRule.action === "off") draft.action = "off";
  try {
    await post("/rules/custom" + (editedRule ? "/" + editedRule.id : ""), draft);
    closeDialog($("rule-dialog")); notify(draft.name + (editedRule ? " saved." : " added."), true); await load();
  } catch (e) { dialogError($("rule-error"), e); }
});
$("rule-cancel").addEventListener("click", () => closeDialog($("rule-dialog")));
$("rule-delete").addEventListener("click", async () => {
  const rule = editedRule; closeDialog($("rule-dialog"));
  if (!await sure("Delete " + rule.name + "? Its words will be sent to the AI as typed.", "Delete")) return;
  await act(() => post("/rules/custom/" + rule.id + "/delete"), rule.name + " deleted."); await load();
});
$("form-try").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const text = $("try-text").value;
  if (!text.trim()) { $("try-text").focus(); return; }
  try { showTryResult($("try-result"), await post("/rules/try", { text: text })); } catch (e) { notify(e.message, false); }
});
function renderFilterStatus(d) {
  const box = $("filter-status"), k = d.kpis, words = el("div", { class: "row-main" }); box.classList.toggle("off", !d.filter_on);
  words.append(el("strong", {}, d.filter_on ? "Filter is on" : "Filter is off: nothing is being checked"),
    el("small", {}, d.filter_on ? int(k.filter_masked) + " hidden and " + int(k.filter_blocked) + " stopped in the last " + d.days + " days"
      : "Remove YANTGUARD_FILTER=false from the .env file, then restart Yant Guard."));
  box.replaceChildren(icon(d.filter_on ? "shield" : "warning", d.filter_on ? "good" : "bad"), words);
}
function renderActivity(list) {
  const box = $("activity"); box.replaceChildren();
  if (!list.length) { box.appendChild(emptyState("Nothing caught yet.")); return; }
  list.slice(0, allActivity ? list.length : MAX_ACTIVITY_ROWS).forEach((a) => {
    const stopped = a.action === "blocked", [many, one] = ruleText(a.rule), who = a.user_name || "someone without a key";
    const plainMany = /^(API|Thai|IBAN|IP)/.test(many) ? many : many.toLowerCase();
    const what = !(a.rule in RULE_TEXT) ? (a.match_count === 1 ? "1 match" : int(a.match_count) + " matches") + " of " + a.rule
      : a.match_count === 1 ? "1 " + one : int(a.match_count) + " " + plainMany;
    const row = el("div", { class: "row" });
    row.append(icon(stopped ? "stop" : "hide", stopped ? "bad" : "info"),
      el("span", { class: "row-main" }, stopped ? "Stopped a message from " + who + " with " + what : "Hid " + what + " for " + who),
      el("span", { class: "muted", title: when(a.created_at) }, ago(a.created_at)));
    box.appendChild(row);
  });
  if (list.length > MAX_ACTIVITY_ROWS) {
    const more = el("div", { class: "more" });
    more.appendChild(button(allActivity ? "Show fewer" : "Show last " + list.length, () => { allActivity = !allActivity; renderActivity(list); })); box.appendChild(more);
  }
}

// ---- budgets: one row per department, fullest first. The status is always written out, never colour alone.
const BUDGET_STATE = { ok: "", warning: "Over 80%", exceeded: "Used up" };
const MAX_BUDGET_ROWS = 6;
let allBudgets = false;
function budgetBar(b) {
  const bar = el("div", { class: "bar", role: "img", "aria-label": b.department + " has used " + b.percent + " percent of its budget" });
  const fill = el("span", { class: b.state }); fill.style.width = Math.min(b.percent, 100) + "%";
  bar.appendChild(fill); bar.appendChild(el("i", { class: "mark80", title: "80%" })); return bar;
}
function budgetRow(b) {
  const row = el("div", { class: "row budget" }), edit = button(b.limit == null ? "Set limit" : "Edit", () => openLimitDialog(b.department, b.limit_exact ?? b.limit));
  edit.setAttribute("aria-label", (b.limit == null ? "Set" : "Edit") + " the limit of " + b.department);
  row.appendChild(el("span", { class: "name" }, b.department));
  if (b.limit == null) row.append(el("span", { class: "muted row-main" }, "No limit"), el("span", { class: "amount" }, money(b.spent_exact ?? b.spent)));
  else {
    row.append(budgetBar(b), el("span", { class: "status-" + b.state + " state" }, BUDGET_STATE[b.state] || Math.floor(b.percent) + "%"),
      el("span", { class: "amount" }, money(b.spent_exact ?? b.spent) + " of " + money(b.limit_exact ?? b.limit)));
  }
  row.appendChild(edit); return row;
}
function renderBudgets(list) {
  const box = $("budgets"); box.replaceChildren();
  if (!list.length) { box.appendChild(emptyAction("No departments yet.", "+ Add department", openDeptDialog)); return; }
  const used = (b) => (b.limit == null ? -1 : b.percent), sorted = list.slice().sort((x, y) => used(y) - used(x));
  sorted.slice(0, allBudgets ? sorted.length : MAX_BUDGET_ROWS).forEach((b) => box.appendChild(budgetRow(b)));
  if (sorted.length > MAX_BUDGET_ROWS) {
    const more = el("div", { class: "more" });
    more.appendChild(button(allBudgets ? "Show fewer" : "Show all " + sorted.length, () => { allBudgets = !allBudgets; renderBudgets(list); })); box.appendChild(more);
  }
}

// ---- charts
function niceMax(v) {
  if (v <= 0) return 1;
  const p = Math.pow(10, Math.floor(Math.log10(v))), n = v / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
}
function frame(W, H, M, max, fmt) {
  const s = svg("svg", { viewBox: "0 0 " + W + " " + H, role: "img" });
  const grid = svg("g", { class: "grid" }), axis = svg("g", { class: "axis" });
  for (let i = 0; i <= 4; i++) {
    const y = M.t + (H - M.t - M.b) * (1 - i / 4);
    grid.appendChild(svg("line", { x1: M.l, x2: W - M.r, y1: y, y2: y }));
    axis.appendChild(svg("text", { x: M.l - 6, y: y + 4, "text-anchor": "end" }, fmt(max * i / 4)));
  }
  s.append(grid, axis); return { s, axis };
}
function xLabels(axis, days, xOf, W, H, M) {
  const step = Math.max(1, Math.ceil(days.length / 8));
  days.forEach((d, i) => { if (i % step === 0) axis.appendChild(svg("text", { x: xOf(i), y: H - M.b + 16, "text-anchor": "middle" }, d.slice(5))); });
}
// Drawn at the width it is shown, so the labels keep their size in a small window.
const CHART_HEIGHT = 230;
function chartWidth(box) { const w = box.parentElement.clientWidth - 36; return w > 0 ? Math.max(w, 320) : 720; }
function emptyChart(box, text) { box.replaceChildren(el("div", { class: "empty" }, text)); }

function groupDepartments(daily) {
  const totals = {};
  daily.forEach((r) => { totals[r.department] = (totals[r.department] || 0) + Number(r.cost_usd) + r.requests * 1e-9; });
  let names = Object.keys(totals).sort((a, b) => totals[b] - totals[a]);
  let keep = names;
  if (names.length > PALETTE.length) keep = names.slice(0, PALETTE.length - 1);
  const folded = (n) => keep.includes(n) ? n : "Other";
  const order = keep.slice().sort(); if (names.length > keep.length) order.push("Other");
  return { order, folded };
}

function renderCost(daily) {
  const box = $("chart-cost"), legend = $("legend-cost"); legend.replaceChildren();
  if (!daily.length) { emptyChart(box, "No requests in this period."); return; }
  const { order, folded } = groupDepartments(daily);
  const days = [...new Set(daily.map((r) => r.day))].sort();
  const cell = {}; daily.forEach((r) => { const k = r.day + "|" + folded(r.department); const c = cell[k] || (cell[k] = { cost: 0n, n: 0 }); c.cost += usdUnits(r.cost_usd_exact ?? r.cost_usd); c.n += r.requests; });
  const totals = days.map((d) => order.reduce((s, n) => s + Number(cell[d + "|" + n]?.cost || 0n) / 1e12, 0));
  const max = niceMax(Math.max.apply(null, totals)), W = chartWidth(box), H = CHART_HEIGHT, M = { l: 56, r: 12, t: 12, b: 28 };
  const { s, axis } = frame(W, H, M, max, (v) => "$" + v.toFixed(4));
  const band = (W - M.l - M.r) / days.length, bw = Math.min(30, band * 0.62);
  const xOf = (i) => M.l + band * (i + 0.5), yOf = (v) => M.t + (H - M.t - M.b) * (1 - v / max);
  days.forEach((d, i) => {
    let acc = 0;
    order.forEach((n, j) => {
      const c = cell[d + "|" + n]; if (!c || c.cost <= 0) return;
      const height = Number(c.cost) / 1e12;
      const y1 = yOf(acc + height), y0 = yOf(acc); acc += height;
      const r = svg("rect", { x: xOf(i) - bw / 2, y: y1, width: bw, height: Math.max(y0 - y1, 1), rx: 2, fill: cssVar(PALETTE[j]), stroke: cssVar("--surface"), "stroke-width": 2 });
      r.addEventListener("mousemove", (e) => showTip(e, d + " | " + n + " | " + money(c.cost) + " | " + c.n + " requests"));
      r.addEventListener("mouseleave", hideTip); s.appendChild(r);
    });
  });
  xLabels(axis, days, xOf, W, H, M);
  box.replaceChildren(s);
  order.forEach((n, j) => { const li = el("span"); const sw = el("i"); sw.style.background = cssVar(PALETTE[j]); li.append(sw, document.createTextNode(n)); legend.appendChild(li); });
}

function renderRequests(daily) {
  const box = $("chart-requests");
  if (!daily.length) { emptyChart(box, "No requests in this period."); return; }
  const per = {}; daily.forEach((r) => { per[r.day] = (per[r.day] || 0) + r.requests; });
  const days = Object.keys(per).sort(), vals = days.map((d) => per[d]);
  const max = niceMax(Math.max.apply(null, vals)), W = chartWidth(box), H = CHART_HEIGHT, M = { l: 56, r: 12, t: 12, b: 28 };
  const { s, axis } = frame(W, H, M, max, (v) => String(Math.round(v)));
  const xOf = (i) => days.length === 1 ? (W + M.l - M.r) / 2 : M.l + (W - M.l - M.r) * i / (days.length - 1);
  const yOf = (v) => M.t + (H - M.t - M.b) * (1 - v / max), colour = cssVar("--s1");
  s.appendChild(svg("polyline", { points: vals.map((v, i) => xOf(i) + "," + yOf(v)).join(" "), fill: "none", stroke: colour, "stroke-width": 2 }));
  vals.forEach((v, i) => {
    const c = svg("circle", { cx: xOf(i), cy: yOf(v), r: 4, fill: colour, stroke: cssVar("--surface"), "stroke-width": 2 });
    const hit = svg("circle", { cx: xOf(i), cy: yOf(v), r: 12, fill: "transparent" });
    hit.addEventListener("mousemove", (e) => showTip(e, days[i] + " | " + v + " requests")); hit.addEventListener("mouseleave", hideTip);
    s.append(c, hit);
  });
  xLabels(axis, days, xOf, W, H, M);
  box.replaceChildren(s);
}

// One chart at a time: cost or requests.
function showChart(name) {
  ["cost", "requests"].forEach((x) => {
    $("show-" + x).setAttribute("aria-pressed", String(x === name)); $("chart-" + x).hidden = x !== name;
  });
  $("legend-cost").hidden = name !== "cost";
}
let resizeTimer = 0;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { if (summaryData && currentTab === "overview") { renderCost(summaryData.daily); renderRequests(summaryData.daily); } }, 150);
});
$("show-cost").addEventListener("click", () => showChart("cost"));
$("show-requests").addEventListener("click", () => showChart("requests"));

// ---- everything
// ---- request log: one line per request, details under the line that is open
const LOG_PAGE = 50, LOG_MAX = 500;
const log = { outcome: "", outcomeName: "", user: "", department: "", noDepartment: false, provider: "", rows: [], more: false, open: null, ask: 0 };
function deptChoiceValue(department, noDepartment) { return noDepartment ? "none" : department ? "dept:" + department : ""; }
function parseDeptChoice(value) {
  if (value === "none") return { department: "", noDepartment: true };
  if (value.startsWith("dept:")) return { department: value.slice(5), noDepartment: false };
  return { department: "", noDepartment: false };
}
function fillDepartmentChoices(values, hasNone, department, noDepartment) {
  const list = department && !values.includes(department) ? values.concat(department) : values, sel = $("log-department");
  const options = [el("option", { value: "" }, "All departments"), ...list.map((v) => el("option", { value: "dept:" + v }, v))];
  if (hasNone || noDepartment) options.push(el("option", { value: "none" }, "(no department)"));
  sel.replaceChildren(...options);
  sel.value = deptChoiceValue(department, noDepartment);
}
function openRequests(filters) {        // from the Usage page, already filtered
  Object.assign(log, { outcome: "", outcomeName: "", user: "", department: "", noDepartment: false, provider: "", rows: [], open: null }, filters); showTab("log");
}
function setLogFilter(change) { Object.assign(log, { rows: [], open: null }, change); loadLog(); }
const providerLabel = (name) => ((providerData || []).find((p) => p.name === name) || {}).label || name;
// older = true adds the next page; otherwise the pages that are open are read again, so nothing closes on a refresh.
async function loadLog(older) {
  const ask = ++log.ask, last = older ? log.rows[log.rows.length - 1] : null;
  const q = new URLSearchParams({ days: $("days").value, outcome: log.outcome, user: log.user, department: log.department, provider: log.provider,
    limit: String(older ? LOG_PAGE : Math.min(Math.max(LOG_PAGE, log.rows.length), LOG_MAX)) });
  if (log.noDepartment) q.set("no_department", "true");
  if (last) { q.set("before_time", last.time); q.set("before_id", last.id); }
  try {
    const r = await fetch("/dashboard/api/requests?" + q, { cache: "no-store" });
    if (r.status === 401) { location.replace("/dashboard/login"); return; }
    if (!r.ok) throw new Error("The server answered HTTP " + r.status + ".");
    const d = await r.json();
    if (ask !== log.ask) return;                       // a newer question was asked meanwhile
    log.rows = last ? log.rows.concat(d.requests) : d.requests; log.more = d.more;
    if (!last) {
      fillDepartmentChoices(d.departments || [], !!d.has_no_department, log.department, log.noDepartment);
      fillChoices("log-user", "All users", d.users, log.user, (u) => u);
      fillChoices("log-provider", "All providers", d.providers, log.provider, providerLabel);
    }
    renderLog();
  } catch (e) { if (ask === log.ask) notify("Could not load the request log: " + e.message, false); }
}
function fillChoices(id, all, values, chosen, label) {
  const list = chosen && !values.includes(chosen) ? values.concat(chosen) : values, sel = $(id);
  sel.replaceChildren(el("option", { value: "" }, all), ...list.map((v) => el("option", { value: v }, label(v)))); sel.value = chosen;
}
function dayName(date) {
  const days = Math.round((new Date().setHours(0, 0, 0, 0) - new Date(date).setHours(0, 0, 0, 0)) / 86400000);
  return days === 0 ? "Today" : days === 1 ? "Yesterday" : date.toLocaleDateString([], { weekday: "long", day: "numeric", month: "long" });
}
function reasonText(r) {                // the stored reason, with the filter's rule names in plain words
  const found = /^Blocked by security filter: (.+)$/.exec(r.error || "");
  return found ? "The message contained: " + found[1].split(", ").map((x) => ruleText(x)[0]).join(", ") + "." : r.error || "";
}
function logDetails(r) {
  const box = el("div", { class: "log-details" }), reason = r.status_code === 200 ? "" : reasonText(r);
  if (reason) box.appendChild(el("p", {}, reason));
  [["AI", [r.model, r.provider && providerLabel(r.provider)].filter(Boolean).join(", ")], ["Department", r.department], ["Cost", r.billing_mode === "free" ? "No per-token cost" : r.cost_usd == null ? "" : money(r.cost_usd_exact ?? r.cost_usd)],
    ["Tokens", r.tokens == null ? "" : int(r.tokens)], ["Time taken", r.latency_ms == null ? "" : seconds(r.latency_ms)], ["Sent", when(r.time)], ["HTTP code", r.status_code]]
    .filter(([, value]) => value).forEach(([label, value]) => { const cell = el("div"); cell.append(el("small", {}, label), document.createTextNode(String(value))); box.appendChild(cell); });
  return box;
}
function logRow(r) {
  const at = new Date(r.time), open = log.open === r.id;
  const row = el("button", { type: "button", class: "row log-row", "aria-expanded": String(open) });
  row.append(el("span", { class: "muted" }, at.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })), el("i", { class: "dot " + resultKind(r), "aria-hidden": "true" }),
    el("span", { class: "name" }, r.user), el("span", { class: "log-result" }, r.outcome), el("span", { class: "amount" }, r.billing_mode === "free" ? "No per-token cost" : r.cost_usd == null ? "" : money(r.cost_usd_exact ?? r.cost_usd)), icon("next"));
  row.addEventListener("click", () => {
    const wasOpen = row.getAttribute("aria-expanded") === "true";
    $("log-list").querySelectorAll(".log-details").forEach((x) => x.remove());
    $("log-list").querySelectorAll(".log-row").forEach((x) => x.setAttribute("aria-expanded", "false"));
    log.open = wasOpen ? null : r.id;
    if (!wasOpen) { row.setAttribute("aria-expanded", "true"); row.after(logDetails(r)); }
  });
  return open ? [row, logDetails(r)] : [row];
}
function renderLog() {
  const box = $("log-list"), more = $("log-more"), chip = $("log-outcome"), filtered = log.outcome || log.user || log.department || log.noDepartment || log.provider;
  $("log-all").setAttribute("aria-pressed", String(!log.outcome)); $("log-answered").setAttribute("aria-pressed", String(log.outcome === "answered"));
  $("log-problems").setAttribute("aria-pressed", String(!!log.outcome && log.outcome !== "answered"));
  chip.hidden = !log.outcomeName; chip.textContent = log.outcomeName + " ✕"; chip.setAttribute("aria-label", "Show everything that was not answered, not only: " + log.outcomeName);
  box.replaceChildren(); more.replaceChildren();
  if (!log.rows.length) {
    box.appendChild(filtered ? emptyAction("No requests match.", "Clear filters", () => setLogFilter({ outcome: "", outcomeName: "", user: "", department: "", noDepartment: false, provider: "" })) : emptyState("No requests in this period."));
    return;
  }
  let day = "";
  log.rows.forEach((r) => {
    const name = dayName(new Date(r.time));
    if (name !== day) { day = name; box.appendChild(el("h3", { class: "day" }, name)); }
    box.append(...logRow(r));
  });
  if (log.more) more.appendChild(button("Show older", (ev) => { ev.currentTarget.disabled = true; loadLog(true); }));
  else if (log.rows.length > LOG_PAGE) more.appendChild(el("span", { class: "muted" }, "That is everything in this period."));
}
$("log-all").addEventListener("click", () => setLogFilter({ outcome: "", outcomeName: "" }));
$("log-answered").addEventListener("click", () => setLogFilter({ outcome: "answered", outcomeName: "" }));
$("log-problems").addEventListener("click", () => setLogFilter({ outcome: "problems", outcomeName: "" }));
$("log-outcome").addEventListener("click", () => setLogFilter({ outcome: "problems", outcomeName: "" }));
$("log-department").addEventListener("change", () => setLogFilter(parseDeptChoice($("log-department").value)));
$("log-user").addEventListener("change", () => setLogFilter({ user: $("log-user").value }));
$("log-provider").addEventListener("change", () => setLogFilter({ provider: $("log-provider").value }));

function render(d) {
  summaryData = d; renderTiles(); renderTodo();
  renderBudgets(d.budgets); renderCost(d.daily); renderRequests(d.daily);
  renderUsage(d); renderFilterStatus(d); renderRules(d); renderActivity(d.audit);
  if (currentTab === "log") loadLog();
}

let timer = null;
async function load() {
  const err = $("error");
  try {
    const r = await fetch("/dashboard/api/summary?days=" + encodeURIComponent($("days").value), { cache: "no-store" });
    if (r.status === 401) { location.replace("/dashboard/login"); return; }
    if (!r.ok) throw new Error("The server answered HTTP " + r.status + ".");
    render(await r.json()); err.hidden = true;
    $("updated").textContent = "Updated " + new Date().toLocaleTimeString();
  } catch (e) {
    err.textContent = "Could not load the numbers: " + e.message; err.hidden = false;
  }
}
const TITLES = { overview: "Overview", usage: "Usage", security: "Security", log: "Request log", people: "People", providers: "Providers", prices: "Price history", settings: "Settings" };
const MANAGE_PAGES = ["people", "providers", "prices", "settings"];
let currentTab = "overview";
function showTab(name) {
  currentTab = name;
  document.querySelectorAll(".nav button").forEach((x) => { if (x.dataset.tab === name) x.setAttribute("aria-current", "page"); else x.removeAttribute("aria-current"); });
  document.querySelectorAll(".tab").forEach((t) => { t.hidden = t.id !== "tab-" + name; });
  $("page-title").textContent = TITLES[name];
  $("period-controls").hidden = MANAGE_PAGES.includes(name);
  $("manage-msg").hidden = true;
  $("side").classList.remove("open");
  $(name === "overview" ? "chart-period" : "top-period").appendChild($("period"));     // the picker sits next to what it changes
  if (MANAGE_PAGES.includes(name)) loadManage();
  if (name === "settings") loadSettings();
  if (name === "log") loadLog();
  if (name === "prices") loadPriceHistory();
  if (name === "overview") refreshAll();       // a budget or user may just have been changed on another page
  window.scrollTo(0, 0);
}
document.querySelectorAll(".nav button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));
$("days").addEventListener("change", load);
// Refresh reloads the numbers and the to-do items; auto-refresh leaves the management pages alone so a form is never wiped while someone types.
const refreshAll = () => { load(); loadManage(); };
$("refresh").addEventListener("click", refreshAll);
$("auto").addEventListener("change", () => { clearInterval(timer); if ($("auto").checked) timer = setInterval(refreshAll, 30000); });

// ================================================================ account
async function post(path, body) {
  const r = await fetch("/dashboard/api" + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  if (r.status === 401) { location.replace("/dashboard/login"); throw new Error("Please sign in."); }
  let data = {};
  try { data = await r.json(); } catch (e) { /* no body */ }
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "That input is not valid.");
  return data;
}

$("logout").addEventListener("click", async () => {
  try { await post("/logout"); } catch (e) { /* leaving anyway */ }
  location.replace("/dashboard/login");
});

const pwDialog = $("password-dialog");
const openPassword = () => { $("form-password").reset(); $("pw-error").hidden = true; pwDialog.showModal(); };
$("open-password").addEventListener("click", () => { toggleAccount(false); $("account-button").focus(); openPassword(); });
$("pw-cancel").addEventListener("click", () => pwDialog.close());
$("form-password").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const err = $("pw-error"); err.hidden = true;
  if ($("pw-new").value !== $("pw-new2").value) { err.textContent = "The two new passwords are not the same."; err.hidden = false; return; }
  try {
    await post("/password", { old_password: $("pw-old").value, new_password: $("pw-new").value });
    pwDialog.close(); notify("Password changed. Other sessions were signed out.", true);
  } catch (e) { err.textContent = e.message; err.hidden = false; }
});

// ================================================================ manage
// Messages are toasts: good ones fade after a few seconds, problems stay until clicked.
let toastTimer = 0;
function notify(text, good) {
  const m = $("manage-msg"); m.textContent = text; m.className = "msg toast " + (good ? "good" : "bad"); m.hidden = false;
  clearTimeout(toastTimer); if (good) toastTimer = setTimeout(() => { m.hidden = true; }, 6000);
}
$("manage-msg").addEventListener("click", () => { $("manage-msg").hidden = true; });

// Asks before anything that cannot be undone. Cancel is the default button; Esc cancels.
function sure(text, okLabel) {
  const d = $("confirm-dialog");
  if (typeof d.showModal !== "function") return Promise.resolve(window.confirm(text));
  $("confirm-text").textContent = text; $("confirm-ok").textContent = okLabel || "Yes, continue";
  return new Promise((resolve) => {
    const done = (v) => { d.onclose = null; $("confirm-ok").onclick = null; $("confirm-cancel").onclick = null; if (d.open) d.close(); resolve(v); };
    $("confirm-ok").onclick = () => done(true); $("confirm-cancel").onclick = () => done(false); d.onclose = () => done(false);
    d.showModal();
  });
}
// Shows something once and helps to pass it on: a sign-in message for a person, or a key for a program.
function showHandover(title, text, note, copyLabel) {
  $("handover-title").textContent = title; $("handover-text").textContent = text; $("handover-note").textContent = note; $("handover-copy").textContent = copyLabel;
  if (typeof $("handover-dialog").showModal === "function") $("handover-dialog").showModal();
}
function showSignIn(r) {
  showHandover(r.user + " can sign in now", "Hi " + r.user.split(" ")[0] + ", your YantChat account is ready.\nOpen YantChat and sign in.\n\nEmail: " + r.email + "\nPassword: " + r.password +
    "\n\nYou can change the password under My account.", "Send it privately. The password is shown only once.", "Copy message");
}
function showKey(user, key) { showHandover("API key for " + user, key, "Shown only once. If it is lost, create a new one.", "Copy key"); }
$("form-handover").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try { await navigator.clipboard.writeText($("handover-text").textContent); $("handover-copy").textContent = "Copied"; }
  catch (e) { $("handover-note").textContent = "Could not copy. Select the text and press Ctrl+C."; }
});
function endHandover() { $("handover-text").textContent = ""; closeDialog($("handover-dialog")); }
$("handover-done").addEventListener("click", endHandover);
$("handover-dialog").addEventListener("close", () => { $("handover-text").textContent = ""; });

async function act(fn, okText) {
  try { await fn(); if (okText) notify(okText, true); await loadManage(); return true; }
  catch (e) { notify(e.message, false); return false; }
}
function button(label, onclick, cls) { const b = el("button", { type: "button", class: "small " + (cls || "") }, label); b.addEventListener("click", onclick); return b; }

// ---- people page: short rows; the controls are inside the one that is open
const people = { user: null, department: null, more: false, all: false };
const MAX_USER_ROWS = 25;
const enc = (name) => encodeURIComponent(name);
function fillDepartments(id, first, chosen) {
  const names = manageData.departments.map((d) => d.name), sel = $(id);
  sel.replaceChildren(...(first ? [el("option", { value: "" }, first)] : []), ...names.map((n) => el("option", { value: n }, n)));
  sel.value = names.includes(chosen) ? chosen : first ? "" : names[0] || "";
}
function openRow(cells, open, toggle, details, cls) {       // a line that opens; used for users and departments
  const row = el("button", { type: "button", class: "row " + cls, "aria-expanded": String(open) });
  row.append(...cells, icon("next")); row.addEventListener("click", toggle);
  return open ? [row, details()] : [row];
}
function named(name, small) { const words = el("span", { class: "name" }, name); words.appendChild(el("small", {}, small)); return words; }
function detailLine(label, value, ...actions) {
  const line = el("div", { class: "detail-line" }), box = el("span", { class: "row-main" });
  if (typeof value === "string") box.textContent = value; else box.append(...value);
  line.append(el("span", { class: "muted" }, label), box, ...actions); return line;
}

function renderSignups(d) {
  $("signups-card").hidden = !d.signups.length;
  $("m-signups").replaceChildren(...d.signups.map((s) => {
    const row = signupRow(s);
    row.appendChild(button("Reject", async () => {
      if (await sure("Reject the request of " + s.name + "? They can ask again.", "Reject")) act(() => post("/signups/" + s.id + "/reject"), "Request rejected.");
    }, "danger"));
    return row;
  }));
}

async function resetPassword(u) {
  if (!await sure("Give " + u.user + " a new password? The old one stops working and they are signed out everywhere.", "Reset password")) return;
  try { const r = await post("/users/" + enc(u.user) + "/login", { email: u.email }); await loadManage(); showSignIn(r); } catch (e) { notify(e.message, false); }
}
async function turnOff(u) {
  if (!await sure("Turn off access for " + u.user + "? They are refused from now on. Nothing is deleted.", "Turn off access")) return;
  act(() => post("/users/" + enc(u.user) + "/active", { active: false }), u.user + " has no access now.");
}
function userDetails(u) {
  const box = el("div", { class: "details-box" }), actions = el("div", { class: "inline" });
  if (u.active) {
    actions.append(u.email ? button("Reset password", () => resetPassword(u)) : button("Set up sign-in", () => openLoginDialog(u.user)),
      button("Change department", () => openMoveDialog(u)), button("Turn off access", () => turnOff(u), "danger"));
  } else actions.append(button("Turn on access", () => act(() => post("/users/" + enc(u.user) + "/active", { active: true }), u.user + " has access again."), "add"));
  box.append(actions, el("p", { class: "muted" }, u.last_used ? "Last used AI " + ago(u.last_used) : "Has not used AI yet"));

  const more = el("details"), keys = el("span", { class: "inline" }), prefixes = u.key_prefixes ? u.key_prefixes.split(",").map((x) => x.trim()) : [];
  more.open = people.more; more.addEventListener("toggle", () => { people.more = more.open; });
  more.appendChild(el("summary", {}, "More"));
  prefixes.forEach((p) => {
    const pill = el("span", { class: "pill" }, p + "…");
    pill.appendChild(button("Cancel key", async () => { if (await sure("Cancel the key " + p + "…? Any program using it is refused.", "Cancel key")) act(() => post("/keys/revoke", { prefix: p }), "Key cancelled."); }, "danger"));
    keys.appendChild(pill);
  });
  more.appendChild(detailLine("API keys", prefixes.length ? [keys] : "None. Only programs need one.", button("New key", () => openKeyDialog(u))));
  if (u.email) more.appendChild(detailLine("Email sign-in", u.email, button("Remove", async () => { if (await sure("Remove the email sign-in of " + u.user + "? They can no longer use YantChat with a password.", "Remove")) act(() => post("/users/" + enc(u.user) + "/login/remove"), "Email sign-in removed."); }, "danger")));
  box.appendChild(more); return box;
}
function renderUsers(d) {
  const box = $("m-users"), q = $("user-search").value.trim().toLowerCase(), dept = $("user-dept").value; box.replaceChildren();
  $("user-search").hidden = $("user-dept").hidden = !d.users.length;
  if (!d.users.length) { box.appendChild(emptyAction("No users yet.", "+ Add user", openUserDialog)); return; }
  const found = d.users.filter((u) => (!dept || u.department === dept) && (!q || (u.user + "\n" + (u.email || "") + "\n" + u.department).toLowerCase().includes(q)));
  if (!found.length) {
    box.appendChild(emptyAction("Nobody matches.", "Clear", () => { $("user-search").value = ""; $("user-dept").value = ""; renderUsers(d); })); return;
  }
  found.slice(0, people.all ? found.length : MAX_USER_ROWS).forEach((u) => {
    const state = el("span", { class: "state " + (u.active ? "status-ok" : "muted") }, u.active ? "Active" : "Turned off");
    box.append(...openRow([named(u.user, u.email || (u.active_keys ? "API key only" : "No sign-in yet")), el("span", {}, u.department), state], people.user === u.user,
      () => { people.user = people.user === u.user ? null : u.user; people.more = false; renderUsers(manageData); refocus(box, u.user); }, () => userDetails(u), "user-row"));
  });
  if (found.length > MAX_USER_ROWS) {
    const more = el("div", { class: "more" });
    more.appendChild(button(people.all ? "Show fewer" : "Show all " + found.length, () => { people.all = !people.all; renderUsers(manageData); })); box.appendChild(more);
  }
}
function refocus(box, name) {       // the list was drawn again: keep keyboard users on their line
  const row = [...box.querySelectorAll("button.row")].find((r) => r.querySelector(".name").firstChild.textContent === name); if (row) row.focus();
}

async function setAccess(dep, provider, allowed, count) {
  const label = providerLabel(provider);
  if (!allowed && !await sure("Stop " + dep.name + " from using " + label + "? This affects " + (count === 1 ? "1 person" : count + " people") + " at once.", "Stop access")) { renderDepartments(manageData); return; }
  act(() => post("/access", { department: dep.name, provider: provider, allowed: allowed }), dep.name + (allowed ? " can use " : " can no longer use ") + label + ".");
}
function departmentDetails(dep, count, providers) {
  const box = el("div", { class: "details-box" });
  if (!providers.length) box.appendChild(detailLine("Allowed AI", "No AI provider is set up yet.", button("Open Providers", () => showTab("providers"))));
  else {
    box.appendChild(detailLine("Allowed AI", providers.map((p) => {
      const label = el("label", { class: "tick" }), tick = el("input", { type: "checkbox" }); tick.checked = dep.providers.includes(p);
      tick.addEventListener("change", () => setAccess(dep, p, tick.checked, count)); label.append(tick, document.createTextNode(" " + providerLabel(p))); return label;
    })));
  }
  box.appendChild(detailLine("Monthly limit", dep.budget == null ? "No limit. Spent " + money(dep.spent_exact ?? dep.spent) + " this month." : money(dep.spent_exact ?? dep.spent) + " of " + money(dep.budget_exact ?? dep.budget) + " used this month",
    button(dep.budget == null ? "Set limit" : "Edit", () => openLimitDialog(dep.name, dep.budget_exact ?? dep.budget))));
  return box;
}
function renderDepartments(d) {
  fillDepartments("new-user-dept", "", $("new-user-dept").value); fillDepartments("user-dept", "All departments", $("user-dept").value);
  const box = $("m-departments"), headcount = {}; box.replaceChildren();
  if (!d.departments.length) { box.appendChild(emptyAction("No departments yet.", "+ Add department", openDeptDialog)); return; }
  d.users.forEach((u) => { headcount[u.department] = (headcount[u.department] || 0) + 1; });
  d.departments.forEach((dep) => {
    const count = headcount[dep.name] || 0, allowed = dep.providers.filter((p) => d.providers.includes(p));
    const ai = allowed.length ? el("span", {}, allowed.map(providerLabel).join(", ")) : el("span", { class: "status-warning" }, "No AI allowed");
    const spent = el("span", { class: "spent" });
    if (dep.budget) {
      const pct = Math.round(dep.spent / dep.budget * 1000) / 10;
      spent.append(el("small", {}, money(dep.spent_exact ?? dep.spent) + " of " + money(dep.budget_exact ?? dep.budget)), budgetBar({ department: dep.name, percent: pct, state: dep.state }));
    } else spent.appendChild(el("small", {}, "No limit"));
    box.append(...openRow([named(dep.name, count === 1 ? "1 person" : count + " people"), ai, spent], people.department === dep.name,
      () => { people.department = people.department === dep.name ? null : dep.name; renderDepartments(manageData); refocus(box, dep.name); }, () => departmentDetails(dep, count, d.providers), "dept-row"));
  });
}
$("user-search").addEventListener("input", () => { if (manageData) renderUsers(manageData); });
$("user-dept").addEventListener("change", () => { if (manageData) renderUsers(manageData); });

// ---- AI providers
const PRESETS = [
  { id: "gemini", label: "Google Gemini", hint: "Create the key in Google AI Studio." },
  { id: "groq", label: "Groq", hint: "Create the key in the Groq console." },
  { id: "openai", label: "OpenAI", url: "https://api.openai.com/v1", hint: "Create the key on the OpenAI platform page." },
  { id: "mistral", label: "Mistral AI", url: "https://api.mistral.ai/v1", hint: "Create the key in the Mistral console." },
  { id: "deepseek", label: "DeepSeek", url: "https://api.deepseek.com", hint: "Create the key on the DeepSeek platform page." },
  { id: "together", label: "Together AI", url: "https://api.together.xyz/v1", hint: "Create the key in your Together account." },
  { id: "openrouter", label: "OpenRouter", url: "https://openrouter.ai/api/v1", hint: "Create the key in your OpenRouter account." },
  { id: "meta", label: "Meta (Muse)", url: "https://api.meta.ai/v1", hint: "Create the key in the Meta Model API dashboard." },
  { id: "ollama", label: "On this computer", url: "http://localhost:11434/v1", local: true, hint: "For Ollama or LM Studio. No key is needed." },
  { id: "custom", label: "Other", url: "", custom: true, hint: "Any service with an OpenAI-style /chat/completions address." },
];
// A few providers can be recognised from the start of their keys.
const KEY_HINTS = [["AIza", "gemini"], ["gsk_", "groq"], ["sk-or-", "openrouter"]];
const PREFERRED = { gemini: /flash-lite/, groq: /gpt-oss-20b/ };
let openProvider = null;

// [colour, words]. The worst news wins; an answer after a failed test means it works again.
function providerState(p) {
  const t = p.test, answered = p.month.last_answer;
  if (!p.configured) return ["refused", "No key"];
  if (t && !t.ok && !(answered && answered > t.at)) return ["failed", t.result];
  if (p.billing_mode !== "free" && p.price_in == null) return ["refused", "No price set"];
  return (t && t.ok) || answered ? ["good", "Working"] : ["untested", "Not tested yet"];
}
const providerUsers = (name) => (manageData ? manageData.departments.filter((d) => d.providers.includes(name)) : []);
const BUILT_IN_NOTE = " (built-in price, may be outdated)";
const priceText = (p) => p.billing_mode === "free" ? "Free tier · No per-token cost" : p.price_in == null ? "Not set, so requests are blocked" : "$" + p.price_in + " in, $" + p.price_out + " out per 1M tokens" + (p.price_source === "reference" ? " (synced price, estimated)" : p.price_source === "fallback" ? BUILT_IN_NOTE : "");
function providerDetails(p) {
  const box = el("div", { class: "details-box" }), actions = el("div", { class: "inline" }), departments = manageData ? manageData.departments : [];
  actions.append(button("Test again", () => testProvider(p)), button("Change key", () => openProviderEdit(p, "key")), button("Model and price", () => openProviderEdit(p, "model")));
  if (p.key_source !== ".env") actions.append(button("Remove", async () => {
    const n = providerUsers(p.name).length;
    if (await sure("Remove " + p.label + "? " + (n ? plural(n, "department") + " can no longer use it." : "No department uses it."), "Remove")) { await act(() => post("/providers/" + enc(p.name) + "/delete", {}), p.label + " removed."); load(); }
  }, "danger"));
  box.appendChild(actions);
  if (p.test) box.appendChild(el("p", { class: p.test.ok ? "muted" : "status-exceeded" }, p.test.message + " (" + ago(p.test.at) + ")"));
  box.appendChild(detailLine("Who can use it", departments.length ? departments.map((d) => {
    const label = el("label", { class: "tick" }), tick = el("input", { type: "checkbox" }); tick.checked = d.providers.includes(p.name);
    tick.addEventListener("change", () => setAccess(d, p.name, tick.checked, manageData.users.filter((u) => u.department === d.name).length));
    label.append(tick, document.createTextNode(" " + d.name)); return label;
  }) : "No departments yet.", ...(departments.length ? [] : [button("Add department", openDeptDialog)])));
  box.append(detailLine("Price", priceText(p)), detailLine("API key", p.key_hint ? p.key_hint + (p.key_source === ".env" ? " (from the .env file)" : "") : "Not needed"));
  const preset = PRESETS.find((entry) => entry.id === (p.preset || p.name));
  box.appendChild(detailLine("Provider type", preset ? preset.label : "Custom"));
  if (p.base_url) box.appendChild(detailLine("Address", p.base_url));
  return box;
}
function renderProviders(list) {
  const box = $("m-providers"); box.replaceChildren();
  if (!list.length) { box.appendChild(emptyAction("No AI provider yet.", "+ Add provider", openProviderDialog)); return; }
  list.forEach((p) => {
    const [kind, words] = providerState(p), status = el("span", {}, words), nobody = !providerUsers(p.name).length;
    status.appendChild(el("small", { class: nobody ? "status-warning" : "" }, nobody ? "Nobody can use it yet" : p.test ? "Tested " + ago(p.test.at) : ""));
    box.append(...openRow([el("i", { class: "dot " + kind, "aria-hidden": "true" }), named(p.label, (p.model || "No model") + (p.billing_mode === "free" ? " · Free tier" : "")), status,
      el("span", { class: "amount", title: "This month" }, usdUnits(p.month.cost_usd_exact ?? p.month.cost_usd) > 0n ? money(p.month.cost_usd_exact ?? p.month.cost_usd) : "")], openProvider === p.name,
    () => { openProvider = openProvider === p.name ? null : p.name; renderProviders(providerData); refocus(box, p.label); }, () => providerDetails(p), "provider-row"));
  });
}
async function testProvider(p) {
  notify("Testing " + p.label + " ...", true);
  try { const r = await post("/providers/" + enc(p.name) + "/test", {}); await loadManage(); notify(p.label + ": " + r.message, r.ok); return r.ok; }
  catch (e) { notify(e.message, false); return false; }
}

// ---- adding a provider in three steps: choose, connect, finish
const wizard = { step: 1, preset: null, prices: {}, known: false };
const priceOrNull = (id) => $(id).disabled ? null : $(id).value.trim() || null;
function updateBilling(prefix) {
  const free = $(prefix + "-free").checked;
  $(prefix + "-in").disabled = $(prefix + "-out").disabled = free;
  if (prefix === "pv") $("pv-unknown-box").hidden = free || !!wizard.prices[$("pv-model").value.trim()];
  $(prefix + "-price-note").textContent = free
    ? "No per-token cost. We record usage without adding it to the department's spending. Check your plan before saving."
    : prefix === "pv" && wizard.known ? "Known price per 1M tokens. Leave empty to use it."
    : prefix === "pv" ? "Per 1M tokens, from the provider's price page. Without a price, requests to this model are blocked."
    : "Per 1M tokens. Without a price, requests to this model are blocked.";
}
for (const prefix of ["pv", "pe"]) {
  for (const mode of ["metered", "free"]) {
    $(prefix + "-" + mode).addEventListener("change", () => updateBilling(prefix));
  }
}
// Free tier is the admin's word only: nothing here can see what the provider really bills.
const sureFree = (model) => sure("Use Free tier for " + (model || "this model") + "? Yant Guard will not count its cost or stop it when the budget is used up. Check with the provider that this account is not billed.", "Use Free tier");
function openProviderDialog() {
  openDialog($("provider-dialog"), $("form-provider"), $("pv-error")); $("pv-models").replaceChildren(); wizard.prices = {};
  $("pv-departments").replaceChildren(...(manageData ? manageData.departments : []).map((d) => {
    const label = el("label", { class: "tick" }), tick = el("input", { type: "checkbox", value: d.name }); label.append(tick, document.createTextNode(" " + d.name)); return label;
  }));
  if (!$("pv-departments").children.length) $("pv-departments").textContent = "No departments yet. You can choose later.";
  goStep(1);
}
function choosePreset(p) {
  $("pv-metered").checked = true; wizard.preset = p; $("pv-name").value = p.custom ? "" : p.id; $("pv-url").value = p.url || ""; $("pv-key").value = ""; $("pv-model").value = "";
  $("pv-name-box").hidden = !p.custom; $("pv-url-box").hidden = !p.custom && !p.local; $("pv-key-box").hidden = !!p.local; $("pv-hint").textContent = p.hint; goStep(2);
}
function goStep(n) {
  wizard.step = n; const p = wizard.preset;
  $("pv-step").textContent = "Step " + n + " of 3"; $("pv-title").textContent = n === 1 ? "Which AI do you use?" : n === 2 ? "Connect " + (p.custom ? "your AI" : p.local ? "the AI on this computer" : p.label) : "Almost done";
  $("pv-choose").hidden = n !== 1; $("pv-connect").hidden = n !== 2; $("pv-finish").hidden = n !== 3; $("pv-error").hidden = true; $("pv-skip").hidden = true;
  $("pv-next").hidden = n === 1; $("pv-next").textContent = n === 2 ? (p.local ? "Check" : "Check key") : "Save and test"; $("pv-back").hidden = n === 1;
  if (n === 2) (p.custom ? $("pv-name") : p.local ? $("pv-url") : $("pv-key")).focus();
  if (n === 3) { showKnownPrice(); $("pv-model").focus(); }
}
PRESETS.forEach((p) => { const b = el("button", { type: "button" }, p.label); b.addEventListener("click", () => choosePreset(p)); $("pv-choose").appendChild(b); });
function showKnownPrice() {
  const known = wizard.prices[$("pv-model").value.trim()], exists = (providerData || []).some((x) => x.name === $("pv-name").value.trim().toLowerCase());
  wizard.known = !!known && !exists;             // a second account gets a name of its own, so its price has to be saved with it
  $("pv-in").placeholder = wizard.known ? known.in : ""; $("pv-out").placeholder = wizard.known ? known.out : "";
  if (known && exists && !$("pv-in").value && !$("pv-out").value) { $("pv-in").value = known.in; $("pv-out").value = known.out; }
  updateBilling("pv");
}
$("pv-model").addEventListener("input", showKnownPrice);
$("pv-key").addEventListener("input", () => {
  const key = $("pv-key").value.trim(), hit = KEY_HINTS.find(([prefix]) => key.startsWith(prefix));
  if (!hit || wizard.preset.custom || wizard.preset.id === hit[1]) return;
  choosePreset(PRESETS.find((x) => x.id === hit[1])); $("pv-key").value = key; $("pv-hint").textContent = "This looks like a " + wizard.preset.label + " key, so the provider was changed.";
});
async function connectProvider() {
  const key = $("pv-key").value.trim(), p = wizard.preset, name = $("pv-name").value.trim().toLowerCase();
  if (p.custom && !/^[a-z][a-z0-9_-]{1,29}$/.test(name)) throw new Error("Enter a short name: small letters, numbers, - or _, starting with a letter.");
  if ((p.custom || p.local) && !$("pv-url").value.trim()) throw new Error("Enter the web address.");
  if (!key && !p.local) throw new Error("Paste the API key first.");
  const r = await post("/providers/discover", { name: name, base_url: $("pv-url").value.trim() || null, api_key: key || null });
  if (!r.ok) { $("pv-skip").hidden = false; throw new Error(r.message); }
  $("pv-models").replaceChildren(...r.models.map((m) => el("option", { value: m }))); wizard.prices = r.prices || {};
  if (!$("pv-model").value) { const want = PREFERRED[p.id]; $("pv-model").value = (want && r.models.find((m) => want.test(m))) || r.models[0] || ""; }
  goStep(3); $("pv-found").textContent = r.message;
}
async function saveNewProvider() {
  const p = wizard.preset, model = $("pv-model").value.trim(), priceIn = priceOrNull("pv-in"), priceOut = priceOrNull("pv-out");
  if (!model) throw new Error("Choose a model.");
  if ((priceIn === null) !== (priceOut === null)) throw new Error("Enter both prices, or leave both empty.");
  if (!$("pv-free").checked && priceIn === null && !wizard.known && !$("pv-unknown").checked) throw new Error("Enter the price, or tick that you do not know it yet.");
  if (!$("pv-free").checked && priceIn === null && !wizard.known && !await sure("Save " + model + " without a price? Its requests are blocked until you set one.", "Save without a price")) throw new Error("Not saved. Enter both prices first.");
  if ($("pv-free").checked && !await sureFree(model)) throw new Error("Not saved. Check your plan with the provider, or choose Metered.");
  const r = await post("/providers", { name: $("pv-name").value.trim(), label: p.custom ? $("pv-name").value.trim() : p.local ? "Local model" : p.label, base_url: $("pv-url").value.trim() || null,
    billing_mode: $("pv-free").checked ? "free" : "metered", model: model, api_key: $("pv-key").value.trim() || null, price_in: priceIn, price_out: priceOut, new: true });
  const chosen = [...$("pv-departments").querySelectorAll("input:checked")].map((x) => x.value);
  closeDialog($("provider-dialog")); $("pv-key").value = ""; openProvider = r.name;
  try { for (const d of chosen) await post("/access", { department: d, provider: r.name, allowed: true }); } catch (e) { notify(e.message, false); }
  await loadManage(); const saved = providerData.find((x) => x.name === r.name); if (saved) await testProvider(saved);
  load();
}
$("form-provider").addEventListener("submit", async (ev) => {
  ev.preventDefault(); if (wizard.step === 1) return;
  const next = $("pv-next"), words = next.textContent; next.disabled = true; next.textContent = wizard.step === 2 ? "Checking ..." : "Saving ..."; $("pv-error").hidden = true;
  try { await (wizard.step === 2 ? connectProvider() : saveNewProvider()); } catch (e) { next.textContent = words; dialogError($("pv-error"), e); } finally { next.disabled = false; }
});
$("pv-skip").addEventListener("click", () => { goStep(3); $("pv-found").textContent = ""; });
$("pv-back").addEventListener("click", () => goStep(wizard.step - 1));
$("pv-cancel").addEventListener("click", () => closeDialog($("provider-dialog")));
$("provider-dialog").addEventListener("close", () => { $("pv-key").value = ""; });
$("add-provider").addEventListener("click", openProviderDialog);

// ---- changing one: its key, or its model and price
let editedProvider = null, editPart = "key";
async function openProviderEdit(p, part) {
  editedProvider = p; editPart = part; openDialog($("provider-edit-dialog"), $("form-provider-edit"), $("pe-error"));
  $("pe-title").textContent = (part === "key" ? "Change key: " : "Model and price: ") + p.label; $("pe-key-part").hidden = part !== "key"; $("pe-model-part").hidden = part === "key";
  $("pe-url-box").hidden = !p.base_url; $("pe-url").value = p.base_url || ""; $("pe-model").value = p.model || ""; $("pe-in").value = p.price_in == null ? "" : p.price_in; $("pe-out").value = p.price_out == null ? "" : p.price_out;
  $(p.billing_mode === "free" ? "pe-free" : "pe-metered").checked = true;
  updateBilling("pe");
  $("pe-models").replaceChildren();
  let known = {};
  $("pe-model").oninput = () => {
    const model = $("pe-model").value.trim(), k = known[model];
    $(model === p.model && p.billing_mode === "free" ? "pe-free" : "pe-metered").checked = true;
    $("pe-in").value = k ? k.in : "";
    $("pe-out").value = k ? k.out : "";
    updateBilling("pe");
  };
  if (part === "key") { $("pe-key").focus(); return; }
  $("pe-model").focus();
  try {                                            // the model names are a help, not needed to save
    const r = await post("/providers/discover", { name: p.name, base_url: p.base_url }); if (editedProvider !== p) return;
    $("pe-models").replaceChildren(...r.models.map((m) => el("option", { value: m })));
    known = r.prices || {};
  } catch (e) { /* type the name instead */ }
}
$("form-provider-edit").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const p = editedProvider, key = $("pe-key").value.trim(), priceIn = priceOrNull("pe-in"), priceOut = priceOrNull("pe-out");
  // A price nobody typed (from the built-in list) stays that way: sending it back would mark it as entered by an admin.
  const untouched = $("pe-model").value.trim() === p.model && priceIn === p.price_in && priceOut === p.price_out && !OWN_PRICE.includes(p.price_source);
  if (editPart === "key" && !key && p.key_hint) { dialogError($("pe-error"), new Error("Paste the new key.")); return; }
  if (editPart === "model" && !$("pe-free").checked && priceIn === null && priceOut === null && !await sure("Save " + $("pe-model").value.trim() + " without a price? If it has no approved or built-in price, its requests are blocked until you set one.", "Save without a price")) return;
  const newlyFree = $("pe-free").checked && (p.billing_mode !== "free" || $("pe-model").value.trim() !== p.model);
  if (editPart === "model" && newlyFree && !await sureFree($("pe-model").value.trim())) return;
  try {
    await post("/providers", { name: p.name, billing_mode: $("pe-free").checked ? "free" : "metered", label: p.label, base_url: p.base_url ? $("pe-url").value.trim() : null, model: $("pe-model").value.trim() || null, api_key: key || null, price_in: untouched ? null : priceIn, price_out: untouched ? null : priceOut, new: false });
    closeDialog($("provider-edit-dialog")); await testProvider(p); load();
  } catch (e) { dialogError($("pe-error"), e); }
});
$("pe-cancel").addEventListener("click", () => closeDialog($("provider-edit-dialog")));
$("provider-edit-dialog").addEventListener("close", () => { $("pe-key").value = ""; $("pe-model").oninput = null; });

// ---- model prices: one line for the model each provider uses; nothing changes until an admin approves it
let priceData = null;
const OTHER_MODELS = "https://models.litellm.ai/", OWN_PRICE = ["manual", "migration", "prices_json"];
const SKIPPED = {
  not_found: "was not found in the latest price sync. It may be retired, so check with the provider.",
  zero: "has a price of 0 in the price list. It may be free or billed in another way, so check with the provider.",
  incomplete: "has no complete price in the price list. Check with the provider.",
  conflict: "has two different prices in the price list. Check with the provider.",
};
const syncedItems = () => (priceData ? priceData.items.filter((i) => i.in_use) : []);
const rates = (x) => "$" + x.in + " in, $" + x.out + " out";
const isMissing = (item) => item.state === "no_price" && !item.kept;
async function decidePrice(item, what, body, done) {
  if (!await act(() => post("/prices/" + item.id + "/" + what, body), done)) await loadManage();       // show what is true now
}
const sourceNote = (x) => OWN_PRICE.includes(x.source) ? " (your price)" : x.source === "fallback" ? BUILT_IN_NOTE : "";
function changeTag(c, side) {                      // the colour is the size of the change, the sign is its direction
  const text = c.percent == null ? "from $0" : /^[+-]0\.0$/.test(c.percent) ? c.percent[0] + "<0.1%" : c.percent + "%";
  return el("span", { class: "price-change " + c.level }, text + " " + side);
}
function priceButtons(p, item, words) {            // use the synced price, or cancel it and go back
  const own = item.state === "admin_price", waiting = item.state === "waiting", synced = !!item.live && item.live.source === "reference";
  const next = { in: item.changes.input.new, out: item.changes.output.new }, shown = item.live ? item.live.version_id : null, buttons = [];
  if (waiting) {                                   // an own price is never compared on the page
    const line = el("span", { class: "price-line" }, "New " + rates(next));
    for (const [kind, side] of [["input", "in"], ["output", "out"]]) if (item.changes[kind].flagged) line.append(" ", changeTag(item.changes[kind], side));
    words.appendChild(line);
  }
  if (item.long_prompt && (waiting || synced)) words.appendChild(el("span", { class: "price-line" }, "Long prompts cost more than this."));
  if (!synced || waiting || item.state === "rejected") buttons.push(button("Apply LiteLLM price", async () => {
    const now = item.live ? rates(item.live) : "no price";
    if (!waiting && !await sure((own ? "Stop using your own price for " + item.model + " and apply the LiteLLM price?" : "Apply the LiteLLM price for " + item.model + "?") +
      (now === rates(next) ? " The price stays " + now + "." : " It changes from " + now + " to " + rates(next) + ".") + " You can go back at any time.", "Apply LiteLLM price")) return;
    await decidePrice(item, "approve", { live_version_id: shown, replace_admin_price: own }, p.label + " now uses " + rates(next) + ".");
  }, waiting ? "add" : ""));
  if (waiting) buttons.push(button("Reject", () => decidePrice(item, "reject", {}, p.label + (item.live ? " keeps its price." : " still has no price, so its requests are blocked."))));
  else if (synced) buttons.push(button("Stop using LiteLLM price", async () => {
    const back = item.before;
    if (await sure("Stop using the LiteLLM price for " + item.model + "? " + (back ? "It goes back from " + rates(item.live) + " to " + rates(back) + sourceNote(back) + "." : "It had no price before, so its requests will be blocked."), "Stop using LiteLLM price"))
      await decidePrice(item, "cancel", { live_version_id: shown }, p.label + (back ? " now uses " + rates(back) + "." : " has no price now, so its requests are blocked."));
  }));
  return buttons;
}
function missingPrice(p, item, words) {
  words.appendChild(el("span", { class: "price-line" }, "This model " + SKIPPED[item.skipped]));
  const change = button("Change model or price", () => openProviderEdit(p, "model"));
  if (!item.live) return [change];
  return [button("Keep using", async () => {
    if (await sure("Keep using " + item.model + "?\nThis model " + SKIPPED[item.skipped] + "\n\u2022 The cost may be wrong if the price has changed.\n\u2022 Requests may fail if the provider has retired this model.\nCurrent price: " + rates(item.live) + " per 1M tokens", "Keep using"))
      await decidePrice(item, "keep", {}, p.label + " keeps its price. You will be reminded in 30 days.");
  }), change];
}
function priceRow(p) {
  const row = el("div", { class: "row" }), words = el("div", { class: "row-main" }), item = syncedItems().find((i) => i.provider === p.name);
  words.append(el("strong", {}, p.model || "No model"), document.createTextNode(" " + p.label),
    el("span", { class: "price-line" }, (p.price_in == null ? "Price: " : "Now ") + priceText(p) + (p.billing_mode !== "free" && OWN_PRICE.includes(p.price_source) ? " (your price)" : "")));
  row.appendChild(words);
  if (p.billing_mode === "free") return row;
  if (item && item.changes.input) row.append(...priceButtons(p, item, words));
  else if (item && isMissing(item)) row.append(...missingPrice(p, item, words));
  return row;
}
function renderPrices() {
  const box = $("m-prices"), d = priceData; box.replaceChildren();
  $("price-synced").textContent = !d ? "" : d.synced_at ? "Last sync: " + ago(d.synced_at) + " by " + d.synced_by : "No sync yet";
  if (!d) box.appendChild(el("p", { class: "status-exceeded" }, "Could not load the synced prices."));
  $("sync-prices").disabled = providerData.length > 0 && providerData.every((p) => p.billing_mode === "free");
  box.append(...providerData.map(priceRow));
  if (!providerData.length) box.appendChild(el("p", { class: "muted" }, "No AI provider yet."));
  const more = el("p", { class: "note" });
  more.appendChild(el("a", { href: OTHER_MODELS, target: "_blank", rel: "noopener noreferrer" }, "See other models")); box.appendChild(more);
}
function priceTodo() {                             // only the models in use, and nothing about an admin's own prices
  if (!priceData || !priceData.synced_at) return [];
  const items = syncedItems(), waiting = items.filter((i) => i.state === "waiting").length, open = () => button("Open", () => showTab("providers"));
  const rows = items.filter((i) => isMissing(i) && i.live).map((i) => attentionRow("warning", i.model, "has no usable price in the latest sync", open()));   // without any price it is listed above as blocked
  if (waiting) rows.unshift(attentionRow("providers", plural(waiting, "synced price"), waiting === 1 ? "is waiting for your review" : "are waiting for your review", open()));
  if (priceData.stale && providerData.some((p) => p.billing_mode !== "free")) rows.push(attentionRow("warning", "Model prices", "were last synced more than 30 days ago", open()));
  return rows;
}
$("sync-prices").addEventListener("click", async (ev) => {
  const b = ev.currentTarget, words = b.textContent; b.disabled = true; b.textContent = "Syncing ...";
  await act(() => post("/prices/sync"), "Prices synced. Nothing changes until you choose a synced price."); b.disabled = false; b.textContent = words;
});

// ---- price history: read only
const HISTORY_ROWS = 25, priceLog = { data: null, column: 0, down: true, shown: HISTORY_ROWS };
const priceCell = (x) => x ? rates(x) : "No price";
const priceType = (c) => !c.new ? "-" : OWN_PRICE.includes(c.new.source) ? "Your price" : c.new.source === "reference" ? "Synced price" : "Built-in price";
const priceOrder = (x) => x ? [Number(x.in), Number(x.out)] : [-1, -1];      // "no price" comes before $0
const HISTORY = [                                  // title, what the cell shows, what it is sorted by
  ["When", (c) => when(c.at), (c) => [Date.parse(c.at)]],
  ["Model", (c) => c.model, (c) => [c.model, providerLabel(c.provider)]],
  ["Old price", (c) => priceCell(c.old), (c) => priceOrder(c.old)],
  ["New price", (c) => priceCell(c.new), (c) => priceOrder(c.new)],
  ["Type", priceType, (c) => [priceType(c)]],
  ["By", (c) => c.by || "-", (c) => [c.by || ""]],
];
function compareKeys(a, b) { for (let i = 0; i < a.length; i++) { if (a[i] < b[i]) return -1; if (a[i] > b[i]) return 1; } return 0; }
function historyRow(c) {
  const row = el("tr");
  HISTORY.forEach(([title, text]) => { const cell = el("td", {}, text(c)); if (title === "Model") cell.appendChild(el("small", {}, providerLabel(c.provider))); row.appendChild(cell); });
  return row;
}
function historySince(period) {                     // in the time zone of this computer
  if (period === "today") return new Date().setHours(0, 0, 0, 0);
  return period ? Date.now() - Number(period) * 86400000 : -Infinity;
}
function renderPriceHistory() {
  const box = $("price-history"), d = priceLog.data, q = $("history-search").value.trim().toLowerCase(); if (!d) return;
  box.replaceChildren(); ["history-search", "history-period", "history-sort"].forEach((id) => { $(id).hidden = !d.changes.length; });
  $("history-sort").value = priceLog.column ? "" : priceLog.down ? "newest" : "oldest";      // a column title can change the order too
  if (!d.changes.length) { box.appendChild(emptyState("No price has been changed yet.")); return; }
  const key = HISTORY[priceLog.column][2], way = priceLog.down ? -1 : 1, since = historySince($("history-period").value);
  const found = d.changes.filter((c) => Date.parse(c.at) >= since && [c.model, providerLabel(c.provider), priceType(c), c.by || ""].some((x) => x.toLowerCase().includes(q)))
    .sort((a, b) => way * compareKeys(key(a), key(b)) || Date.parse(b.at) - Date.parse(a.at));
  if (!found.length) { box.appendChild(emptyAction("Nothing matches.", "Clear", () => { $("history-search").value = ""; $("history-period").value = ""; renderPriceHistory(); })); return; }
  const scroll = el("div", { class: "scroll" }), table = el("table"), head = el("tr"), body = el("tbody"), thead = el("thead");
  HISTORY.forEach(([title], i) => {
    const cell = el("th", { scope: "col", "aria-sort": i !== priceLog.column ? "none" : priceLog.down ? "descending" : "ascending" }), sort = el("button", { type: "button" }, title);
    sort.addEventListener("click", () => { priceLog.down = i === priceLog.column ? !priceLog.down : i === 0; priceLog.column = i; renderPriceHistory(); $("price-history").querySelectorAll("th button")[i].focus(); });
    cell.appendChild(sort); head.appendChild(cell);
  });
  body.append(...found.slice(0, priceLog.shown).map(historyRow)); thead.appendChild(head); table.append(thead, body); scroll.appendChild(table); box.appendChild(scroll);
  const more = el("div", { class: "more" }), left = found.length - priceLog.shown;
  if (left > 0) more.appendChild(button("Show more", () => { priceLog.shown += HISTORY_ROWS; renderPriceHistory(); }));
  more.appendChild(el("span", { class: "muted" }, int(Math.min(found.length, priceLog.shown)) + " of " + plural(found.length, "change") + (d.total > d.changes.length ? ". Only the newest " + int(d.changes.length) + " are listed." : "")));
  box.appendChild(more);
}
async function loadPriceHistory() {
  try {
    const r = await fetch("/dashboard/api/price-history", { cache: "no-store" });
    if (r.status === 401) { location.replace("/dashboard/login"); return; }
    if (!r.ok) throw new Error("The server answered HTTP " + r.status + ".");
    priceLog.data = await r.json(); renderPriceHistory();
  } catch (e) { notify("Could not load the price history: " + e.message, false); }
}
$("history-search").addEventListener("input", () => { priceLog.shown = HISTORY_ROWS; renderPriceHistory(); });
$("history-period").addEventListener("change", () => { priceLog.shown = HISTORY_ROWS; renderPriceHistory(); });
$("history-sort").addEventListener("change", () => { priceLog.column = 0; priceLog.down = $("history-sort").value === "newest"; renderPriceHistory(); });

async function loadManage() {
  try {
    const r = await fetch("/dashboard/api/manage", { cache: "no-store" });
    if (r.status === 401) { location.replace("/dashboard/login"); return; }
    if (!r.ok) throw new Error("The server answered HTTP " + r.status + ".");
    const d = await r.json();
    const pr = (await (await fetch("/dashboard/api/providers", { cache: "no-store" })).json()).providers;
    const prices = await fetch("/dashboard/api/prices", { cache: "no-store" });
    manageData = d; providerData = pr; priceData = prices.ok ? await prices.json() : null;
    renderDepartments(d); renderSignups(d); renderUsers(d); renderProviders(pr); renderPrices(); renderPriceHistory();
    renderTodo(); if (summaryData) renderModels(summaryData.by_model);      // now the provider names are known
    renderAdminActivity(d.actions);
  } catch (e) { notify("Could not load the management data: " + e.message, false); }
}

// ---- settings page
let settingsData = null, allActions = false;
async function loadSettings() {
  try {
    const r = await fetch("/dashboard/api/settings", { cache: "no-store" });
    if (r.status === 401) { location.replace("/dashboard/login"); return; }
    if (!r.ok) throw new Error("The server answered HTTP " + r.status + ".");
    settingsData = await r.json(); renderSettings(settingsData);
  } catch (e) { notify("Could not load the settings: " + e.message, false); }
}
function showAdminSignIn(r) {
  showHandover(r.username + " can sign in now", "Your Yant Guard admin account\n\nUsername: " + r.username + "\nPassword: " + r.password + "\n\nChange the password after you sign in.",
    "Send it privately. The password is shown only once.", "Copy message");
}
function adminRow(a) {
  const row = el("div", { class: "row" }), words = named(a.username, a.me ? "You" : a.last_signed_in ? "Last signed in " + ago(a.last_signed_in) : "Has not signed in yet"); words.classList.add("row-main");
  row.appendChild(words);
  if (a.me) { row.appendChild(button("Change password", openPassword)); return row; }
  row.append(button("Reset password", async () => {
    if (!await sure("Give " + a.username + " a new password? The old one stops working and they are signed out.", "Reset password")) return;
    try { showAdminSignIn(await post("/admins/" + a.id + "/reset")); loadManage(); } catch (e) { notify(e.message, false); }
  }), button("Remove", async () => {
    if (!await sure("Remove the admin " + a.username + "? They are signed out at once.", "Remove admin")) return;
    await act(() => post("/admins/" + a.id + "/remove"), a.username + " is no longer an admin."); loadSettings();
  }, "danger"));
  return row;
}
function renderSettings(d) {
  $("s-admins").replaceChildren(...d.admins.map(adminRow));
  $("signup-on").setAttribute("aria-pressed", String(d.signup.enabled)); $("signup-off").setAttribute("aria-pressed", String(!d.signup.enabled));
  if (document.activeElement !== $("signup-domain")) $("signup-domain").value = d.signup.domain;

  const address = $("s-address"), row = el("div", { class: "row" }), words = named(d.shared && d.address ? d.address : "Only this computer can connect",
    d.shared && d.address ? "Put this address in YantChat on the other computers" : "To let other computers use YantChat, start Yant Guard with --share"); words.classList.add("row-main");
  row.append(icon(d.shared ? "ok" : "warning", d.shared ? "good" : "warn"), words);
  if (d.shared && d.address) row.appendChild(button("Copy", async () => {
    try { await navigator.clipboard.writeText(d.address); notify("Address copied.", true); } catch (e) { notify("Could not copy. Select the address and press Ctrl+C.", false); }
  }));
  address.replaceChildren(row);

  const box = $("s-backup"), line = el("div", { class: "row" }), last = d.backup;
  const text = named(last ? "Last backup: " + ago(last.at) : "No backup yet", last ? last.folder : "Saves the database and its key file in a folder on this computer"); text.classList.add("row-main");
  line.append(icon(last ? "ok" : "warning", last ? "good" : "warn"), text, button("Back up now", async (ev) => {
    const b = ev.currentTarget; b.disabled = true; await act(() => post("/backup"), "Backup saved."); await loadSettings(); b.disabled = false;
  }, "add"));
  box.replaceChildren(line);
  if (last) box.appendChild(el("p", { class: "muted note" }, last.has_key ? "Copy this folder to another disk and keep it safe: whoever has it can read the saved keys and chats."
    : "The key is set with YANTGUARD_SECRET_KEY, so it is not in the backup. Keep it safe yourself: without it, saved keys and chats cannot be read."));
}
async function saveSignup(enabled, domain, text) {
  try { await post("/settings/signup", { enabled: enabled, domain: domain }); notify(text, true); $("signup-domain").blur(); loadManage(); } catch (e) { notify(e.message, false); }
  loadSettings();
}
$("signup-on").addEventListener("click", () => settingsData && saveSignup(true, settingsData.signup.domain, "Employees can ask for an account."));
$("signup-off").addEventListener("click", () => settingsData && saveSignup(false, settingsData.signup.domain, "Only admins can add people now."));
$("form-domain").addEventListener("submit", (ev) => {
  ev.preventDefault(); const domain = $("signup-domain").value.trim();
  saveSignup(!settingsData || settingsData.signup.enabled, domain, domain ? "Only " + domain.replace(/^@/, "") + " addresses are accepted." : "Any email is accepted.");
});
$("add-admin").addEventListener("click", () => { openDialog($("admin-dialog"), $("form-admin"), $("admin-error")); $("admin-username").focus(); });
$("admin-cancel").addEventListener("click", () => closeDialog($("admin-dialog")));
$("form-admin").addEventListener("submit", async (ev) => {
  ev.preventDefault(); const name = $("admin-username").value.trim();
  if (!name) { dialogError($("admin-error"), new Error("Enter a username.")); return; }
  try { const r = await post("/admins", { username: name }); closeDialog($("admin-dialog")); loadSettings(); loadManage(); showAdminSignIn(r); } catch (e) { dialogError($("admin-error"), e); }
});

// What admins did, as sentences. {d} is the stored detail; an action that is not listed is shown as it was stored.
const ACTION_TEXT = {
  "admin account created": "created the first admin account", "changed own password": "changed their own password", "signed in": "signed in", "login failed": "Failed sign-in: {d}",
  "added department": "added the department {d}", "added user": "added {d}", "approved sign-up": "approved a sign-up for {to}", "rejected sign-up": "rejected a sign-up request",
  "set login": "gave {d} a new sign-in", "removed login": "removed the email sign-in of {d}", "moved user": "moved {from} to {to}", "enabled user": "turned on access for {d}", "disabled user": "turned off access for {d}",
  "created key": "created an API key for {d}", "replaced key": "replaced the API keys of {d}", "revoked key": "cancelled the API key {d}...", "allowed provider": "allowed {d}", "blocked provider": "blocked {d}",
  "set budget": "set the limit of {d}", "removed budget": "removed the limit of {d}", "saved provider": "saved the provider {d}", "removed provider": "removed the provider {d}", "tested provider": "tested {d}",
  "changed security rule": "changed the filter: {d}", "added security rule": "added to the filter: {d}", "edited security rule": "edited in the filter: {d}", "deleted security rule": "deleted from the filter: {d}",
  "added admin": "added the admin {d}", "removed admin": "removed the admin {d}", "reset admin password": "reset the password of the admin {d}", "changed sign-up rules": "changed sign-ups: {d}", "made a backup": "made a backup",
  "admin password reset in the admin menu": "Password of the admin {d} was reset in the admin menu",
};
const plainRules = (text) => text.replace(/^(\S+) -> (mask|block|off)$/, (all, rule, action) => ruleText(rule)[0] + " -> " + action).replace(/ -> mask$/, ": Hide").replace(/ -> block$/, ": Stop").replace(/ -> off$/, ": Off");
function actionSentence(a) {
  const detail = plainRules(a.detail || ""), [from, to] = detail.split(" -> "), words = ACTION_TEXT[a.action];
  const said = words ? words.replace("{d}", () => detail).replace("{from}", () => from).replace("{to}", () => to || "") : a.action + (detail ? ": " + detail : "");
  return a.admin_name ? a.admin_name + " " + said : said;
}
function renderAdminActivity(list) {
  const box = $("m-actions"); box.replaceChildren();
  if (!list.length) { box.appendChild(emptyState("Nothing yet.")); return; }
  list.slice(0, allActions ? list.length : 8).forEach((a) => {
    const row = el("div", { class: "row" });
    row.append(el("span", { class: "row-main" }, actionSentence(a)), el("span", { class: "muted", title: when(a.created_at) }, ago(a.created_at))); box.appendChild(row);
  });
  if (list.length > 8) { const more = el("div", { class: "more" }); more.appendChild(button(allActions ? "Show fewer" : "Show last " + list.length, () => { allActions = !allActions; renderAdminActivity(list); })); box.appendChild(more); }
}

// ---- the small dialogs. Errors show inside the dialog (a toast would sit behind it).
function openDialog(dialog, form, err) { form.reset(); err.hidden = true; if (typeof dialog.showModal === "function") dialog.showModal(); }
function closeDialog(dialog) { if (dialog.open && typeof dialog.close === "function") dialog.close(); }
function dialogError(err, e) { err.textContent = e.message; err.hidden = false; }

function openDeptDialog() { openDialog($("dept-dialog"), $("form-department"), $("dept-error")); $("new-department").focus(); }
function openUserDialog() {
  if (!manageData || !manageData.departments.length) { openDeptDialog(); return; }     // a user needs a department first
  $("nu-email-box").hidden = false;
  openDialog($("user-dialog"), $("form-user"), $("user-error")); $("new-user").focus();
}
let loginUser = "";
function openLoginDialog(user) {
  loginUser = user; $("ls-title").textContent = user;
  openDialog($("login-dialog"), $("form-login-set"), $("login-error")); $("ls-email").focus();
}
let movedUser = "";
function openMoveDialog(u) {
  movedUser = u.user; $("move-title").textContent = u.user;
  openDialog($("move-dialog"), $("form-move"), $("move-error")); fillDepartments("move-to", "", u.department);
}
$("move-cancel").addEventListener("click", () => closeDialog($("move-dialog")));
$("form-move").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const to = $("move-to").value;
  try {
    await post("/users/" + enc(movedUser) + "/department", { department: to });
    closeDialog($("move-dialog")); notify(movedUser + " is in " + to + " now.", true); refreshAll();
  } catch (e) { dialogError($("move-error"), e); }
});
let keyUser = "";
function openKeyDialog(u) {
  keyUser = u.user; $("key-user").textContent = u.user; $("key-replace-box").hidden = !u.active_keys;
  openDialog($("key-dialog"), $("form-key"), $("key-error"));
}
$("key-cancel").addEventListener("click", () => closeDialog($("key-dialog")));
$("form-key").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    const r = await post("/users/" + enc(keyUser) + "/keys", { replace: $("key-replace").checked });
    closeDialog($("key-dialog")); await loadManage(); showKey(r.user, r.key);
  } catch (e) { dialogError($("key-error"), e); }
});
$("nu-program").addEventListener("change", () => { $("nu-email-box").hidden = $("nu-program").checked; });
let limitDepartment = "";
function openLimitDialog(department, limit) {
  limitDepartment = department; $("limit-title").textContent = department;
  openDialog($("limit-dialog"), $("form-limit"), $("limit-error"));
  $("limit-value").value = limit == null ? "" : limit; $("limit-value").focus();
}
$("limit-cancel").addEventListener("click", () => closeDialog($("limit-dialog")));
$("form-limit").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const raw = $("limit-value").value.trim(), limit = raw || null;
  if (limit !== null && !(limit > 0)) { dialogError($("limit-error"), new Error("Enter an amount above 0, or leave it empty for no limit.")); return; }
  try {
    await post("/budgets", { department: limitDepartment, monthly_limit_usd: limit });
    closeDialog($("limit-dialog")); notify(limit === null ? limitDepartment + " has no limit now." : "Limit saved for " + limitDepartment + ".", true); refreshAll();
  } catch (e) { dialogError($("limit-error"), e); }
});
$("add-user").addEventListener("click", openUserDialog);
$("add-dept").addEventListener("click", openDeptDialog);
$("dept-cancel").addEventListener("click", () => closeDialog($("dept-dialog")));
$("user-cancel").addEventListener("click", () => closeDialog($("user-dialog")));
$("login-cancel").addEventListener("click", () => closeDialog($("login-dialog")));

$("form-department").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try { await post("/departments", { name: $("new-department").value }); closeDialog($("dept-dialog")); notify("Department added.", true); await loadManage(); }
  catch (e) { dialogError($("dept-error"), e); }
});
$("form-user").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const name = $("new-user").value.trim(), email = $("nu-email").value.trim(), program = $("nu-program").checked;
  if (!name) { dialogError($("user-error"), new Error("Enter a name.")); $("new-user").focus(); return; }
  if (!program && !email) { dialogError($("user-error"), new Error("Enter their email.")); $("nu-email").focus(); return; }
  const save = ev.submitter || $("form-user").querySelector("[type=submit]"); save.disabled = true;       // a double click must not add two
  try {
    const r = await post("/users", { name: name, department: $("new-user-dept").value, email: program ? null : email });
    closeDialog($("user-dialog")); people.user = r.user; await loadManage();
    if (r.key) showKey(r.user, r.key); else showSignIn(r);
  } catch (e) { dialogError($("user-error"), e); } finally { save.disabled = false; }
});
$("form-login-set").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try { const r = await post("/users/" + enc(loginUser) + "/login", { email: $("ls-email").value.trim() }); closeDialog($("login-dialog")); await loadManage(); showSignIn(r); }
  catch (e) { dialogError($("login-error"), e); }
});

// ================================================================ start
(async function start() {
  try {
    const info = await (await fetch("/dashboard/api/session", { cache: "no-store" })).json();
    if (!info.authenticated) { location.replace("/dashboard/login"); return; }
    $("admin-name").textContent = $("account-button").title = info.username; $("admin-initial").textContent = [...info.username][0].toUpperCase();
  } catch (e) { /* load() reports the problem */ }
  load(); loadManage();
})();
