import { esc, fmtMin, pct, relDay } from "./lib.js";

let editing = null; // the open task whose panel is showing
let timing = null; // the finished task whose time is showing
let view = { q: "", course: "", sort: "due" };

const SORTS = { due: "due date", risk: "risk", est: "longest", new: "newest" };
const FILTER_FROM = 6; // fewer tasks fit on a screen: no controls needed

export async function load(ctx) {
  const wanted = [ctx.api("GET", "/api/finished")];
  const id = editing ?? timing;
  if (id !== null) wanted.push(ctx.api("GET", `/api/tasks/${id}/time`).catch(() => null)); // finished or dropped meanwhile
  const [json, time] = await Promise.all(wanted);
  return { finished: json.tasks, time: time ?? null };
}

/** Show where a finished task's time can be corrected. */
export function showTime(id) {
  editing = null;
  timing = String(id);
}

function datalists(state) {
  const options = (values) =>
    (values ?? []).map((value) => `<option value="${esc(value)}"></option>`).join("");
  return (
    `<datalist id="courses">${options(state?.courses)}</datalist>` +
    `<datalist id="kinds">${options(state?.kinds)}</datalist>`
  );
}

function energyFields(current) {
  return (
    `<div class="field row">` +
    `<label class="row"><input type="radio" name="energy" value="deep"${current === "deep" ? " checked" : ""}> deep</label>` +
    `<label class="row"><input type="radio" name="energy" value="shallow"${current === "shallow" ? " checked" : ""}> shallow</label>` +
    `</div>`
  );
}

const REPEATS = { "": "no", daily: "every day", weekdays: "every weekday", weekly: "every week", fortnightly: "every two weeks", monthly: "every month" };

function repeatField(id, current) {
  const options = Object.entries(REPEATS)
    .map(([value, label]) => `<option value="${value}"${value === (current ?? "") ? " selected" : ""}>${label}</option>`)
    .join("");
  return `<div class="field"><label for="${id}">repeats (from its due date)</label><select id="${id}" name="repeat">${options}</select></div>`;
}

function addForm() {
  return `
    <form data-act="add" data-draft class="card">
      <h2>Add a task</h2>
      <div class="field">
        <label for="add-title">title</label>
        <input id="add-title" name="title" required maxlength="200">
      </div>
      <div class="field">
        <label for="add-est">estimate</label>
        <input id="add-est" name="est" required placeholder="90m, 2h, 1h30m">
      </div>
      <div class="field">
        <label for="add-due">due</label>
        <input id="add-due" name="due" type="date">
      </div>
      <details data-keep="add-more">
      <summary>course, repeat, first step…</summary>
      <div class="field">
        <label for="add-course">course</label>
        <input id="add-course" name="course" list="courses" autocomplete="off">
      </div>
      <div class="field">
        <label for="add-kind">kind</label>
        <input id="add-kind" name="kind" list="kinds" autocomplete="off">
      </div>
      ${repeatField("add-repeat")}
      ${energyFields("deep")}
      <div class="field">
        <label for="add-first">first step</label>
        <input id="add-first" name="first" placeholder="a tiny first step">
      </div>
      </details>
      <button class="btn btn-primary" type="submit">Add</button>
    </form>`;
}

