"use strict";
const $ = (id) => document.getElementById(id);
const el = (tag, attrs, text) => {
  const e = document.createElement(tag);
  Object.entries(attrs || {}).forEach(([k, v]) => e.setAttribute(k, v));
  if (text !== undefined) e.textContent = text;
  return e;
};
function money(value) {
  if (value == null) return "-";
  const text = typeof value === "number" ? value.toFixed(12) : String(value);
  const [whole, part = ""] = text.split(".");
  const places = part.padEnd(12, "0");
  const units = BigInt(whole + places.slice(0, 4)), rest = BigInt(places.slice(4));
  const up = rest > 50000000n || (rest === 50000000n && units % 2n === 1n);
  const digits = String(units + (up ? 1n : 0n)).padStart(5, "0");
  return "$" + digits.slice(0, -4) + "." + digits.slice(-4);
}
let apiKey = "", providers = [];

// ---------------------------------------------------------------- theme
function applyTheme(t) {
  document.documentElement.setAttribute("data-theme", t);
  try { localStorage.setItem("yc_theme", t); } catch (e) { /* private mode */ }
  const b = $("theme"); if (b) b.textContent = t === "dark" ? "☀ Light" : "🌙 Dark";
}
(function initTheme() {
  let t = "";
  try { t = localStorage.getItem("yc_theme") || ""; } catch (e) { /* ignore */ }
  if (t !== "light" && t !== "dark") t = window.matchMedia && matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  applyTheme(t);
})();

// ---------------------------------------------------------------- copy
async function copyText(text, button) {
  let ok = false;
  try { await navigator.clipboard.writeText(text); ok = true; } catch (e) {
    try {
      const t = document.createElement("textarea"); t.value = text; document.body.appendChild(t); t.select();
      ok = document.execCommand("copy"); t.remove();
    } catch (e2) { ok = false; }
  }
  if (button) {
    const old = button.textContent; button.textContent = ok ? "Copied" : "Could not copy";
    setTimeout(() => { button.textContent = old; }, 1400);
  }
}
function copyButton(getText) {
  const b = el("button", { type: "button", class: "mini" }, "Copy");
  b.addEventListener("click", () => copyText(getText(), b));
  return b;
}

// ---------------------------------------------------------------- formatted answers
// A small Markdown reader: headings, lists, quotes, tables, code blocks, bold, italic, `code`. Everything is
// built as text nodes, so an answer can never inject HTML or scripts. Links are shown as text, never opened.
const INLINE = /`([^`\n]+)`|\*\*(.+?)\*\*|(?<![\w*])\*(?!\s)([^*\n]+?)\*(?![\w*])|\[([^\]\n]+)\]\((https?:\/\/[^)\s]+)\)/g;
function inline(parent, text) {
  const re = new RegExp(INLINE.source, "g");   // its own copy: bold/italic call inline() again inside the loop
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) parent.appendChild(document.createTextNode(text.slice(last, m.index)));
    if (m[1] !== undefined) parent.appendChild(el("code", {}, m[1]));
    else if (m[2] !== undefined) { const b = el("strong"); inline(b, m[2]); parent.appendChild(b); }
    else if (m[3] !== undefined) { const i = el("em"); inline(i, m[3]); parent.appendChild(i); }
    else { parent.appendChild(el("span", { class: "link", title: m[5] }, m[4])); parent.appendChild(document.createTextNode(" (" + m[5] + ")")); }
    last = m.index + m[0].length;
  }
  if (last < text.length) parent.appendChild(document.createTextNode(text.slice(last)));
}
function codeBlock(code, lang) {
  const box = el("div", { class: "code" }), head = el("div", { class: "code-head" });
  head.appendChild(el("span", {}, lang || "code")); head.appendChild(copyButton(() => code));
  const pre = el("pre"); pre.appendChild(el("code", {}, code));
  box.append(head, pre); return box;
}
const cells = (row) => row.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
const TABLE_SEP = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;
const ITEM = /^(\s*)([-*•]|\d+[.)])\s+(.*)$/;
function renderMarkdown(src) {
  const root = el("div", { class: "md" });
  const lines = String(src).replace(/\r\n?/g, "\n").split("\n");
  let i = 0, para = [], m;
  const flush = () => { if (para.length) { const p = el("p"); inline(p, para.join("\n")); root.appendChild(p); para = []; } };
  while (i < lines.length) {
    const line = lines[i];
    if ((m = /^\s*```\s*([\w+#.-]*)\s*$/.exec(line))) {
      flush(); const code = []; i++;
      while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) code.push(lines[i++]);
      i++; root.appendChild(codeBlock(code.join("\n"), m[1])); continue;
    }
    if (!line.trim()) { flush(); i++; continue; }
    if ((m = /^(#{1,6})\s+(.*)$/.exec(line))) {
      flush(); const h = el("h" + Math.min(6, m[1].length + 2)); inline(h, m[2]); root.appendChild(h); i++; continue;
    }
    if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { flush(); root.appendChild(el("hr")); i++; continue; }
    if (/^\s*>/.test(line)) {
      flush(); const q = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) q.push(lines[i++].replace(/^\s*>\s?/, ""));
      const b = el("blockquote"); inline(b, q.join("\n")); root.appendChild(b); continue;
    }
    if (line.includes("|") && i + 1 < lines.length && TABLE_SEP.test(lines[i + 1])) {
      flush(); const wrap = el("div", { class: "table-wrap" }), t = el("table"), hr = el("tr");
      cells(line).forEach((c) => { const th = el("th"); inline(th, c); hr.appendChild(th); });
      t.appendChild(el("thead")).appendChild(hr); const body = el("tbody"); i += 2;
      while (i < lines.length && lines[i].trim() && lines[i].includes("|")) {
        const tr = el("tr"); cells(lines[i++]).forEach((c) => { const td = el("td"); inline(td, c); tr.appendChild(td); }); body.appendChild(tr);
      }
      t.appendChild(body); wrap.appendChild(t); root.appendChild(wrap); continue;
    }
    if ((m = ITEM.exec(line))) {
      flush(); const ordered = /\d/.test(m[2]), list = el(ordered ? "ol" : "ul");
      while (i < lines.length) {
        const it = ITEM.exec(lines[i]);
        if (it && /\d/.test(it[2]) === ordered) {
          const li = el("li", it[1].length >= 2 ? { class: "sub" } : {}); inline(li, it[3]); list.appendChild(li); i++;
        } else if (it === null && lines[i].trim() && /^\s{2,}/.test(lines[i]) && list.lastChild) {
          list.lastChild.appendChild(document.createTextNode("\n" + lines[i].trim())); i++;
        } else break;
      }
      root.appendChild(list); continue;
    }
    para.push(line); i++;
  }
  flush();
  return root;
}

