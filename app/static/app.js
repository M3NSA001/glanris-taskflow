"use strict";
// TaskFlow front end. Plain JavaScript, no build step.

const $ = (sel) => document.querySelector(sel);
const state = { user: null, lists: [], currentId: null, items: [], filter: "all", ai: false };

// ---------- API ----------
async function api(path, { method = "GET", body } = {}) {
  const opts = { method, headers: { "X-Requested-With": "taskflow" }, credentials: "same-origin" };
  if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  const res = await fetch(path, opts);
  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) {
    if (res.status === 401 && state.user) { state.user = null; showAuth(); }
    throw new Error(errorText(data) || "Something went wrong. Please try again.");
  }
  return data;
}
function errorText(data) {
  if (!data || !data.detail) return "";
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) {
    const d = data.detail[0];
    const field = d.loc ? d.loc[d.loc.length - 1] : "";
    const msg = (d.msg || "").replace(/^Value error, /, "");
    if (field === "password" && d.type === "string_too_short") return "Password must be at least 8 characters.";
    if (field === "new_password" && d.type === "string_too_short") return "New password must be at least 8 characters.";
    return msg || "Please check the form.";
  }
  return "";
}

// ---------- helpers ----------
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") node.className = v;
    else if (k === "dataset") Object.assign(node.dataset, v);
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v === true) node.setAttribute(k, "");
    else if (v !== false && v != null) node.setAttribute(k, v);
  }
  for (const c of children) if (c != null) node.append(c);
  return node;
}
// ---------- empty states ----------
// Line drawings, not stock art: they carry the same stroke as the UI.
const ART = {
  list: `<svg viewBox="0 0 120 96" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <rect x="20" y="10" width="80" height="76" rx="12"/><path d="M36 34h30M36 50h44M36 66h20"/></svg>`,
  clear: `<svg viewBox="0 0 120 96" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <rect x="20" y="10" width="80" height="76" rx="12"/><path d="M36 34h26M36 50h20"/>
      <circle cx="84" cy="64" r="18" fill="var(--panel)"/><path d="M75 64l6 6 12-13" stroke="var(--accent)" stroke-width="3"/></svg>`,
  done: `<svg viewBox="0 0 120 96" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <rect x="20" y="10" width="80" height="76" rx="12"/><circle cx="40" cy="36" r="6"/><path d="M56 36h30"/>
      <circle cx="40" cy="60" r="6"/><path d="M56 60h20"/></svg>`,
  calendar: `<svg viewBox="0 0 120 96" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <rect x="18" y="18" width="84" height="68" rx="12"/><path d="M18 40h84M40 10v16M80 10v16"/>
      <path d="M50 62l7 7 14-16" stroke="var(--accent)" stroke-width="3"/></svg>`,
  nolist: `<svg viewBox="0 0 120 96" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
      <rect x="30" y="8" width="70" height="20" rx="8"/><rect x="22" y="32" width="78" height="20" rx="8"/>
      <rect x="14" y="56" width="86" height="32" rx="10"/><path d="M34 72h26" stroke="var(--accent)" stroke-width="3"/></svg>`,
};
function emptyState(node, art, line, hint, action) {
  const drawing = el("div", { class: "art" });
  drawing.innerHTML = ART[art] || "";
  node.replaceChildren(drawing, el("p", { class: "line" }, line));
  if (hint) node.append(el("p", { class: "hint" }, hint));
  if (action) node.append(action);
}

// A short animation on one row, cleaned up after it runs.
function flash(id, cls) {
  const row = document.querySelector(`#items li.item[data-id="${id}"]`);
  if (!row) return;
  row.classList.add(cls);
  // A timer, not animationend: the tick and strike inside the row end at different times.
  setTimeout(() => row.classList.remove(cls), 700);
}

const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

// Moves rows smoothly to their new places after a re-render, so a ticked item slides down to the done pile.
function slideRows(render) {
  if (calm()) { render(); return; }
  const before = new Map();
  document.querySelectorAll("#items li.item").forEach((r) => before.set(r.dataset.id, r.getBoundingClientRect().top));
  render();
  document.querySelectorAll("#items li.item").forEach((r) => {
    const top = before.get(r.dataset.id);
    if (top == null) return;
    const dy = top - r.getBoundingClientRect().top;
    if (Math.abs(dy) < 1) return;
    r.style.transition = "none";
    r.style.transform = `translateY(${dy}px)`;
    r.getBoundingClientRect(); // lock in the start position
    r.style.transition = "transform .42s cubic-bezier(.2,.8,.2,1)";
    r.style.transform = "";
    r.addEventListener("transitionend", () => { r.style.transition = ""; }, { once: true });
  });
}

