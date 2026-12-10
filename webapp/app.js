"use strict";

const DEVICE_ID = "ai-pocket-1";
const TOKEN_KEY = "ai_pocket_app_token";
const $ = (sel) => document.querySelector(sel);

// ---------- helpers ----------
function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    el.append(c.nodeType ? c : document.createTextNode(String(c)));
  }
  return el;
}

function svgEl(markup) {
  const t = document.createElement("template");
  t.innerHTML = markup.trim();
  return t.content.firstChild;
}

const ROBOT = `<svg class="mascot" viewBox="0 0 100 100" aria-hidden="true">
  <ellipse cx="50" cy="92" rx="26" ry="6" fill="#bfe0f5"/>
  <rect x="22" y="22" width="56" height="50" rx="22" fill="#f4c542"/>
  <rect x="29" y="32" width="42" height="30" rx="14" fill="#1b2a4a"/>
  <circle cx="41" cy="47" r="5" fill="#5fd0ff"/><circle cx="59" cy="47" r="5" fill="#5fd0ff"/>
  <rect x="42" y="70" width="16" height="16" rx="7" fill="#4a90d2"/>
  <rect x="45" y="10" width="10" height="12" rx="5" fill="#f4c542"/>
</svg>`;

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.hidden = true), 2800);
}

function closeSheet() {
  const o = $("#overlay");
  o.hidden = true;
  o.replaceChildren();
}

function openSheet(content, { dismissable = true } = {}) {
  const o = $("#overlay");
  o.replaceChildren(h("div", { class: "sheet" }, content));
  o.hidden = false;
  o.onclick = (e) => { if (dismissable && e.target === o) closeSheet(); };
}

// ---------- API ----------
async function api(path, opts = {}) {
  const token = localStorage.getItem(TOKEN_KEY) || "";
  const res = await fetch("/api/app" + path, {
    ...opts,
    headers: {
      Authorization: "Bearer " + token,
      ...(opts.body ? { "Content-Type": "application/json" } : {}),
    },
  });
  if (res.status === 401) {
    askToken();
    throw new Error("unauthorized");
  }
  if (!res.ok) {
    let msg = "Request failed (" + res.status + ")";
    try { msg = (await res.json()).error || msg; } catch (_) {}
    throw new Error(msg);
  }
  return res.json();
}

const qs = (o) => new URLSearchParams({ device_id: DEVICE_ID, ...o }).toString();

function askToken() {
  const input = h("input", { type: "password", placeholder: "App token", autocomplete: "off" });
  const err = h("div", { class: "err" });
  openSheet([
    h("h2", {}, "Connect to your AI Pocket"),
    h("label", { class: "field" }, "Enter the app token set on your server", input),
    err,
    h("button", {
      class: "btn blue",
      onclick: () => {
        if (!input.value.trim()) { err.textContent = "Token is required"; return; }
        localStorage.setItem(TOKEN_KEY, input.value.trim());
        closeSheet();
        render();
      },
    }, "Continue"),
  ], { dismissable: false });
}

// ---------- date helpers ----------
const pad = (n) => String(n).padStart(2, "0");
const dayKey = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const fmtTime = (d) => `${pad(d.getHours())}:${pad(d.getMinutes())}`;
const fmtShort = (d) => `${MONTHS[d.getMonth()].slice(0, 3)} ${d.getDate()}, ${d.getFullYear()} · ${fmtTime(d)}`;

function fmtWhen(iso) {
  const d = new Date(iso);
  const now = new Date();
  const yest = new Date(now); yest.setDate(now.getDate() - 1);
  let hr = d.getHours() % 12 || 12;
  const t = `${pad(hr)}:${pad(d.getMinutes())} ${d.getHours() >= 12 ? "PM" : "AM"}`;
  if (dayKey(d) === dayKey(now)) return `Today - ${t}`;
  if (dayKey(d) === dayKey(yest)) return `Yesterday - ${t}`;
  return `${MONTHS[d.getMonth()].slice(0, 3)} ${d.getDate()} - ${t}`;
}

function ago(iso) {
  if (!iso) return "Never";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "Just now";
  if (s < 3600) return Math.floor(s / 60) + " min ago";
  if (s < 86400) return Math.floor(s / 3600) + " h ago";
  return Math.floor(s / 86400) + " d ago";
}

