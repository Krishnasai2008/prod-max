import { esc, relDay } from "./lib.js";

let calendar = null; // the events just read
let deck = null; // the cards just read: { path, name, count, sample }
let topics = [];
let following = { feeds: [], waiting: [] };

export async function load(ctx) {
  const [study, calendars] = await Promise.all([ctx.api("GET", "/api/study"), ctx.api("GET", "/api/calendars")]);
  following = calendars;
  topics = study.topics ?? [];
  return { topics: topics.map(({ id, name, course }) => ({ id, name, course })), calendar, deck, following };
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
  const source = calendar ?? (following.waiting?.length ? { events: following.waiting, waiting: true } : null);
  const events = source?.events ?? [];
  const list = !source
    ? ""
    : events.length
      ? `<form data-act="addEvents" data-draft><p>${events.length} ${source.waiting ? "new " : ""}${events.length === 1 ? "event" : "events"}${source.waiting ? "" : " ahead"}. ` +
        `Choose what each one is; a task also needs your estimate.</p>` +
        `<ul class="events">${events.map((event, index) => eventRow(event, index, today)).join("")}</ul>` +
        (source.address ? followFields() : "") +
        `<div class="row"><button type="submit" class="btn btn-primary">${source.address ? "Save" : "Add the chosen ones"}</button>` +
        (source.waiting
          ? `<button type="button" class="btn" data-act="leaveOut">Leave them all out</button></div></form>`
          : `<button type="button" class="btn" data-act="clearCalendar">Close</button></div></form>`)
      : `<p class="muted">no events ahead in that calendar</p>` +
        (source.address ? `<form data-act="addEvents" data-draft>${followFields()}<button type="submit" class="btn">Save</button></form>` : "");
  return (
    `<section class="card"><h2>Deadlines from a calendar</h2>` +
    `<p class="muted">Moodle, Canvas, Google Calendar and others can export an .ics file, or give you its address.</p>` +
    fileBox("import-ics", "Calendar file: choose it, or drop it here", ".ics,text/calendar", "calendarFile") +
    `<form data-act="calendarAddress" data-draft class="row"><input name="source" type="url" required aria-label="calendar address" ` +
    `placeholder="or its address: https://…"><button type="submit" class="btn">Read it</button></form>${feedList()}${list}` +
    `<p class="muted">The other way round: <a href="/api/deadlines.ics" download="pm-deadlines.ics">your deadlines as a calendar file</a>, for Google, Apple or Outlook.</p></section>`
  );
}

function followFields() {
  return (
    `<div class="field"><label><input type="checkbox" name="follow" value="1" checked> keep an eye on this calendar: a deadline that moves there moves here</label></div>` +
    `<div class="field"><label for="follow-est">add its new events as tasks by itself, with this estimate</label>` +
    `<input id="follow-est" name="auto" class="short" placeholder="2h" autocomplete="off"><small class="muted">leave it empty to be asked about each one</small></div>`
  );
}

function feedList() {
  const feeds = following.feeds ?? [];
  if (!feeds.length) return "";
  return (
    `<h3>Following</h3><ul class="events">` +
    feeds
      .map(
        (feed) =>
          `<li class="event"><div><b>${esc(feed.name)}</b> <span class="muted">${esc(feed.site)}</span><br>` +
          `<span class="muted">${feed.checked ? `read ${esc(feed.checked.slice(0, 16).replace("T", " "))}` : "not read yet"}</span>` +
          (feed.error ? `<br><span role="status">${esc(feed.error)}</span>` : "") +
          `</div><button type="button" class="btn btn-small" data-act="unfollow" data-id="${esc(feed.id)}" data-name="${esc(feed.name)}">Stop following</button></li>`,
      )
      .join("") +
    `</ul><button type="button" class="btn btn-small" data-act="syncCalendars">Look for changes now</button>`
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
  calendar = { ...(await ctx.api("POST", "/api/calendar/read", { source })), source };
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
    const shown = calendar?.events ?? following.waiting ?? [];
    const events = shown.flatMap((event, index) => {
      const as = data[`as-${index}`];
      if (!as) return [];
      const est = String(data[`est-${index}`] ?? "").trim();
      if (as === "task" && !est) throw new Error(`how long will "${event.title}" take? Give it an estimate, like 2h`);
      return [{ uid: event.uid, title: event.title, first: event.first, last: event.last, course: event.course, as, est }];
    });
    const follow = calendar?.address && data.follow ? calendar.source : "";
    if (!events.length && !follow) throw new Error("choose what to add first");
    // what was shown and left out isn't offered again when the calendar is followed
    const rest = follow || !calendar ? shown.filter((event) => !events.some((e) => e.uid === event.uid)).map((event) => event.uid) : [];
    const done = await ctx.api("POST", "/api/calendar", { events, follow, auto_est: follow ? String(data.auto ?? "").trim() : "", rest });
    calendar = null;
    const said = [];
    if (done.tasks) said.push(`${done.tasks} ${done.tasks === 1 ? "task" : "tasks"}`);
    if (done.days) said.push(`${done.days} ${done.days === 1 ? "day" : "days"} off`);
    ctx.toast([said.length ? `added ${said.join(" and ")}` : "", done.following ? "following the calendar" : ""].filter(Boolean).join("; "));
  },

  async leaveOut(_data, ctx) {
    await ctx.api("POST", "/api/calendar", { rest: (following.waiting ?? []).map((event) => event.uid) });
  },

  async unfollow({ id, name }, ctx) {
    if (!ctx.confirm(`Stop following ${name}? The tasks from it stay.`)) return;
    await ctx.api("POST", `/api/calendars/${id}/drop`);
  },

  async syncCalendars(_data, ctx) {
    const { changed, wrong } = await ctx.api("POST", "/api/calendars/sync");
    ctx.toast(wrong.length ? wrong[0] : changed ? "there is news: see Today" : "nothing changed");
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