// The sign-in token stays in this window only (sessionStorage), never in a cookie or the URL.
const store = {
  get() { try { return sessionStorage.getItem("yg_key") || ""; } catch (e) { return ""; } },
  set(v) { try { v ? sessionStorage.setItem("yg_key", v) : sessionStorage.removeItem("yg_key"); } catch (e) { /* private mode */ } },
};

async function call(path, options) {
  const r = await fetch(path, { cache: "no-store", ...options,
    headers: { "Content-Type": "application/json", "X-API-Key": apiKey, ...((options || {}).headers || {}) } });
  let data = {};
  try { data = await r.json(); } catch (e) { /* no body */ }
  const filtered = r.headers && r.headers.get && r.headers.get("x-security-filter");
  if (filtered && data && typeof data === "object") data._filter = filtered;
  if (!r.ok) {
    const err = new Error(typeof data.detail === "string" ? data.detail : "Something went wrong. Try again.");
    err.status = r.status; throw err;
  }
  return data;
}

// Plain words for every way a request can be refused.
const TITLES = {
  400: "Blocked by the security filter",
  401: "You are not signed in",
  403: "Not allowed",
  422: "The request was not valid",
  429: "Limit reached",
  502: "The AI provider could not answer",
  503: "The AI provider is not available",
  504: "The AI provider took too long",
};
function explain(e) {
  if (e instanceof TypeError) return "Could not reach the gateway. Check that it is running.";
  const title = TITLES[e.status];
  return title ? title + ". " + e.message : e.message;
}

function showSignIn(message) {
  $("app").hidden = true; $("signin").hidden = false;
  if (message) say("login-error", message);
}

async function enter(key) {
  apiKey = key;
  const me = await call("/app/api/me");
  store.set(key);
  providers = me.providers;
  $("who").textContent = me.user + " · " + me.department;
  $("greeting").textContent = "Hello, " + String(me.user).split(" ")[0];
  if (me.limits) { promptLimit = me.limits.prompt_chars || promptLimit; messageLimit = me.limits.message_chars || messageLimit; }
  if (me.chat_retention) { keepDays = me.chat_retention.days; warnDays = me.chat_retention.warn_days; }
  $("prompt").maxLength = messageLimit; setCount();
  showView("chat");
  loadChats();
  renderBudget(me.budget);
  const sel = $("provider"); sel.replaceChildren();
  providers.forEach((p) => sel.appendChild(el("option", { value: p.name }, p.label)));
  syncModel();
  const none = !providers.length;
  $("ask").disabled = none;
  if (none) showAskError("Your department has no AI provider yet. Ask your administrator to allow one.");
  $("signin").hidden = true; $("app").hidden = false;
  await loadUsage();
}

function renderBudget(b) {
  const box = $("budget"); box.replaceChildren();
  if (b.state === "no_budget") { box.hidden = true; return; }
  box.hidden = false;
  box.className = "msg budget-note " + (b.state === "ok" ? "good" : "bad");
  box.appendChild(el("div", {}, b.state === "exceeded"
    ? "Your department has used its monthly budget (" + money(b.limit) + "). Ask an administrator to raise it."
    : "Department budget: " + b.percent + "% used, " + money(b.remaining) + " left this month."));
  const bar = el("div", { class: "bar" }), fill = el("span", { class: b.state === "ok" ? "" : b.state });
  fill.style.width = Math.max(2, Math.min(100, Number(b.percent) || 0)) + "%";
  bar.appendChild(fill); box.appendChild(bar);
}

function syncModel() {
  const p = providers.find((x) => x.name === $("provider").value);
  $("model").value = p ? p.model : "";
}

function showAskError(text, neutral) { const b = $("ask-error"); b.hidden = !text; b.textContent = text || ""; b.className = neutral ? "msg" : "msg bad"; }

function historyCost(r) {
  if (r.cost_usd != null) return money(r.cost_usd_exact ?? r.cost_usd);
  if (!r.success) return "-";
  const missing = [];
  if (r.prompt_tokens == null) missing.push("input");
  if (r.completion_tokens == null) missing.push("output");
  return missing.length ? "Unknown (no valid " + missing.join(" or ") + " token count reported)" : "Unknown";
}