// ---------- reminder modal ----------
function addReminderSheet(onDone, presetDate) {
  const now = new Date(Date.now() + 5 * 60000);
  const base = presetDate ? new Date(presetDate) : now;
  const defaultVal = `${dayKey(base)}T${presetDate ? "09:00" : fmtTime(now)}`;
  const msg = h("input", { type: "text", maxlength: "300", placeholder: "e.g. Team meeting" });
  const when = h("input", { type: "datetime-local", value: defaultVal });
  const err = h("div", { class: "err" });
  const save = h("button", { class: "btn", onclick: async () => {
    err.textContent = "";
    if (!msg.value.trim()) { err.textContent = "Please enter a message"; return; }
    if (!when.value) { err.textContent = "Please pick a date and time"; return; }
    save.disabled = true;
    try {
      await api("/reminders", {
        method: "POST",
        body: JSON.stringify({ message: msg.value.trim(), due_at: when.value, device_id: DEVICE_ID }),
      });
      closeSheet();
      toast("Reminder added");
      onDone();
    } catch (e) {
      err.textContent = e.message;
      save.disabled = false;
    }
  } }, "Save");
  openSheet([
    h("h2", {}, "Add Reminder"),
    h("label", { class: "field" }, "Message", msg),
    h("label", { class: "field" }, "Date & time", when),
    err,
    h("div", { class: "btns" }, h("button", { class: "btn outline", onclick: closeSheet }, "Cancel"), save),
  ]);
  msg.focus();
}

function reminderCard(r, reload, { full = false } = {}) {
  const due = new Date(r.due_at);
  const done = r.status === "completed";
  const upcoming = !done && due > new Date();
  const badge = done ? h("span", { class: "badge off" }, "Completed")
    : upcoming ? h("span", { class: "badge blue" }, "Upcoming")
    : h("span", { class: "badge", style: "background:var(--red)" }, "Due");
  const actions = full && !done ? h("div", { class: "actions" },
    h("button", { class: "btn outline small", onclick: async () => {
      try { await api("/reminders/" + r.id, { method: "PATCH", body: JSON.stringify({ status: "completed" }) }); reload(); }
      catch (e) { toast(e.message); }
    } }, "Mark Complete"),
    h("button", { class: "btn danger small", onclick: () => remove() }, "Delete"),
  ) : full ? h("div", { class: "actions" },
    h("button", { class: "btn danger small", onclick: () => remove() }, "Delete")) : null;

  async function remove() {
    if (!confirm("Delete this reminder?")) return;
    try { await api("/reminders/" + r.id, { method: "DELETE" }); reload(); }
    catch (e) { toast(e.message); }
  }

  return h("div", { class: "reminder" + (done ? " done" : "") },
    h("header", {}, r.message),
    h("div", { class: "body" }, h("span", {}, fmtShort(due)), full ? badge : null, actions));
}

// ---------- views ----------
const views = {};
let timer = null;

views.home = async (root) => {
  const [status, all] = await Promise.all([api("/status?" + qs({})), null]);
  const hr = new Date().getHours();
  const greet = hr < 11 ? "Good morning!" : hr < 15 ? "Good afternoon!" : hr < 19 ? "Good evening!" : "Good night!";
  const online = status.connected;

  root.replaceChildren(
    h("section", { class: "hero" },
      h("div", {},
        h("small", {}, "SMART AI POCKET"),
        h("h1", {}, greet),
        h("p", {}, "Your little companion is here"),
        h("span", { class: "pill" }, online ? "AI Pocket is Ready for you" : "AI Pocket is offline")),
      svgEl(ROBOT)),
    h("div", { class: "section", style: "margin-top:22px" },
      h("div", { class: "card" },
        h("div", { class: "card-head" }, h("h2", {}, "Device Overview"),
          h("span", { class: "badge" + (online ? "" : " off") }, online ? "Connected" : "Offline")),
        h("div", { class: "grid2" },
          stat("Wi-Fi Status", online ? "Connected" : "Offline"),
          stat("Last Sync", online ? "Just now" : ago(status.last_seen)),
          stat("Usage Today", status.questions_today + (status.questions_today === 1 ? " Question" : " Questions")),
          stat("Device", "ESP32 Pocket")),
        h("button", { class: "btn", style: "margin-top:14px", onclick: () => go("settings") }, "Manage Device →"))),
    h("div", { class: "row-title" }, h("h2", {}, "Upcoming Reminders"),
      h("button", { class: "link", onclick: () => go("calendar") }, "View all →")),
    h("div", { class: "section", id: "upc" },
      ...(status.upcoming_reminders.length
        ? status.upcoming_reminders.map((r) => reminderCard(r, render))
        : [h("div", { class: "empty" }, "No upcoming reminders")])),
    h("button", { class: "add-box", style: "margin-top:8px", onclick: () => addReminderSheet(render) }, "+ Add Reminder"),
  );
};

