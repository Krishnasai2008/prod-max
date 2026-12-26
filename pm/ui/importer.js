import { esc, relDay } from "./lib.js";

let calendar = null; // the events just read
let deck = null; // the cards just read: { path, name, count, sample }
let topics = [];

export async function load(ctx) {
  const study = await ctx.api("GET", "/api/study");
  topics = study.topics ?? [];
  return { topics: topics.map(({ id, name, course }) => ({ id, name, course })), calendar, deck };
}

/** A box to choose a file, or to drop one on. */
export function fileBox(id, label, accept, act, data = "") {
  return (
    `<div class="field"><label for="${id}">${label}</label>` +
    `<input id="${id}" class="drop" type="file" data-pick="${act}" ${data} accept="${accept}"></div>`
  );
}

export function topicSelect(id, list, extra = "") {
  const options = list
    .map((topic) => `<option value="${esc(topic.id)}">${esc(topic.course ? `${topic.course} / ${topic.name}` : topic.name)}</option>`)
    .join("");
  return `<select id="${id}" name="topic">${options}${extra}</select>`;
}

function when(event, today) {
  const last = event.last !== event.first ? ` to ${esc(event.last)}` : "";
  const rel = relDay(event.first, today);
  return `${esc(event.first)}${last}${rel ? ` <span class="muted">(${esc(rel)})</span>` : ""}`;
}

function eventRow(event, index, today) {
  const name = esc(event.title);
  return (
    `<li class="event"><div><b>${name}</b>${event.course ? ` <span class="tag">${esc(event.course)}</span>` : ""}` +
    `${event.known ? ' <span class="tag">added before</span>' : ""}<br>${when(event, today)}</div>` +
    `<div class="row"><select name="as-${index}" aria-label="what to do with ${name}">` +
    `<option value="">leave out</option><option value="task">add as a task</option><option value="off">a day off</option></select>` +
    `<input name="est-${index}" class="short" placeholder="2h" aria-label="estimate for ${name}" autocomplete="off"></div></li>`
  );
}

function calendarCard(today) {
  const events = calendar?.events ?? [];
  const list = !calendar
    ? ""
    : events.length
      ? `<form data-act="addEvents" data-draft><p>${events.length} ${events.length === 1 ? "event" : "events"} ahead. ` +
        `Choose what each one is; a task also needs your estimate.</p>` +
        `<ul class="events">${events.map((event, index) => eventRow(event, index, today)).join("")}</ul>` +
        `<div class="row"><button type="submit" class="btn btn-primary">Add the chosen ones</button>` +
        `<button type="button" class="btn" data-act="clearCalendar">Close</button></div></form>`
      : `<p class="muted">no events ahead in that calendar</p>`;
  return (
    `<section class="card"><h2>Deadlines from a calendar</h2>` +
    `<p class="muted">Moodle, Canvas, Google Calendar and others can export an .ics file, or give you its address.</p>` +
    fileBox("import-ics", "Calendar file: choose it, or drop it here", ".ics,text/calendar", "calendarFile") +
    `<form data-act="calendarAddress" data-draft class="row"><input name="source" type="url" required aria-label="calendar address" ` +
    `placeholder="or its address: https://…"><button type="submit" class="btn">Read it</button></form>${list}</section>`
  );
}

function deckCard(list) {
  const preview = !deck
    ? ""
    : `<form data-act="addDeck" data-draft><p>${deck.count} ${deck.count === 1 ? "card" : "cards"} in ${esc(deck.name)}, like:</p>` +
      `<ul class="muted">${deck.sample.map((card) => `<li>${esc(card.question)} → ${esc(card.answer)}</li>`).join("")}</ul>` +
      `<div class="field"><label for="deck-topic">topic</label>${topicSelect("deck-topic", list, '<option value="new">a new topic…</option>')}</div>` +
      `<div class="field"><label for="deck-new">name of the new topic</label>` +
      `<input id="deck-new" name="name" maxlength="200" placeholder="only for a new topic"></div>` +
      `<div class="row"><button type="submit" class="btn btn-primary">Add them</button>` +
      `<button type="button" class="btn" data-act="clearDeck">Close</button></div></form>`;
  return (
    `<section class="card"><h2>Flashcards from Anki</h2>` +
    `<p class="muted">An exported deck (.apkg) or text file with the question and the answer. The words come along; pictures, sound and your Anki history don't.</p>` +
    fileBox("import-deck", "Deck: choose it, or drop it here", ".apkg,.colpkg,.txt,.csv,.tsv", "deckFile") +
    `${preview}</section>`
  );
}

export function html(state, extra = {}) {
  const today = String(state?.now ?? "").slice(0, 10);
  return (
    calendarCard(today) +
    deckCard(extra.topics ?? []) +
    `<section class="card"><h2>Your notes and slides</h2>` +
    `<p class="muted">Review the sections of a Markdown file, or the pages of a PDF.</p>` +
    `<button type="button" class="btn" data-act="notes">Add items from a file</button></section>`
  );
}

async function readCalendar(source, ctx) {
  calendar = await ctx.api("POST", "/api/calendar/read", { source });
}

export const actions = {
  async calendarFile({ file }, ctx) {
    const { path } = await ctx.upload(file, true);
    await readCalendar(path, ctx);
  },

  async calendarAddress({ source }, ctx) {
    await readCalendar(source, ctx);
  },

  clearCalendar() {
    calendar = null;
  },

  async addEvents(data, ctx) {
    const events = (calendar?.events ?? []).flatMap((event, index) => {
      const as = data[`as-${index}`];
      if (!as) return [];
      const est = String(data[`est-${index}`] ?? "").trim();
      if (as === "task" && !est) throw new Error(`how long will "${event.title}" take? Give it an estimate, like 2h`);
      return [{ uid: event.uid, title: event.title, first: event.first, last: event.last, course: event.course, as, est }];
    });
    if (!events.length) throw new Error("choose what to add first");
    const done = await ctx.api("POST", "/api/calendar", { events });
    calendar = null;
    const said = [];
    if (done.tasks) said.push(`${done.tasks} ${done.tasks === 1 ? "task" : "tasks"}`);
    if (done.days) said.push(`${done.days} ${done.days === 1 ? "day" : "days"} off`);
    ctx.toast(`added ${said.join(" and ")}`);
  },

  async deckFile({ file }, ctx) {
    const { path } = await ctx.upload(file, true);
    deck = { ...(await ctx.api("POST", "/api/decks/read", { path })), path, name: file.name };
  },

  clearDeck() {
    deck = null;
  },

  async addDeck(data, ctx) {
    let topic = data.topic;
    if (topic === "new") {
      const name = String(data.name ?? "").trim();
      if (!name) throw new Error("name the new topic");
      topic = (await ctx.api("POST", "/api/topics", { name })).id;
    }
    const done = await ctx.api("POST", "/api/decks", { path: deck.path, topic_id: Number(topic) });
    deck = null;
    ctx.toast(`added ${done.added} ${done.added === 1 ? "card" : "cards"}${done.skipped ? ` (${done.skipped} already there)` : ""}`);
  },

  async notes(_data, ctx) {
    await ctx.openAddStudy();
  },
};