async function loadUsage() {
  const u = await call("/app/api/usage");
  const k = $("kpis"); k.replaceChildren();
  [["Requests", u.month.requests], ["Tokens", u.month.tokens.toLocaleString()],
   ["Cost (list price)", money(u.month.cost_usd_exact ?? u.month.cost_usd)], ["Blocked", u.month.blocked]].forEach(([label, value]) => {
    const t = el("div", { class: "kpi" });
    t.appendChild(el("div", { class: "label" }, label)); t.appendChild(el("div", { class: "value" }, String(value)));
    k.appendChild(t);
  });
  const box = $("recent"); box.replaceChildren();
  if (!u.recent.length) { box.appendChild(el("p", { class: "muted" }, "No requests yet.")); return; }
  const t = el("table"), head = el("tr");
  ["When", "Provider", "Model", "Input tokens", "Output tokens", "Total tokens", "Estimated cost", "Result"].forEach((h) => head.appendChild(el("th", {}, h)));
  t.appendChild(el("thead")).appendChild(head);
  const body = el("tbody");
  u.recent.forEach((r) => {
    const tr = el("tr");
    const when = new Date(r.created_at);
    const unreported = r.success ? "Not reported" : "-";
    [isNaN(when) ? r.created_at : when.toLocaleString(), r.provider || "-", r.model || "-",
     r.prompt_tokens ?? unreported, r.completion_tokens ?? unreported, r.total_tokens ?? unreported, historyCost(r)]
      .forEach((v) => tr.appendChild(el("td", {}, String(v))));
    tr.appendChild(el("td", { class: r.success ? "state-ok" : "state-bad" }, r.success ? "OK" : (TITLES[r.status_code] || "Failed")));
    body.appendChild(tr);
  });
  t.appendChild(body); box.appendChild(t);
}

function showForm(which) {
  $("form-login").hidden = which !== "login"; $("form-signup").hidden = which !== "signup";
  (which === "login" ? $("login-email") : $("signup-name")).focus();
}
$("to-signup").addEventListener("click", (ev) => { ev.preventDefault(); showForm("signup"); });
$("to-login").addEventListener("click", (ev) => { ev.preventDefault(); showForm("login"); });

function say(id, text, good) { const b = $(id); b.hidden = !text; b.textContent = text || ""; b.className = good ? "msg good" : "error"; }

$("form-login").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const button = $("login-submit"); button.disabled = true; say("login-error", "");
  try {
    const r = await call("/app/api/login", { method: "POST", headers: { "X-API-Key": "" },
      body: JSON.stringify({ email: $("login-email").value.trim(), password: $("login-password").value }) });
    await enter(r.token);
    $("login-password").value = "";
  } catch (e) { apiKey = ""; say("login-error", e instanceof TypeError ? explain(e) : e.message); }
  finally { button.disabled = false; }
});

$("form-signup").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  if ($("signup-password").value !== $("signup-confirm").value) { say("signup-msg", "The two passwords are not the same."); return; }
  const button = $("signup-submit"); button.disabled = true; say("signup-msg", "");
  try {
    const r = await call("/app/api/signup", { method: "POST", headers: { "X-API-Key": "" },
      body: JSON.stringify({ name: $("signup-name").value, email: $("signup-email").value.trim(), password: $("signup-password").value }) });
    $("login-email").value = $("signup-email").value.trim();
    ["signup-name", "signup-email", "signup-password", "signup-confirm"].forEach((id) => { $(id).value = ""; });
    showForm("login"); say("login-error", r.message, true);
  } catch (e) { say("signup-msg", e instanceof TypeError ? explain(e) : e.message); }
  finally { button.disabled = false; }
});

// ---------------------------------------------------------------- chat
// The conversation lives only in this tab. The gateway takes one text per request, so each question is sent
// together with the latest earlier messages, trimmed to fit the 4000-character limit.
let promptLimit = 12000, messageLimit = 4000;     // replaced by the server's numbers in enter()
const KEEP_TURNS = 20;
let chat = [];   // [{role: "user" | "assistant", text}]
let busy = false, inflight = null, replaceNext = false, lastReplace = false;

// Returns {prompt, omitted}: omitted = earlier messages that no longer fit and are not sent.
function buildPrompt(question, history) {
  history = history || chat;
  const head = "You are a helpful assistant in a chat. Continue the conversation below and answer the last message.\n\n";
  const tail = "User: " + question + "\nAssistant:";
  let room = promptLimit - head.length - tail.length - 20, lines = [];
  for (const m of history.slice(-KEEP_TURNS * 2).reverse()) {
    const line = (m.role === "user" ? "User: " : "Assistant: ") + m.text + "\n";
    if (line.length > room) break;
    lines.unshift(line); room -= line.length;
  }
  return { prompt: lines.length ? head + lines.join("") + tail : question, omitted: history.length - lines.length };
}

