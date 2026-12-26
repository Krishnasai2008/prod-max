import test from "node:test";
import assert from "node:assert/strict";

import { actions, enter, html, load } from "../../pm/ui/settings.js";

const SETTINGS = {
  values: {
    hours_per_day: "4",
    peak: "09-12",
    new_per_day: "10",
    nudge_hours: "08-22",
    watch: "~/Downloads",
    watch_ignore: "",
    course_codes: "",
    notes_url: "",
    notes_dir: "",
    llm_cmd: "",
  },
  db: "~/.local/share/prod-max/pm.db",
  files: 12,
};

function fakeCtx(overrides = {}) {
  const calls = [];
  const ctx = {
    state: {},
    async api(method, path, body) {
      calls.push(body === undefined ? [method, path] : [method, path, body]);
      return overrides.reply ?? SETTINGS;
    },
    refresh: async () => {},
    go: () => {},
    toast: () => {},
    run: () => {},
    confirm: () => true,
    ...overrides,
  };
  return { ctx, calls };
}

function withSettings(settings) {
  return html({}, { settings });
}

test("load fetches the settings", async () => {
  const { ctx, calls } = fakeCtx();
  const extra = await load(ctx);
  assert.deepEqual(calls, [["GET", "/api/settings"]]);
  assert.equal(extra.settings, SETTINGS);
});

test("html says loading until the settings arrive", () => {
  assert.equal(html({}, {}), '<p class="muted">loading…</p>');
  assert.equal(html({}), '<p class="muted">loading…</p>');
});

test("every setting gets a field with its label and value, in a few groups", () => {
  const out = withSettings(SETTINGS);
  for (const key of Object.keys(SETTINGS.values)) assert.ok(out.includes(`id="setting-${key}" name="${key}"`), key);
  assert.ok(out.includes('<label for="setting-hours_per_day">Hours you can work a day</label>'));
  assert.ok(out.includes('name="hours_per_day" value="4"'));
  assert.ok(out.includes("used by the plan and the risk simulation; 0.1–16"));
  assert.ok(out.includes("database: ~/.local/share/prod-max/pm.db"));
  assert.ok(out.includes("12 files indexed"));
  assert.ok(!out.includes("<h2>Other</h2>"));
});