// New AI steps show up one at a time, as if being written.
function typeIn(ids) {
  if (calm()) return;
  ids.forEach((id, n) => {
    const row = document.querySelector(`#items li.item[data-id="${id}"]`);
    if (!row) return;
    row.style.setProperty("--d", `${n * 0.24}s`);
    row.classList.add("typed");
    setTimeout(() => row.classList.remove("typed"), 800 + n * 240);
  });
}

// A burst of tomato and gold at the end of the progress bar when a list is finished.
const CLEARED = ["Cleared it. Go and rest.", "All done. Treat yourself.", "List cleared. Nice one.", "Nothing left. Put your feet up."];
function celebrate() {
  if (calm()) return;
  const bar = document.querySelector(".progress");
  if (!bar) return;
  const burst = el("div", { class: "burst" });
  for (let n = 0; n < 18; n++) {
    const angle = (Math.PI * 2 * n) / 18 + Math.random() * 0.4;
    const dist = 28 + Math.random() * 34;
    const dot = el("i", {});
    dot.style.setProperty("--dx", `${Math.round(Math.cos(angle) * dist)}px`);
    dot.style.setProperty("--dy", `${Math.round(Math.sin(angle) * dist)}px`);
    dot.style.animationDelay = `${n * 8}ms`;
    burst.append(dot);
  }
  bar.append(burst);
  setTimeout(() => burst.remove(), 1100);
}

const todayISO = () => { const d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 10); };
function dueLabel(iso) {
  const today = todayISO();
  if (iso === today) return { text: "Due today", cls: "today" };
  const days = Math.round((new Date(iso) - new Date(today)) / 86400000);
  if (days === 1) return { text: "Due tomorrow", cls: "" };
  if (days < 0) return { text: days === -1 ? "Overdue · yesterday" : `Overdue · ${-days} days`, cls: "overdue" };
  const d = new Date(iso + "T00:00:00");
  return { text: "Due " + d.toLocaleDateString(undefined, { weekday: days < 7 ? "short" : undefined, day: "numeric", month: "short" }), cls: "" };
}
let toastTimer = null, toastUndo = null;
function toast(text, undo) {
  clearTimeout(toastTimer);
  $("#toast-text").textContent = text;
  toastUndo = undo || null;
  $("#toast-undo").hidden = !undo;
  $("#toast").hidden = false;
  toastTimer = setTimeout(() => { $("#toast").hidden = true; toastUndo = null; }, undo ? 6000 : 3000);
}
function confirmBox(text, yesLabel = "Delete") {
  const d = $("#confirm-dialog");
  $("#confirm-text").textContent = text;
  $("#confirm-yes").textContent = yesLabel;
  d.returnValue = "";
  d.showModal();
  return new Promise((resolve) => d.addEventListener("close", () => resolve(d.returnValue === "yes"), { once: true }));
}
const current = () => state.lists.find((l) => l.id === state.currentId);

// ---------- theme ----------
function applyTheme(t) {
  document.documentElement.dataset.theme = t;
  document.querySelector('meta[name="theme-color"]').content = t === "dark" ? "#1c0914" : "#fbeee2";
  $("#theme-btn").textContent = t === "dark" ? "Light mode" : "Dark mode";
}
applyTheme(localStorage.getItem("theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
$("#theme-btn").addEventListener("click", () => {
  const t = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  localStorage.setItem("theme", t); applyTheme(t);
});

// ---------- auth view ----------
function showAuth() {
  $("#app-view").hidden = true; $("#auth-view").hidden = false;
  $("#login-form [name=email]").focus();
}
function setTab(which) {
  const login = which === "login";
  $("#tab-login").setAttribute("aria-selected", login); $("#tab-signup").setAttribute("aria-selected", !login);
  $("#login-form").hidden = !login; $("#signup-form").hidden = login;
  $("#auth-heading").textContent = login ? "Welcome back" : "Create your account";
  (login ? $("#login-form [name=email]") : $("#signup-form [name=name]")).focus();
}
$("#tab-login").addEventListener("click", () => setTab("login"));
$("#tab-signup").addEventListener("click", () => setTab("signup"));

function bindAuthForm(form, path, check) {
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const err = form.querySelector(".form-error");
    const data = Object.fromEntries(new FormData(form));
    const problem = check(data);
    if (problem) { err.textContent = problem; return; }
    err.textContent = "";
    const btn = form.querySelector("button[type=submit]"); btn.disabled = true;
    try { state.user = await api(path, { method: "POST", body: data }); form.reset(); await startApp(); }
    catch (ex) { err.textContent = ex.message; }
    finally { btn.disabled = false; }
  });
}
bindAuthForm($("#login-form"), "/api/auth/login", (d) =>
  !d.email.trim() || !d.password ? "Please enter your email and password." : "");