function setCount() { $("count").textContent = $("prompt").value.length + " / " + messageLimit; }
function updateContextNote() {
  const n = $("context-note"), hist = replaceNext ? chat.slice(0, -2) : chat;
  const omitted = hist.length ? buildPrompt("", hist).omitted : 0;
  n.hidden = omitted === 0;
  n.textContent = omitted ? "Older messages (" + omitted + ") are no longer sent to the AI, so it may not remember them. Start a new chat for a fresh start." : "";
}
function syncLastActions() { $("last-actions").hidden = busy || chat.length < 2 || chat.length <= copied; }   // a copied answer is not regenerated
function setReplaceNext(v) { replaceNext = v; $("edit-banner").hidden = !v; updateContextNote(); }
function filterNote(h) {
  if (!h) return "";
  return "🔒 Hidden before sending: " + h.replace(/^masked:\s*/, "").replace(/_/g, " ").replace(/ x(\d+)/g, " ×$1");
}
function lastBubble(cls) {
  const kids = $("messages").children;
  for (let i = kids.length - 1; i >= 0; i--) if (kids[i].className === cls) return kids[i];
  return null;
}

let lastQuestion = "", copied = 0;        // copied: how many messages at the start came from a shared result

function scrollDown() { const box = $("scroll"); box.scrollTop = box.scrollHeight; }
function syncWelcome() { $("welcome").hidden = $("messages").children.length > 0; }

// kind: "me" | "ai" | "ai wait" | "ai fail". Answers ("ai") are formatted; the others are plain text.
function bubble(kind, text, note, filter) {
  let b;
  if (kind === "ai") {
    b = el("div", { class: "bubble ai" });
    b.appendChild(renderMarkdown(text));
    const meta = el("div", { class: "meta" });
    if (note) meta.appendChild(el("small", {}, note));
    if (filter) meta.appendChild(el("small", { class: "filter", title: "The security filter replaced these before the AI saw your message. Earlier messages of this chat that are sent as context are counted too." }, filter));
    meta.appendChild(copyButton(() => text)); b.appendChild(meta);
  } else if (kind === "ai wait") {
    b = el("div", { class: "bubble ai wait" });
    const dots = el("span", { class: "dots" }); for (let n = 0; n < 3; n++) dots.appendChild(el("span"));
    b.append(dots, el("span", { class: "sr-only" }, " " + text));
  } else {
    b = el("div", { class: "bubble " + kind }, text);
    if (note) b.appendChild(el("small", {}, note));
  }
  $("messages").appendChild(b); syncWelcome(); scrollDown();
  return b;
}

function growPrompt() { const t = $("prompt"); t.style.height = "auto"; t.style.height = Math.min(200, t.scrollHeight) + "px"; }
function resetChat() {
  chat = []; $("messages").replaceChildren(); showAskError(""); $("prompt").value = ""; setCount();
  $("chat-title").textContent = "New chat"; lastQuestion = ""; currentChatId = null; lastSaved = true; keepShown = false; copied = 0; $("based-on").hidden = true; growPrompt(); syncWelcome();
  setReplaceNext(false); syncLastActions();
  if (typeof renderChatList === "function") renderChatList();
}

