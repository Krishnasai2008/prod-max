import { esc, fmtClock, fmtMin, pct, routeOf, stateKey, shouldRender, ROUTES } from "./lib.js";
import * as today from "./today.js";
import { warnLong } from "./today.js";
import * as tasks from "./tasks.js";
import * as review from "./review.js";
import * as study from "./study.js";
import * as risk from "./risk.js";
import * as stats from "./stats.js";
import * as settings from "./settings.js";
import * as bugs from "./bugs.js";
import * as files from "./files.js";
import * as addstudy from "./addstudy.js";
import * as spot from "./spot.js";
import * as exam from "./exam.js";
import * as practice from "./practice.js";
import * as versus from "./versus.js";
import * as importer from "./importer.js";
import * as week from "./week.js";

const screens = { today, tasks, review, study, risk, stats, bugs, files, settings, spot, exam, practice, versus, import: importer, week };

const ROUTE_KEYS = {
  "1": "today",
  "2": "tasks",
  "3": "review",
  "4": "study",
  "5": "risk",
  "6": "stats",
  "7": "bugs",
  "8": "files",
  "9": "settings",
  "0": "exam",
  p: "practice",
  v: "versus",
  i: "import",
  w: "week",
};

const screenEl = document.querySelector("#screen");
const titleEl = document.querySelector("#screen-title");
const headerEl = document.querySelector("header");
const navEl = document.querySelector("#nav");
const moreEl = document.querySelector("#more");
const chipEl = document.querySelector("#timer-chip");
const crunchEl = document.querySelector("#crunch");
const reviewsEl = document.querySelector("#reviews");
const bannerEl = document.querySelector("#banner");
const toastEl = document.querySelector("#toast");
const helpEl = document.querySelector("#help");
const addstudyEl = document.querySelector("#addstudy");

let state = null;
let renderedKey = "";
let arrivedAt = 0;
let dirty = false;
let route = routeOf(location.hash);
let toastTimer = 0;
let extra = {};
let busy = false;
let busySince = 0;
const drafts = {}; // route -> what is typed in its data-draft forms but not sent
let loadFailed = ""; // why the screen's own data couldn't be loaded; shown in place of the screen

const shared = {
  async reopen({ id }, context) {
    await context.api("POST", `/api/tasks/${id}/reopen`);
    context.toast(`#${id} is open again`);
  },
  async fixTime({ id }) {
    tasks.showTime(id);
    go("tasks");
  },
  async openDemo(_data, context) {
    const tab = window.open("", "_blank"); // now, while it is the click's doing: later the browser would block it
    try {
      const { url } = await context.api("POST", "/api/demo");
      if (tab) tab.location = url;
      else location.assign(url);
    } catch (error) {
      tab?.close();
      throw error;
    }
  },
  async clearNotices({ id }, context) {
    await context.api("POST", "/api/notices/clear", { up_to: Number(id) });
  },
  async closeGuide(_data, context) {
    await context.api("POST", "/api/guide/close");
  },
  async reload() {}, // the error panel's button: every action ends by loading again
  async stop(_data, context) {
    warnLong(await context.api("POST", "/api/stop"), context);
  },
};

function context() {
  return {
    state,
    api,
    upload,
    refresh,
    go,
    toast,
    run: runAction,
    patch(id, html) {
      const el = screenEl.querySelector("#" + CSS.escape(id));
      if (el) el.innerHTML = html;
    },
    busy: () => busy,
    confirm: window.confirm.bind(window),
    openAddStudy: async (path) => {
      await addstudy.open(context(), path);
      renderDialog();
    },
  };
}

async function api(method, path, body) {
  const options = { method, headers: {} };
  if (method === "POST") {
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body ?? {});
  }
  const response = await fetch(path, options);
  let json = {};
  try {
    json = await response.json();
  } catch {
    json = {};
  }
  if (response.status === 401) location.reload(); // the cookie is gone: the server's own page says what to do
  if (!response.ok) {
    throw new Error(json.error ?? `request failed (${response.status})`);
  }
  return json;
}

