import { esc } from "./lib.js";

const FIELDS = {
  hours_per_day: ["Hours you can work a day", "used by the plan and the risk simulation; 0.1–16"],
  peak: ["Peak hours", "when deep work goes first, like 09-12"],
  new_per_day: ["New study items a day", "how many never-reviewed items enter the queue each day"],
  nudge_hours: ["Nudge hours", "start nudges are only sent between these hours, like 08-22"],
  watch: ["Watched folders", "folders to index, separated by :"],
  watch_ignore: ["Ignored folders", "folders under the watched ones to skip, separated by :"],
  course_codes: ["Course codes", "name=CODE pairs separated by ; like os=CS F372"],
  notes_url: ["Notes site address", "https://…; where pm stats --push sends the summary"],
  versus_url: ["Scoreboard address", "https://…; the site that holds the versus scoreboard (yours or a friend's); empty turns it off"],
  agent_daily_calls: ["Model calls a day", "how many times the background jobs may call the language model each day; 0 turns them off"],
  lh_dir: ["LearnHarness data folder", "leave empty to use its usual place; pm only reads it"],
  llm_cmd: ["Language model command", "a command that reads a prompt on stdin and prints the reply; used for spot-the-error"],
  backup_dir: ["Another folder for the daily copies", "one that a cloud drive syncs keeps them safe if this computer breaks, like ~/Dropbox/pm"],
  notes_dir: ["Notes folder", "the docs folder of your notes site, like ~/my-notes/notes-site/docs; items from it link to the site"],
};

// title, what it is for, its settings, and the one that "Save and test" tries. Optional groups start closed while empty.
const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];

const EXTRAS = {
  exam: ["Exam", "a question bank, past papers and timed mock tests"],
  practice: ["Practice", "generated problems, checked by code"],
  bugs: ["Bugs", "the errors pm run logged: how often, and how long each took"],
  versus: ["Versus", "a daily study contest with friends"],
  learnharness: ["LearnHarness", "sessions of a separate tutor app"],
};

const GROUPS = [
  { title: "Your day", short: true, keys: ["hours_per_day", "peak", "nudge_hours", "new_per_day"], week: true },
  { title: "Folders and courses", keys: ["watch", "watch_ignore", "course_codes"] },
  {
    title: "Language model", optional: true, keys: ["llm_cmd", "agent_daily_calls"], test: "llm_cmd",
    about: "Writes spot-the-error cards and practice variants. Parts of your notes go to whatever this command talks to. pm setup, in a terminal, finds Claude Code, Ollama and llm for you.",
  },
  {
    title: "Notes site", optional: true, keys: ["notes_url", "notes_dir"], test: "notes_url", site: true,
    about: "Your own site with your notes, your stats and a planner box for your phone.",
  },
  {
    title: "Versus scoreboard", extra: "versus", optional: true, keys: ["versus_url"], test: "versus_url", site: true,
    about: "A daily study contest with friends. It sends numbers per day, never titles or files.",
  },
  { title: "LearnHarness", extra: "learnharness", optional: true, keys: ["lh_dir"], about: "A separate tutor app whose sessions pm can read as study evidence." },
];

let phoneLink = null; // shown until the screen is left: { url, svg }
let stored = {}; // what the form was drawn from, so Save sends only what changed

export async function load(ctx) {
  const settings = await ctx.api("GET", "/api/settings");
  stored = { ...settings.values };
  return { settings, phoneLink: phoneLink?.url };
}

export function enter() {
  phoneLink = null;
}

function field(key, value, separator) {
  const [label, hint] = Object.hasOwn(FIELDS, key) ? FIELDS[key] : [key, ""];
  const id = `setting-${key}`;
  const shown = key.startsWith("watch") ? hint.replace(/:$/, separator) : hint;
  return (
    `<div class="field">` +
    `<label for="${esc(id)}">${esc(label)}</label>` +
    `<input id="${esc(id)}" name="${esc(key)}" value="${esc(value)}"${shown ? ` aria-describedby="${esc(id)}-hint"` : ""}>` +
    (shown ? `<p class="muted hint" id="${esc(id)}-hint">${esc(shown)}</p>` : "") +
    `</div>`
  );
}

/** "sat 6, sun 0" -> { sat: "6", sun: "0" } */
function parseWeek(value) {
  return Object.fromEntries(String(value ?? "").split(",").map((part) => part.trim().split(/\s+/)).filter((part) => part.length === 2));
}

function weekFields(value) {
  const week = parseWeek(value);
  return (
    `<fieldset class="week"><legend>Hours on days that differ (empty: the usual)</legend><div class="row">` +
    DAYS.map((day) => `<label>${day}<input name="week-${day}" type="number" min="0" max="16" step="any" value="${esc(week[day] ?? "")}"></label>`).join("") +
    `</div></fieldset>`
  );
}