function showView(name) {
  ["chat", "shared", "usage", "account"].forEach((v) => {
    $("view-" + v).hidden = v !== name; $("nav-" + v).classList.toggle("active", v === name);
  });
  $("sidebar").classList.remove("open");
  if (name === "chat") { growPrompt(); $("prompt").focus(); }      // its height cannot be measured while hidden
}
$("nav-chat").addEventListener("click", () => showView("chat"));
$("nav-shared").addEventListener("click", () => { say2("shared-msg", ""); newsShown = new Set(); showView("shared"); loadShared(); });
$("nav-usage").addEventListener("click", () => { showView("usage"); loadUsage().catch(() => {}); });
$("nav-account").addEventListener("click", () => showView("account"));
$("toggle-side").addEventListener("click", () => $("sidebar").classList.toggle("open"));
$("theme").addEventListener("click", () => applyTheme(document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark"));
document.querySelectorAll(".example").forEach((b) => b.addEventListener("click", () => {
  $("prompt").value = b.dataset.text || ""; $("prompt").dispatchEvent(new Event("input")); $("prompt").focus();
}));

// ---------------------------------------------------------------- saved chats (kept on the company server, yours only)
let currentChatId = null, chatList = [];
let lastSaved = true;     // false: the last answer on screen is not in the saved chat, so it must not replace an older one
let keepDays = 30, warnDays = 7, keepShown = false;   // the server sends the real numbers (see enter)

// Whole calendar days until the chat is deleted, or null when that is still far away.
function daysLeft(c) {
  const end = new Date(c.expires_at), now = new Date();
  if (isNaN(end) || end - now > warnDays * 86400000) return null;
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  return Math.max(0, Math.round((day(end) - day(now)) / 86400000));
}
function renderExpiryNote() {
  const n = chatList.filter((c) => daysLeft(c) !== null).length, box = $("expiry-note");
  box.hidden = !n;
  box.textContent = n ? (n === 1 ? "1 chat" : n + " chats") + " will be deleted within " + warnDays + " days. Send a message in a chat to keep it." : "";
}
// Pop-up for the first message of every new chat. The message is sent meanwhile; nothing waits for OK.
function showKeepDialog() {
  if (keepShown) return;                             // "Try again" of the same first message
  keepShown = true;
  $("keep-title").textContent = "This chat is kept for " + keepDays + " days";
  $("keep-text").textContent = "It will be deleted " + keepDays + " days after your last message. Sending a new message restarts the "
    + keepDays + " days. Copy anything you need to keep.";
  if (!$("keep-dialog").open) $("keep-dialog").showModal();
}
$("keep-dialog").addEventListener("close", () => $("prompt").focus());

function dayGroup(iso) {
  const d = new Date(iso); if (isNaN(d)) return "Earlier";
  const start = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((start(new Date()) - start(d)) / 86400000);
  return days <= 0 ? "Today" : days === 1 ? "Yesterday" : days < 8 ? "Previous 7 days" : "Earlier";
}

function renderChatList() {
  const box = $("chat-list"), q = $("chat-search").value.trim().toLowerCase();
  box.replaceChildren(); renderExpiryNote();
  const shown = chatList.filter((c) => !q || c.title.toLowerCase().includes(q));
  if (!shown.length) { box.appendChild(el("p", { class: "chat-empty" }, chatList.length ? "No chat matches." : "Your chats will appear here.")); return; }
  let group = "";
  shown.forEach((c) => {
    const g = dayGroup(c.updated_at);
    if (g !== group) { group = g; box.appendChild(el("div", { class: "chat-group" }, g)); }
    box.appendChild(chatItem(c));
  });
}

function chatItem(c) {
  const row = el("div", { class: "chat-item" + (c.id === currentChatId ? " active" : ""), "data-id": String(c.id) });
  const open = el("button", { type: "button", class: "chat-name", title: c.title }, c.title);
  const left = daysLeft(c);
  if (left !== null) open.appendChild(el("small", { class: "chat-expiry" }, left === 0 ? "Deletes today" : left === 1 ? "Deletes tomorrow" : "Deletes in " + left + " days"));
  open.addEventListener("click", () => openChat(c.id));
  const actions = el("div", { class: "chat-actions" });
  const edit = el("button", { type: "button", class: "mini", "aria-label": "Rename", title: "Rename" }, "✎");
  edit.addEventListener("click", () => startRename(row, c));
  const del = el("button", { type: "button", class: "mini", "aria-label": "Delete", title: "Delete" }, "🗑");
  let armed = 0;
  del.addEventListener("click", async () => {      // two clicks: the first one only asks "Sure?"
    if (!armed) {
      armed = setTimeout(() => { armed = 0; del.textContent = "🗑"; del.classList.remove("sure"); }, 3000);
      del.textContent = "Sure?"; del.classList.add("sure"); return;
    }
    clearTimeout(armed); armed = 0;
    try {
      await call("/app/api/chats/" + c.id + "/delete", { method: "POST", body: "{}" });
      if (currentChatId === c.id) resetChat();
      await loadChats();
    } catch (e) { showAskError(explain(e)); }
  });
  actions.append(edit, del); row.append(open, actions);
  return row;
}

function startRename(row, c) {
  const input = el("input", { type: "text", class: "chat-rename", maxlength: "80" }); input.value = c.title;
  row.replaceChildren(input); input.focus(); input.select();
  let done = false;
  const finish = async (save) => {
    if (done) return; done = true;
    const title = input.value.trim();
    if (save && title && title !== c.title) {
      try {
        const r = await call("/app/api/chats/" + c.id + "/rename", { method: "POST", body: JSON.stringify({ title }) });
        if (currentChatId === c.id) $("chat-title").textContent = r.title;   // as saved: private data is hidden
      } catch (e) { showAskError(explain(e)); }
    }
    await loadChats();
  };
  input.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter") { ev.preventDefault(); finish(true); } else if (ev.key === "Escape") finish(false);
  });
  input.addEventListener("blur", () => finish(true));
}

async function loadChats() {
  loadShared();                 // keeps the red number and the Share buttons right
  try { chatList = (await call("/app/api/chats")).chats; } catch (e) { chatList = []; }
  renderChatList();
}

async function openChat(id) {
  try {
    const c = await call("/app/api/chats/" + id);
    resetChat(); currentChatId = c.id; $("chat-title").textContent = c.title;
    c.messages.forEach((m) => {
      if (m.role === "user") bubble("me", m.content);
      else if (m.copied) { bubble("ai", m.content, "Shared by " + c.based_on); copied = 2; }
      else bubble("ai", m.content, [m.provider, m.model, m.tokens != null ? m.tokens + " tokens" : ""].filter(Boolean).join(" · ")).querySelector(".meta").appendChild(shareButton(m.id));
      chat.push({ role: m.role, text: m.content });
    });
    if (c.based_on) { $("based-on").textContent = "Based on a result by " + c.based_on; $("based-on").hidden = false; }
    setReplaceNext(false); syncLastActions(); updateContextNote();
    showView("chat"); renderChatList(); scrollDown();
  } catch (e) { showAskError(explain(e)); if (e.status === 404) loadChats(); }
}

async function saveExchange(question, r, replace) {
  try {
    const out = await call("/app/api/chats/save", { method: "POST", body: JSON.stringify({
      chat_id: currentChatId, question, answer: r.answer,   // the server makes the title from the question
      provider: r.provider, model: r.model, tokens: r.usage?.total_tokens ?? null,
      replace_last: !!(replace && currentChatId && lastSaved) }) });
    currentChatId = out.chat_id; lastSaved = true;
    const b = lastBubble("bubble ai"); if (b && out.answer_id) b.querySelector(".meta").appendChild(shareButton(out.answer_id));
  } catch (e) { lastSaved = false; showAskError("The answer is on your screen, but it was not saved. " + (e instanceof TypeError ? explain(e) : e.message)); }
  await loadChats();
}
$("chat-search").addEventListener("input", renderChatList);