function taskRow(task, todayIso) {
  const id = esc(task.id);
  const running = task.running === true;
  const title = esc(task.title);
  const start = running
    ? `<button type="button" class="btn btn-small" data-act="start" data-id="${id}" disabled>running</button>`
    : `<button type="button" class="btn btn-small" data-act="start" data-id="${id}" aria-label="Start ${title}">Start</button>`;
  const tags = [task.course, task.kind === "task" ? "" : task.kind, task.repeat ? `↻ ${REPEATS[task.repeat]}` : ""].filter(Boolean).map((tag) => ` <span class="tag">${esc(tag)}</span>`).join("");
  const links = (task.links ?? []).map((link) => linkChip(task, link)).join("");
  const rel = task.due ? relDay(task.due, todayIso) : "";
  const due = task.due
    ? `${esc(task.due)}${rel ? ` <span class="muted">(${esc(rel)})</span>` : ""}`
    : "—";
  const late =
    task.p_late === null || task.p_late === undefined ? "—" : `late ${pct(task.p_late)}`;
  const startBy = task.start_by
    ? `${esc(task.start_by)}${task.behind ? ' <span class="tag">BEHIND</span>' : ""}`
    : "—";
  return `
        <tr${running ? ' class="running"' : ""}>
          <td class="task-title"><span>${title}</span>${tags}${task.doubtful ? ' <span class="tag">check the time</span>' : ""}${links ? `<div class="row links">${links}</div>` : ""}</td>
          <td data-label="logged">${esc(fmtMin(task.logged_min))} / ${esc(fmtMin(task.est_min))}</td>
          <td data-label="due"${task.due ? "" : ' class="blank"'}>${due}</td>
          <td${late === "—" ? ' class="blank"' : ""}>${late}</td>
          <td data-label="start by"${task.start_by ? "" : ' class="blank"'}>${startBy}</td>
          <td class="task-buttons">
            <div class="row">
              ${start}
              <button type="button" class="btn btn-small" data-act="done" data-id="${id}" aria-label="Done: ${title}">Done</button>
              <button type="button" class="btn btn-small" data-act="edit" data-id="${id}" aria-expanded="false" aria-label="More for ${title}">More</button>
            </div>
          </td>
        </tr>`;
}

function linkChip(task, link) {
  const close = `<button type="button" class="link-x" data-act="dropLink" data-id="${esc(task.id)}" data-link="${esc(link.id)}" aria-label="remove link ${esc(link.short)}">×</button>`;
  const target = String(link.target ?? "");
  let body;
  if (link.kind === "url" && /^https?:\/\//i.test(target)) {
    body = `<a href="${esc(target)}" target="_blank" rel="noopener noreferrer">${esc(link.short)}</a>`;
  } else if (link.kind === "file" || link.kind === "folder") {
    body = `<button type="button" class="link-open" data-act="openLink" data-id="${esc(task.id)}" data-link="${esc(link.id)}">${esc(link.short)}</button>`;
  } else {
    body = `<s>${esc(link.short ?? target)}</s>`;
  }
  return `<span class="link-chip">${body}${close}</span>`;
}

const clock = (iso) => String(iso).slice(11, 16);

export function timeList(time) {
  if (!time) return "";
  const rows = (time.sessions ?? []).map((item) => {
    const id = esc(item.id);
    const when = `${esc(String(item.start).slice(0, 10))}${item.logged ? "" : ` ${esc(clock(item.start))}`}`;
    if (item.running) return `<li class="row"><span>${when}</span><span class="muted">running</span></li>`;
    return (
      `<li><form data-act="setTime" data-draft data-session="${id}" class="row">` +
      `<span>${when}</span>` +
      `<input name="duration" required value="${esc(fmtMin(item.minutes))}" aria-label="length on ${when}" autocomplete="off">` +
      `<button type="submit" class="btn btn-small">Save</button>` +
      `<button type="button" class="btn btn-small" data-act="dropTime" data-session="${id}" data-length="${esc(fmtMin(item.minutes))}">Remove</button>` +
      (item.doubtful ? `<span class="tag">very long: is that right? Save it to confirm</span>` : "") +
      `</form></li>`
    );
  });
  return rows.length ? `<ul class="sessions">${rows.join("")}</ul>` : '<p class="muted">no time yet</p>';
}