function daysOffCard(days) {
  const rows = days
    .map((day) => {
      const span = day.to === day.from ? day.from : `${day.from} to ${day.to}`;
      return (
        `<li class="spread"><span>${esc(span)}${day.hours ? `, ${esc(day.hours)}h` : ""}${day.note ? ` <span class="muted">${esc(day.note)}</span>` : ""}</span>` +
        `<button type="button" class="btn btn-small" data-act="backOn" data-from="${esc(day.from)}" data-to="${esc(day.to)}" aria-label="remove ${esc(span)}">Remove</button></li>`
      );
    })
    .join("");
  return (
    `<section class="card"><h2>Days off</h2>` +
    `<p class="muted">The plan and the risk leave these days out. Give hours for a day that is only cut short.</p>` +
    (rows ? `<ul>${rows}</ul>` : "") +
    `<form data-act="takeOff" data-draft><div class="fields">` +
    `<div class="field"><label for="off-from">first day</label><input id="off-from" name="from" type="date" required></div>` +
    `<div class="field"><label for="off-to">last day</label><input id="off-to" name="to" type="date"></div>` +
    `<div class="field"><label for="off-hours">hours you do have</label><input id="off-hours" name="hours" type="number" min="0" max="16" step="any" placeholder="0"></div>` +
    `<div class="field"><label for="off-note">what for</label><input id="off-note" name="note" maxlength="200"></div></div>` +
    `<button type="submit" class="btn">Take them off</button></form></section>`
  );
}

function phoneCard(on, link) {
  return (
    `<section class="card"><h2>On your phone</h2>` +
    `<p class="muted">Tasks, the timer and reviews on your phone, while it is on the same Wi-Fi as this computer. The connection isn't encrypted: ` +
    `use it on a network you trust, not in a café.</p>` +
    (link
      ? `<div class="qr">${link.svg}</div><p>Scan it with the phone's camera, or open <code>${esc(link.url)}</code></p>` +
        `<p class="muted">The code works once, for ten minutes; the phone stays connected. If the page doesn't open, allow pm (Python) in this computer's firewall.</p>`
      : "") +
    `<div class="row"><button type="button" class="btn" data-act="phoneOn">${on ? "Connect a phone" : "Turn it on"}</button>` +
    (on ? `<button type="button" class="btn" data-act="phoneOff">Turn it off</button>` : "") +
    `</div></section>`
  );
}

function backupsCard(data, values) {
  const days = data.backups?.days ?? [];
  return (
    `<section class="card"><h2>Backups</h2>` +
    `<p>${days.length ? `The last copy is from ${esc(days[0])}; the last 7 days are kept` : "No daily copy yet: the background service makes one a day (pm watch --install)"}` +
    ` <span class="muted">in ${esc(data.backups?.folder)}</span></p>` +
    `<form data-act="save">${field("backup_dir", values.backup_dir, ":")}<button type="submit" class="btn">Save</button></form>` +
    `<p class="muted">To go back to a day, in a terminal: pm backup --restore ${esc(days[0] ?? "2026-11-30")}</p></section>`
  );
}

function extrasCard(chosen, on) {
  const rows = Object.entries(EXTRAS)
    .map(([key, [label, about]]) => {
      const used = on.has(key) && !chosen.includes(key);
      return (
        `<label class="row check"><input type="checkbox" name="extra-${key}"${on.has(key) ? " checked" : ""}${used ? " disabled" : ""}>` +
        `<span><b>${label}</b>: ${about}${used ? ' <span class="muted">(in use)</span>' : ""}</span></label>`
      );
    })
    .join("");
  return (
    `<section class="card"><h2>More parts</h2><p class="muted">Off until you want them. Each one adds its own screen.</p>` +
    `<form data-act="saveExtras">${rows}<button type="submit" class="btn">Save</button></form></section>`
  );
}

function loginForm(group, data) {
  const key = group.test;
  if (!group.site || !data.values[key]) return "";
  const user = data.logins?.[key];
  return (
    `<form data-act="login" data-site="${esc(key)}">` +
    `<h3>Login</h3>` +
    `<p class="muted">${user ? `saved for ${esc(user)}; fill this in to change it` : "no login saved for this site yet"}</p>` +
    `<div class="field"><label for="login-user-${esc(key)}">User name</label>` +
    `<input id="login-user-${esc(key)}" name="user" required autocomplete="username"></div>` +
    `<div class="field"><label for="login-password-${esc(key)}">Password</label>` +
    `<input id="login-password-${esc(key)}" name="password" type="password" required autocomplete="current-password"></div>` +
    `<button type="submit" class="btn">Save login and test</button>` +
    `</form>`
  );
}