$("signout").addEventListener("click", () => {
  if (inflight) inflight.abort();
  const token = apiKey; apiKey = ""; store.set(""); resetChat(); chatList = []; clearShared(); $("chat-search").value = ""; renderChatList(); showSignIn("");
  fetch("/app/api/logout", { method: "POST", headers: { "X-API-Key": token, "Content-Type": "application/json" } }).catch(() => {});
});
$("new-chat").addEventListener("click", () => { resetChat(); $("prompt").focus(); });
$("provider").addEventListener("change", syncModel);
$("prompt").addEventListener("input", () => { setCount(); growPrompt(); });
$("prompt").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); $("form-ask").requestSubmit ? $("form-ask").requestSubmit() : $("form-ask").dispatchEvent(new Event("submit", { cancelable: true })); }
});

function setBusy(on) {
  busy = on; const b = $("ask");
  b.textContent = on ? "■" : "↑"; b.classList.toggle("stop", on);
  b.setAttribute("aria-label", on ? "Stop" : "Send"); b.title = on ? "Stop waiting (Esc)" : "Send (Enter)";
  syncLastActions();
}
function stopWaiting() { if (inflight) inflight.abort(); }
$("ask").addEventListener("click", (ev) => { if (busy) { ev.preventDefault(); stopWaiting(); } });
document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && busy && !$("keep-dialog").open) stopWaiting(); });

// replace = true: this question and its answer take the place of the last exchange (Regenerate, Edit last message).
// The old exchange stays on screen, dimmed, until the new answer has arrived.
async function ask(question, replace) {
  if (!question || busy || $("ask").disabled) return;
  showAskError("");
  const canReplace = !!replace && chat.length >= 2;
  const { prompt } = buildPrompt(question, canReplace ? chat.slice(0, -2) : chat);
  const old = canReplace ? [lastBubble("bubble me"), lastBubble("bubble ai")].filter(Boolean) : [];
  old.forEach((b) => b.classList.add("replacing"));
  const meBubble = bubble("me", question); lastQuestion = question; lastReplace = canReplace;
  if (!chat.length) { $("chat-title").textContent = question.length > 60 ? question.slice(0, 57) + "..." : question; }
  if (chat.length <= copied) showKeepDialog();        // the first own message of this chat
  $("prompt").value = ""; setCount(); growPrompt(); setReplaceNext(false);
  const waiting = bubble("ai wait", "Thinking ...");
  inflight = new AbortController(); setBusy(true);
  let answered = false;
  try {
    const r = await call("/api/gateway/request", { method: "POST", signal: inflight.signal,
      body: JSON.stringify({ provider: $("provider").value, prompt }) });
    if (canReplace) { old.forEach((b) => b.remove()); chat.splice(-2, 2); }
    chat.push({ role: "user", text: question }, { role: "assistant", text: r.answer });
    const tokens = r.usage?.total_tokens ?? null;
    waiting.remove(); bubble("ai", r.answer, r.provider + " · " + r.model + " · " + (tokens == null ? "Total tokens not reported" : tokens + " tokens"), filterNote(r._filter));
    answered = true;
    await saveExchange(question, r, canReplace);
  } catch (e) {
    waiting.remove(); old.forEach((b) => b.classList.remove("replacing"));
    if (e && e.name === "AbortError") {            // the person pressed Stop: put the message back in the box
      meBubble.remove(); syncWelcome(); $("prompt").value = question; setCount(); growPrompt(); setReplaceNext(canReplace);
      showAskError("Stopped. Your message is back in the box. The AI provider may still have finished that request.", true);
    } else if (!answered) {
      const fail = bubble("ai fail", explain(e) + (e.status === 400 ? " Your message was not sent to the AI. Edit it or press New chat." : ""));
      if (e.status !== 400 && e.status !== 401) {
        const retry = el("button", { type: "button", class: "mini" }, "Try again");
        retry.addEventListener("click", () => {
          const prev = fail.previousElementSibling; if (prev && prev.className === "bubble me") prev.remove();
          fail.remove(); syncWelcome(); $("prompt").value = lastQuestion; setReplaceNext(lastReplace); $("form-ask").requestSubmit();
        });
        fail.appendChild(document.createTextNode(" ")); fail.appendChild(retry);
      }
      if (e.status === 401) showSignIn("Your session ended. Sign in again.");
    }
  } finally {
    inflight = null; setBusy(false); $("ask").disabled = !providers.length; $("prompt").focus(); updateContextNote();
  }
  if (!answered) return;
  try { const me = await call("/app/api/me"); renderBudget(me.budget); await loadUsage(); } catch (e) { /* the answer is already shown */ }
}

$("form-ask").addEventListener("submit", (ev) => { ev.preventDefault(); ask($("prompt").value.trim(), replaceNext); });
$("regen").addEventListener("click", () => { if (!busy && chat.length >= 2) ask(chat[chat.length - 2].text, true); });
$("edit-last").addEventListener("click", () => {
  if (busy || chat.length < 2) return;
  $("prompt").value = chat[chat.length - 2].text; setCount(); growPrompt(); setReplaceNext(true); $("prompt").focus();
});
$("edit-cancel").addEventListener("click", () => { $("prompt").value = ""; setCount(); growPrompt(); setReplaceNext(false); });