bindAuthForm($("#signup-form"), "/api/auth/signup", (d) => {
  if (!d.name.trim() || !d.email.trim() || !d.password) return "Please fill in every field.";
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(d.email.trim())) return "Please enter a valid email address.";
  if (d.password.length < 8) return "Password must be at least 8 characters.";
  return "";
});

$("#logout-btn").addEventListener("click", async () => {
  await api("/api/auth/logout", { method: "POST" }).catch(() => {});
  state.user = null; state.lists = []; state.currentId = null;
  showAuth();
});

// ---------- app start ----------
// Uses the viewer's own clock, so the greeting matches where they are.
function greeting(hour) {
  if (hour < 5) return "Still up";
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}
function greet() {
  if (!state.user) return;
  $("#whoami").textContent = `${greeting(new Date().getHours())}, ${state.user.name.split(" ")[0]}`;
}
async function startApp() {
  $("#auth-view").hidden = true; $("#app-view").hidden = false;
  greet();
  clearInterval(state.greetTimer);
  state.greetTimer = setInterval(greet, 5 * 60 * 1000); // stays right if the tab is left open
  try { state.ai = (await api("/api/config")).ai_enabled; } catch { state.ai = false; }
  await loadLists();
  if (!calm()) { const ul = $("#lists"); ul.classList.add("stagger"); setTimeout(() => ul.classList.remove("stagger"), 800); }
  const saved = Number(localStorage.getItem("lastList"));
  await openList(state.lists.some((l) => l.id === saved) ? saved : state.lists[0]?.id ?? null);
}

// ---------- lists ----------
async function loadLists() { state.lists = await api("/api/lists"); renderLists(); }

function renderLists() {
  const ul = $("#lists"); ul.replaceChildren();
  for (const l of state.lists) {
    const li = el("li", {
      tabindex: "0", draggable: l.role === "owner" ? "true" : "false",
      "aria-current": l.id === state.currentId ? "true" : "false", dataset: { id: l.id },
      onclick: () => { openList(l.id); closeSidebar(); },
      onkeydown: (e) => { if (e.key === "Enter") { openList(l.id); closeSidebar(); } },
    },
      el("span", { class: "name" }, l.name),
      l.role === "editor" ? el("span", { class: "badge", title: `Shared by ${l.owner_name}` }, "shared") : null,
      l.shared_with > 0 && l.role === "owner" ? el("span", { class: "badge", title: "You shared this list" }, "team") : null,
      el("span", { class: "count", "aria-label": `${l.open} open` }, String(l.open)));
    ul.append(li);
  }
  enableDrag(ul, "li", async (ids) => {
    const order = ids.map(Number);
    state.lists.sort((a, b) => order.indexOf(a.id) - order.indexOf(b.id));
    renderLists();
    await api("/api/lists/order", { method: "PUT", body: { ids: order } }).catch((e) => toast(e.message));
  }, (li) => li.getAttribute("draggable") === "true");
}

$("#new-list-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = $("#new-list-name"); const name = input.value.trim();
  if (!name) return;
  try {
    const l = await api("/api/lists", { method: "POST", body: { name } });
    input.value = ""; state.lists.push(l); renderLists(); await openList(l.id);
    $("#new-item-text").focus();
  } catch (ex) { toast(ex.message); }
});

async function openList(id) {
  state.currentId = id;
  renderLists();
  const has = id != null;
  $("#list-view").hidden = !has; $("#no-list").hidden = has;
  if (!has) {
    emptyState($("#no-list"), "nolist", "You have no lists yet",
      "A list can be a project, a week, or the shopping.",
      el("button", { class: "ghost", type: "button", onclick: () => {
        if (matchMedia("(max-width: 820px)").matches) {
          $("#sidebar").classList.add("open"); $("#scrim").hidden = false;
          $("#menu-btn").setAttribute("aria-expanded", "true");
        }
        $("#new-list-name").focus();
      } }, "Create your first list"));
    return;
  }
  localStorage.setItem("lastList", id);
  const l = current();
  $("#list-title").textContent = l.name;
  document.title = `${l.name} · TaskFlow`;
  const owner = l.role === "owner";
  $("#delete-list-btn").hidden = !owner;
  $("#share-btn").textContent = owner ? "Share" : "Members";
  $("#list-title").title = owner ? "Click to rename" : `Shared by ${l.owner_name}`;
  $("#export-btn").href = `/api/lists/${id}/export.csv`;
  state.items = await api(`/api/lists/${id}/items`);
  renderItems();
  const ul = $("#items");
  ul.classList.add("stagger");
  setTimeout(() => ul.classList.remove("stagger"), 700);
}

