/* ══════════════════════════════════════════════════════════════
   Cardinal — интерфейс: главный экран с журналом, чат, конфиг.
   Только нативные API: fetch, EventSource, localStorage.
   ══════════════════════════════════════════════════════════════ */
"use strict";

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];

/* ─────────────────────────── Тост ─────────────────────────── */

let toastTimer = null;
function toast(text, kind = "") {
  const el = $("#toast");
  el.textContent = text;
  el.className = "toast " + kind;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 3200);
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  let data = null;
  try { data = await res.json(); } catch (_) { /* не JSON — не беда */ }
  if (!res.ok) {
    const msg = (data && data.error) || `HTTP ${res.status}`;
    const err = new Error(msg);
    err.data = data;
    throw err;
  }
  return data;
}

/* ─────────────────────────── Тема ─────────────────────────── */

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = theme === "dark" ? "#1b1b1f" : "#f5f5f7";
  localStorage.setItem("theme", theme);
}

applyTheme(localStorage.getItem("theme") ||
  (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark"));

$("#theme-toggle").addEventListener("click", () => {
  applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
});

/* ─────────────────────────── Навигация ─────────────────────────── */

const screens = { home: $("#screen-home"), chat: $("#screen-chat"), config: $("#screen-config") };
let current = "home";

function go(name) {
  if (current === "config" && name !== "config" && cfgDirty && !confirm("Есть несохранённые изменения конфига. Уйти без сохранения?")) {
    return;
  }
  current = name;
  for (const [key, el] of Object.entries(screens)) el.hidden = key !== name;
  $$(".nav-item").forEach(b => b.classList.toggle("active", b.dataset.screen === name));
  if (name === "chat" && !chatsLoaded) loadChats();
  if (name === "config" && !cfgLoaded) loadConfig();
}

$$(".nav-item").forEach(b => b.addEventListener("click", () => go(b.dataset.screen)));
$("#btn-go-chat").addEventListener("click", () => go("chat"));

/* ═══════════════════════════ ГЛАВНЫЙ ЭКРАН ═══════════════════════════ */

const botPill = $("#bot-pill");
const botState = $("#bot-state");
const botMeta = $("#bot-meta");
const btnStart = $("#btn-start");
const btnStop = $("#btn-stop");
const btnRestart = $("#btn-restart");

let accConnected = false;

function fmtUptime(sec) {
  if (!sec) return "—";
  const s = Math.floor(sec);
  if (s < 60) return `${s} сек`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} мин ${s % 60} с`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h} ч ${m % 60} мин`;
  return `${Math.floor(h / 24)} д ${h % 24} ч`;
}

function renderStatus(st) {
  const running = st.running;

  botPill.textContent = running ? "работает" : (st.exitCode !== null && st.exitCode !== 0 ? `упал (${st.exitCode})` : "остановлен");
  botPill.className = "pill " + (running ? "pill-on" : (st.exitCode ? "pill-err" : "pill-off"));

  botState.textContent = running ? "работает" : "остановлен";
  botState.className = "state " + (running ? "state-on" : "state-off");

  btnStart.disabled = running;
  btnStop.disabled = !running;
  btnRestart.disabled = !running;

  $("#sys-pid").textContent = st.pid ?? "—";
  $("#sys-uptime").textContent = running ? fmtUptime(st.uptime) : "—";
}

async function refreshStatus() {
  try {
    const st = await api("/api/status");
    renderStatus(st.bot);
    renderAccount(st.account, st.configExists);
  } catch (_) { /* сервер молчит — SSE подтянет */ }
}

function renderAccount(acc, configExists) {
  const pill = $("#acc-state");
  const meta = $("#acc-meta");
  const btn = $("#btn-connect");

  if (acc && acc.username) {
    accConnected = true;
    pill.textContent = "подключён";
    pill.className = "state state-on";
    meta.textContent = `Вы вошли как ${acc.username}${acc.banned ? " · аккаунт заблокирован" : ""}`;
    btn.textContent = "Переподключить";
    $("#btn-go-chat").disabled = false;
  } else {
    accConnected = false;
    pill.textContent = configExists ? "не подключён" : "нет конфига";
    pill.className = "state state-off";
    meta.textContent = configExists
      ? "Чат работает и без бота — нужен только golden_key в конфиге."
      : "Файл конфига ещё не создан. Заполните его во вкладке «Конфиг».";
    btn.textContent = "Подключить";
  }
}

btnStart.addEventListener("click", () => act("/api/bot/start", btnStart));
btnStop.addEventListener("click", () => act("/api/bot/stop", btnStop));
btnRestart.addEventListener("click", () => act("/api/bot/restart", btnRestart));

async function act(url, btn) {
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = "…";
  try {
    const st = await api(url, { method: "POST" });
    renderStatus(st);
    toast(url.endsWith("stop") ? "Бот остановлен" : "Бот запущен", "ok");
  } catch (e) {
    toast(e.message, "err");
  } finally {
    btn.textContent = old;
    refreshStatus();
  }
}

$("#btn-connect").addEventListener("click", async () => {
  const btn = $("#btn-connect");
  const old = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Подключаюсь…";
  try {
    const r = await api("/api/fp/connect", { method: "POST" });
    renderAccount(r.account, true);
    toast(`Подключено: ${r.account.username}`, "ok");
    loadChats();
  } catch (e) {
    toast(e.message, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = old;
  }
});

/* ── Журнал ── */

const logEl = $("#log");
let logLines = 0;
const LOG_MAX = 1500;

function appendLogs(items) {
  const follow = $("#log-follow").checked;
  const nearBottom = logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 40;
  const frag = document.createDocumentFragment();

  for (const item of items) {
    const line = document.createElement("div");
    line.className = item.level === "err" ? "l-err" : (item.level === "bot" ? "l-bot" : "");
    const t = new Date(item.ts * 1000);
    const hh = String(t.getHours()).padStart(2, "0");
    const mm = String(t.getMinutes()).padStart(2, "0");
    const ss = String(t.getSeconds()).padStart(2, "0");
    line.innerHTML = `<span class="l-ts">${hh}:${mm}:${ss}</span> `;
    line.appendChild(document.createTextNode(item.text));
    frag.appendChild(line);
  }

  logEl.appendChild(frag);
  logLines += items.length;
  while (logLines > LOG_MAX && logEl.firstChild) { logEl.removeChild(logEl.firstChild); logLines--; }

  if (follow && nearBottom) logEl.scrollTop = logEl.scrollHeight;
}

$("#btn-log-clear").addEventListener("click", () => { logEl.textContent = ""; logLines = 0; });
logEl.addEventListener("scroll", () => {
  const near = logEl.scrollHeight - logEl.scrollTop - logEl.clientHeight < 20;
  if (near) $("#log-follow").checked = true;
});

/* ── Системные метрики ── */

async function refreshSys() {
  try {
    const r = await fetch("/api/sys");
    if (!r.ok) return;
    const d = await r.json();
    if (d.memText) $("#sys-mem").textContent = d.memText;
    if (d.loadText) $("#sys-load").textContent = d.loadText;
    if (d.cpuText) $("#sys-load").textContent = d.cpuText;
  } catch (_) { /* метрики — приятный бонус, не обязательство */ }
}

/* ── SSE: статус + журнал ── */

function connectSSE() {
  const es = new EventSource("/api/events");

  es.addEventListener("status", ev => renderStatus(JSON.parse(ev.data)));
  es.addEventListener("logs", ev => appendLogs(JSON.parse(ev.data)));
  es.addEventListener("tick", () => { refreshSys(); });

  es.onerror = () => { /* EventSource сам переподключится */ };
}

/* ═══════════════════════════ ЧАТ ═══════════════════════════ */

const chatListEl = $("#chat-list");
const messagesEl = $("#messages");
const composerEl = $("#composer");
const composerText = $("#composer-text");

let chatsLoaded = false;
let chats = [];
let activeChat = null;
let activeChatData = null;
let chatBusy = false;

function initials(name) {
  return (name || "?").trim().slice(0, 2);
}

function renderChatList() {
  const q = $("#chat-filter").value.trim().toLowerCase();
  const list = q ? chats.filter(c => (c.name || "").toLowerCase().includes(q)) : chats;

  if (!list.length) {
    chatListEl.innerHTML = `<div class="empty">${chats.length ? "Ничего не найдено" : "Чатов нет"}</div>`;
    return;
  }

  chatListEl.innerHTML = "";
  for (const c of list) {
    const btn = document.createElement("button");
    btn.className = "chat-item" + (c.unread ? " unread" : "") + (activeChat === c.id ? " active" : "");
    btn.type = "button";

    const av = document.createElement("div");
    av.className = "avatar";
    av.textContent = initials(c.name);

    const body = document.createElement("div");
    body.className = "chat-item-body";
    const top = document.createElement("div");
    top.className = "chat-item-top";
    const name = document.createElement("div");
    name.className = "chat-item-name";
    name.textContent = c.name || `Чат ${c.id}`;
    top.appendChild(name);
    if (c.unread) {
      const dot = document.createElement("i");
      dot.className = "dot";
      top.appendChild(dot);
    }
    const text = document.createElement("div");
    text.className = "chat-item-text";
    text.textContent = c.lastMessage || "—";
    body.append(top, text);

    btn.append(av, body);
    btn.addEventListener("click", () => openChat(c.id));
    chatListEl.appendChild(btn);
  }
}

async function loadChats() {
  chatListEl.innerHTML = `<div class="empty">Загружаю…</div>`;
  try {
    const r = await api("/api/chats");
    chats = r.chats || [];
    chatsLoaded = true;
    renderChatList();
    updateChatBadge();
  } catch (e) {
    chatsLoaded = false;
    chatListEl.innerHTML = `<div class="empty">${escapeHtml(e.message)}<br><br>
      <button class="btn primary tiny" id="chat-retry">Повторить</button></div>`;
    const retry = $("#chat-retry");
    if (retry) retry.addEventListener("click", loadChats);
  }
}

function updateChatBadge() {
  const n = chats.filter(c => c.unread).length;
  const badge = $("#chat-badge");
  badge.hidden = n === 0;
  badge.textContent = n > 9 ? "9+" : String(n);
}

$("#chat-refresh").addEventListener("click", loadChats);
$("#chat-filter").addEventListener("input", renderChatList);
$("#chat-back").addEventListener("click", () => $("#screen-chat").classList.remove("open"));

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, ch =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
}

function renderMessages() {
  messagesEl.innerHTML = "";
  const msgs = (activeChatData && activeChatData.messages) || [];

  if (!msgs.length) {
    messagesEl.innerHTML = `<div class="empty">Сообщений пока нет</div>`;
    return;
  }

  for (const m of msgs) messagesEl.appendChild(messageNode(m));
  messagesEl.scrollTop = messagesEl.scrollHeight;
}

function messageNode(m) {
  // type: "0" (NON_SYSTEM) или null — обычное сообщение, остальное — системное.
  const isSystem = m.type !== null && m.type !== undefined && m.type !== "" && m.type !== "0";
  if (isSystem) {
    const el = document.createElement("div");
    el.className = "msg-sys";
    el.textContent = m.text || "—";
    return el;
  }

  const el = document.createElement("div");
  el.className = "msg " + (m.mine ? "mine" : "them");

  if (!m.mine && m.author) {
    const a = document.createElement("div");
    a.className = "msg-author";
    a.textContent = m.author;
    if (m.badge) {
      const b = document.createElement("span");
      b.className = "msg-badge";
      b.textContent = m.badge;
      a.appendChild(b);
    }
    el.appendChild(a);
  }

  if (m.text) el.appendChild(document.createTextNode(m.text));

  if (m.image) {
    const img = document.createElement("img");
    img.src = m.image;
    img.loading = "lazy";
    img.alt = m.imageName || "";
    el.appendChild(img);
  } else if (m.imageName) {
    const f = document.createElement("span");
    f.className = "msg-file";
    f.textContent = "📎 " + m.imageName;
    el.appendChild(f);
  }

  return el;
}

async function openChat(id) {
  if (chatBusy) return;
  chatBusy = true;
  activeChat = id;
  renderChatList();
  $("#screen-chat").classList.add("open");

  $("#chat-head").hidden = false;
  composerEl.hidden = false;
  $("#chat-name").textContent = "Загрузка…";
  $("#chat-sub").textContent = "";
  messagesEl.innerHTML = `<div class="empty">Загружаю историю…</div>`;

  try {
    const data = await api(`/api/chats/${id}`);
    activeChatData = data;
    $("#chat-name").textContent = data.name || `Чат ${id}`;
    $("#chat-sub").textContent = data.lookingText || "";
    renderMessages();

    const c = chats.find(x => x.id === id);
    if (c) { c.unread = false; renderChatList(); updateChatBadge(); }
  } catch (e) {
    messagesEl.innerHTML = `<div class="empty">${escapeHtml(e.message)}</div>`;
  } finally {
    chatBusy = false;
    composerText.focus();
  }
}

composerEl.addEventListener("submit", async ev => {
  ev.preventDefault();
  const text = composerText.value.trim();
  if (!text || !activeChat) return;

  const btn = $("#composer-send");
  btn.disabled = true;
  composerText.disabled = true;

  try {
    const r = await api(`/api/chats/${activeChat}/messages`, {
      method: "POST",
      body: JSON.stringify({ text }),
    });
    if (!activeChatData) activeChatData = { messages: [] };
    activeChatData.messages = activeChatData.messages || [];
    activeChatData.messages.push(r.message);
    composerText.value = "";
    composerText.style.height = "auto";
    renderMessages();
    loadChats();
  } catch (e) {
    toast(e.message, "err");
  } finally {
    btn.disabled = false;
    composerText.disabled = false;
    composerText.focus();
  }
});

composerText.addEventListener("input", () => {
  composerText.style.height = "auto";
  composerText.style.height = Math.min(composerText.scrollHeight, 130) + "px";
});
composerText.addEventListener("keydown", ev => {
  if (ev.key === "Enter" && !ev.shiftKey) {
    ev.preventDefault();
    composerEl.requestSubmit();
  }
});

/* ═══════════════════════════ КОНФИГ ═══════════════════════════ */

let cfgLoaded = false;
let cfgDirty = false;
let cfgValues = {};        // section -> field -> value (рабочая копия)
let cfgOriginal = {};
let cfgSchema = {};
let cfgSection = null;

function setDirty(v) {
  cfgDirty = v;
  $("#config-dirty").hidden = !v;
  $("#cfg-save").disabled = !v;
}

async function loadConfig() {
  try {
    const d = await api("/api/config");
    cfgSchema = d.schema || {};
    cfgValues = clone(d.values || {});
    cfgOriginal = clone(cfgValues);
    cfgLoaded = true;
    rawMode = false;
    setDirty(false);
    buildTabs();
    selectSection(cfgSection || Object.keys(cfgSchema)[0]);
    $("#raw-text").value = (await api("/api/config/raw")).raw || "";
  } catch (e) {
    toast(e.message, "err");
  }
}

const clone = o => JSON.parse(JSON.stringify(o));

function buildTabs() {
  const tabs = $("#config-tabs");
  tabs.innerHTML = "";
  for (const [key, data] of Object.entries(cfgSchema)) {
    const b = document.createElement("button");
    b.className = "tab";
    b.textContent = data.title || key;
    b.dataset.section = key;
    b.addEventListener("click", () => selectSection(key));
    tabs.appendChild(b);
  }
}

function selectSection(key) {
  cfgSection = key;
  $$("#config-tabs .tab").forEach(t => t.classList.toggle("active", t.dataset.section === key));
  renderSection(key);
}

function renderSection(key) {
  const wrap = $("#config-form");
  wrap.innerHTML = "";
  const data = cfgSchema[key];
  if (!data) return;

  const sec = document.createElement("div");
  sec.className = "section";

  const head = document.createElement("div");
  head.className = "section-head";
  head.innerHTML = `<h3>${escapeHtml(data.title || key)}</h3>` +
    (data.desc ? `<p>${escapeHtml(data.desc)}</p>` : "");
  sec.appendChild(head);

  const fields = data.fields || {};
  for (const [name, spec] of Object.entries(fields)) {
    if (spec.type === "hidden") continue;
    sec.appendChild(fieldNode(key, name, spec));
  }

  wrap.appendChild(sec);
}

function fieldValue(section, field) {
  return (cfgValues[section] && cfgValues[section][field]) ?? "";
}

function setValue(section, field, value) {
  if (!cfgValues[section]) cfgValues[section] = {};
  cfgValues[section][field] = value;
  const changed = JSON.stringify(cfgValues) !== JSON.stringify(cfgOriginal);
  setDirty(changed);
}

function fieldNode(section, name, spec) {
  const row = document.createElement("div");
  const multiline = spec.type === "area";
  row.className = "field" + (multiline ? " row-top wide" : "");

  const label = document.createElement("div");
  label.className = "field-label";
  label.innerHTML = `<div class="fl">${escapeHtml(spec.label || name)}</div>` +
    (spec.hint ? `<div class="fh">${escapeHtml(spec.hint)}</div>` : "");

  const ctrl = document.createElement("div");
  ctrl.className = "field-ctrl";
  const val = fieldValue(section, name);

  if (spec.type === "toggle") {
    const sw = document.createElement("label");
    sw.className = "switch";
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = val === "1";
    input.addEventListener("change", () => setValue(section, name, input.checked ? "1" : "0"));
    const track = document.createElement("span");
    track.className = "track";
    sw.append(input, track);
    ctrl.appendChild(sw);
    row.append(label, ctrl);
    return row;
  }

  if (spec.type === "select") {
    const sel = document.createElement("select");
    sel.className = "inp";
    for (const [optVal, optLabel] of spec.options || []) {
      const o = document.createElement("option");
      o.value = optVal;
      o.textContent = optLabel;
      sel.appendChild(o);
    }
    sel.value = val || ((spec.options || [["", ""]])[0][0]);
    sel.addEventListener("change", () => setValue(section, name, sel.value));
    ctrl.appendChild(sel);
    row.append(label, ctrl);
    return row;
  }

  if (spec.type === "number") {
    const inp = document.createElement("input");
    inp.className = "inp";
    inp.type = "number";
    if (spec.min !== undefined) inp.min = spec.min;
    if (spec.max !== undefined) inp.max = spec.max;
    inp.value = val;
    inp.addEventListener("input", () => setValue(section, name, inp.value));
    inp.addEventListener("blur", () => {
      const n = parseInt(inp.value, 10);
      const lo = spec.min ?? 0, hi = spec.max ?? 1e9;
      if (Number.isNaN(n)) { inp.value = fieldValue(section, name); return; }
      const clamped = Math.max(lo, Math.min(hi, n));
      inp.value = String(clamped);
      setValue(section, name, inp.value);
    });
    ctrl.appendChild(inp);
    row.append(label, ctrl);
    return row;
  }

  if (multiline) {
    const ta = document.createElement("textarea");
    ta.className = "inp";
    ta.value = val;
    ta.spellcheck = false;
    ta.addEventListener("input", () => setValue(section, name, ta.value));
    row.append(label, ctrl);
    ctrl.style.width = "100%";
    ctrl.appendChild(ta);
    return row;
  }

  // text / secret
  const inp = document.createElement("input");
  inp.className = "inp";
  inp.type = spec.type === "secret" ? "password" : "text";
  inp.value = val;
  inp.placeholder = spec.placeholder || "";
  inp.autocomplete = "off";
  inp.spellcheck = false;
  inp.addEventListener("input", () => setValue(section, name, inp.value));

  if (spec.type === "secret") {
    const eye = document.createElement("button");
    eye.type = "button";
    eye.className = "icon-btn";
    eye.title = "Показать";
    eye.innerHTML = `<svg viewBox="0 0 24 24" width="16" height="16"><path fill="none" stroke="currentColor" stroke-width="1.7" d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12Z"/><circle cx="12" cy="12" r="3" fill="none" stroke="currentColor" stroke-width="1.7"/></svg>`;
    eye.addEventListener("click", () => {
      const show = inp.type === "password";
      inp.type = show ? "text" : "password";
      eye.title = show ? "Скрыть" : "Показать";
    });
    ctrl.append(inp, eye);
  } else {
    ctrl.appendChild(inp);
  }

  row.append(label, ctrl);
  return row;
}

$("#cfg-save").addEventListener("click", async () => {
  const btn = $("#cfg-save");
  btn.disabled = true;
  try {
    if (rawMode && !$("#config-raw").hidden) {
      await api("/api/config/raw", { method: "PUT", body: JSON.stringify({ raw: $("#raw-text").value }) });
    } else {
      await api("/api/config", { method: "PUT", body: JSON.stringify({ values: cfgValues }) });
      cfgOriginal = clone(cfgValues);
    }
    setDirty(false);
    clearErrors();
    toast("Конфиг сохранён", "ok");
    if (accConnected) {
      await api("/api/config/reload", { method: "POST" }).catch(() => {});
      accConnected = false;
      await refreshStatus();
    }
    if (botRunning()) {
      if (confirm("Бот запущен. Перезапустить его, чтобы применить изменения?")) {
        await act("/api/bot/restart", btnRestart);
      }
    }
  } catch (e) {
    showErrors(e.data && e.data.errors);
    toast(e.message, "err");
  } finally {
    btn.disabled = cfgDirty;
  }
});

function botRunning() { return !$("#btn-stop").disabled; }

function clearErrors() {
  $$(".field.invalid").forEach(f => f.classList.remove("invalid"));
  $$(".field-err").forEach(e => e.remove());
}

function showErrors(errors) {
  clearErrors();
  if (!errors || !errors.length) return;
  for (const err of errors) {
    const rows = $$(".field");
    // Находим поле по подписи секции — проще всего пересобрать текущую секцию.
    const sec = cfgSchema[err.section];
    if (!sec) continue;
    const label = (sec.fields[err.field] || {}).label || err.field;
    const row = rows.find(r => {
      const fl = r.querySelector(".fl");
      return fl && fl.textContent === label;
    });
    if (!row) continue;
    row.classList.add("invalid");
    const msg = document.createElement("div");
    msg.className = "field-err";
    msg.textContent = err.message;
    row.appendChild(msg);
  }
  const first = $(".field.invalid");
  if (first) first.scrollIntoView({ block: "center", behavior: "smooth" });
}

$("#cfg-reload").addEventListener("click", async () => {
  if (cfgDirty && !discardConfirm()) return;
  cfgLoaded = false;
  await loadConfig();
  toast("Сброшено к файлу", "ok");
});

$("#cfg-raw-toggle").addEventListener("click", () => {
  const raw = $("#config-raw");
  const form = $("#config-form");
  const showRaw = raw.hidden;
  raw.hidden = !showRaw;
  form.hidden = showRaw;
  $("#cfg-raw-toggle").textContent = showRaw ? "Форма" : "Как есть";
  if (showRaw) $("#raw-text").focus();
});

$("#raw-text").addEventListener("input", () => {
  // Сырой режим: сохраняем текст как есть, минуя схему.
  rawMode = true;
  setDirty(true);
});
let rawMode = false;

function discardConfirm() {
  return confirm("Есть несохранённые изменения конфига. Сбросить их?");
}

/* ═══════════════════════════ СТАРТ ═══════════════════════════ */

refreshStatus();
connectSSE();
refreshSys();
loadChats().catch(() => {});