function editRow(task, time) {
  const id = esc(task.id);
  const locked = Number(task.logged_min) > 0;
  const est = `<input id="edit-est-${id}" name="est" value="${esc(fmtMin(task.est_min))}"${locked ? " disabled" : ""}>`;
  return `
        <tr class="editing">
          <td colspan="6">
            <form data-act="save" data-draft data-id="${id}">
              <h3>#${id} ${esc(task.title)}</h3>
              <div class="field">
                <label for="edit-title-${id}">title</label>
                <input id="edit-title-${id}" name="title" required maxlength="200" value="${esc(task.title)}" data-focus>
              </div>
              <div class="fields">
              <div class="field">
                <label for="edit-est-${id}">estimate</label>
                ${est}
                ${locked ? '<span class="muted">locked: time is logged</span>' : ""}
              </div>
              <div class="field">
                <label for="edit-due-${id}">due</label>
                <input id="edit-due-${id}" name="due" type="date" value="${esc(task.due)}">
              </div>
              <div class="field">
                <label for="edit-course-${id}">course</label>
                <input id="edit-course-${id}" name="course" list="courses" value="${esc(task.course)}" autocomplete="off">
              </div>
              <div class="field">
                <label for="edit-kind-${id}">kind</label>
                <input id="edit-kind-${id}" name="kind" list="kinds" value="${esc(task.kind)}" autocomplete="off">
              </div>
              ${repeatField(`edit-repeat-${id}`, task.repeat)}
              </div>
              ${energyFields(task.energy)}
              <div class="field">
                <label for="edit-first-${id}">first step</label>
                <input id="edit-first-${id}" name="first" value="${esc(task.first_step)}" placeholder="a tiny first step">
              </div>
              <div class="row">
                <button type="submit" class="btn btn-primary">Save</button>
                <button type="button" class="btn" data-act="cancel">Close</button>
              </div>
            </form>
            <h3>Time</h3>
            <form data-act="log" data-draft data-id="${id}" class="row">
              <label>log <input name="duration" required placeholder="30m" autocomplete="off"></label>
              <button type="submit" class="btn btn-small">Log</button>
            </form>
            ${timeList(time)}
            <h3>Files and links</h3>
            <div class="row">${(task.links ?? []).map((link) => linkChip(task, link)).join("")}</div>
            <form data-act="addLink" data-draft data-id="${id}" class="row">
              <input name="target" required placeholder="a file path or https://…" autocomplete="off" aria-label="link a file or address">
              <button type="submit" class="btn btn-small">Add link</button>
            </form>
            <p><button type="button" class="btn btn-small" data-act="drop" data-id="${id}">Drop this task</button></p>
          </td>
        </tr>`;
}

function shown(tasks) {
  const words = view.q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const found = tasks.filter((task) => {
    if (view.course && (task.course ?? "") !== view.course) return false;
    const text = [task.title, task.course, task.kind, task.first_step].join(" ").toLowerCase();
    return words.every((word) => text.includes(word));
  });
  const due = (a, b) => String(a.due ?? "9999").localeCompare(String(b.due ?? "9999")) || a.id - b.id;
  const orders = {
    due,
    risk: (a, b) => (b.p_late ?? -1) - (a.p_late ?? -1) || due(a, b),
    est: (a, b) => b.est_min - a.est_min || due(a, b),
    new: (a, b) => b.id - a.id,
  };
  return found.sort(orders[view.sort] ?? due);
}

function listHtml(state, time) {
  const tasks = state?.tasks ?? [];
  if (!tasks.length) return '<p class="muted">no open tasks</p>';
  const todayIso = String(state?.now ?? "").slice(0, 10);
  const found = shown(tasks);
  // an open panel stays, whatever is typed in the search box
  const panel = tasks.find((task) => String(task.id) === editing);
  if (panel && !found.includes(panel)) found.unshift(panel);
  if (!found.length) return '<p class="muted">no task matches</p>';
  const rows = found
    .map((task) => (String(task.id) === editing ? editRow(task, time) : taskRow(task, todayIso)))
    .join("");
  return (
    `<table class="tasks"><thead><tr><th>task</th><th>logged / estimate</th><th>due</th><th>late</th><th>start by</th>` +
    `<th><span class="sr">actions</span></th></tr></thead><tbody>${rows}</tbody></table>`
  );
}