// rename by clicking the title
function startRename() {
  const l = current(); if (!l || l.role !== "owner") return;
  const h = $("#list-title");
  const input = el("input", { class: "p-field", value: l.name, maxlength: "100", "aria-label": "List name" });
  h.replaceChildren(input); input.focus(); input.select();
  let done = false;
  const finish = async (save) => {
    if (done) return; done = true;
    const name = input.value.trim();
    if (save && name && name !== l.name) {
      try { Object.assign(l, await api(`/api/lists/${l.id}`, { method: "PATCH", body: { name } })); renderLists(); }
      catch (ex) { toast(ex.message); }
    }
    h.textContent = l.name;
  };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") finish(true); if (e.key === "Escape") finish(false); });
  input.addEventListener("blur", () => finish(true));
}
$("#list-title").addEventListener("click", startRename);
$("#list-title").addEventListener("keydown", (e) => { if (e.key === "Enter" && e.target === $("#list-title")) startRename(); });

$("#delete-list-btn").addEventListener("click", async () => {
  const l = current();
  const extra = l.total ? ` and its ${l.total} item${l.total === 1 ? "" : "s"}` : "";
  if (!(await confirmBox(`Delete “${l.name}”${extra}? This can't be undone.`))) return;
  try {
    await api(`/api/lists/${l.id}`, { method: "DELETE" });
    state.lists = state.lists.filter((x) => x.id !== l.id);
    await openList(state.lists[0]?.id ?? null);
    toast("List deleted.");
  } catch (ex) { toast(ex.message); }
});

// ---------- items ----------
function visibleItems() {
  const today = todayISO();
  return state.items.filter((i) => {
    if (state.filter === "open") return !i.done;
    if (state.filter === "done") return i.done;
    if (state.filter === "overdue") return !i.done && i.due_date && i.due_date < today;
    return true;
  });
}

function updateCounts() {
  const l = current(); if (!l) return;
  l.total = state.items.length;
  l.open = state.items.filter((i) => !i.done).length;
  const done = l.total - l.open;
  const pct = l.total ? Math.round((done / l.total) * 100) : 0;
  $("#progress-bar").style.width = pct + "%";
  document.querySelector(".progress").setAttribute("aria-valuenow", pct);
  const overdue = state.items.filter((i) => !i.done && i.due_date && i.due_date < todayISO()).length;
  rollMeta(l, l.open, done, overdue);
  $("#clear-done-btn").hidden = done === 0;
  renderLists();
}

// The counts under the list name roll to their new values, like a scoreboard.
let metaShown = null, metaFrame = 0;
function metaText(l, open, done, overdue) {
  if (!l.total) return "No items yet";
  const parts = [`${open} open`, `${done} done`];
  if (overdue) parts.push(`${overdue} overdue`);
  if (l.role === "editor") parts.push(`shared by ${l.owner_name}`);
  return parts.join(" · ");
}
function rollMeta(l, open, done, overdue) {
  cancelAnimationFrame(metaFrame);
  const from = metaShown && metaShown.id === l.id ? metaShown : null;
  metaShown = { id: l.id, open, done };
  if (!from || calm() || (from.open === open && from.done === done)) { $("#list-meta").textContent = metaText(l, open, done, overdue); return; }
  const start = performance.now(), ms = 420;
  const step = (now) => {
    const t = Math.min(1, (now - start) / ms), e = 1 - Math.pow(1 - t, 3);
    const o = Math.round(from.open + (open - from.open) * e), d = Math.round(from.done + (done - from.done) * e);
    $("#list-meta").textContent = metaText(l, o, d, overdue);
    if (t < 1) metaFrame = requestAnimationFrame(step);
  };
  metaFrame = requestAnimationFrame(step);
}

function sortItems() { state.items.sort((a, b) => (a.done - b.done) || (a.position - b.position) || (a.id - b.id)); }

