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
  notes_dir: ["Notes folder", "the docs folder of your notes site, like ~/prod-max/notes-site/docs; items from it link to the site"],
};

// title, what it is for, its settings, and the one that "Save and test" tries. Optional groups start closed while empty.
const GROUPS = [
  { title: "Your day", short: true, keys: ["hours_per_day", "peak", "nudge_hours", "new_per_day"] },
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
    title: "Versus scoreboard", optional: true, keys: ["versus_url"], test: "versus_url", site: true,
    about: "A daily study contest with friends. It sends numbers per day, never titles or files.",
  },
  { title: "LearnHarness", optional: true, keys: ["lh_dir"], about: "A separate tutor app whose sessions pm can read as study evidence." },
];

let stored = {}; // what the form was drawn from, so Save sends only what changed

export async function load(ctx) {
  const settings = await ctx.api("GET", "/api/settings");
  stored = { ...settings.values };
  return { settings };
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
  const known = new Set(GROUPS.flatMap((group) => group.keys));
  const other = { title: "Other", keys: Object.keys(values).filter((key) => !known.has(key)) };
  return (
    `<div class="settings">` +
    [...GROUPS, other].map((group) => card(group, { ...data, values })).join("") +
    `<p class="muted">database: ${esc(data.db)}</p>` +
    `<p class="muted">${esc(data.files ?? 0)} files indexed</p>` +
    `</div>`
  );
}

export const actions = {
  async save(data, ctx) {
    for (const [key, value] of Object.entries(data)) {
      if (key === "act" || key === "test" || value === stored[key]) continue;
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