function stat(label, value) {
  return h("div", { class: "stat" }, h("small", {}, label), h("b", {}, value));
}

let calState = { month: new Date(new Date().getFullYear(), new Date().getMonth(), 1), sel: dayKey(new Date()) };

views.calendar = async (root) => {
  const reminders = await api("/reminders?" + qs({}));
  const byDay = {};
  for (const r of reminders) (byDay[dayKey(new Date(r.due_at))] ||= []).push(r);

  const first = calState.month;
  const lead = first.getDay();
  const dim = new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate();
  const todayKey = dayKey(new Date());
  const grid = h("div", { class: "cal-grid" }, ["S", "M", "T", "W", "T", "F", "S"].map((d) => h("div", { class: "dow" }, d)));
  for (let i = 0; i < lead; i++) grid.append(h("div"));
  for (let d = 1; d <= dim; d++) {
    const date = new Date(first.getFullYear(), first.getMonth(), d);
    const key = dayKey(date);
    const list = byDay[key] || [];
    const open = list.filter((r) => r.status !== "completed");
    const late = open.some((r) => new Date(r.due_at) < new Date());
    grid.append(h("button", {
      class: "day" + (key === calState.sel ? " sel" : "") + (key === todayKey ? " today" : ""),
      onclick: () => { calState.sel = key; render(); },
    }, String(d), open.length ? h("i", { class: late ? "late" : "" }) : null));
  }

  const selDate = new Date(calState.sel + "T00:00");
  const items = byDay[calState.sel] || [];
  const shift = (n) => () => { calState.month = new Date(first.getFullYear(), first.getMonth() + n, 1); render(); };

  root.replaceChildren(
    h("div", { class: "topbar" }),
    h("div", { class: "page-head" },
      h("div", {}, h("h1", {}, "Calendar"), h("p", {}, "Your upcoming schedule, all in one place")),
      h("button", { class: "fab", "aria-label": "Add reminder", onclick: () => addReminderSheet(render, calState.sel) }, "+")),
    h("div", { class: "cal" },
      h("div", { class: "cal-head" },
        h("button", { class: "nav-btn", "aria-label": "Previous month", onclick: shift(-1) }, "‹"),
        h("b", {}, `${MONTHS[first.getMonth()]} ${first.getFullYear()}`),
        h("button", { class: "nav-btn", "aria-label": "Next month", onclick: shift(1) }, "›")),
      grid),
    h("div", { class: "day-title" },
      h("span", {}, `${WEEKDAYS[selDate.getDay()]}, ${MONTHS[selDate.getMonth()].slice(0, 3)} ${selDate.getDate()}`),
      h("small", {}, `${items.length} reminder${items.length === 1 ? "" : "s"}`)),
    h("div", { class: "section" },
      ...(items.length ? items.map((r) => reminderCard(r, render, { full: true })) : [h("div", { class: "empty" }, "No reminders on this day")])),
  );
};

let histState = { q: "", fav: false };

views.history = async (root) => {
  const list = h("div", {});
  const input = h("input", { type: "search", placeholder: "Search Conversations....", value: histState.q, "aria-label": "Search conversations" });

  async function load() {
    const rows = await api("/history?" + qs({ q: histState.q, favorites: histState.fav ? "1" : "0" }));
    list.replaceChildren(...(rows.length ? rows.map(convo) : [h("div", { class: "empty" }, histState.q || histState.fav ? "No matching conversations" : "No conversations yet. Ask your AI Pocket something!")]));
  }

  function convo(c) {
    const answer = h("p", { class: "clamp" }, c.answer);
    const star = h("button", { class: "star", "aria-label": "Toggle favorite", onclick: async (e) => {
      e.stopPropagation();
      try {
        await api("/history/" + c.id, { method: "PATCH", body: JSON.stringify({ favorite: !c.favorite }) });
        c.favorite = !c.favorite;
        star.textContent = c.favorite ? "★" : "☆";
        if (histState.fav) load();
      } catch (err) { toast(err.message); }
    } }, c.favorite ? "★" : "☆");
    return h("div", { class: "convo", onclick: () => answer.classList.toggle("clamp") },
      h("div", { class: "top" }, h("h3", {}, c.question), star),
      h("time", {}, fmtWhen(c.created_at)), answer);
  }

  const chip = (label, fav, cls = "") => h("button", {
    class: "chip " + cls + (histState.fav === fav ? " active" : ""),
    onclick: () => { histState.fav = fav; render(); },
  }, label);

  let debounce;
  input.addEventListener("input", () => {
    clearTimeout(debounce);
    debounce = setTimeout(() => { histState.q = input.value.trim(); load().catch((e) => toast(e.message)); }, 300);
  });

  root.replaceChildren(
    h("div", { class: "topbar" }),
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Question History"), h("p", {}, "Pick up where you left off"))),
    h("label", { class: "search" },
      svgEl('<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/></svg>'), input),
    h("div", { class: "chips" }, chip("All Chats", false), chip("Favorites", true, "fav")),
    list,
  );
  await load();
};