function renderItems() {
  sortItems();
  const ul = $("#items"); ul.replaceChildren();
  const list = visibleItems();
  for (const item of list) ul.append(itemRow(item));
  const empty = list.length === 0;
  $("#empty").hidden = !empty;
  if (empty) {
    const msgs = {
      all: ["list", "Nothing here yet", "Add the first thing above."],
      open: ["clear", "All done here", "Nice work."],
      done: ["done", "Nothing ticked off yet", "Tick something and it lands here."],
      overdue: ["calendar", "Nothing overdue", "You're on track."],
    };
    const [art, line, hint] = msgs[state.filter];
    emptyState($("#empty"), art, line, hint);
  }
  updateCounts();
  enableDrag(ul, "li.item", reorderItems, (li) => !li.classList.contains("done"));
}

function itemRow(item) {
  const chips = el("div", { class: "chips" });
  if (item.due_date) {
    const d = item.done ? { text: "Due " + item.due_date, cls: "" } : dueLabel(item.due_date);
    chips.append(el("span", { class: `chip ${d.cls}` }, d.text));
  }
  if (item.priority === 2) chips.append(el("span", { class: "chip high" }, "High priority"));
  if (item.notes) chips.append(el("span", { class: "chip notes", title: item.notes }, "Notes"));
  const text = el("span", { class: "text", tabindex: "0", role: "button", "aria-label": `Edit: ${item.text}` }, item.text);
  text.addEventListener("click", () => inlineEdit(item, text));
  text.addEventListener("keydown", (e) => { if (e.key === "Enter") inlineEdit(item, text); });
  const li = el("li", { class: "item" + (item.done ? " done" : ""), dataset: { id: item.id },
      draggable: item.done ? "false" : "true",
      onkeydown: (e) => keyboardMove(e, item) },
    el("button", { class: "handle", type: "button", "aria-label": "Drag to reorder (or Alt + arrow keys)", tabindex: "-1" }, "⋮⋮"),
    el("input", { type: "checkbox", class: "check", checked: item.done,
      "aria-label": `Mark “${item.text}” ${item.done ? "not done" : "done"}`,
      onchange: (e) => toggle(item, e.target.checked) }),
    el("div", { class: "text-wrap" }, text, chips.childElementCount ? chips : null),
    el("span", { class: `prio p${item.priority}`, title: ["Low", "Normal", "High"][item.priority] + " priority" }),
    el("div", { class: "actions" },
      el("button", { class: "icon-btn", type: "button", title: "Details", "aria-label": `Details for “${item.text}”`, onclick: () => openDetails(item) }, "⋯"),
      el("button", { class: "icon-btn", type: "button", title: "Delete", "aria-label": `Delete “${item.text}”`, onclick: () => removeItem(item) }, "✕")));
  return li;
}

function inlineEdit(item, span) {
  const input = el("input", { class: "text-input p-field", value: item.text, maxlength: "500", "aria-label": "Edit item" });
  span.replaceWith(input); input.focus(); input.select();
  let done = false;
  const finish = async (save) => {
    if (done) return; done = true;
    const text = input.value.trim();
    if (save && text && text !== item.text) await patchItem(item, { text });
    renderItems();
  };
  input.addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Enter") finish(true); if (e.key === "Escape") finish(false); });
  input.addEventListener("blur", () => finish(true));
}

async function patchItem(item, body) {
  try { Object.assign(item, await api(`/api/items/${item.id}`, { method: "PATCH", body })); }
  catch (ex) { toast(ex.message); }
}

// The tick lands straight away and the save follows; if the save fails the row goes back.
async function toggle(item, done) {
  const was = item.done;
  item.done = done;
  slideRows(renderItems);
  if (done) {
    flash(item.id, "just-done");
    const cleared = state.items.length > 1 && state.items.every((i) => i.done);
    if (cleared) celebrate();
    toast(cleared ? CLEARED[Math.floor(Math.random() * CLEARED.length)] : "Ticked off.", () => toggle(item, false));
  }
  try {
    Object.assign(item, await api(`/api/items/${item.id}`, { method: "PATCH", body: { done } }));
  } catch (ex) {
    item.done = was;
    renderItems();
    toast(ex.message);
  }
}

$("#new-item-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = $("#new-item-text"); const text = input.value.trim();
  if (!text || state.currentId == null) { input.focus(); return; }
  const due = $("#new-item-due").value || null;
  const priority = Number($("#new-item-priority").value);
  try {
    const item = await api(`/api/lists/${state.currentId}/items`, { method: "POST", body: { text, due_date: due, priority } });
    state.items.push(item);
    input.value = ""; $("#new-item-due").value = ""; $("#new-item-priority").value = "1";
    if (state.filter === "done") setFilter("all"); else renderItems();
    flash(item.id, "enter");
    input.focus();
  } catch (ex) { toast(ex.message); }
});

