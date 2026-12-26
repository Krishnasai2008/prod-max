import test from "node:test";
import assert from "node:assert/strict";

import { actions, html, load } from "../../pm/ui/importer.js";

const EVENTS = [
  { uid: "1", title: "Essay <1>", first: "2026-12-30", last: "2026-12-30", all_day: true, course: "HIST", known: false },
  { uid: "2", title: "Holiday", first: "2026-12-24", last: "2026-12-27", all_day: true, course: null, known: true },
];

function fake(replies = {}) {
  const calls = [];
  const toasts = [];
  const ctx = {
    async api(method, path, body) {
      calls.push(body === undefined ? [method, path] : [method, path, body]);
      return replies[path] ?? {};
    },
    async upload(file, once) {
      calls.push(["upload", file.name, once]);
      return { path: `/data/imports/${file.name}` };
    },
    toast: (text) => toasts.push(text),
  };
  return { ctx, calls, toasts };
}

const draw = async (ctx) => html({ now: "2026-12-26T10:00:00" }, await load(ctx));

test("a calendar file becomes tasks and days off", async () => {
  const { ctx, calls, toasts } = fake({ "/api/calendar/read": { events: EVENTS }, "/api/calendar": { tasks: 1, days: 2 } });
  await actions.calendarFile({ file: { name: "uni.ics" } }, ctx);
  assert.deepEqual(calls, [["upload", "uni.ics", true], ["POST", "/api/calendar/read", { source: "/data/imports/uni.ics" }]]);
  const out = await draw(ctx);
  assert.ok(out.includes("Essay &lt;1&gt;"));
  assert.ok(out.includes("added before"));
  assert.ok(out.includes("2026-12-24 to 2026-12-27"));
  await assert.rejects(actions.addEvents({ "as-0": "", "as-1": "" }, ctx), /choose what to add/);
  await assert.rejects(actions.addEvents({ "as-0": "task", "est-0": " " }, ctx), /estimate/);
  await actions.addEvents({ "as-0": "task", "est-0": "3h", "as-1": "off", "est-1": "" }, ctx);
  const sent = calls.at(-1)[2].events;
  assert.deepEqual(sent.map((e) => [e.uid, e.as, e.est]), [["1", "task", "3h"], ["2", "off", ""]]);
  assert.deepEqual(toasts, ["added 1 task and 2 days off"]);
  assert.ok(!(await draw(ctx)).includes("Essay"));
});

test("a deck goes to a topic that exists, or to a new one", async () => {
  const { ctx, calls, toasts } = fake({
    "/api/decks/read": { count: 2, sample: [{ question: "q<b>", answer: "a" }] },
    "/api/topics": { id: 9 },
    "/api/decks": { added: 1, skipped: 1 },
    "/api/study": { topics: [{ id: 3, name: "paging", course: "os" }] },
  });
  await actions.deckFile({ file: { name: "os.apkg" } }, ctx);
  const out = await draw(ctx);
  assert.ok(out.includes("2 cards in os.apkg"));
  assert.ok(out.includes("q&lt;b&gt;"));
  assert.ok(out.includes("os / paging"));
  await assert.rejects(actions.addDeck({ topic: "new", name: " " }, ctx), /name the new topic/);
  await actions.addDeck({ topic: "new", name: "French" }, ctx);
  assert.deepEqual(calls.at(-1), ["POST", "/api/decks", { path: "/data/imports/os.apkg", topic_id: 9 }]);
  assert.deepEqual(toasts, ["added 1 card (1 already there)"]);
});