views.settings = async (root) => {
  const status = await api("/status?" + qs({}));
  const online = status.connected;
  const check = h("button", { class: "btn blue", onclick: async () => {
    check.disabled = true;
    try {
      const s = await api("/status?" + qs({}));
      toast(s.connected ? "Device is online" : "Device offline. Last seen: " + ago(s.last_seen));
      render();
    } catch (e) { toast(e.message); check.disabled = false; }
  } }, "Check Connection");

  const row = (title, sub, onclick) => h("button", { class: "setting", onclick }, h("b", {}, title), h("span", {}, sub));
  const soon = () => toast("Coming soon");

  root.replaceChildren(
    h("div", { class: "topbar" }),
    h("div", { class: "page-head" }, h("div", {}, h("h1", {}, "Settings"), h("p", {}, "Your device, your preferences"))),
    h("div", { class: "card dev-card" },
      h("div", { class: "card-head" },
        h("div", {}, h("h2", {}, "Smart AI Pocket"), h("p", { style: "font-size:14px;margin-top:6px;color:var(--muted)" }, "ESP32 - Personal Device")),
        h("span", { class: "badge blue" + (online ? "" : " off") }, online ? "Connected" : "Offline")),
      svgEl(ROBOT),
      h("div", { class: "kv" }, h("span", {}, "Device Connection"), h("span", { class: "switch" + (online ? "" : " off"), role: "img", "aria-label": online ? "On" : "Off" })),
      h("div", { class: "kv" }, h("span", {}, "Wi-Fi Status"), h("span", { class: online ? "ok" : "bad" }, online ? "Connected" : "Offline")),
      h("div", { class: "kv" }, h("span", {}, "Last seen"), h("span", {}, ago(status.last_seen))),
      check),
    h("div", { class: "card dev-card" },
      h("h2", { style: "margin-bottom:10px;font-size:15px" }, "Account"),
      row("User Profile", "Manage your personal details", soon),
      row("Notifications", "Reminder and device alerts", soon),
      row("Appearance", "Light mode", soon),
      row("Privacy & Data", "Manage conversation data", () => {
        openSheet([
          h("h2", {}, "Privacy & Data"),
          h("p", { class: "field" }, "Delete all saved conversations for this device. This cannot be undone."),
          h("div", { class: "btns" },
            h("button", { class: "btn outline", onclick: closeSheet }, "Cancel"),
            h("button", { class: "btn danger", onclick: async () => {
              try { await api("/history?" + qs({}), { method: "DELETE" }); closeSheet(); toast("History cleared"); }
              catch (e) { toast(e.message); }
            } }, "Clear history")),
        ]);
      }),
      row("Sign out", "Remove the app token from this phone", () => {
        localStorage.removeItem(TOKEN_KEY);
        askToken();
      }),
    ),
    h("p", { class: "foot" }, "Smart AI Pocket - Companion app v1.0"),
  );
};

// ---------- router ----------
let current = "home";

function go(tab) {
  current = tab;
  history.replaceState(null, "", "#" + tab);
  render();
}

async function render() {
  clearTimeout(timer);
  document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === current));
  if (!localStorage.getItem(TOKEN_KEY)) { askToken(); return; }
  const root = $("#view");
  try {
    await views[current](root);
  } catch (e) {
    if (e.message !== "unauthorized") {
      root.replaceChildren(h("div", { class: "empty" }, "Cannot reach the server. ", h("button", { class: "link", onclick: render }, "Try again")));
    }
    return;
  }
  // Refresh live status on Home and Settings.
  if (current === "home" || current === "settings") {
    timer = setTimeout(render, 15000);
  }
}

document.querySelectorAll("#tabs button").forEach((b) => b.addEventListener("click", () => go(b.dataset.tab)));
const start = location.hash.slice(1);
if (views[start]) current = start;
render();

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("sw.js").catch(() => {});
}
