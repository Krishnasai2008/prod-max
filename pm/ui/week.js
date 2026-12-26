import { esc, fmtMin, pct, relDay } from "./lib.js";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
let back = null; // null: the server picks this week or the last one

export async function load(ctx) {
  const week = await ctx.api("GET", `/api/week${back === null ? "" : `?back=${back}`}`);
  return { week };
}

const list = (rows) => `<ul class="week-list">${rows.map((row) => `<li>${row}</li>`).join("")}</ul>`;
const names = { 0: "This week", 1: "Last week" };

function bars(days) {
  const most = Math.max(60, ...days.map((day) => day.min));
  return (
    `<ol class="week-days">` +
    days
      .map((day, index) => {
        const height = Math.round((100 * day.min) / most);
        return (
          `<li><span class="week-bar" aria-hidden="true"><i style="height:${height}%"></i></span>` +
          `<b>${DAYS[index]}</b><small>${day.off && !day.min ? "off" : esc(fmtMin(day.min))}</small></li>`
        );
      })
      .join("") +
    `</ol>`
  );
}

function behind(week) {
  const title = names[week.back] ?? `${week.back} weeks ago`;
  const done = week.finished ?? [];
  let out =
    `<section class="card"><div class="spread"><h2>${title}</h2><span class="muted">${esc(week.from)} to ${esc(week.to)}</span></div>` +
    `<p><b>${esc(fmtMin(week.worked_min))}</b> worked of ${esc(fmtMin(week.planned_min))} planned` +
    (week.reviews ? `, ${week.reviews} reviews, ${esc(pct(week.recalled / week.reviews))} recalled` : "") +
    `</p>${bars(week.days ?? [])}` +
    `<h3>Finished</h3>` +
    (done.length
      ? list(done.map((task) => `${esc(task.title)} <span class="muted">${esc(fmtMin(task.logged_min))} for a guess of ${esc(fmtMin(task.est_min))}${task.late ? ", late" : ""}</span>`))
      : `<p class="muted">nothing finished</p>`);
  if (week.over?.length) {
    out += `<h3>Took longer than you thought</h3>` + list(week.over.map((task) => `${esc(task.title)} <span class="muted">×${Number(task.ratio).toFixed(1)}</span>`));
  }
  if (week.slipped?.length) {
    out += `<h3>Slipped</h3>` + list(week.slipped.map((task) =>
      `${esc(task.title)} <span class="muted">due ${esc(task.due)}, ${task.done ? `done ${esc(task.done)}` : "still open"}</span>`));
  }
  return (
    out +
    `<div class="row"><button type="button" class="btn btn-small" data-act="move" data-back="${week.back + 1}">Earlier</button>` +
    (week.back > 0 ? `<button type="button" class="btn btn-small" data-act="move" data-back="${week.back - 1}">Later</button>` : "") +
    `</div></section>`
  );
}

function ahead(week, today) {
  const next = week.ahead ?? {};
  const due = next.due ?? [];
  const short = next.need_min - next.room_min;
  return (
    `<section class="card"><h2>From today to ${esc(next.to)}</h2>` +
    (due.length
      ? `<p>${esc(fmtMin(next.need_min))} of work is due, and you have ${esc(fmtMin(next.room_min))}. ` +
        (short > 0
          ? `<b>That is ${esc(fmtMin(short))} too much:</b> move or drop something, or begin with the first one today.</p>`
          : `It fits, with ${esc(fmtMin(-short))} to spare.</p>`) +
        list(due.map((task) =>
          `${esc(task.title)}${task.behind ? ' <span class="tag">BEHIND</span>' : ""} <span class="muted">due ${esc(relDay(task.due, today))}, ` +
          `late ${esc(pct(task.p_late))}, start by ${esc(task.start_by)}</span>`))
      : `<p class="muted">nothing is due. <a href="#/tasks">Add what is coming up</a></p>`) +
    (next.off?.length
      ? `<p class="muted">days off: ${next.off.map((day) => esc(day.from + (day.to !== day.from ? ` to ${day.to}` : "") + (day.note ? ` (${day.note})` : ""))).join(", ")}</p>`
      : "") +
    `<p><a href="#/risk">See the risk of each deadline</a></p></section>`
  );
}

export function html(state, extra = {}) {
  if (!extra.week) return '<p class="muted">loading…</p>';
  return behind(extra.week) + ahead(extra.week, String(state?.now ?? "").slice(0, 10));
}

export const actions = {
  move(data) {
    back = Number(data.back);
  },
};