// Delete waits a few seconds so Undo can bring the item back without a round trip.
const pendingDeletes = new Map();
function removeItem(item) {
  const idx = state.items.indexOf(item);
  state.items.splice(idx, 1); renderItems();
  const commit = setTimeout(async () => {
    pendingDeletes.delete(item.id);
    try { await api(`/api/items/${item.id}`, { method: "DELETE" }); }
    catch (ex) { toast(ex.message); state.items.push(item); renderItems(); }
  }, 6000);
  pendingDeletes.set(item.id, commit);
  toast(`Deleted “${item.text.slice(0, 40)}”.`, () => {
    clearTimeout(commit); pendingDeletes.delete(item.id); state.items.push(item); renderItems();
  });
}
// If the page closes before the Undo window ends, send the deletes straight away.
addEventListener("pagehide", () => {
  for (const [id, timer] of pendingDeletes) {
    clearTimeout(timer);
    fetch(`/api/items/${id}`, { method: "DELETE", keepalive: true, headers: { "X-Requested-With": "taskflow" } });
  }
  pendingDeletes.clear();
});
$("#toast-undo").addEventListener("click", () => { const f = toastUndo; $("#toast").hidden = true; toastUndo = null; if (f) f(); });

$("#clear-done-btn").addEventListener("click", async () => {
  const n = state.items.filter((i) => i.done).length;
  if (!(await confirmBox(`Remove ${n} completed item${n === 1 ? "" : "s"}?`, "Remove"))) return;
  try {
    await api(`/api/lists/${state.currentId}/clear-completed`, { method: "POST" });
    state.items = state.items.filter((i) => !i.done); renderItems(); toast("Completed items cleared.");
  } catch (ex) { toast(ex.message); }
});

function setFilter(f) {
  state.filter = f;
  document.querySelectorAll(".filters button").forEach((b) => b.setAttribute("aria-pressed", b.dataset.filter === f));
  renderItems();
}
document.querySelectorAll(".filters button").forEach((b) => b.addEventListener("click", () => setFilter(b.dataset.filter)));

async function reorderItems(ids) {
  const order = ids.map(Number);
  const moved = state.items.filter((i) => order.includes(i.id));
  moved.forEach((i) => { i.position = order.indexOf(i.id); });
  renderItems();
  const allOpen = state.items.filter((i) => !i.done).map((i) => i.id);
  await api(`/api/lists/${state.currentId}/items/order`, { method: "PUT", body: { ids: allOpen } }).catch((e) => toast(e.message));
}

