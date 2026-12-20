"use strict";
const $ = (id) => document.getElementById(id);
const el = (tag, attrs, text) => {
  const e = document.createElement(tag);
  Object.entries(attrs || {}).forEach(([k, v]) => e.setAttribute(k, v));
  if (text !== undefined) e.textContent = text;
  return e;
};
const money = (n) => (n == null ? "-" : "$" + Number(n).toFixed(n && n < 0.01 ? 5 : 4));
let apiKey = "", providers = [];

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
  const box = $("budget");
  if (b.state === "no_budget") { box.hidden = true; return; }
  box.hidden = false;
  box.className = "msg " + (b.state === "ok" ? "good" : "bad");
  box.textContent = b.state === "exceeded"
    ? "Your department has used its monthly budget (" + money(b.limit) + "). Ask an administrator to raise it."
    : "Department budget: " + b.percent + "% used, " + money(b.remaining) + " left this month.";
}

function syncModel() {
  const p = providers.find((x) => x.name === $("provider").value);
  $("model").value = p ? p.model : "";
}

function showAskError(text) { const b = $("ask-error"); b.hidden = !text; b.textContent = text || ""; }

async function loadUsage() {
  const u = await call("/app/api/usage");
  const k = $("kpis"); k.replaceChildren();
  [["Requests", u.month.requests], ["Tokens", u.month.tokens.toLocaleString()],
   ["Cost (list price)", money(u.month.cost_usd)], ["Blocked", u.month.blocked]].forEach(([label, value]) => {
    const t = el("div", { class: "kpi" });
    t.appendChild(el("div", { class: "label" }, label)); t.appendChild(el("div", { class: "value" }, String(value)));
    k.appendChild(t);
  });
  const box = $("recent"); box.replaceChildren();
  if (!u.recent.length) { box.appendChild(el("p", { class: "muted" }, "No requests yet.")); return; }
  const t = el("table"), head = el("tr");
  ["When", "Provider", "Model", "Tokens", "Cost", "Result"].forEach((h) => head.appendChild(el("th", {}, h)));
  t.appendChild(el("thead")).appendChild(head);
  const body = el("tbody");
  u.recent.forEach((r) => {
    const tr = el("tr");
    const when = new Date(r.created_at);
    [isNaN(when) ? r.created_at : when.toLocaleString(), r.provider || "-", r.model || "-",
     r.total_tokens == null ? "-" : r.total_tokens, r.cost_usd == null ? "-" : money(r.cost_usd)]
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
const MAX_PROMPT = 4000, KEEP_TURNS = 8;
let chat = [];   // [{role: "user" | "assistant", text}]

function buildPrompt(question) {
  const head = "You are a helpful assistant in a chat. Continue the conversation below and answer the last message.\n\n";
  const tail = "User: " + question + "\nAssistant:";
  let room = MAX_PROMPT - head.length - tail.length - 20, lines = [];
  for (const m of chat.slice(-KEEP_TURNS * 2).reverse()) {
    const line = (m.role === "user" ? "User: " : "Assistant: ") + m.text + "\n";
    if (line.length > room) break;
    lines.unshift(line); room -= line.length;
  }
  return lines.length ? head + lines.join("") + tail : question;
}

function bubble(kind, text, note) {
  const b = el("div", { class: "bubble " + kind }, text);
  if (note) b.appendChild(el("small", {}, note));
  const box = $("messages"); box.appendChild(b); box.scrollTop = box.scrollHeight;
  return b;
}

function resetChat() { chat = []; $("messages").replaceChildren(); showAskError(""); $("prompt").value = ""; $("count").textContent = "0 / 4000"; }

$("signout").addEventListener("click", () => {
  const token = apiKey; apiKey = ""; store.set(""); resetChat(); showSignIn("");
  fetch("/app/api/logout", { method: "POST", headers: { "X-API-Key": token, "Content-Type": "application/json" } }).catch(() => {});
});
$("new-chat").addEventListener("click", () => { resetChat(); $("prompt").focus(); });
$("provider").addEventListener("change", syncModel);
$("prompt").addEventListener("input", () => { $("count").textContent = $("prompt").value.length + " / 4000"; });
$("prompt").addEventListener("keydown", (ev) => {
  if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) { ev.preventDefault(); $("form-ask").requestSubmit ? $("form-ask").requestSubmit() : $("form-ask").dispatchEvent(new Event("submit", { cancelable: true })); }
});

$("form-ask").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const question = $("prompt").value.trim();
  if (!question || $("ask").disabled) return;
  showAskError("");
  const prompt = buildPrompt(question);
  bubble("me", question);
  $("prompt").value = ""; $("count").textContent = "0 / 4000";
  const waiting = bubble("ai wait", "Thinking ...");
  const button = $("ask"); button.disabled = true;
  try {
    const r = await call("/api/gateway/request", { method: "POST", body: JSON.stringify({ provider: $("provider").value, prompt }) });
    chat.push({ role: "user", text: question }, { role: "assistant", text: r.answer });
    const tokens = (r.usage && r.usage.total_tokens) || 0;
    waiting.remove(); bubble("ai", r.answer, r.provider + " · " + r.model + " · " + tokens + " tokens");
  } catch (e) {
    waiting.remove();
    bubble("ai fail", explain(e) + (e.status === 400 ? " Your message was not sent to the AI. Edit it or press New chat." : ""));
    if (e.status === 401) showSignIn("Your session ended. Sign in again.");
  } finally { button.disabled = !providers.length; $("prompt").focus(); }
  try { const me = await call("/app/api/me"); renderBudget(me.budget); await loadUsage(); } catch (e) { /* the answer is already shown */ }
});

const saved = store.get();
if (saved) enter(saved).catch(() => showSignIn("")); else showSignIn("");