function controls(state) {
  if ((state?.tasks ?? []).length < FILTER_FROM) {
    view = { q: "", course: "", sort: "due" };
    return "";
  }
  const option = (value, label, now) => `<option value="${esc(value)}"${value === now ? " selected" : ""}>${esc(label)}</option>`;
  const courses = [...new Set(state.tasks.map((task) => task.course).filter(Boolean))].sort();
  if (!courses.includes(view.course)) view.course = "";
  return (
    `<div class="row finder">` +
    `<input type="search" name="q" data-act="find" aria-label="search tasks" placeholder="search tasks" value="${esc(view.q)}">` +
    (courses.length
      ? `<select name="course" data-act="find" aria-label="course">${option("", "all courses", view.course)}${courses.map((c) => option(c, c, view.course)).join("")}</select>`
      : "") +
    `<select name="sort" data-act="find" aria-label="order">${Object.entries(SORTS).map(([value, label]) => option(value, `by ${label}`, view.sort)).join("")}</select>` +
    `</div>`
  );
}

function openTasks(state, time) {
  return (
    `<section class="card"><h2>Open tasks</h2>${controls(state)}` +
    `<div id="open-list">${listHtml(state, time)}</div></section>`
  );
}

function finishedSection(finished, time) {
  const items = finished
    .map((task) => {
      const id = String(task.id);
      const open = id === timing;
      const ratio =
        task.ratio === null || task.ratio === undefined
          ? "—"
          : `×${Number(task.ratio).toFixed(2)}`;
      const late =
        task.late === null || task.late === undefined
          ? ""
          : task.late
            ? '<span class="tag">late</span>'
            : '<span class="tag">on time</span>';
      return (
        `<li><div class="spread finished"><span>${esc(task.title)}${task.doubtful ? ' <span class="tag">check the time</span>' : ""}</span>` +
        `<span class="muted">${esc(fmtMin(task.logged_min))} / ${esc(fmtMin(task.est_min))}</span><span>${esc(ratio)}</span>${late}` +
        (Number(task.logged_min) > 0
          ? `<button type="button" class="btn btn-small" data-act="${open ? "closeTime" : "openTime"}" data-id="${esc(id)}" aria-expanded="${open}">${open ? "Close" : "Time"}</button>`
          : "") +
        `</div>${open ? timeList(time) : ""}</li>`
      );
    })
    .join("");
  const body = finished.length
    ? `<ul>${items}</ul>`
    : '<p class="muted">nothing finished yet</p>';
  return `<section class="card"><h2>Recently finished</h2>${body}</section>`;
}

let latest = {}; // what the live search redraws from

/** A task finished without the timer: ask, since that is what pm learns from. */
export function tookCard(state) {
  const task = state.untimed;
  if (!task) return "";
  const quick = [1, 1.5, 2]
    .map((times) => fmtMin(Math.round(task.est_min * times)))
    .map((text) => `<button type="button" class="btn btn-small" data-act="took" data-id="${esc(task.id)}" data-took="${esc(text)}">${esc(text)}</button>`)
    .join("");
  return (
    `<section class="card"><h2>Roughly how long did it take?</h2><p>${esc(task.title)}: no time was logged, and you guessed ${esc(fmtMin(task.est_min))}. ` +
    `<span class="muted">This is what pm learns from.</span></p>` +
    `<form class="row" data-act="took" data-id="${esc(task.id)}" data-draft>${quick}` +
    `<label for="took-other">or</label><input id="took-other" name="took" class="short" placeholder="45m" autocomplete="off" required>` +
    `<button type="submit" class="btn btn-small">Save</button>` +
    `<button type="button" class="btn btn-small" data-act="took" data-id="${esc(task.id)}" data-took="">I don't know</button></form></section>`
  );
}

/** Used by Today and Tasks. */
export async function took({ id, took: length }, ctx) {
  await ctx.api("POST", `/api/tasks/${id}/took`, length ? { took: String(length).trim() } : {});
  if (length) ctx.toast?.("thanks, noted");
}

export function html(state, extra = {}) {
  latest = { state, time: extra.time ?? null };
  return (
    datalists(state) +
    tookCard(state) +
    addForm() +
    openTasks(state, extra.time) +
    finishedSection(extra.finished ?? [], extra.time)
  );
}

// in step at once, so a refresh inside the search's pause keeps what is typed
export function input(event) {
  const field = event?.target;
  if (field?.dataset?.act === "find" && field.name in view) view[field.name] = field.value;
  return false;
}