test("optional groups are closed while empty and open once set", () => {
  const model = (settings) => withSettings(settings).match(/<details[^>]*Language model"[^>]*>/)[0];
  assert.ok(!model(SETTINGS).includes(" open"));
  assert.ok(model({ ...SETTINGS, values: { ...SETTINGS.values, llm_cmd: "x" } }).includes(" open"));
  assert.ok(!model({ ...SETTINGS, values: { ...SETTINGS.values, agent_daily_calls: "0" } }).includes(" open"));
});

test("folders are separated the way this system does it", () => {
  assert.ok(withSettings(SETTINGS).includes("folders to index, separated by :<"));
  const out = withSettings({ ...SETTINGS, separator: ";" });
  assert.ok(out.includes("folders to index, separated by ;<"));
  assert.ok(out.includes("ones to skip, separated by ;<"));
});

test("a site has a login form once its address is saved", () => {
  assert.ok(!withSettings(SETTINGS).includes('data-act="login"'));
  const values = { ...SETTINGS.values, notes_url: "https://x.dev" };
  assert.ok(withSettings({ ...SETTINGS, values }).includes("no login saved"));
  const out = withSettings({ ...SETTINGS, values, logins: { notes_url: "<ana>" } });
  assert.ok(out.includes('<form data-act="login" data-site="notes_url">'));
  assert.ok(out.includes("saved for &lt;ana&gt;"));
});

test("a value with markup is escaped inside the value attribute", () => {
  const settings = {
    ...SETTINGS,
    values: { ...SETTINGS.values, notes_url: '"><script>' },
  };
  const out = withSettings(settings);
  assert.ok(out.includes('value="&quot;&gt;&lt;script&gt;"'));
  assert.ok(!out.includes('"><script>'));
});

test("an unknown key is drawn under Other with the key as its label and no hint", () => {
  const out = withSettings({ ...SETTINGS, values: { ...SETTINGS.values, x_new: "1" } });
  const other = out.slice(out.indexOf("<h2>Other</h2>"));
  assert.ok(other.includes('<label for="setting-x_new">x_new</label>'));
  assert.ok(other.includes('<input id="setting-x_new" name="x_new" value="1">'));
  assert.ok(!other.slice(0, other.indexOf("</form>")).includes('class="muted hint"'));
});

test("save posts only what changed and says saved", async () => {
  const { ctx, calls } = fakeCtx();
  await load(ctx);
  calls.length = 0;
  const toasts = [];
  ctx.toast = (message) => toasts.push(message);
  await actions.save({ act: "save", hours_per_day: "4", peak: "10-13" }, ctx);
  assert.deepEqual(calls, [["POST", "/api/settings", { key: "peak", value: "10-13" }]]);
  assert.deepEqual(toasts, ["saved"]);
});

test("save and test tries the setting, and a failed test keeps what was saved", async () => {
  const { ctx, calls } = fakeCtx({ reply: { reply: "ok" } });
  const toasts = [];
  ctx.toast = (message) => toasts.push(message);
  await actions.save({ act: "save", llm_cmd: "my-llm", test: "llm_cmd" }, ctx);
  assert.deepEqual(calls.at(-1), ["POST", "/api/settings/check", { site: "llm_cmd" }]);
  assert.equal(toasts.at(-1), "it answered: ok");
  ctx.api = async (method, path) => {
    if (path.endsWith("/check")) throw new Error("HTTP 401");
  };
  await actions.save({ versus_url: "https://y.dev", test: "versus_url" }, ctx);
  assert.equal(toasts.at(-1), "saved, but the test failed: HTTP 401");
  await assert.rejects(actions.save({ versus_url: "", test: "versus_url" }, ctx), /nothing to test/);
});

test("login posts the site, user and password", async () => {
  const { ctx, calls } = fakeCtx();
  await actions.login({ act: "login", site: "notes_url", user: "ana", password: "p" }, ctx);
  assert.deepEqual(calls, [["POST", "/api/settings/login", { site: "notes_url", user: "ana", password: "p" }]]);
});

test("save lets an api error through", async () => {
  const ctx = {
    api: async () => {
      throw new Error("unknown setting 'nope'");
    },
    toast: () => {
      throw new Error("should not toast an error");
    },
  };
  await assert.rejects(actions.save({ nope: "1" }, ctx), /unknown setting/);
});

test("the notes folder setting has its own label and hint", () => {
  const out = withSettings(SETTINGS);
  assert.ok(out.includes('<label for="setting-notes_dir">Notes folder</label>'));
  assert.ok(
    out.includes(
      "the docs folder of your notes site, like ~/my-notes/notes-site/docs; items from it link to the site",
    ),
  );
});

test("lh_dir is drawn with its label", () => {
  const out = html({ extras: ["learnharness"] }, { settings: { ...SETTINGS, values: { ...SETTINGS.values, lh_dir: "" } } });
  assert.ok(!withSettings({ ...SETTINGS, values: { ...SETTINGS.values, lh_dir: "" } }).includes("setting-lh_dir"), "only once it is turned on");
  assert.ok(out.includes('<label for="setting-lh_dir">LearnHarness data folder</label>'));
  assert.ok(out.includes("pm only reads it"));
});

test("llm_cmd is drawn as the language model command", () => {
  const out = withSettings(SETTINGS);
  assert.ok(out.includes('<label for="setting-llm_cmd">Language model command</label>'));
  assert.ok(out.includes("used for spot-the-error"));
});

test("agent_daily_calls is drawn with its label", () => {
  const out = withSettings({ ...SETTINGS, values: { ...SETTINGS.values, agent_daily_calls: "0" } });
  assert.ok(out.includes('<label for="setting-agent_daily_calls">Model calls a day</label>'));
  assert.ok(out.includes("0 turns them off"));
});

test("weekday hours are seven boxes, saved as one setting", async () => {
  const values = { ...SETTINGS.values, week_hours: "sat 6, sun 0" };
  const { ctx, calls } = fakeCtx({ reply: { ...SETTINGS, values } });
  await load(ctx);
  const out = withSettings({ ...SETTINGS, values });
  assert.match(out, /name="week-sat"[^>]*value="6"/);
  assert.match(out, /name="week-sun"[^>]*value="0"/);
  assert.match(out, /name="week-mon"[^>]*value=""/);
  assert.ok(!out.includes('name="week_hours"'));
  const boxes = { "week-mon": "", "week-tue": "", "week-wed": "2.5", "week-thu": "", "week-fri": "", "week-sat": "6", "week-sun": "0" };
  await actions.save({ act: "save", ...boxes }, ctx);
  assert.deepEqual(calls.at(-1), ["POST", "/api/settings", { key: "week_hours", value: "wed 2.5, sat 6, sun 0" }]);
  const count = calls.length;
  await actions.save({ act: "save", ...boxes }, ctx);
  assert.equal(calls.length, count, "unchanged: nothing is sent");
});

test("days off are listed, added and removed", async () => {
  const out = withSettings({ ...SETTINGS, days_off: [{ from: "2026-12-24", to: "2026-12-26", hours: 0, note: "<b>home" }] });
  assert.ok(out.includes("2026-12-24 to 2026-12-26"));
  assert.ok(out.includes("&lt;b&gt;home"));
  const { ctx, calls } = fakeCtx({ reply: { days: 1 } });
  await actions.takeOff({ from: "2026-12-31", to: "", hours: "", note: "" }, ctx);
  await actions.backOn({ from: "2026-12-31", to: "2026-12-31" }, ctx);
  assert.deepEqual(calls, [
    ["POST", "/api/days-off", { from: "2026-12-31", to: "", hours: 0, note: "" }],
    ["POST", "/api/days-off/drop", { from: "2026-12-31", to: "2026-12-31" }],
  ]);
});

test("the phone's code shows after turning it on, and goes when the screen is entered again", async () => {
  const values = { ...SETTINGS.values, phone: "off" };
  const { ctx } = fakeCtx({ reply: { on: true, url: "http://192.168.1.5:8321/?code=x", svg: "<svg></svg>" } });
  assert.ok(withSettings({ ...SETTINGS, values }).includes("Turn it on"));
  await actions.phoneOn({}, ctx);
  const out = withSettings({ ...SETTINGS, values: { ...values, phone: "on" } });
  assert.ok(out.includes('<div class="qr"><svg></svg></div>'));
  assert.ok(out.includes("isn't encrypted"));
  enter();
  assert.ok(!withSettings({ ...SETTINGS, values: { ...values, phone: "on" } }).includes("qr"));
});

test("optional parts: what is in use can't be unchecked", async () => {
  const values = { ...SETTINGS.values, extras: "exam" };
  const out = html({ extras: ["exam", "bugs"] }, { settings: { ...SETTINGS, values } });
  assert.match(out, /name="extra-exam" checked>/);
  assert.match(out, /name="extra-bugs" checked disabled>/);
  assert.match(out, /name="extra-versus">/);
  const { ctx, calls } = fakeCtx();
  await actions.saveExtras({ "extra-practice": "on", "extra-exam": "on" }, ctx);
  assert.deepEqual(calls.at(-1), ["POST", "/api/settings", { key: "extras", value: "exam, practice" }]);
});