// ---------------------------------------------------------------- shared results
// The server decides what somebody may see and do; this page only shows it.
const SHARED_EVERY = 60000;      // look for something to approve, or a decision, once a minute
let sharedTimer = 0, sharedData = null, openShared = null, shareMessage = null, shareCheck = "";
const STATUS = { waiting: "Waiting for approval", approved: "Approved", rejected: "Rejected" };
const day = (iso) => { const d = new Date(iso); return isNaN(d) ? "" : d.toLocaleDateString(); };
function clearShared() { clearInterval(sharedTimer); sharedTimer = 0; sharedData = null; openShared = null; ["decide", "approved", "mine"].forEach((x) => $("shared-" + x).replaceChildren()); $("shared-badge").hidden = true; $("messages").classList.remove("can-share"); }

async function loadShared() {
  const key = apiKey;
  try {
    const d = await call("/app/api/shared"); if (key !== apiKey) return;      // somebody else signed in meanwhile
    sharedData = d;
    if (!sharedTimer) sharedTimer = setInterval(() => { if (!document.hidden) loadShared(); }, SHARED_EVERY);
  } catch (e) { if (key !== apiKey) return; if (e.status === 401) { clearInterval(sharedTimer); sharedTimer = 0; } if (!$("view-shared").hidden) say2("shared-msg", explain(e)); return; }
  $("messages").classList.toggle("can-share", !!sharedData.projects.length);
  const looking = !$("view-shared").hidden, n = sharedData.to_approve.length + (looking ? 0 : sharedData.news.length);
  $("shared-badge").hidden = !n; $("shared-badge").textContent = n;
  if (!looking) return;
  if (sharedData.news.length) { sharedData.news.forEach((id) => newsShown.add(id)); call("/app/api/shared/seen", { method: "POST", body: "{}" }).catch(() => {}); }
  if (!typingReason()) renderShared();             // do not take away what a head is writing
}
let newsShown = new Set();        // marked "New" until the person leaves the page
function typingReason() { const i = $("shared-decide").querySelector("input"); return !!i && !!openShared && (i.value !== "" || document.activeElement === i); }
function sharedBody(r) {
  const box = el("div", { class: "share-text" }); box.append(el("p", { class: "share-question" }, r.question), renderMarkdown(r.answer)); return box;
}
function sharedRow(list, r, note) {
  const holder = el("div"), id = list + r.id, open = openShared && openShared.id === id, row = el("button", { type: "button", class: "shared-row", "aria-expanded": String(!!open) });
  const words = el("span", {}, r.title); words.appendChild(el("small", {}, [r.project, r.author, day(r.created_at)].join(" · ")));
  row.appendChild(words); if (note) row.appendChild(el("span", { class: "muted" }, note));
  row.addEventListener("click", async () => {
    if (open) { openShared = null; renderShared(); return; }
    try { openShared = { id, r: await call("/app/api/shared/" + r.id) }; say2("shared-msg", ""); } catch (e) { openShared = null; say2("shared-msg", e.message); loadShared(); }
    renderShared();
    const again = document.querySelector("#view-shared [aria-expanded=true]"); if (again) again.focus();
  });
  holder.appendChild(row); if (open) holder.appendChild(sharedDetails(openShared.r)); return holder;
}
function sharedDetails(r) {
  const box = el("div", { class: "shared-open" }), actions = el("div", { class: "row-buttons" });
  if (r.reason) box.appendChild(el("p", { class: "msg bad" }, "Reason: " + r.reason));
  if (r.status === "approved" && r.decided_by) box.appendChild(el("p", { class: "muted note" }, "Approved by " + r.decided_by));
  if (r.based_on) box.appendChild(el("p", { class: "muted note" }, "Based on a result by " + r.based_on));
  box.appendChild(sharedBody(r));
  const act = async (path, body, done) => {
    actions.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    try { await call("/app/api/shared/" + r.id + path, { method: "POST", body: JSON.stringify(body) }); say2("shared-msg", done, true); } catch (e) { say2("shared-msg", e.message); }
    openShared = null; await loadShared();
  };
  if (r.can_decide) {
    const reason = el("input", { type: "text", maxlength: "200", placeholder: "Reason, if you reject (optional)", "aria-label": "Reason" });
    const yes = el("button", { type: "button", class: "primary" }, "Approve"), no = el("button", { type: "button", class: "danger" }, "Reject");
    yes.addEventListener("click", () => act("/decide", { approve: true }, "Approved. The project can see it now."));
    no.addEventListener("click", () => act("/decide", { approve: false, reason: reason.value }, "Rejected."));
    actions.append(yes, reason, no);
  } else {
    if (r.status === "approved") {
      const use = el("button", { type: "button", class: "primary" }, "Use in my chat");
      use.addEventListener("click", async () => {
        if (busy) { say2("shared-msg", "Wait for the answer in your open chat first."); return; }
        use.disabled = true;
        try { const out = await call("/app/api/shared/" + r.id + "/use", { method: "POST", body: "{}" }); await openChat(out.chat_id); await loadChats(); $("prompt").focus(); }
        catch (e) { openShared = null; say2("shared-msg", e.message); loadShared(); }
      });
      actions.appendChild(use);
    }
    actions.appendChild(copyButton(() => r.answer));
  }
  if (r.can_remove) {
    const del = el("button", { type: "button", class: "danger" }, "Remove"); let armed = 0;
    del.addEventListener("click", () => {          // two clicks: the first only asks
      if (!armed) { del.textContent = "Remove for everyone?"; del.classList.add("sure"); armed = setTimeout(() => { armed = 0; del.textContent = "Remove"; del.classList.remove("sure"); }, 3000); return; }
      clearTimeout(armed); act("/remove", {}, "Removed.");
    });
    actions.appendChild(del);
  }
  box.appendChild(actions); return box;
}
function renderShared() {
  const d = sharedData; if (!d) return;
  $("shared-decide-box").hidden = !d.to_approve.length; $("shared-mine-box").hidden = !d.mine.length;
  $("shared-decide").replaceChildren(...d.to_approve.map((r) => sharedRow("decide", r)));
  $("shared-mine").replaceChildren(...d.mine.map((r) => sharedRow("mine", r, (newsShown.has(r.id) ? "New: " : "") + STATUS[r.status])));
  $("shared-approved").replaceChildren(...d.approved.map((r) => sharedRow("approved", r)));
  if (!d.approved.length) $("shared-approved").appendChild(el("p", { class: "muted" }, d.projects.length ? "Nothing is shared yet. Click Share under a good answer in one of your chats." : d.to_approve.length || d.mine.length ? "Nothing is shared yet." : "You are not in a project yet. Ask your administrator."));
}