/** Give pm its own copy of a file: a browser never says where one is. once: it is only read now, not kept. */
async function upload(file, once = false, same = "") {
  const query = `name=${encodeURIComponent(file.name)}${once ? "&for=import" : ""}${same ? `&same=${same}` : ""}`;
  const response = await fetch(`/api/upload?${query}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: file });
  const json = await response.json().catch(() => ({}));
  if (response.status === 409 && !same) {
    const replace = window.confirm(`pm has another ${file.name}. Is this a new version of it?\n\nOK replaces the old one. Cancel keeps both.`);
    return upload(file, once, replace ? "replace" : "both");
  }
  if (!response.ok) throw new Error(json.error ?? `upload failed (${response.status})`);
  return json;
}

function currentElapsed() {
  if (!state?.running) return 0;
  const base = Number(state.running.elapsed_s ?? 0);
  return base + Math.max(0, Math.floor((performance.now() - arrivedAt) / 1000));
}

function updateElapsed() {
  const text = fmtClock(currentElapsed());
  for (const el of document.querySelectorAll("[data-elapsed]")) {
    el.textContent = text;
  }
  const name = titleEl.textContent;
  const minutes = Math.floor(currentElapsed() / 60);
  document.title = state?.running ? `▶ ${fmtMin(minutes)} · ${runningTitle()}` : `${name} · pm`;
}

function runningTitle() {
  const task = (state.tasks ?? []).find((item) => item.id === state.running.task_id);
  return task ? task.title : `#${state.running.task_id}`;
}

function renderHeader() {
  if (!state) return;
  if (state.running) {
    const title = runningTitle();
    chipEl.innerHTML =
      `<span class="chip-title" title="${esc(title)}">${esc(title)}</span>` +
      `<b class="clock" data-elapsed>${fmtClock(currentElapsed())}</b>` +
      `<button type="button" class="btn btn-small" data-act="stop">Stop</button>`;
    chipEl.hidden = false;
  } else {
    chipEl.innerHTML = "";
    chipEl.hidden = true;
  }
  crunchEl.textContent = `${pct(state.crunch ?? 0)} risk`;
  crunchEl.setAttribute("aria-label", `the chance that any deadline slips: ${pct(state.crunch ?? 0)}`);
  crunchEl.hidden = !(state.tasks ?? []).some((task) => task.due);
  reviewsEl.textContent = `${state.reviews_due ?? 0} due`;
  reviewsEl.hidden = !state.reviews_due;
}

/** The optional parts show up once they are turned on or used; what only the computer can do stays off the phone. */
function renderParts() {
  const on = new Set(state?.extras ?? []);
  document.querySelector("#demo").hidden = state?.demo !== true;
  for (const el of document.querySelectorAll("[data-extra], [data-pc]")) {
    el.hidden = (el.dataset.extra !== undefined && !on.has(el.dataset.extra)) || (el.dataset.pc !== undefined && state?.phone === true);
  }
}

function renderNav() {
  for (const link of navEl.querySelectorAll("[data-route]")) {
    if (link.dataset.route === route) {
      link.setAttribute("aria-current", "page");
    } else {
      link.removeAttribute("aria-current");
    }
  }
  const inside = moreEl.querySelector('[aria-current="page"]');
  moreEl.querySelector("summary").textContent = inside ? inside.textContent : "More";
  moreEl.classList.toggle("current", !!inside);
  moreEl.open = false;
  titleEl.textContent = navEl.querySelector(`[data-route="${route}"]`)?.textContent ?? (route === "spot" ? "Spot the error" : route);
}

const draftForms = () => [...screenEl.querySelectorAll("form[data-draft]")];
const formKey = (form) => JSON.stringify({ ...form.dataset });
const isChoice = (field) => field.type === "radio" || field.type === "checkbox";
const draftFields = (form) => [...form.elements].filter((field) =>
  field.name && !field.disabled && ["INPUT", "TEXTAREA", "SELECT"].includes(field.tagName)
  && !["password", "file"].includes(field.type) && !field.multiple);

let drawn = ""; // the route whose forms are on the page
let sentForm = ""; // the form whose sending caused this redraw: it starts empty again

/** Remember what is typed but not sent. */
function keepDrafts() {
  if (drawn !== route) return;
  const kept = {};
  for (const form of draftForms()) {
    const key = formKey(form);
    if (key === sentForm) continue;
    const typed = draftFields(form)
      .map((field, index) => ({ index, name: field.name, value: isChoice(field) ? field.checked : field.value, field }))
      .filter(({ field, value }) => {
        if (isChoice(field)) return value !== field.defaultChecked;
        if (field.tagName === "SELECT") return ![...field.options].some((o) => o.defaultSelected && o.value === value) && field.selectedIndex > 0;
        return value !== field.defaultValue;
      })
      .map(({ index, name, value }) => ({ index, name, value }));
    if (typed.length) kept[key] = typed;
  }
  drafts[route] = kept;
  sentForm = "";
}

function restoreDrafts() {
  dirty = false;
  const kept = drafts[route] ?? {};
  for (const form of draftForms()) {
    const fields = draftFields(form);
    for (const { index, name, value } of kept[formKey(form)] ?? []) {
      const field = fields[index];
      if (field?.name !== name) continue;
      if (isChoice(field)) field.checked = value;
      else field.value = value;
      const fold = field.closest("details");
      if (fold) fold.open = true;
      dirty = true;
    }
  }
}

/** How to find the focused control again after the screen is redrawn. */
function focusMark() {
  const el = document.activeElement;
  if (!el || !screenEl.contains(el)) return null;
  const owner = el.closest("form[data-act], [data-act]");
  return { id: el.id, name: el.name ?? "", tag: el.tagName, owner: owner ? JSON.stringify({ ...owner.dataset }) : "",
    top: el.getBoundingClientRect().top };
}

function restoreFocus(mark, wasOpen) {
  const wanted = screenEl.querySelector("[data-focus]");
  if (wanted && !wasOpen) return wanted.focus(); // a panel that just opened
  if (!mark) return;
  const same = [...screenEl.querySelectorAll("button, input, select, textarea, a, summary, [tabindex]")].find((el) => {
    if (mark.id) return el.id === mark.id;
    if (el.tagName !== mark.tag || (el.name ?? "") !== mark.name) return false;
    const owner = el.closest("form[data-act], [data-act]");
    return (owner ? JSON.stringify({ ...owner.dataset }) : "") === mark.owner;
  });
  if (same && !same.disabled) same.focus({ preventScroll: true });
  else titleEl.focus({ preventScroll: true }); // what was focused is gone: stay on the screen, not at the page's top
}

function renderScreen() {
  const screen = screens[route] ?? screens.today;
  keepDrafts();
  drawn = "";
  if (loadFailed) {
    screenEl.innerHTML =
      `<div class="card" role="alert"><p>Couldn't load this screen: ${esc(loadFailed)}</p>` +
      `<button type="button" class="btn" data-act="reload">Try again</button></div>`;
    return;
  }
  // a section the person opened or closed stays that way when fresh data redraws the screen
  const mark = focusMark();
  const wasOpen = !!screenEl.querySelector("[data-focus]");
  const folds = new Map([...screenEl.querySelectorAll("details[data-keep]")].map((el) => [el.dataset.keep, el.open]));
  screenEl.innerHTML = screen.html(state, extra);
  for (const el of screenEl.querySelectorAll("details[data-keep]")) {
    if (folds.has(el.dataset.keep)) el.open = folds.get(el.dataset.keep);
  }
  drawn = route;
  renderParts();
  restoreDrafts();
  updateElapsed();
  if (typeof screen.after === "function") screen.after(screenEl);
  restoreFocus(mark, wasOpen);
}

function maybeRender() {
  if (!state) return;
  const nextKey = stateKey(state) + JSON.stringify(extra) + loadFailed;
  // a background refresh never redraws under a focused live control (search box, slider); an action resets renderedKey
  const holding = renderedKey !== "" && !!liveControl(document.activeElement);
  if (!shouldRender(renderedKey, nextKey, dirty || holding)) return;
  renderScreen();
  renderedKey = nextKey;
}

function renderDialog() {
  // keep focus and the section list's scroll across a re-render (a checkbox click re-renders)
  const focusId = addstudyEl.contains(document.activeElement) ? document.activeElement.id : "";
  const scroll = addstudyEl.querySelector(".sections")?.scrollTop ?? 0;
  addstudyEl.innerHTML = addstudy.html(addstudy.current());
  const list = addstudyEl.querySelector(".sections");
  if (list) list.scrollTop = scroll;
  if (focusId) document.getElementById(focusId)?.focus();
  if (addstudy.current().open && !addstudyEl.open) {
    addstudyEl.showModal();
  } else if (!addstudy.current().open && addstudyEl.open) {
    addstudyEl.close();
  }
}

async function loadExtra() {
  const screen = screens[route] ?? screens.today;
  if (typeof screen.load !== "function") {
    extra = {};
    loadFailed = "";
    return;
  }
  const mine = route;
  try {
    const loaded = (await screen.load(context())) ?? {};
    if (mine !== route) return; // an answer for a screen that is no longer shown
    extra = loaded;
    loadFailed = "";
  } catch (error) {
    if (mine !== route) return;
    loadFailed = error instanceof Error ? error.message : String(error);
  }
}

async function enterScreen() {
  const screen = screens[route] ?? screens.today;
  if (typeof screen.enter !== "function") return;
  try {
    await screen.enter(context());
  } catch (error) {
    toast(error instanceof Error ? error.message : String(error));
  }
}

async function refresh(draw = true) {
  try {
    state = await api("GET", "/api/state");
    arrivedAt = performance.now();
    bannerEl.hidden = true;
    renderHeader();
    renderParts();
    if (draw) maybeRender();
  } catch {
    bannerEl.textContent = "pm ui is not answering";
    bannerEl.hidden = false;
  }
}

/** Fetch what the screen shows. Together, unless the screen has to see the new state before it asks for its own data. */
async function reload() {
  if (typeof (screens[route] ?? screens.today).enter === "function") {
    await loadExtra();
    await refresh();
  } else {
    await Promise.all([loadExtra(), refresh(false)]);
    maybeRender();
  }
}

// undo: { label, act, ...data }, a button that runs a shared action
function toast(message, undo) {
  toastEl.textContent = String(message ?? "");
  if (undo) {
    const { label, act, ...data } = undo;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "btn btn-small";
    button.textContent = label;
    button.addEventListener("click", () => {
      toastEl.textContent = "";
      run(shared[act], data);
    });
    toastEl.append(button);
  }
  clearTimeout(toastTimer);
  const hide = () => {
    if (busy) toastTimer = setTimeout(hide, 500); // "testing…" stays until there is an answer
    else toastEl.textContent = "";
  };
  toastTimer = setTimeout(hide, undo ? 10000 : 5000);
}

function go(name) {
  if (!ROUTES.includes(name)) return;
  if (routeOf(location.hash) === name) {
    route = name;
    renderNav();
    return;
  }
  location.hash = `#/${name}`;
}

function actionFor(name) {
  return screens[route]?.actions?.[name] ?? shared[name];
}

function runAction(name, data) {
  const action = actionFor(name);
  if (action) return run(action, data);
}

async function run(action, data, sent) {
  if (busy) {
    // a quick double click is dropped quietly; a click during a slow call gets told
    if (Date.now() - busySince > 1000) toast("still working on the last action, try again in a moment");
    return;
  }
  busy = true;
  busySince = Date.now();
  // the action's reload already uses what is typed (screens' input hooks), so a pending live call is stale
  for (const timer of liveTimers.values()) clearTimeout(timer);
  liveTimers.clear();
  try {
    await action(data, context());
    if (sent) sentForm = sent;
    dirty = false;
    renderedKey = "";
    await reload();
  } catch (error) {
    toast(error instanceof Error ? error.message : String(error));
  } finally {
    busy = false;
  }
}

function focusField(name) {
  let attempts = 0;
  const seek = () => {
    const field = screenEl.querySelector(`[name="${name}"]`);
    if (field) {
      field.focus();
      return;
    }
    if (attempts++ < 60) requestAnimationFrame(seek);
  };
  requestAnimationFrame(seek);
}

screenEl.addEventListener("click", (event) => {
  const trigger = event.target.closest("[data-act]:not(form):not(input):not(select):not(textarea)");
  if (!trigger || !screenEl.contains(trigger)) return;
  const action = actionFor(trigger.dataset.act);
  if (!action) return;
  event.preventDefault();
  run(action, { ...trigger.dataset });
});

screenEl.addEventListener("submit", (event) => {
  const form = event.target.closest("form[data-act]");
  if (!form) return;
  event.preventDefault();
  const action = actionFor(form.dataset.act);
  if (!action) return;
  const formData = new FormData(form, event.submitter);
  const data = { ...form.dataset, ...Object.fromEntries(formData) };
  for (const select of form.querySelectorAll("select[multiple]")) {
    data[select.name] = formData.getAll(select.name);
  }
  run(action, data, formKey(form));
});

/** A file chosen in a [data-pick] box, or dropped on it, is dealt with at once: there is nothing to submit. */
function picked(event) {
  const box = event.target.closest?.("input[type=file][data-pick]");
  if (!box) return null;
  const file = box.files?.[0];
  return file ? { name: box.dataset.pick, data: { ...box.dataset, file } } : null;
}

screenEl.addEventListener("change", (event) => {
  const pick = picked(event);
  if (pick) runAction(pick.name, pick.data);
});

addstudyEl.addEventListener("change", (event) => {
  const pick = picked(event);
  if (pick) runDialog(addstudy.actions[pick.name], pick.data);
});

for (const name of ["dragover", "drop"]) {
  window.addEventListener(name, (event) => {
    if (!event.target.closest?.("input")) event.preventDefault(); // a file dropped beside the box would replace the page
  });
}

async function runDialog(action, data) {
  if (busy) return;
  busy = true;
  try {
    await action(data, context());
    renderDialog();
    if (action === addstudy.actions.add && !addstudy.current().open) {
      await loadExtra();
      await refresh();
    }
  } catch (error) {
    toast(error instanceof Error ? error.message : String(error));
  } finally {
    busy = false;
  }
}

addstudyEl.addEventListener("click", (event) => {
  const trigger = event.target.closest("[data-act]:not(form)");
  if (!trigger || !addstudyEl.contains(trigger)) return;
  const action = addstudy.actions[trigger.dataset.act];
  if (!action) return;
  event.preventDefault();
  runDialog(action, { ...trigger.dataset });
});

addstudyEl.addEventListener("submit", (event) => {
  const form = event.target.closest("form[data-act]");
  if (!form || !addstudyEl.contains(form)) return;
  event.preventDefault();
  const action = addstudy.actions[form.dataset.act];
  if (!action) return;
  const formData = new FormData(form);
  runDialog(action, { ...form.dataset, ...Object.fromEntries(formData) });
});

addstudyEl.addEventListener("input", (event) => {
  if (addstudy.input(event)) renderDialog();
});

addstudyEl.addEventListener("change", (event) => {
  if (addstudy.input(event)) renderDialog();
});

addstudyEl.addEventListener("close", () => {
  addstudy.actions.close({}, context());
  renderDialog();
});

function formClean() {
  const texts = screenEl.querySelectorAll(
    'input:not([type]):not([data-act]), input[type="text"]:not([data-act]), input[type="search"]:not([data-act]), input[type="number"]:not([data-act]), input[type="date"]:not([data-act]), input[type="password"]:not([data-act]), input[type="range"]:not([data-act]), textarea:not([data-act])',
  );
  const choices = screenEl.querySelectorAll(
    'input[type="radio"]:not([data-act]), input[type="checkbox"]:not([data-act])',
  );
  const selects = screenEl.querySelectorAll("select:not([data-act])");
  return (
    [...texts].every((field) => field.value === field.defaultValue) &&
    [...choices].every((field) => field.checked === field.defaultChecked) &&
    [...selects].every((select) =>
      [...select.options].every((option) => option.selected === option.defaultSelected),
    )
  );
}

function trackDirty() {
  dirty = true;
  if (formClean()) {
    dirty = false;
    maybeRender();
  }
}

function liveControl(target) {
  if (!(target instanceof HTMLElement)) return null;
  if (!["INPUT", "SELECT", "TEXTAREA"].includes(target.tagName)) return null;
  if (!target.dataset.act || !screenEl.contains(target)) return null;
  return target;
}

const liveTimers = new Map();

function liveAction(el) {
  const action = screens[route]?.actions?.[el.dataset.act];
  if (!action) return;
  try {
    Promise.resolve(
      action({ ...el.dataset, name: el.name, value: el.value }, context()),
    ).catch((error) => toast(error instanceof Error ? error.message : String(error)));
  } catch (error) {
    toast(error instanceof Error ? error.message : String(error));
  }
}

function debounceLive(el) {
  clearTimeout(liveTimers.get(el.dataset.act));
  liveTimers.set(
    el.dataset.act,
    setTimeout(() => {
      liveTimers.delete(el.dataset.act);
      liveAction(el);
    }, 250),
  );
}

screenEl.addEventListener("input", (event) => {
  const screen = screens[route] ?? screens.today;
  if (typeof screen.input === "function") screen.input(event, context());
  const live = liveControl(event.target);
  if (live) debounceLive(live);
  else trackDirty();
});
screenEl.addEventListener("change", (event) => {
  const live = liveControl(event.target);
  if (live) {
    if (live.tagName === "SELECT") debounceLive(live);
  } else {
    trackDirty();
  }
});

headerEl.addEventListener("click", (event) => {
  const trigger = event.target.closest("[data-act]:not(form)");
  if (!trigger || !headerEl.contains(trigger)) return;
  const action = shared[trigger.dataset.act];
  if (!action) return;
  event.preventDefault();
  run(action, { ...trigger.dataset });
});

document.addEventListener("click", (event) => {
  // the menu closes on a click outside it, and on the screen already shown (no hashchange comes for that one)
  if (moreEl.open && (!moreEl.contains(event.target) || event.target.closest("a"))) moreEl.open = false;
});

document.addEventListener("keydown", (event) => {
  if (event.ctrlKey || event.metaKey || event.altKey) return;
  if (!document.querySelector("dialog[open]")) {
    const screen = screens[route] ?? screens.today;
    if (typeof screen.keys === "function") {
      let handled = false;
      try {
        handled = screen.keys(event, context());
      } catch (error) {
        toast(error instanceof Error ? error.message : String(error));
      }
      if (handled) {
        event.preventDefault();
        renderedKey = "";
        renderScreen();
        return;
      }
    }
  }
  if (event.key === "Escape") {
    if (moreEl.open) {
      moreEl.open = false;
      moreEl.querySelector("summary").focus();
    }
    if (helpEl.open) helpEl.close();
    return;
  }
  const target = event.target;
  if (
    target instanceof HTMLElement &&
    (target.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName))
  ) return;
  if (document.querySelector("dialog[open]")) return;
  if (ROUTE_KEYS[event.key]) {
    go(ROUTE_KEYS[event.key]);
  } else if (event.key === "n") {
    go("tasks");
    focusField("title");
  } else if (event.key === "s") {
    if (state?.running) {
      go("today");
      focusField("note");
    } else {
      const item = state?.today?.plan?.[0];
      const action = screens.today.actions?.start;
      if (item && action) run(action, { id: String(item.task_id) });
    }
  } else if (event.key === "/") {
    if (ROUTES.includes("files")) {
      event.preventDefault();
      go("files");
      focusField("q");
    }
  } else if (event.key === "?") {
    helpEl.showModal();
  }
});

async function showScreen() {
  const mine = route;
  // a screen that opens something first looks at the state; the others load at the same time
  if (typeof (screens[route] ?? screens.today).enter === "function") {
    await refresh(false);
    await enterScreen();
    await loadExtra();
  } else {
    await Promise.all([refresh(false), loadExtra()]);
  }
  if (mine !== route) return; // left again meanwhile
  renderedKey = "";
  maybeRender();
}

window.addEventListener("hashchange", async () => {
  for (const timer of liveTimers.values()) clearTimeout(timer);
  liveTimers.clear();
  keepDrafts();
  drawn = "";
  route = routeOf(location.hash);
  dirty = false;
  extra = {};
  screenEl.replaceChildren(); // nothing of the last screen can be clicked, or carry its focus, into this one
  renderNav();
  await showScreen();
  if (document.activeElement === document.body || navEl.contains(document.activeElement)) titleEl.focus({ preventScroll: true });
});


document.addEventListener("visibilitychange", () => {
  if (!document.hidden) reload();
});

setInterval(reload, 60000);
setInterval(updateElapsed, 1000);

screenEl.innerHTML = '<p class="muted">loading…</p>';
renderNav();
showScreen();