function card(group, data) {
  const { values } = data;
  const keys = group.keys.filter((key) => Object.hasOwn(values, key));
  if (!keys.length) return "";
  const inner =
    (group.about ? `<p class="muted">${esc(group.about)}</p>` : "") +
    `<form data-act="save">` +
    `<div${group.short ? ' class="fields"' : ""}>${keys.map((key) => field(key, values[key], data.separator ?? ":")).join("")}</div>` +
    (group.week && Object.hasOwn(values, "week_hours") ? weekFields(values.week_hours) : "") +
    `<div class="row"><button type="submit" class="btn btn-primary">Save</button>` +
    (group.test ? `<button type="submit" class="btn" name="test" value="${esc(group.test)}">Save and test</button>` : "") +
    `</div></form>` +
    loginForm(group, data);
  if (!group.optional) return `<section class="card"><h2>${esc(group.title)}</h2>${inner}</section>`;
  const on = keys.some((key) => values[key] && values[key] !== "0");
  return (
    `<details class="card" data-keep="${esc(group.title)}"${on ? " open" : ""}><summary><h2>${esc(group.title)}</h2>` +
    `<span class="tag">${on ? "on" : "optional"}</span></summary>${inner}</details>`
  );
}

export function html(state, extra) {
  const data = extra?.settings;
  if (!data) return '<p class="muted">loading…</p>';
  const values = data.values ?? {};
  const on = new Set(state?.extras ?? []);
  const groups = GROUPS.filter((group) => !group.extra || on.has(group.extra) || values[group.keys[0]]);
  const known = new Set([...GROUPS.flatMap((group) => group.keys), "week_hours", "backup_dir", "phone", "extras"]);
  const other = { title: "Other", keys: Object.keys(values).filter((key) => !known.has(key)) };
  return (
    `<div class="settings">` +
    card(groups[0], { ...data, values }) +
    (data.days_off ? daysOffCard(data.days_off) : "") +
    (Object.hasOwn(values, "phone") ? phoneCard(values.phone === "on", phoneLink) : "") +
    [...groups.slice(1), other].map((group) => card(group, { ...data, values })).join("") +
    (Object.hasOwn(values, "extras") ? extrasCard(values.extras.split(", "), on) : "") +
    (data.backups ? backupsCard(data, values) : "") +
    `<p class="muted">database: ${esc(data.db)}</p>` +
    `<p class="muted">${esc(data.files ?? 0)} files indexed</p>` +
    `<p><a href="https://github.com/Krishnasai2008/prod-max/blob/main/docs/faq.md" target="_blank" rel="noopener noreferrer">Common questions</a> · ` +
    `<a href="https://github.com/Krishnasai2008/prod-max/issues/new/choose" target="_blank" rel="noopener noreferrer">Report a problem</a></p>` +
    `</div>`
  );
}

export const actions = {
  async takeOff(data, ctx) {
    const { days } = await ctx.api("POST", "/api/days-off", { from: data.from, to: data.to, hours: Number(data.hours || 0), note: data.note });
    ctx.toast(`${days} ${days === 1 ? "day" : "days"} changed`);
  },

  async backOn({ from, to }, ctx) {
    await ctx.api("POST", "/api/days-off/drop", { from, to });
  },

  async phoneOn(_data, ctx) {
    phoneLink = await ctx.api("POST", "/api/phone", { on: true });
  },

  async phoneOff(_data, ctx) {
    await ctx.api("POST", "/api/phone", { on: false });
    phoneLink = null;
    ctx.toast("off: phones that were connected have to scan again");
  },

  async saveExtras(data, ctx) {
    const value = Object.keys(EXTRAS).filter((key) => data[`extra-${key}`]).join(", ");
    await ctx.api("POST", "/api/settings", { key: "extras", value });
    ctx.toast("saved: the screens are in the More menu");
  },

  async save(data, ctx) {
    if ("week-mon" in data) {
      data.week_hours = DAYS.filter((day) => data[`week-${day}`] !== "").map((day) => `${day} ${Number(data[`week-${day}`])}`).join(", ");
    }
    for (const [key, value] of Object.entries(data)) {
      if (key === "act" || key === "test" || key.startsWith("week-") || value === stored[key]) continue;
      await ctx.api("POST", "/api/settings", { key, value });
      stored[key] = value;
    }
    if (!data.test) {
      ctx.toast("saved");
      return;
    }
    if (!data[data.test]) throw new Error("saved; there is nothing to test while it is empty");
    ctx.toast("saved, testing…");
    try {
      const answer = await ctx.api("POST", "/api/settings/check", { site: data.test });
      ctx.toast(data.test === "llm_cmd" ? `it answered: ${answer.reply}` : "the site accepts your login");
    } catch (error) {
      ctx.toast(`saved, but the test failed: ${error.message}`); // not thrown: the login form should appear
    }
  },

  async login({ site, user, password }, ctx) {
    await ctx.api("POST", "/api/settings/login", { site, user, password });
    ctx.toast("saved: the site accepts it");
  },
};