function shareButton(messageId) {
  const b = el("button", { type: "button", class: "mini share-btn" }, "Share"); b.addEventListener("click", () => openShare(messageId)); return b;
}
async function openShare(messageId) {
  showAskError("");
  try {
    const p = await call("/app/api/shared/preview/" + messageId);
    if (!p.projects.length) { showAskError("You are not in a project yet. Ask your administrator."); return; }
    shareMessage = messageId; shareCheck = p.check; say2("share-error", "");
    $("share-project").replaceChildren(...p.projects.map((x) => el("option", { value: x.id }, x.name)));
    $("share-title").value = p.title; $("share-preview").replaceChildren(sharedBody(p).firstChild, renderMarkdown(p.answer));
    $("share-long").hidden = !buildPrompt(" ".repeat(200), [{ role: "user", text: p.question }, { role: "assistant", text: p.answer }]).omitted;
    $("share-dialog").showModal(); $("share-preview").scrollTop = 0; $("share-title").focus();
  } catch (e) { showAskError(e instanceof TypeError ? explain(e) : e.message); }
}
$("share-cancel").addEventListener("click", () => $("share-dialog").close());
$("share-dialog").addEventListener("close", () => { $("share-preview").replaceChildren(); $("share-title").value = ""; });
$("form-share").addEventListener("submit", async (ev) => {
  ev.preventDefault(); const b = $("share-send"), title = $("share-title").value.trim();
  if (!title) { say2("share-error", "Type a title."); $("share-title").focus(); return; }
  b.disabled = true;
  try {
    await call("/app/api/shared", { method: "POST", body: JSON.stringify({ message_id: shareMessage, project_id: Number($("share-project").value), title, check: shareCheck }) });
    $("share-dialog").close(); showAskError("Sent for approval. You can follow it under Shared.", true); loadShared();
  } catch (e) { say2("share-error", e instanceof TypeError ? explain(e) : e.message); } finally { b.disabled = false; }
});

// ---------------------------------------------------------------- my account
$("forgot").addEventListener("click", (ev) => { ev.preventDefault(); $("forgot-note").hidden = !$("forgot-note").hidden; });

function say2(id, text, good) { const b = $(id); b.hidden = !text; b.textContent = text || ""; b.className = good ? "msg good" : "msg bad"; }
$("form-password").addEventListener("submit", async (ev) => {
  ev.preventDefault(); say2("pw-msg", "");
  if ($("pw-new").value !== $("pw-confirm").value) { say2("pw-msg", "The two new passwords are not the same."); return; }
  const button = $("pw-submit"); button.disabled = true;
  try {
    const r = await call("/app/api/password", { method: "POST", body: JSON.stringify({ current: $("pw-current").value, new: $("pw-new").value }) });
    ["pw-current", "pw-new", "pw-confirm"].forEach((id) => { $(id).value = ""; });
    say2("pw-msg", r.message, true);
  } catch (e) {
    if (e.status === 401) showSignIn("Your session ended. Sign in again."); else say2("pw-msg", e instanceof TypeError ? explain(e) : e.message);
  } finally { button.disabled = false; }
});

let deleteArmed = 0;
$("delete-all").addEventListener("click", async () => {
  const b = $("delete-all");
  if (!deleteArmed) {                              // two clicks: the first only asks
    b.textContent = "Click again to delete all my chats"; b.classList.add("sure");
    deleteArmed = setTimeout(() => { deleteArmed = 0; b.textContent = "Delete all my chats"; b.classList.remove("sure"); }, 4000);
    return;
  }
  clearTimeout(deleteArmed); deleteArmed = 0; b.textContent = "Delete all my chats"; b.classList.remove("sure");
  try {
    const r = await call("/app/api/chats/delete-all", { method: "POST", body: "{}" });
    resetChat(); await loadChats();
    say2("delete-all-msg", r.deleted ? "Deleted " + r.deleted + (r.deleted === 1 ? " chat." : " chats.") : "You had no saved chats.", true);
  } catch (e) { say2("delete-all-msg", e instanceof TypeError ? explain(e) : e.message); }
});

const saved = store.get();
if (saved) enter(saved).catch(() => showSignIn("")); else showSignIn("");