/** The word after Done: how to undo it, or, when the timer ran suspiciously long, how to correct that. */
export function sayDone(answer, id, ctx) {
  if (answer?.long) {
    ctx.toast?.(`#${id} done, but its timer ran ${fmtMin(answer.minutes)}`, { label: "Correct it", act: "fixTime", id: String(id) });
  } else {
    ctx.toast?.(answer?.next ? `#${id} done; the next one is due ${answer.next}` : `#${id} done`, { label: "Undo", act: "reopen", id: String(id) });
  }
}

export const actions = {
  async add(data, ctx) {
    const body = {};
    for (const field of ["title", "est", "due", "course", "kind", "energy", "first", "repeat"]) {
      const value = data[field] ?? "";
      if (value !== "") body[field] = value;
    }
    await ctx.api("POST", "/api/tasks", body);
  },

  find(data, ctx) {
    if (data.name in view) view[data.name] = data.value;
    ctx.patch("open-list", listHtml(latest.state, latest.time));
  },

  edit(data) {
    if (data?.id === undefined) return;
    editing = String(data.id);
    timing = null;
  },

  openTime(data) {
    showTime(data.id);
  },

  closeTime() {
    timing = null;
  },

  async setTime(data, ctx) {
    await ctx.api("POST", `/api/sessions/${data.session}`, { duration: data.duration });
    ctx.toast?.("saved");
  },

  async dropTime(data, ctx) {
    if (!ctx.confirm(`Remove this ${data.length} session?`)) return;
    await ctx.api("POST", `/api/sessions/${data.session}/drop`);
  },

  cancel() {
    editing = null;
  },

  async save(data, ctx) {
    const id = String(data.id);
    const task = (ctx.state?.tasks ?? []).find((item) => String(item.id) === id);
    if (!task) throw new Error(`no task #${id}`);
    const stored = {
      title: task.title,
      est: fmtMin(task.est_min),
      due: task.due ?? "",
      course: task.course ?? "",
      kind: task.kind ?? "",
      energy: task.energy,
      first: task.first_step ?? "",
      repeat: task.repeat ?? "",
    };
    const body = {};
    for (const [field, old] of Object.entries(stored)) {
      if (!(field in data)) continue;
      const value = String(data[field] ?? "");
      if (value !== String(old ?? "")) body[field] = value;
    }
    if (Object.keys(body).length === 0) {
      editing = null;
      return;
    }
    await ctx.api("POST", `/api/tasks/${id}/edit`, body);
    editing = null;
  },

  async start(data, ctx) {
    await ctx.api("POST", `/api/tasks/${data.id}/start`);
  },

  async addLink(data, ctx) {
    await ctx.api("POST", `/api/tasks/${data.id}/links`, { target: data.target });
  },

  async dropLink(data, ctx) {
    await ctx.api("POST", `/api/tasks/${data.id}/links/${data.link}/drop`, undefined);
  },

  async openLink(data, ctx) {
    const answer = await ctx.api("POST", `/api/tasks/${data.id}/links/${data.link}/open`, undefined);
    if (answer?.skipped?.length) ctx.toast(answer.skipped[0]);
  },

  took,

  async log(data, ctx) {
    await ctx.api("POST", `/api/tasks/${data.id}/log`, { duration: data.duration });
    ctx.toast?.(`logged ${data.duration} on #${data.id}`);
  },

  async done(data, ctx) {
    sayDone(await ctx.api("POST", `/api/tasks/${data.id}/done`), data.id, ctx);
  },

  async drop(data, ctx) {
    const id = String(data.id);
    const task = (ctx.state?.tasks ?? []).find((item) => String(item.id) === id);
    const title = task ? task.title : "";
    if (!ctx.confirm(`Drop #${id} ${title}? Its logged time is kept.`)) return;
    await ctx.api("POST", `/api/tasks/${id}/drop`);
    editing = null;
    ctx.toast?.(`#${id} dropped`, { label: "Undo", act: "reopen", id });
  },
};