function keyboardMove(e, item) {
  if (!e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown") || item.done) return;
  e.preventDefault();
  const open = state.items.filter((i) => !i.done);
  const idx = open.indexOf(item); const to = idx + (e.key === "ArrowUp" ? -1 : 1);
  if (to < 0 || to >= open.length) return;
  [open[idx], open[to]] = [open[to], open[idx]];
  reorderItems(open.map((i) => i.id)).then(() => {
    document.querySelector(`.item[data-id="${item.id}"] .check`)?.focus();
  });
}

// ---------- drag and drop ----------
function enableDrag(container, selector, onDrop, canDrag) {
  let dragged = null;
  container.querySelectorAll(selector).forEach((node) => {
    if (!canDrag(node)) return;
    node.addEventListener("dragstart", (e) => { dragged = node; node.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", node.dataset.id); });
    node.addEventListener("dragend", () => { node.classList.remove("dragging"); clearMarks(); dragged = null; });
    node.addEventListener("dragover", (e) => {
      if (!dragged || node === dragged || !canDrag(node)) return;
      e.preventDefault(); clearMarks();
      const r = node.getBoundingClientRect();
      node.classList.add(e.clientY < r.top + r.height / 2 ? "drop-above" : "drop-below");
    });
    node.addEventListener("drop", (e) => {
      if (!dragged || node === dragged) return;
      e.preventDefault();
      const after = node.classList.contains("drop-below");
      clearMarks();
      node[after ? "after" : "before"](dragged);
      onDrop([...container.querySelectorAll(selector)].filter(canDrag).map((n) => n.dataset.id));
    });
  });
  function clearMarks() { container.querySelectorAll(".drop-above,.drop-below").forEach((n) => n.classList.remove("drop-above", "drop-below")); }
}

// ---------- item details + AI ----------
let detailsItem = null;
function openDetails(item) {
  detailsItem = item;
  const f = $("#item-form");
  f.elements.text.value = item.text; f.elements.due_date.value = item.due_date || ""; f.elements.priority.value = String(item.priority); f.elements.notes.value = item.notes || "";
  $("#ai-btn").hidden = !state.ai;
  $("#item-dialog").showModal();
}
$("#item-dialog").addEventListener("close", async () => {
  const item = detailsItem; detailsItem = null;
  if (!item || $("#item-dialog").returnValue !== "save") return;
  const f = $("#item-form");
  const text = f.elements.text.value.trim();
  const body = { notes: f.elements.notes.value, priority: Number(f.elements.priority.value) };
  if (text) body.text = text;
  if (f.elements.due_date.value) body.due_date = f.elements.due_date.value; else body.clear_due_date = true;
  await patchItem(item, body); renderItems();
});
$("#ai-btn").addEventListener("click", async () => {
  const item = detailsItem; const btn = $("#ai-btn");
  btn.disabled = true; btn.textContent = "Thinking…";
  try {
    const steps = await api(`/api/items/${item.id}/breakdown`, { method: "POST" });
    const had = new Set(state.items.map((i) => i.id));
    state.items = await api(`/api/lists/${state.currentId}/items`);
    $("#item-dialog").close("cancel"); renderItems();
    typeIn(state.items.filter((i) => !had.has(i.id)).map((i) => i.id));
    toast(`Added ${steps.length} steps under “${item.text.slice(0, 30)}”.`);
  } catch (ex) { toast(ex.message); }
  finally { btn.disabled = false; btn.textContent = "Break into steps"; }
});

// ---------- sharing ----------
async function loadMembers() {
  const l = current(); const ul = $("#members"); ul.replaceChildren();
  const data = await api(`/api/lists/${l.id}/shares`);
  ul.append(el("li", {}, el("span", { class: "who" }, data.owner.name, el("small", {}, data.owner.email + " · owner"))));
  for (const m of data.members) {
    const isMe = m.id === state.user.id;
    const canRemove = l.role === "owner" || isMe;
    ul.append(el("li", {}, el("span", { class: "who" }, m.name, el("small", {}, m.email)),
      canRemove ? el("button", { type: "button", class: "ghost", onclick: async () => {
        await api(`/api/lists/${l.id}/shares/${m.id}`, { method: "DELETE" });
        if (isMe) { $("#share-dialog").close(); await loadLists(); await openList(state.lists[0]?.id ?? null); toast("You left the list."); }
        else { await loadMembers(); await loadLists(); }
      } }, isMe ? "Leave" : "Remove") : null));
  }
}
$("#share-btn").addEventListener("click", async () => {
  const l = current();
  $("#share-title").textContent = l.role === "owner" ? `Share “${l.name}”` : `Members of “${l.name}”`;
  $("#share-form .row").hidden = l.role !== "owner";
  $("#share-form .hint").hidden = l.role !== "owner";
  $("#share-form .form-error").textContent = "";
  await loadMembers();
  $("#share-dialog").showModal();
});
$("#share-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target; const err = f.querySelector(".form-error");
  try {
    const u = await api(`/api/lists/${state.currentId}/shares`, { method: "POST", body: { email: f.elements.email.value.trim() } });
    f.elements.email.value = ""; err.textContent = ""; await loadMembers(); await loadLists(); toast(`Shared with ${u.name}.`);
  } catch (ex) { err.textContent = ex.message; }
});
document.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));

// ---------- account ----------
$("#settings-btn").addEventListener("click", () => { document.querySelectorAll("#settings-dialog .form-error").forEach((p) => (p.textContent = "")); $("#settings-dialog").showModal(); });
$("#password-form").addEventListener("submit", async (e) => {
  e.preventDefault(); const f = e.target; const err = f.querySelector(".form-error");
  try { await api("/api/me/password", { method: "POST", body: Object.fromEntries(new FormData(f)) }); f.reset(); err.textContent = ""; toast("Password changed."); }
  catch (ex) { err.textContent = ex.message; }
});
$("#delete-account-form").addEventListener("submit", async (e) => {
  e.preventDefault(); const f = e.target; const err = f.querySelector(".form-error");
  if (!(await confirmBox("Delete your account and all the lists you own? This can't be undone.", "Delete account"))) return;
  try { await api("/api/me", { method: "DELETE", body: { password: f.elements.password.value } }); f.reset(); $("#settings-dialog").close(); state.user = null; showAuth(); }
  catch (ex) { err.textContent = ex.message; }
});

