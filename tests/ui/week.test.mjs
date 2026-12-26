import test from "node:test";
import assert from "node:assert/strict";

import { actions, html, load } from "../../pm/ui/week.js";

const WEEK = {
  back: 1, from: "2026-11-02", to: "2026-11-08", worked_min: 120, planned_min: 240, reviews: 4, recalled: 3,
  days: Array.from({ length: 7 }, (_, n) => ({ day: `2026-11-0${n + 2}`, min: n === 0 ? 120 : 0, off: n === 6 })),
  finished: [{ id: 1, title: "Lab <1>", est_min: 60, logged_min: 120, late: true }],
  over: [{ id: 1, title: "Lab <1>", ratio: 2 }],
  slipped: [{ id: 2, title: "Essay", due: "2026-11-05", done: null }],
  ahead: { to: "2026-11-15", need_min: 300, room_min: 240, off: [{ from: "2026-11-14", to: "2026-11-15", hours: 0, note: "trip" }],
    due: [{ id: 3, title: "Quiz", due: "2026-11-10", p_late: 0.4, start_by: "2026-11-09", behind: true }] },
};
const STATE = { now: "2026-11-09T10:00:00" };

test("the week is shown, and what doesn't fit is said", () => {
  const out = html(STATE, { week: WEEK });
  for (const text of ["Last week", "4 reviews, 75% recalled", "Lab &lt;1&gt;", "×2.0", "still open", "That is 1h too much", "BEHIND", "2026-11-14 to 2026-11-15 (trip)", "<small>off</small>"]) {
    assert.ok(out.includes(text), text);
  }
  assert.ok(html(STATE, {}).includes("loading"));
});

test("an empty week, and one that fits", () => {
  const empty = { ...WEEK, back: 0, reviews: 0, finished: [], over: [], slipped: [], ahead: { to: "2026-11-15", due: [], off: [] } };
  const out = html(STATE, { week: empty });
  assert.ok(out.includes("nothing finished") && out.includes("nothing is due") && !out.includes("Later"));
  assert.ok(html(STATE, { week: { ...WEEK, ahead: { ...WEEK.ahead, room_min: 420 } } }).includes("with 2h to spare"));
});

test("moving asks for that week", async () => {
  const calls = [];
  const ctx = { api: async (...args) => (calls.push(args), WEEK) };
  await load(ctx);
  actions.move({ back: "2" });
  await load(ctx);
  assert.deepEqual(calls, [["GET", "/api/week"], ["GET", "/api/week?back=2"]]);
});