// ---------- search ----------
let searchTimer = null, results = [], active = -1;
$("#search").addEventListener("input", (e) => {
  clearTimeout(searchTimer);
  const q = e.target.value.trim();
  if (q.length < 2) { $("#search-results").hidden = true; return; }
  searchTimer = setTimeout(async () => {
    try { results = await api(`/api/search?q=${encodeURIComponent(q)}`); } catch { results = []; }
    active = -1; renderResults();
  }, 200);
});
function renderResults() {
  const ul = $("#search-results"); ul.replaceChildren();
  if (!results.length) ul.append(el("li", { class: "in" }, "No matches."));
  results.forEach((r, i) => ul.append(el("li", { class: i === active ? "active" : "", onmousedown: () => goResult(r) },
    el("div", {}, (r.done ? "✓ " : "") + r.text), el("div", { class: "in" }, "in " + r.list_name))));
  ul.hidden = false;
}
async function goResult(r) {
  $("#search-results").hidden = true; $("#search").value = "";
  setFilter("all"); await openList(r.list_id);
  const row = document.querySelector(`.item[data-id="${r.id}"]`);
  if (row) { row.scrollIntoView({ block: "center" }); row.querySelector(".check").focus(); }
}
$("#search").addEventListener("keydown", (e) => {
  if ($("#search-results").hidden) return;
  if (e.key === "ArrowDown") { active = Math.min(active + 1, results.length - 1); renderResults(); e.preventDefault(); }
  if (e.key === "ArrowUp") { active = Math.max(active - 1, 0); renderResults(); e.preventDefault(); }
  if (e.key === "Enter" && results[active >= 0 ? active : 0]) goResult(results[active >= 0 ? active : 0]);
  if (e.key === "Escape") { $("#search-results").hidden = true; e.target.blur(); }
});
$("#search").addEventListener("blur", () => setTimeout(() => ($("#search-results").hidden = true), 150));

// ---------- mobile sidebar ----------
function closeSidebar() { $("#sidebar").classList.remove("open"); $("#scrim").hidden = true; $("#menu-btn").setAttribute("aria-expanded", "false"); }
$("#menu-btn").addEventListener("click", () => { $("#sidebar").classList.add("open"); $("#scrim").hidden = false; $("#menu-btn").setAttribute("aria-expanded", "true"); });
$("#scrim").addEventListener("click", closeSidebar);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && $("#sidebar").classList.contains("open")) { closeSidebar(); $("#menu-btn").focus(); }
});

// ---------- keyboard shortcuts ----------
document.addEventListener("keydown", (e) => {
  const typing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) || document.querySelector("dialog[open]");
  if (typing || $("#app-view").hidden || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "/") { e.preventDefault(); $("#search").focus(); }
  if (e.key === "n" && !$("#list-view").hidden) { e.preventDefault(); $("#new-item-text").focus(); }
});

// ---------- show / hide password ----------
// Adds a Show button to every password box so people can check what they typed.
function addPasswordToggles() {
  document.querySelectorAll('input[type="password"]').forEach((input) => {
    if (input.closest(".pw-wrap")) return;
    const wrap = el("span", { class: "pw-wrap" });
    input.replaceWith(wrap);
    const btn = el("button", { type: "button", class: "pw-toggle", "aria-pressed": "false" }, "Show");
    btn.setAttribute("aria-label", "Show password");
    btn.addEventListener("click", (e) => {
      e.preventDefault();
      const showing = input.type === "text";
      input.type = showing ? "password" : "text";
      btn.textContent = showing ? "Show" : "Hide";
      btn.setAttribute("aria-pressed", String(!showing));
      btn.setAttribute("aria-label", showing ? "Show password" : "Hide password");
      input.focus();
    });
    wrap.append(input, btn);
    // Hide the password again whenever its form is cleared or sent.
    const form = input.form;
    if (form) {
      const hide = () => { input.type = "password"; btn.textContent = "Show"; btn.setAttribute("aria-pressed", "false"); btn.setAttribute("aria-label", "Show password"); };
      form.addEventListener("reset", hide);
      form.addEventListener("submit", hide);
    }
  });
}
addPasswordToggles();

// ---------- boot ----------
(async () => {
  try { state.user = await api("/api/me"); await startApp(); }
  catch { showAuth(); }
})();
