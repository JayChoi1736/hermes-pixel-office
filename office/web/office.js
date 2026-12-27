// The office page. It polls /state, gives every job a worker, and plays each hand-off that happens while it is open.
// Card text only ever reaches the page through textContent.
import * as handoffs from "./handoffs.js";
import * as helpers from "./helpers.js";
import * as lines from "./lines.js";
import * as meetings from "./meetings.js";
import { $, button, clock, facts, language, make, say, setText, shortTitle, speak, sync } from "./page.js";
import * as art from "./scene.js";
import * as signals from "./signals.js";

const POLL_MS = 2000;
const REPLAYS = 5;                  // missed hand-offs that one click shows, the newest ones
const MAX_PLAYS = 3;                // hand-offs that may be on their way at the same time; the rest apply at once
const MAX_SEATS = 12;               // workers in one team area; more jobs are behind the "+N" next to the name
const SPARE_SEAT = MAX_SEATS;       // one more, only for a bot in work clothes, so that a full area cannot hide it
const STAGES = ["waiting", "development", "review", "done"];
const PAPERS = ["#f2c14e", "#7fc8f8", "#a8e6a1", "#ff9aa2", "#cdb4f6", "#ffb677", "#8fe3d9", "#e6e6a8"];
// What a bot without work does now and then: how long, and where its people stand. A nap happens at the own desk.
const BREAKS = {
  coffee: { seconds: 9, stands: ["coffee"] }, chat: { seconds: 14, stands: ["cooler1", "cooler2"] },
  plant: { seconds: 8, stands: ["plant"] }, nap: { seconds: 25, stands: [] },
};
const CAT_SECONDS = 15;             // how long the cat stays in one place
const STEP = 12;                    // between two people who walk the same way, in art pixels
const APART = 13;                   // from the middle of a hand-off to each of the two who stand there
const GATHER = { most: 4, space: 9 };      // who leaves for a meeting together, side by side left of the coffee machine
const RESULT_SECONDS = 10;          // how long the result of a meeting is on the board before everybody comes back
const DOOR_SECONDS = 0.4;           // between two people who come in through the door
const ROOMY = 208;                  // a floor with room for captions between the furniture, in art pixels
const NEAR = 250;                   // from the wall to a desk, in art pixels; on a phone the others are too far away
const SOURCES = ["cron", "discord", "slack", "telegram"];
const still = matchMedia("(prefers-reduced-motion: reduce)");

let office = null;                  // the latest /state
let room = null;                    // where everything is in this window, in art pixels
let gaugeHeight = 0;                // of one gauge on the wall, or 0 when they are a row below the header
let backdrop = null;                // the empty room, drawn once per layout
const teams = new Map();            // profile -> {profile, name, look, seats}, in the order of the room
// {profile, look, job, seat, sits, place, x, y, errand, helpers, leaving}, returnsTo = the seat they carry a file to,
// and for a break: rest = what it is, stand = where, until = when it ends, away = "break" from leaving the desk until the
// return, or "called" when work waits there. For a walk: end = where it ends, a function like the steps of a way. For a
// hand-off: file = {color, returned} in their hands, face = the side they turn to, visits = they came out of the area only for it.
// meeting = the id of the meeting that they are in or on their way to
const people = [];
const colors = new Map();           // board -> colour of its papers
const seen = new Map();             // board -> newest event this page has dealt with
const travelling = new Map();       // card -> number of hand-offs that carry it right now
const queues = new Map();           // person, bot or card -> the last thing it has to do
const moves = new Set(), flights = new Set(), bursts = new Set(), pauses = new Set(), waits = new Set();
let playing = 0;
let replaying = null;               // {left, total, show, stopped} while missed hand-offs are shown again

// ---- small helpers ---------------------------------------------------------------------------------------------

async function get(path) {
  const answer = await fetch(path, { signal: AbortSignal.timeout(10000) });
  if (answer.status === 401) location.assign(`/login${location.hash}`);
  if (!answer.ok) throw new Error(`${path}: ${answer.status}`);
  return answer.json();
}

const unit = (value, name) => new Intl.NumberFormat(language, { style: "unit", unit: name, unitDisplay: "short" }).format(value);

function duration(since, until = office.now) {
  const seconds = Math.max(0, Math.floor(until - since)), minutes = Math.floor(seconds / 60);
  if (minutes < 1) return unit(seconds, "second");
  return minutes < 60 ? unit(minutes, "minute") : `${unit(Math.floor(minutes / 60), "hour")} ${unit(minutes % 60, "minute")}`;
}

// ---- what the records say --------------------------------------------------------------------------------------

const cardOf = (id) => office.cards.find((card) => card.id === id);
const boardOf = (slug) => office.boards.find((board) => board.slug === slug);
const jobsOf = (profile) => office.jobs.filter((job) => job.profile === profile);
const shortTicket = (ticket) => (ticket.length > 11 ? `…${ticket.slice(-10)}` : ticket);
/** Work clothes over the normal look, while the job is a chat about the bots themselves. */
const lookOf = ({ look, job }) => (job?.workshop ? { ...look, workshop: true } : look);
const ownActivityOf = (job) => say(`activity.${job?.activity ?? "idle"}`);
const delegates = (job) => (job?.helpers?.length ? say("activity.delegates", { n: job.helpers.length }) : "");
/** What a bot does besides, while its subagents work. */
const besides = (job) => (delegates(job) && job.activity !== "delegate" ? ownActivityOf(job) : "");
const activityOf = (job) => [delegates(job) || ownActivityOf(job), besides(job)].filter(Boolean).join(", ");

function colorOf(slug) {
  if (!colors.has(slug)) colors.set(slug, boardOf(slug)?.color || PAPERS[colors.size % PAPERS.length]);
  return colors.get(slug);
}

function inkOn(color) {
  const [r, g, b] = [1, 3, 5].map((at) => parseInt(color.slice(at, at + 2), 16));
  return r * 0.299 + g * 0.587 + b * 0.114 > 120 ? "#1a1423" : "#ffffff";
}

function chatName(job) {
  const name = say(`source.${SOURCES.includes(job.source) ? job.source : "other"}`);
  return job.chats?.length > 1 ? `${name} · ${job.chats.length}` : name;
}

// ---- people ----------------------------------------------------------------------------------------------------

const present = (profile) => people.filter((person) => person.profile === profile && !person.leaving);
const workerOf = (card) => people.find((person) => person.job?.card === card && !person.leaving);
/** The same, if it is a worker of this bot: a later hand-off may already have given the card to another one. */
const workerAt = (card, profile) => present(profile).find((person) => person.job?.card === card);
const restingOf = (profile) => present(profile).find((person) => !person.job && !person.errand);

/** Who waits at the door with the open questions. Whoever is there or on the way stays, so that a new job sends no second person. */
function leadAtDoor() {
  if (!office.questions.length) return undefined;
  const all = present(office.lead).filter((person) => !person.errand);
  const onTheWay = (person) => person.place === "moving" && person.end?.() === room.waiting;
  return all.find((person) => person.place === "door") ?? all.find(onTheWay) ?? all.find((person) => !person.job)
    ?? all.find((person) => !person.job.card) ?? all[0];
}

let nextKey = 1;

function join(profile, seat, { atDesk = false, errand = "", visits = false } = {}) {
  const person = {
    key: String(nextKey++), profile, look: teams.get(profile).look, job: null, seat, sits: seat,
    place: atDesk ? "desk" : visits ? "area" : "gate", x: 0, y: 0, errand, helpers: new Map(), leaving: false,
    rest: "", stand: "", until: 0, away: "", end: null, file: null, face: 0, visits, meeting: "", fromSpareSeat: seat === SPARE_SEAT,
  };
  people.push(person);
  return person;
}

/** The first seat that nobody else has, still sits in, or brings a returned paper to. */
function freeSeat(profile, person, workClothes = false) {
  const taken = new Set();
  for (const other of people) {
    if (other.profile !== profile || other === person) continue;
    if (!other.leaving) taken.add(other.seat);
    if (other.place === "desk") taken.add(other.sits);
    taken.add(other.returnsTo);
  }
  for (let seat = 0; seat < MAX_SEATS; seat++) if (!taken.has(seat)) return seat;
  return workClothes && !taken.has(SPARE_SEAT) ? SPARE_SEAT : undefined;
}

/** One worker per job, each in a seat it keeps. A bot without a job has one resting character. */
function seatPeople(first) {
  const jobs = new Map(office.jobs.map((job) => [job.id, job]));
  for (const person of people) {
    person.job = jobs.get(person.job?.id) ?? null;
    if (person.meeting && person.job && !isOnlyMeeting(person.job)) person.job = null;      // the chats besides need somebody at the desk
    if (person.seat === SPARE_SEAT && !person.job?.workshop && !person.leaving && (person.job || !person.helpers.size)) {
      const seat = freeSeat(person.profile, person);
      if (seat === undefined) Object.assign(person, { job: null, leaving: true });
      else person.seat = seat;
    }
  }
  const visitors = [...office.jobs].sort((a, b) => a.profile.localeCompare(b.profile));
  for (const { profile, name } of [...office.residents, ...visitors])
    if (!teams.has(profile)) teams.set(profile, { profile, name, look: art.looksOf(profile, teams.size), seats: 1 });

  sendToMeetings(first);
  const given = new Set(people.map((person) => person.job?.id));
  for (const job of office.jobs) {
    if (given.has(job.id)) continue;
    const guest = isOnlyMeeting(job) && people.find((person) => person.profile === job.profile && person.meeting === job.meeting);
    if (guest) {
      guest.job = job;
      continue;
    }
    const carrier = job.card && present(job.profile).find((person) => person.errand === job.card);
    const free = carrier || restingOf(job.profile);
    const seat = free?.seat ?? freeSeat(job.profile, undefined, Boolean(job.workshop));
    if (seat === undefined) continue;
    Object.assign(free ?? join(job.profile, seat, { atDesk: first }), { job, seat, errand: "" });
  }

  for (const team of teams.values()) {
    const mine = present(team.profile), working = mine.some((person) => person.job && !person.meeting);
    const isOut = mine.some((person) => person.meeting && person.seat !== undefined);
    const idle = mine.filter((person) => !person.job && !person.errand);
    if (!working && !isOut) {
      const rests = idle.shift() ?? join(team.profile, freeSeat(team.profile), { atDesk: first });
      if (!rests.helpers.size) rests.seat = freeSeat(team.profile, rests);       // they come back to this desk
    }
    for (const person of idle) person.leaving = true;
    team.seats = Math.max(team.seats, ...present(team.profile).map((person) => (person.seat ?? 0) + 1));
  }

  for (const person of people) if (!person.meeting) helpers.follow(person, first);
}

/** The seat of these chats would be empty: all of them are in a meeting that goes on. */
const isOnlyMeeting = (job) => Boolean(job.meeting) && job.chats.every((chat) => meetings.isRunning(chat.meeting));

/** One person of each bot goes to a meeting that has begun. When the page opens they are there already. */
function sendToMeetings(first) {
  for (const meeting of meetings.running()) {
    const isMissing = (profile) => teams.has(profile) && !people.some((person) => person.profile === profile && person.meeting === meeting.id);
    const group = meetings.membersOf(meeting).filter(isMissing).map((profile) => guestFrom(profile, first));
    for (const person of group) Object.assign(person, { meeting: meeting.id, errand: "meeting" });
    if (first) for (const person of group) person.place = "gate";
    else for (let at = 0; at < group.length; at += GATHER.most) goOut(group.slice(at, at + GATHER.most));
  }
}

/** Whoever has no other work gets up. A bot at work sends one more person, and so does the lead, who may be needed at the door. */
function guestFrom(profile, first) {
  const isLead = profile === office.lead, isFree = (person) => !person.errand && !person.helpers.size && !isInHandoff(person);
  const free = !isLead && present(profile).find((person) => isFree(person) && (person.job ? isOnlyMeeting(person.job) : true));
  const isHome = first && !isLead && jobsOf(profile).every(isOnlyMeeting);
  return free || join(profile, isHome ? freeSeat(profile) : undefined, { errand: "meeting", visits: !isHome });
}

/** They come together in front of the door, and leave through it one after the other. */
function goOut(group) {
  const line = [...group].sort((a, b) => leftOf(a) - leftOf(b)), gateX = () => ({ x: room.gate.x, y: room.walkY });
  queue(["meeting door", ...group], async () => {
    await Promise.all(line.map((person, index) => walk(person, [...wayOut(person), () => ({ x: index * GATHER.space, y: room.walkY })])));
    if (!still.matches) await pause(1, {});
    const byDoor = [...line].sort((a, b) => Math.abs(a.x - room.gate.x) - Math.abs(b.x - room.gate.x));
    await Promise.all(byDoor.map(async (person, index) => {
      if (index && !still.matches) await pause(index * DOOR_SECONDS, {});
      await walk(person, [gateX, () => room.gate]);
      Object.assign(person, { place: "gate", away: "" });
    }));
    render();
  });
}

/** The result stays on the board for a moment, then the sign goes out and everybody comes back through the door. */
async function endMeeting(id) {
  await pause(RESULT_SECONDS, {});
  if (!meetings.finish(id)) return;
  for (const person of people.filter(({ meeting }) => meeting === id))
    queue([person], () => comeBack(person)).then(() => settle(person));
  render();
}

/** To their own desk, or to a free one if their chat goes on. Whoever was sent besides the others is not needed any more. */
function comeBack(person) {
  const { profile, job } = person, isNeeded = job || !present(profile).some((other) => other !== person && !other.meeting);
  Object.assign(person, { meeting: "", errand: "" });
  if (isNeeded) person.seat ??= freeSeat(profile, person);
  if (!isNeeded || person.seat === undefined) return Object.assign(person, { leaving: true, visits: true });
  const team = teams.get(profile);
  team.seats = Math.max(team.seats, person.seat + 1);
  render();
}

/** Give back empty seats. Only when nobody is looking: a finished card must not move the others. */
function tidy() {
  if (playing || replaying) return; // a file may be on its way to one of these desks
  for (const [profile, team] of teams) {
    const mine = people.filter((person) => person.profile === profile);
    const visitor = !office.residents.some((resident) => resident.profile === profile);
    if (visitor && !mine.some((person) => person.job || person.meeting || queues.has(person))) {
      for (const person of mine) people.splice(people.indexOf(person), 1);
      teams.delete(profile);
    } else team.seats = Math.max(1, ...mine.flatMap(({ seat, sits }) => [seat, sits]).map((seat) => (seat ?? 0) + 1));
  }
}

/** Run `job` when everything it needs is free. Things for the same person or card happen one after the other. */
function queue(needs, job) {
  const turn = Promise.all(needs.map((need) => queues.get(need))).then(job).catch(console.error).finally(() => {
    for (const need of needs) if (queues.get(need) === turn) queues.delete(need);
  });
  for (const need of needs) queues.set(need, turn);
  return turn;
}

/** Everybody goes where they belong: out of the room, to the door with a question, on their break, or to their seat. */
function settle(person) {
  const goalOf = () => (person.leaving ? (person.visits ? "area" : "gate") : person === leadAtDoor() ? "door" : person.stand ? "break" : "desk");
  const there = (goal) => person.place === goal && (goal !== "desk" || person.sits === person.seat);
  if (person.errand || (!person.leaving && there(goalOf()) && !queues.has(person))) return;
  queue([person], async () => {
    await untilHelpersAreBack(person);
    const goal = goalOf(), { profile, seat, leaving } = person;
    if (person.errand || (leaving && isInHandoff(person))) return;       // first the file, then letGo() calls this again
    if (!there(goal)) {
      if (goal === "break") person.away = "break";
      const place = () => standing(goal, person.stand);
      const way = goal === "desk" ? wayHome(person) : goal === "area" ? [...wayOut(person), gapTop(profile, 0), underFloor(profile)]
        : [...wayOut(person), () => ({ x: place().x, y: room.walkY }), place];
      if (!(await walk(person, way, { hurry: person.away === "called" }))) return;
      Object.assign(person, { place: goal, sits: seat, away: goal === "break" ? "break" : "" });
      if (goal === "break") person.until = idleClock + BREAKS[person.rest].seconds;
    }
    if (leaving && people.includes(person)) people.splice(people.indexOf(person), 1);
    render();
  });
}

// ---- layout ----------------------------------------------------------------------------------------------------

function plan(size, width, narrow, most) {
  const w = Math.floor(width / size), columns = narrow ? 2 : 4, left = narrow ? 2 : 36;
  const boardW = w - left - 2, columnW = Math.floor((boardW - 1 - columns) / columns);
  const perRow = Math.max(1, Math.floor((columnW - 1) / (art.PAPER.w + 1)));
  const rows = Math.min(4, Math.max(2, Math.ceil(most / perRow)));
  const columnH = 7 + rows * (art.PAPER.h + 1), boardH = 2 + (narrow ? 2 * columnH + 1 : columnH);
  const stripH = Math.ceil(lines.heightOf(boardW * size, size) / size), strip = stripH && { x: left, y: boardH + 4, w: boardW, h: stripH };
  const wall = boardH + 4 + (stripH && stripH + 2) + (narrow ? 20 : w < ROOMY ? 8 : 0), door = { x: 6, y: wall - 17 };
  const windows = narrow ? Array.from({ length: Math.floor((w - 44) / 24) }, (_, index) => 40 + index * 24) : [];

  const perLine = Math.max(1, Math.floor((w - 8) / art.CELL)), cell = Math.min(56, Math.floor((w - 8) / perLine));
  const floors = Array.from({ length: perLine }, (_, index) => arrange(index + 1, perLine, wall + art.WALKWAY));
  const floor = floors.reduce((best, next) => (next.h < best.h ? next : best));
  return {
    size, w, ...floor, wall, door, windows, columns, columnW, columnH, cell, slots: perRow * rows,
    board: { x: left, y: 2, w: boardW, h: boardH }, strip, x0: Math.floor((w - perLine * cell) / 2), walkY: wall + art.BREAK,
    catY: wall + art.BREAK + art.PERSON_H - art.CAT.h, captionY: w < ROOMY ? wall - 2 : wall + 13,
    gate: { x: door.x + 2, y: wall + 1 }, waiting: { x: door.x + 15, y: wall + 1 }, ...furnish(w, wall),
  };
}

/** The things along the wall with equal gaps between them, where people stand beside them, and where the cat rests. */
function furnish(w, wall) {
  const start = 38, widths = { coffee: 21, cooler: 26, cushion: 12, plant: 19 };
  const free = w - start - 2 - Object.values(widths).reduce((sum, width) => sum + width);
  const gap = Math.max(0, Math.floor(free / 3)), at = {}, naps = {};
  let x = start;
  for (const [name, width] of Object.entries(widths)) {
    at[name] = x;
    if (gap > 30 && name !== "plant") naps[`after ${name}`] = x + width + Math.floor((gap - art.CAT.w) / 2);
    x += width + gap;
  }
  const y = wall + 1, stand = (x) => ({ x, y });
  return {
    furniture: { coffee: at.coffee, cooler: at.cooler + 10, cushion: at.cushion, ...(free < 0 ? {} : { plant: at.plant + 12 }) },
    stands: { coffee: stand(at.coffee + 12), cooler1: stand(at.cooler), cooler2: stand(at.cooler + 18), plant: stand(at.plant) },
    naps: { cushion: { x: at.cushion + 1, y: wall + art.BREAK - 2 - art.CAT.h },
      ...Object.fromEntries(Object.entries(naps).map(([name, x]) => [name, { x, y: wall + art.BREAK - 1 - art.CAT.h }])) },
  };
}

/** The team areas beside and below each other, with at most `wide` seats in one row of an area. */
function arrange(wide, perLine, top) {
  const areas = {};
  let column = 0, y = top, tallest = 0;
  for (const { profile, seats, look } of teams.values()) {
    const across = Math.min(seats, wide), h = art.SIGN + Math.ceil(seats / wide) * art.ROW + 3;
    if (column + across > perLine) {
      y += tallest;
      column = tallest = 0;
    }
    areas[profile] = { column, y, across, h, color: look.shirt };
    column += across;
    tallest = Math.max(tallest, h);
  }
  return { areas, wide, h: y + tallest };
}

/**
 * The plan with the largest pixels, for a scene that begins `above` pixels below the top of the page. A scroll bar takes width only
 * if this plan needs one: the bar of the moment can come from the old plan below a header or gauges that have just grown.
 */
function largest(above) {
  const next = largestIn(innerWidth, above);
  return above + next.h * next.size <= innerHeight ? next : largestIn($("scene").clientWidth, above);
}

function largestIn(width, above) {
  const narrow = width < 640;
  const most = Math.max(...STAGES.map((stage) => office.stages[stage]));
  let next;
  for (let size = narrow ? 3 : 6; size >= 3; size--) {        // the largest pixels that need no scrolling
    next = plan(size, width, narrow, most);
    if (above + next.h * size <= innerHeight) break;
  }
  return { ...next, h: Math.max(next.h, Math.floor((innerHeight - above) / next.size)) };       // floor down to the edge
}

function layout() {
  const gauges = office.signals?.gauges ?? [], header = $("title").parentElement;
  $("gauges").hidden = !gauges.length;
  let next = largest(Math.ceil(header.getBoundingClientRect().bottom + scrollY));
  gaugeHeight = gauges.length && next.columns > 2 ? signals.heightOnWall(gauges, next) : 0;
  $("gauges").classList.toggle("row", !gaugeHeight);
  if (gauges.length && !gaugeHeight) next = largest(Math.ceil($("scene").getBoundingClientRect().top + scrollY));
  if (JSON.stringify(next) === JSON.stringify(room)) return;
  const old = room, scene = $("scene");
  room = next;
  document.documentElement.style.setProperty("--u", `${room.size}px`);
  scene.style.height = `${room.h * room.size}px`;
  for (const canvas of [$("room"), $("moving")]) {
    canvas.width = room.w;
    canvas.height = room.h;
    canvas.style.width = `${room.w * room.size}px`;
    canvas.style.height = `${room.h * room.size}px`;
  }
  backdrop = document.createElement("canvas");
  backdrop.width = room.w;
  backdrop.height = room.h;
  art.drawRoom(backdrop.getContext("2d"), room);
  put($("wall"), room.board.x, room.board.y, room.board.w, room.board.h);
  $("wall").style.gridTemplateColumns = `repeat(${room.columns}, ${room.columnW * room.size}px)`;
  $("wall").style.gridAutoRows = `${room.columnH * room.size}px`;
  $("wall").style.rowGap = `${room.size}px`;
  if (room.strip) put($("lines"), room.strip.x, room.strip.y, room.strip.w, room.strip.h);
  put($("lead"), room.waiting.x - 8, room.wall - 6, 24, 23);
  if (old) moveAlong(old);          // last, because people also stand at the columns of the wall
}

/**
 * Everybody who is not at a desk moves with the floor, and hand-offs find new places. Whoever stands waiting goes along.
 * Whoever walks goes on from their next corner if the desks around them went elsewhere.
 */
function moveAlong(old) {
  const desksMoved = Object.entries(old.areas).some(([profile, { column, y }]) =>
    room.areas[profile]?.column !== column || room.areas[profile].y - room.wall !== y - old.wall);
  const resized = room.w !== old.w, ways = new Map([...moves, catMove].map(({ person, way }) => [person, way]));
  for (const person of [...people, cat]) {
    person.x *= (room.w - art.CAT.w) / (old.w - art.CAT.w);         // nobody is wider than the cat
    person.y += room.wall - old.wall;
  }
  for (const { show } of handoffs.moveScenes(room)) cancel(show);
  for (const person of [...people, cat]) {
    const next = ways.get(person)?.[0]?.(), lost = resized || (desksMoved && person.y > room.catY);
    if (next) {
      if (lost || (next.x !== person.x && next.y !== person.y)) Object.assign(person, next);
    } else if (person.end) Object.assign(person, person.end());
    else if (lost) person.y = room.walkY;           // about to leave: the way out starts on the free floor
  }
  for (const { person, wait } of moves) if (wait > 0) Object.assign(person, room.gate);          // still outside
  if (resized) bursts.clear();
  if (!room.furniture.plant)
    for (const person of people.filter(({ rest }) => rest === "plant")) {
      endBreak(person);
      settle(person);
    }
}

function put(element, x, y, w, h) {
  Object.assign(element.style, {
    left: `${x * room.size}px`, top: `${y * room.size}px`, width: `${w * room.size}px`, height: `${h * room.size}px`,
  });
}

function spotOf(profile, seat = 0) {
  const area = room.areas[profile] ?? { column: 0, y: room.wall + art.WALKWAY };
  const x = room.x0 + (area.column + (seat % room.wide)) * room.cell;
  const y = area.y + art.SIGN + Math.floor(seat / room.wide) * art.ROW;
  const desk = x + Math.floor((room.cell - art.DESK) / 2);
  return { x, y, desk, sitX: desk + 12, sitY: y + art.HEAD, gapX: x - 4, top: y + art.DESK_TOP };
}

const standing = (place, stand) => (place === "break" ? room.stands[stand] : place === "door" ? room.waiting : room.gate);

// ---- drawing the page ------------------------------------------------------------------------------------------

function render() {
  renderHeader();
  layout();
  signals.renderGauges(office, room, gaugeHeight, (id) => openPanel({ kind: "gauge", id }));
  lines.renderStrip(room.strip ? room.strip.w * room.size : 0, room.size);
  lines.renderMap();
  meetings.renderSign(room);
  meetings.renderRoom();
  for (const [index, stage] of STAGES.entries()) renderColumn($("wall").children[index], stage);
  tracks = gapsToKeepClear();
  handoffs.showCaptions(room);
  sync($("teams"), [...teams.values()], (team) => team.profile, createTeam, updateTeam);
  const lead = leadAtDoor(), count = office.questions.length;
  $("lead").hidden = !lead;
  if (lead) {
    setText($("lead").firstElementChild, `! ${count}`);
    $("lead").setAttribute("aria-label", `${teams.get(lead.profile).name}. ${say("header.questions", { n: count })}`);
  }
  drawn = -1;
}

function renderHeader() {
  const bots = new Set(office.jobs.map((job) => job.profile)).size;
  setText($("summary"), say("header.working", { bots, jobs: office.jobs.length }));
  $("summary").classList.remove("bad");
  $("ask").hidden = !office.questions.length;
  setText($("ask"), say("header.questions", { n: office.questions.length }));
  signals.renderAlerts(office.signals);
  renderReplay();
  const used = new Set(office.cards.map((card) => card.board));
  sync($("projects"), office.boards.filter((board) => used.has(board.slug) || !board.ok), (board) => board.slug,
    () => make("li"), (item, board) => {
      setText(item, board.name);
      item.classList.toggle("bad", !board.ok);
      item.title = board.ok ? "" : say("header.unreadable", { name: board.name });
      item.style.setProperty("--paper", colorOf(board.slug));
    });
}

function renderColumn(column, stage) {
  const cards = office.cards.filter((card) => card.stage === stage);
  setText(column.querySelector("h2"), `${say(`stage.${stage}`)} ${cards.length}`);
  const fits = cards.length <= room.slots;
  const items = fits ? cards : [...cards.slice(0, room.slots - 1), { more: cards.length - room.slots + 1 }];
  sync(column.querySelector(".papers"), items, (item) => item.id ?? "more",
    (item) => (item.more ? button("paper more", () => openPanel({ kind: "stage", stage })) : createPaper()), (element, item) => {
      if (item.more) {
        setText(element, `+${item.more}`);
        element.setAttribute("aria-label", say("stage.more", { n: item.more, stage: say(`stage.${stage}`) }));
      } else updatePaper(element, item, travelling.has(item.id) || Boolean(workerOf(item.id)));
    });
}

function createPaper() {
  const paper = button("paper", () => openPanel({ kind: "card", card: paper.dataset.card }));
  paper.append(make("span", "ticket"), make("span", "title"));
  return paper;
}

function updatePaper(paper, card, away) {
  const color = colorOf(card.board);
  paper.dataset.card = card.id;
  paper.style.setProperty("--paper", color);
  paper.style.setProperty("--text", inkOn(color));
  setText(paper.firstElementChild, shortTicket(card.ticket));
  setText(paper.lastElementChild, shortTitle(card.title));
  paper.classList.toggle("blocked", card.blocked);
  paper.classList.toggle("away", away);
  paper.title = card.title;
  const label = say("card.label", { title: card.title, project: boardOf(card.board)?.name, stage: say(`stage.${card.stage}`) });
  paper.setAttribute("aria-label", card.blocked ? `${label} ${say("card.blocked")}` : label);
}

let tracks = [];
const hasOwnGap = (person) => person.job?.workshop || person.fromSpareSeat;

/** Where somebody walks past texts now, and where somebody in work clothes is going to. */
const gapsToKeepClear = () => gapsOf(people.filter((person) => person.place === "moving" || hasOwnGap(person)));

function gapsOf(walkers) {
  return walkers.flatMap((person) => {
    const move = [...moves].find((move) => move.person === person);
    const seats = hasOwnGap(person) ? [person.seat, person.sits].filter((seat) => seat !== undefined) : [];
    const here = person.place === "moving" ? [() => ({ x: person.x, y: person.y + art.PERSON_H + 1 })] : [];
    return [...move?.way ?? [], ...here, ...seats.map((seat) => gapBeside(person.profile, seat))].map((point) => point())
      .filter(({ y }) => y > room.walkY).map(({ x, y }) => ({ line: Math.round((x + 4 - room.x0) / room.cell), y }));
  });
}

const isTrack = (line, y) => tracks.some((track) => track.line === line && track.y > y);

function createTeam({ profile }) {
  const area = make("section", "team"), openTeam = () => openPanel({ kind: "team", profile });
  const sign = button("sign", openTeam);
  sign.append(make("span", "name"), make("span", "count"));
  const more = button("more", openTeam);
  more.append(make("span"), make("span", "helping"));
  area.append(sign, more, make("div", "seats"));
  return area;
}

function updateTeam(element, { profile, name }) {
  const area = room.areas[profile], jobs = jobsOf(profile), count = say("team.jobs", { n: jobs.length });
  const seated = present(profile).filter((person) => person.seat !== undefined).sort((a, b) => a.seat - b.seat);
  // A chat in a meeting has nobody at a desk, so only its subagents have to be counted here.
  const isAway = (job) => people.some((person) => person.meeting && person.job === job);
  const seatless = jobs.filter((job) => (isAway(job) ? job.helpers.length : !seated.some((person) => person.job === job))), hidden = seatless.length;
  const helping = seatless.reduce((sum, job) => sum + job.helpers.length, 0);
  const [sign, more, seats] = element.children;
  put(element, room.x0 + area.column * room.cell, area.y, area.across * room.cell, area.h);
  const inner = Array.from({ length: area.across }, (_, index) => index + 1).find((line) => isTrack(area.column + line, area.y));
  const left = isTrack(area.column, area.y) ? 5 : 3, edge = isTrack(area.column + area.across, area.y) ? 5 : 3;
  const right = inner ? inner * room.cell - 5 : area.across * room.cell - edge;
  Object.assign(sign.style, { left: `${left * room.size}px`, maxWidth: `${(right - left - (helping ? 26 : 0)) * room.size}px` });
  more.style.right = `${edge * room.size}px`;
  setText(sign.firstElementChild, name);
  setText(sign.lastElementChild, jobs.length > 1 ? count : "");
  sign.setAttribute("aria-label", `${name}. ${jobs.length > 1 ? count : activityOf(jobs[0])}`);
  more.hidden = !hidden;
  setText(more.firstElementChild, `+${hidden}`);
  setText(more.lastElementChild, helping ? `+${helping}` : "");
  more.title = helping ? say("team.moreHelpers", { name, n: hidden, helpers: helping }) : say("team.more", { name, n: hidden });
  more.setAttribute("aria-label", more.title);
  sync(seats, seated, (person) => person.key, createSeat, updateSeat);
}

function openJob({ job, profile }) {
  openPanel(job?.card ? { kind: "card", card: job.card } : { kind: job ? "chats" : "team", profile });
}

function createSeat(person) {
  const seat = make("div", "seat"), words = make("span", "words");
  const worker = button("worker", () => openJob(person));
  words.append(make("span", "ticket"), make("span", "title"));
  worker.append(make("span", "bubble"), words);
  seat.append(worker, createPaper(), make("div", "helpers"));
  return seat;
}

/** The line under a desk without a card. */
function whereabouts({ job, place, away, meeting }) {
  if (meeting) return say("team.inMeeting");
  if (job) return job.card ? "" : chatName(job);
  if (place === "door") return say("team.atDoor");
  return away ? say("team.onBreak") : "";
}

function updateSeat(seat, person) {
  const { profile } = person, job = person.meeting ? null : person.job, area = room.areas[profile], spot = spotOf(profile, person.seat);
  const card = job?.card && cardOf(job.card), [worker, paper, places] = seat.children;
  const [bubble, words] = worker.children, [ticket, title] = words.children;
  put(seat, spot.x + 1 - room.x0 - area.column * room.cell, spot.y - area.y, room.cell - 2, art.ROW - 1);
  seat.style.setProperty("--desk", `${(spot.desk - spot.x) * room.size}px`);
  seat.dataset.card = job?.card ?? "";
  const line = area.column + (person.seat % room.wide);
  seat.classList.toggle("narrow", isTrack(line, spot.y) || isTrack(line + 1, spot.y));
  bubble.className = `bubble ${delegates(job) ? "delegate" : job?.activity ?? "idle"}`;
  bubble.hidden = !job && person.place !== "desk";
  setText(bubble, delegates(job) || ownActivityOf(job));
  setText(ticket, card ? card.ticket : "");
  const about = card ? shortTitle(card.title) : whereabouts(person);
  setText(title, besides(job) || about);
  title.classList.toggle("besides", Boolean(besides(job)));
  worker.setAttribute("aria-label", `${ticket.textContent} ${about || teams.get(profile).name}. ${activityOf(job)}`.trim());
  paper.hidden = !card;
  if (card) updatePaper(paper, card, travelling.has(card.id));
  const others = helpers.render(places, person, teams.get(profile).name, () => openJob(person));
  seat.classList.toggle("helped", person.helpers.size > 0);
  seat.classList.toggle("crowded", others > 0);
}

// ---- walking ---------------------------------------------------------------------------------------------------
// People leave their seat through the gap beside it, use the free floor below the wall, and enter the next gap.
// A way is a list of functions, asked again in every frame, so that a new layout only changes where people walk to.

const gapTop = (profile, seat) => () => ({ x: spotOf(profile, seat).gapX, y: room.walkY });
const gapBeside = (profile, seat, hidden = false) => () => {
  const spot = spotOf(profile, seat);
  return { x: spot.gapX, y: spot.sitY, clip: hidden ? spot.top : 0 };
};
/** Below the edge of the floor beside the first desk. Whoever comes out of the area for a hand-off rises there, like a helper. */
const underFloor = (profile) => () => {
  const { gapX, sitY } = spotOf(profile);
  return { x: gapX, y: sitY + art.PERSON_H, clip: sitY + art.PERSON_H };
};

function waySeat(profile, seat) {
  return [gapTop(profile, seat), gapBeside(profile, seat), () => {
    const spot = spotOf(profile, seat);
    return { x: spot.sitX, y: spot.sitY, clip: spot.top };
  }];
}

/** Somebody whose break ended on the way may still be between the own seat and the gap beside it. */
function behindDesk({ place, x, y }, { gapX, sitX, sitY }) {
  return place === "moving" && y === sitY && x > gapX && x <= sitX;
}

function wayOut(person) {
  if (person.place === "desk" || behindDesk(person, spotOf(person.profile, person.sits)))
    return [gapBeside(person.profile, person.sits, true), gapTop(person.profile, person.sits)];
  if (person.place === "area") return [() => ({ ...gapTop(person.profile, 0)(), clip: underFloor(person.profile)().clip })];
  return [() => ({ x: person.x, y: room.walkY })];
}

function wayHome(person) {
  const spot = spotOf(person.profile, person.seat), way = waySeat(person.profile, person.seat);
  if (behindDesk(person, spot)) return way.slice(2);
  if (person.place === "moving" && person.x === spot.gapX && person.y > room.walkY) return way.slice(1);
  return [...wayOut(person), ...way];
}

function lengthOf(from, way) {
  let length = 0;
  for (const point of way.map((step) => step())) {
    length += Math.hypot(point.x - from.x, point.y - from.y);
    from = point;
  }
  return length;
}

/** Resolves to true at the end of the way, or to false when somebody stopped it. */
function walk(person, way, { sad = false, hurry = false } = {}) {
  const spot = spotOf(person.profile, person.sits);
  const wait = person.place === "gate" ? Math.max(0, ...[...moves].map((move) => move.wait + DOOR_SECONDS)) : -Infinity;
  if (person.place === "desk") Object.assign(person, { x: spot.sitX, y: spot.sitY });
  else if (person.place === "area") Object.assign(person, underFloor(person.profile)());
  else if (person.place !== "moving") Object.assign(person, standing(person.place, person.stand));
  Object.assign(person, { place: "moving", clip: 0, face: 0, end: way.at(-1) });
  if (still.matches) {
    Object.assign(person, way.at(-1)(), { clip: 0 });
    render();
    return Promise.resolve(true);
  }
  const length = lengthOf(person, way);
  const speed = hurry ? Math.max(90, length) : Math.max(45, length / 5) * (sad ? 0.55 : 1);     // in a hurry: one second
  const pace = hurry ? 60 : sad ? 280 : 130;
  return new Promise((done) => {
    moves.add({ person, way: [...way], speed, pace, sad, hurry, wait, done });
    render();         // after that, because a new layout moves everybody along
  });
}

function fly(from, to, file, show) {
  if (still.matches) return Promise.resolve();
  return new Promise((done) => flights.add({ from, to, file, show, age: 0, done }));
}

/** Resolves after some seconds on the clock of the page. `step` gets a number that goes from 0 to 1 in this time. */
function pause(seconds, show, step = () => {}) {
  return new Promise((done) => pauses.add({ seconds, show, step, age: 0, done }));
}

// ---- hand-offs -------------------------------------------------------------------------------------------------

function centerOf(element) {
  const box = element.getBoundingClientRect(), scene = $("scene").getBoundingClientRect();
  return {
    x: (box.left + box.width / 2 - scene.left) / room.size - 3, y: (box.top + box.height / 2 - scene.top) / room.size - 2,
  };
}

const columnOf = (stage) => $("wall").children[STAGES.indexOf(stage)];
const columnSpot = (stage) => centerOf(columnOf(stage).querySelector("h2"));
const handSpot = (person) => () => ({ x: person.x + 6, y: person.y + 6 });
const deskSpot = (profile, seat) => () => ({ x: spotOf(profile, seat).desk + 9, y: spotOf(profile, seat).top + 3 });

/** Where the records say the paper is: on a worker's desk, on the wall, or behind the "+N" of its column. */
const paperSpot = (id, stage) => () => {
  const worker = workerOf(id);
  if (worker) return deskSpot(worker.profile, worker.seat)();
  const column = columnOf(cardOf(id)?.stage ?? stage);
  const paper = [...column.querySelectorAll(".paper")].find((element) => element.dataset.card === id);
  return centerOf(paper ?? column.querySelector(".more") ?? column.querySelector("h2"));
};

/** Another hand-off of the same card is waiting, and goes on from where this one ends. */
const goesOn = (card) => travelling.get(card) > 1;
/** The columns of the wall that a card comes from and goes to. */
const WAYS = { review_requested: ["development", "review"], changes_requested: ["review", "waiting"], completed: ["review", "done"] };
const under = (stage) => () => columnSpot(stage).x + 3;

/** The left edge of somebody, wherever they are. */
function leftOf(person) {
  if (person.place === "moving") return person.x;
  if (person.place === "desk" || person.place === "area") return spotOf(person.profile, person.sits).gapX;
  return standing(person.place, person.stand).x;
}

/** Somebody of this bot for a hand-off: who has the card, who has no work, or else a worker who comes out of the area. */
function someoneOf(profile, card, other) {
  if (!teams.has(profile)) return undefined;
  const isOther = (person) => person !== other;
  return present(profile).find((person) => person.job?.card === card && isOther(person))
    ?? present(profile).find((person) => !person.job && !person.errand && isOther(person))
    ?? join(profile, undefined, { errand: card, visits: true });
}

/** Whoever has subagents on their way back stays until these have handed over their slips. */
const untilHelpersAreBack = (person) => (helpers.areBack(person) ? undefined : new Promise((done) => waits.add({ person, done })));

/** The first half of a hand-off, up to the moment when `taker` has the file, or when it is on the wall. */
async function bring({ event, file, giver, taker, again }, show) {
  const { card, kind } = event, [start, end] = WAYS[kind];
  const goal = again ? () => columnSpot(end) : paperSpot(card, end);
  const middle = giver && taker ? () => leftOf(taker) + 4 : under(giver ? end : start);
  await Promise.all([giver, taker].filter(Boolean).map(untilHelpersAreBack));
  const scene = await handoffs.openScene(show, middle, handoffs.captionOf(event, again), () => room);
  const reveal = () => {
    scene.shown = true;
    handoffs.showCaptions(room);
  };
  const goTo = async (person, side) => {
    const spot = () => ({ x: handoffs.middleOf(scene) + side * APART - 4, y: room.walkY });
    if (await walk(person, [...wayOut(person), spot])) person.face = -side;
    reveal();
  };
  try {
    if (show.over) return;
    if (giver && taker) {
      const side = leftOf(giver) <= leftOf(taker) ? -1 : 1;
      giver.file = file;
      await Promise.all([goTo(giver, side), goTo(taker, -side)]);
      if (!show.over) await handOver(show, file, giver, taker);
    } else if (giver) {
      giver.file = file;
      await goTo(giver, 0);
      if (scene.caption) await pause(still.matches ? 3.5 : 1.5, show);
      if (show.over) return;
      giver.file = null;
      if (kind === "completed" || !goesOn(card)) await fly(handSpot(giver), goal, file, show);
    } else if (taker && kind === "changes_requested") {
      await goTo(taker, 0);
      await pause(still.matches ? 3.5 : 1, show);
      taker.file = file;
    } else {
      reveal();
      await fly(() => columnSpot(start), taker ? deskSpot(taker.profile, taker.seat) : goal, file, show);
      await pause(still.matches ? 3.5 : 1.5, show);
      if (taker) await pinUp(event, taker, again);
    }
    if (kind === "completed" && !still.matches && !show.over) bursts.add(new art.Confetti(goal().x + 3, goal().y));
  } finally {
    handoffs.closeScene(scene);
    handoffs.showCaptions(room);
  }
}

/** Face to face: the file goes from hand to hand. With reduced motion only the result is there, for a moment. */
async function handOver(show, file, giver, taker) {
  if (!still.matches) {
    await pause(0.7, show);
    if (show.over) return;
    giver.file = null;
    await pause(0.9, show, (part) => (show.passing = { file, giver, taker, part }));
    show.passing = null;
    if (show.over) return;
  }
  giver.file = null;
  taker.file = file;
  await pause(still.matches ? 3.5 : 1, show);
}

/** The second half: `taker` sits down with the file. Without a seat they bring it to the wall, or in a replay out of sight. */
async function keep({ event, file, taker, again }, show) {
  if (!taker?.file) return;
  const { card, kind } = event, end = WAYS[kind][1], home = taker.leaving ? undefined : taker.seat;
  if (home !== undefined) {
    taker.returnsTo = home;
    const sat = await walk(taker, [...wayOut(taker), ...waySeat(taker.profile, home)], { sad: kind === "changes_requested" });
    taker.returnsTo = undefined;
    if (sat) Object.assign(taker, { place: "desk", sits: home, file: null });
    if (sat) await pinUp(event, taker, again);
  } else if (again) {
    if (await walk(taker, [...wayOut(taker), gapTop(taker.profile, 0), underFloor(taker.profile)])) taker.place = "area";
  } else if (!goesOn(card)) {
    const scene = await handoffs.openScene(show, under(end), null, () => room);
    if (!show.over && await walk(taker, [...wayOut(taker), () => ({ x: handoffs.middleOf(scene) - 4, y: room.walkY })])) {
      taker.file = null;
      await fly(handSpot(taker), paperSpot(card, end), file, show);
    }
    handoffs.closeScene(scene);
  }
}

/** Until the records give the card to whoever got it, its paper hangs on the wall. */
async function pinUp({ card, kind, board }, taker, again) {
  if (again || workerOf(card) === taker || goesOn(card)) return;
  await fly(deskSpot(taker.profile, taker.sits), paperSpot(card, WAYS[kind][1]), { color: colorOf(board) });
}

/** Whoever helped with a hand-off goes back to their own things. */
function letGo(person, show) {
  Object.assign(person, { file: null, face: 0 });
  show.cast = show.cast.filter((other) => other !== person);
  if (person.errand) Object.assign(person, { errand: "", leaving: true });
  settle(person);
}

const shows = new Set();            // {cast, passing, over} for each hand-off: who is still in it, and the file between two hands

const isInHandoff = (person) => [...shows].some(({ cast }) => cast.includes(person));

/**
 * Both halves, each when everybody in it is free. The giver has other things to do as soon as the file is given away, but
 * no worker of these two bots begins the next hand-off before this one is over.
 */
function perform(scene, show) {
  const { event, giver, taker, again } = scene, bots = event.kind === "completed" ? [event.from] : [event.from, event.to];
  const needs = [event, ...(again ? [] : [event.card]), ...bots.filter(Boolean).map((profile) => `bot ${profile}`)];
  show.cast = [giver, taker].filter(Boolean);
  shows.add(show);
  for (const person of show.cast) {
    callBack(person);
    if (person.away) settle(person);
  }
  queue([...needs, ...show.cast], () => bring(scene, show)).then(() => giver && letGo(giver, show));
  return queue([...needs, taker].filter(Boolean), () => show.over || keep(scene, show)).then(() => {
    shows.delete(show);
    if (taker) letGo(taker, show);
  });
}

const fileOf = ({ board, kind }) => ({ color: colorOf(board), returned: kind === "changes_requested" });

function tell(event, again) {
  const [from, to] = [event.from, event.to].map((profile) => teams.get(profile)?.name ?? profile);
  const text = say(`log.${event.kind}`, { from, to, card: shortTitle(event.title) });
  $("log").append(make("p", "", again ? `${say("handoff.again", { time: clock(event.at) })}. ${text}` : text));
  while ($("log").children.length > 20) $("log").firstElementChild.remove();
}

/** Hand-offs that happened since the last look. The first look at a board only remembers where it stands. */
function newHandoffs() {
  const fresh = office.handoffs.filter((event) => seen.has(event.board) && event.event > seen.get(event.board));
  for (const [board, newest] of Object.entries(office.cursors)) seen.set(board, newest);
  return fresh;
}

function play(event, seenGiver) {
  // Everybody is chosen here, once: the jobs may change while the file is on its way. Work ends their break.
  const giver = seenGiver ?? someoneOf(event.from, event.card);
  let taker;
  if (event.kind === "changes_requested" || (event.kind === "review_requested" && giver)) taker = someoneOf(event.to, event.card, giver);
  else if (event.kind === "review_requested") taker = workerAt(event.card, event.to) ?? restingOf(event.to);
  playing++;
  travelling.set(event.card, (travelling.get(event.card) ?? 0) + 1);
  tell(event);
  perform({ event, file: fileOf(event), giver, taker }, {}).then(() => {
    playing--;
    const left = travelling.get(event.card) - 1;
    if (left) travelling.set(event.card, left);
    else travelling.delete(event.card);
    render();
    for (const person of [...people]) settle(person);
    if (!playing) replayNext();
  });
}

// ---- missed hand-offs ------------------------------------------------------------------------------------------

function renderReplay() {
  const count = handoffs.missed().length, { left, total } = replaying ?? {};
  $("replay").hidden = !count && !replaying;
  setText($("replay"), replaying ? say("handoff.stop", { n: total - left.length + 1, total }) : say("handoff.missed", { n: count }));
}

function toggleReplay() {
  if (replaying) {
    replaying.stopped = true;
    interrupt();
  } else {
    const all = handoffs.missed(), left = all.slice(-REPLAYS);
    replaying = { left, total: left.length, older: all.slice(0, -REPLAYS), show: null, stopped: false };
  }
  replayNext();
}

/** Shows the next one, unless a new hand-off is on its way: that one goes first, and the end of it calls this again. */
function replayNext() {
  if (!replaying || replaying.show || (playing && !replaying.stopped)) return;
  const { left, older, stopped } = replaying;
  if (stopped || !left.length) {
    if (!stopped) handoffs.markSeen(older);
    replaying = null;
    return renderHeader();
  }
  const [event] = left, show = {}, giver = extraOf(event.from), taker = event.kind === "completed" ? undefined : extraOf(event.to, giver);
  replaying.show = show;
  renderHeader();
  tell(event, true);
  perform({ event, file: fileOf(event), giver, taker, again: true }, show).then(() => {
    replaying.show = null;
    if (!show.over) handoffs.markSeen([left.shift()]);
    replayNext();
  });
}

/** Nobody is taken from their work for something that is over. */
function extraOf(profile, other) {
  if (!teams.has(profile)) return undefined;
  const isFree = (person) => person !== other && person.place === "desk" && withoutWork(person) && !queues.has(person);
  return present(profile).find(isFree) ?? join(profile, undefined, { errand: "replay", visits: true });
}

/** If the replay goes on later, it begins with the same hand-off. */
function interrupt() {
  if (replaying?.show) cancel(replaying.show);
}

/** Ends a hand-off at once, wherever it has got to. Its card is then where the records say. */
function cancel(show) {
  if (show.over) return;
  Object.assign(show, { over: true, passing: null });
  const parts = [...[...moves].filter(({ person }) => show.cast.includes(person)), ...[...flights, ...pauses].filter((part) => part.show === show)];
  for (const part of parts) {
    for (const list of [moves, flights, pauses]) list.delete(part);
    part.done(false);
  }
}

function apply(next) {
  const first = !office;
  office = next;
  const fresh = newHandoffs().filter(({ board }) => handoffs.isWatched(board, office)), free = MAX_PLAYS - playing - lines.riding(travelling);
  const riders = new Set(office.lines.flatMap((run) => run.riders)), passes = ({ card, kind }) => kind === "completed" && riders.has(card);
  // The newest ones are played, and before all others the one that sends a train to the flag.
  const newest = [...fresh].sort((a, b) => passes(a) - passes(b)).slice(Math.max(0, fresh.length - free));
  const chosen = fresh.filter((event) => newest.includes(event));
  const unread = new Set(office.boards.filter(({ ok }) => !ok).map(({ slug }) => slug));
  lines.follow(office.lines, office.now, new Map(chosen.map(({ card, kind }) => [card, kind])), free - chosen.length, unread);
  handoffs.takeNote(office);
  for (const id of meetings.follow(office.meetings ?? [], unread)) endMeeting(id);
  // Whoever gives a file away is found before the new state takes the job off them. After several hand-offs at once
  // the giver may be a bot that was never seen with the card. Then somebody else of that bot brings it.
  const givers = chosen.map(({ card, from }) => people.find((person) => person.job?.card === card && person.profile === from));
  seatPeople(first);
  if (first) {
    const lead = leadAtDoor();
    if (lead) lead.place = "door";
  }
  for (const person of people) if (!withoutWork(person)) callBack(person);
  if (chosen.length || replaying?.show?.cast.some((person) => person.job)) interrupt();
  chosen.forEach((event, index) => play(event, givers[index]));
  render();
  for (const person of [...people]) settle(person);
  fillPanel();
}

// ---- idle life -------------------------------------------------------------------------------------------------
// What bots without work and the cat do. None of it comes from a record, so none of it may look like work.

const REMEMBERED = "pixel-office-idle-life";
const dice = random(new URLSearchParams(location.search).get("seed") ?? Date.now());
const kinds = new Bag(Object.keys(BREAKS)), places = new Bag(["nap", "desk"]);
const cat = { at: { nap: "cushion" }, goal: null, x: 0, y: 0, left: false, until: 5 };
const catMove = { person: cat, way: [], speed: 0 };
let lively = true;                  // the switch in the header
let idleClock = 0;                  // seconds that this page was open and visible
let nextBreak = 3;

/** Numbers from 0 to 1 that are the same for the same seed. */
function random(seed) {
  let state = Number(seed) | 0;
  return () => {
    state = (state + 0x6d2b79f5) | 0;
    let mixed = Math.imul(state ^ (state >>> 15), 1 | state);
    mixed = (mixed + Math.imul(mixed ^ (mixed >>> 7), 61 | mixed)) ^ mixed;
    return ((mixed ^ (mixed >>> 14)) >>> 0) / 2 ** 32;
  };
}

function shuffled(items) {
  return items.map((item) => [dice(), item]).sort(([a], [b]) => a - b).map(([, item]) => item);
}

/** Gives out everything once in a random order before anything comes again. What is not possible now is left out. */
function Bag(items) {
  let left = [];
  this.draw = (possible) => {
    if (!left.some(possible)) left = shuffled(items);
    const index = left.findIndex(possible);
    return index < 0 ? undefined : left.splice(index, 1)[0];
  };
}

const withoutWork = (person) => !person.job && !person.errand && !person.leaving && !person.helpers.size && person !== leadAtDoor();
const isNear = (profile, seat) => spotOf(profile, seat).y - room.wall < NEAR;
const onBreak = (person) => person.rest || person.away === "break";

/** Work ends a break: the next settle() is a run to the desk. */
function callBack(person) {
  if (!onBreak(person)) return;
  endBreak(person);
  if (person.away) person.away = "called";
}

/** Stops a break wherever it has got to. The next settle() brings the person home from there. */
function endBreak(person) {
  const move = person.away && [...moves].find((item) => item.person === person);
  if (move) {
    moves.delete(move);
    move.done(false);
  }
  if (person.place === "break") Object.assign(person, standing("break", person.stand), { place: "moving" });
  Object.assign(person, { rest: "", stand: "", end: null });
}

function startBreak() {
  const free = shuffled(people.filter((person) => withoutWork(person) && person.place === "desk" && !person.rest && !queues.has(person)));
  const near = free.filter((person) => isNear(person.profile, person.seat));
  const kind = kinds.draw((name) => {
    const { stands } = BREAKS[name];
    if (name === "plant" && !room.furniture.plant) return false;
    return stands.length ? near.length >= stands.length && stands.every((stand) => !people.some((person) => person.stand === stand))
      : free.length > 0;
  });
  if (!kind) return;
  const { seconds, stands } = BREAKS[kind];
  if (!stands.length) return Object.assign(free[0], { rest: kind, until: idleClock + seconds });
  stands.forEach((stand, index) => {
    Object.assign(near[index], { rest: kind, stand, until: Infinity });
    settle(near[index]);
  });
  poll();         // and from now on more often
}

function stepBreaks() {
  for (const person of people) {
    if (!person.rest) continue;
    const other = people.find((item) => item !== person && item.rest === "chat"), alone = person.rest === "chat" && !other;
    if (person.rest === "chat" && other?.place === "moving") person.until = idleClock + BREAKS.chat.seconds;      // wait
    if (idleClock < person.until && !alone) continue;
    endBreak(person);
    settle(person);
  }
  if (idleClock < nextBreak) return;
  nextBreak = idleClock + 5 + dice() * 6;
  startBreak();
}

const atWork = (profile, seat) => people.find((person) => person.profile === profile && person.place === "desk"
  && person.sits === seat && person.job && person.job.activity !== "quiet" && !person.job.workshop);     // no cat under a hammer

/** From the free floor to a place of the cat. It climbs a desk from the gap beside it and lies down on the keyboard. */
function catWay({ nap, profile, seat }) {
  if (nap) return [() => ({ x: napSpot(nap).x, y: room.catY }), () => napSpot(nap)];
  const gap = () => spotOf(profile, seat).gapX - 1, top = () => spotOf(profile, seat).top - art.CAT.h;
  return [() => ({ x: gap(), y: room.catY }), () => ({ x: gap(), y: top() }), () => ({ x: spotOf(profile, seat).desk + 11, y: top() })];
}
const napSpot = (nap) => room.naps[nap] ?? room.naps.cushion;

function stepCat(seconds) {
  if (cat.goal) {
    const { x } = cat;
    if (advance(catMove, seconds)) {
      if (cat.x !== x) cat.left = cat.x < x;
      return;
    }
    Object.assign(cat, { at: cat.goal, goal: null, until: idleClock + CAT_SECONDS });
    drawn = -1;
  }
  const { profile, seat, nap } = cat.at;
  if (idleClock < cat.until && (nap || atWork(profile, seat))) return;
  const desks = people.filter((person) => atWork(person.profile, person.sits) === person && !person.helpers.size
    && isNear(person.profile, person.sits) && !(person.profile === profile && person.sits === seat));
  const naps = Object.keys(room.naps).filter((name) => name !== nap);
  const kind = places.draw((name) => (name === "desk" ? desks : naps).length > 0);
  cat.until = idleClock + CAT_SECONDS;
  if (!kind) return;
  const desk = shuffled(desks)[0], goal = kind === "desk" ? { profile: desk.profile, seat: desk.sits } : { nap: shuffled(naps)[0] };
  const start = catWay(cat.at), way = [...start.slice(0, -1).reverse(), ...catWay(goal)];
  Object.assign(cat, start.at(-1)(), { goal });
  Object.assign(catMove, { way, speed: Math.max(28, lengthOf(cat, way) / 12) });
  drawn = -1;
}

/** Everybody back to their desk at once: the switch is off, or the system asks for less motion. */
function calmDown() {
  for (const person of people)
    if (onBreak(person)) {
      endBreak(person);
      settle(person);
    }
  Object.assign(cat, { at: { nap: "cushion" }, goal: null, until: idleClock + CAT_SECONDS });
  catMove.way = [];
  drawn = -1;
}

function listenIdle() {
  const box = $("idle");
  try {
    lively = localStorage.getItem(REMEMBERED) !== "off";
  } catch { /* a browser without storage forgets the choice */ }
  box.checked = lively;
  box.addEventListener("change", () => {
    lively = box.checked;
    try {
      localStorage.setItem(REMEMBERED, lively ? "on" : "off");
    } catch { /* as above */ }
  });
}

// ---- animation -------------------------------------------------------------------------------------------------

let last = 0, drawn = -1, movingDrawn = false, idled = false;

function frame(now) {
  requestAnimationFrame(frame);
  if (!room) return;
  // With reduced motion everything that is on its way arrives in this frame.
  const passed = Math.min(0.1, (now - last) / 1000), seconds = still.matches ? Infinity : passed, tick = still.matches ? 0 : Math.floor(now / 130);
  last = now;
  const idling = lively && !still.matches;
  if (idling) {
    idleClock += seconds;
    stepBreaks();
    stepCat(seconds);
  } else if (idled) calmDown();
  idled = idling;
  lines.frame(seconds, tick);
  stepPauses(passed);
  for (const person of people) {
    const hasSpareSeat = person.seat === SPARE_SEAT || person.sits === SPARE_SEAT;
    person.fromSpareSeat = hasSpareSeat || (person.fromSpareSeat && person.place !== "desk");
  }
  const helping = stepHelpers(seconds);
  if (tick !== drawn || helping) drawSeated(tick);
  drawn = tick;
  const moving = moves.size || flights.size || bursts.size || cat.goal || people.some((person) => person.place === "moving");
  if (moving || movingDrawn) drawMoving(seconds, now, tick);
  movingDrawn = Boolean(moving);
}

/** These also last their time with reduced motion, so that a caption can be read. */
function stepPauses(seconds) {
  for (const pause of pauses) {
    pause.age = Math.min(1, pause.age + seconds / pause.seconds);
    pause.step(pause.age);
    if (pause.age < 1) continue;
    pauses.delete(pause);
    pause.done(true);
  }
}

/** Subagents on their way. They let everybody pass who walks through the gap beside the desk. */
function stepHelpers(seconds) {
  const count = () => people.reduce((sum, person) => sum + helpers.visible(person).length, 0), before = count();
  let moved = false;
  for (const person of people) {
    if (!person.helpers.size || person.seat === undefined) continue;
    const spot = spotOf(person.profile, person.seat), line = Math.round((spot.x - room.x0) / room.cell);
    const isClear = () => !gapsOf(people.filter(({ place }) => place === "moving")).some((gap) => gap.line === line && gap.y > spot.y);
    moved = helpers.step(person, spot, seconds, isClear) || moved;
  }
  if (count() !== before) render();         // the "+N" changes in the same frame as the figures
  for (const wait of waits) {
    if (!helpers.areBack(wait.person)) continue;
    waits.delete(wait);
    wait.done();
  }
  return moved;
}

/** Whoever has not entered a gap yet waits until the subagents who are already there have left it. New ones wait in turn. */
function isGapBusy({ person, begun }) {
  if (begun && person.y > room.walkY) return false;
  const gaps = gapsOf([person]);
  return people.some((other) => {
    if (!other.helpers.size || other.seat === undefined) return false;
    const spot = spotOf(other.profile, other.seat), line = Math.round((spot.x - room.x0) / room.cell);
    return gaps.some((gap) => gap.line === line && gap.y > spot.y) && helpers.areInGap(other, spot);
  });
}

function drawSeated(tick) {
  const ctx = $("room").getContext("2d");
  ctx.drawImage(backdrop, 0, 0);
  for (const { profile, seats } of teams.values()) {
    const mine = people.filter((person) => person.profile === profile);
    for (let seat = 0; seat < seats; seat++) {
      const spot = spotOf(profile, seat), sitting = mine.find((person) => person.place === "desk" && person.sits === seat);
      const owner = mine.find((person) => person.seat === seat && !person.leaving);
      if (sitting) {
        const activity = sitting.job?.activity ?? "idle", awake = !["idle", "quiet"].includes(activity);
        const beat = tick + Number(sitting.key), hammers = sitting.job?.workshop === "changing";
        art.drawPerson(ctx, lookOf(sitting), spot.sitX, spot.sitY + (awake && beat % 8 < 4 ? 1 : 0),
          { hands: !hammers && ["run", "write"].includes(activity) && beat % 2, nap: sitting.rest === "nap" });
        if (sitting.rest === "nap") art.drawZs(ctx, spot.sitX, spot.sitY, beat);
      }
      for (const person of mine) if (person.seat === seat && person.helpers.size) helpers.draw(ctx, person, spot, tick);
      art.drawDesk(ctx, spot.desk, spot.y, owner?.meeting ? undefined : owner?.job?.activity, tick);
      if (sitting?.job?.workshop === "changing") art.drawHammer(ctx, sitting.look, spot.sitX, spot.sitY, tick);
    }
  }
  for (const person of people)
    if (person.place === "door" || person.place === "break") {
      const { x, y } = standing(person.place, person.stand);
      art.drawPerson(ctx, lookOf(person), x, y);
      if (person.job?.workshop === "changing") art.drawHammer(ctx, person.look, x, y, tick);
      art.HOLDS[person.rest]?.(ctx, x, y, tick);
    }
  if (people.filter((person) => person.place === "break" && person.rest === "chat").length === 2)
    art.drawTalk(ctx, room.furniture.cooler, room.walkY - 1, tick);
  if (lively && !cat.goal) {
    const { x, y } = catWay(cat.at).at(-1)();
    art.drawCat(ctx, x, y, { left: cat.left, nap: cat.at.nap === "cushion", tail: tick % 32 < 4 });
  }
}

/** Which way somebody walks now: -1, 0 or 1 for each axis. */
function directionOf({ person, way }) {
  const { x, y } = way[0]();
  return [Math.sign(x - person.x), Math.sign(y - person.y)];
}

/** Is somebody just ahead who walks the same way? Then this one lets them go on, so that two people never walk as one. */
function isBehind(move) {
  const { person } = move, [right, down] = directionOf(move);
  return [...moves].some((other) => {
    const x = other.person.x - person.x, y = other.person.y - person.y;
    if (other === move || other.wait > 0 || Math.hypot(x, y) >= STEP) return false;
    const [otherRight, otherDown] = directionOf(other);
    return right === otherRight && down === otherDown && (x * right + y * down || person.key - other.person.key) > 0;
  });
}

/** One step along the way. Returns false at its end. */
function advance({ person, way, speed }, seconds) {
  let left = speed * seconds;
  while (way.length) {
    const goal = way[0](), distance = Math.hypot(goal.x - person.x, goal.y - person.y);
    person.clip = goal.clip ?? 0;
    if (distance > left) {
      person.x += ((goal.x - person.x) / distance) * left;
      person.y += ((goal.y - person.y) / distance) * left;
      return true;
    }
    Object.assign(person, { x: goal.x, y: goal.y });
    left -= distance;
    way.shift();
  }
  return false;
}

/** From the left edge of somebody to the file that they hold out to the other one. */
const heldAt = ({ face }) => (face > 0 ? 7 : 1 - art.FILE.w);

function drawMoving(seconds, now, tick) {
  const ctx = $("moving").getContext("2d");
  ctx.clearRect(0, 0, room.w, room.h);
  const walking = new Map();
  for (const move of moves) {
    walking.set(move.person, move);
    move.wait -= seconds;
    if (move.wait > 0 || (!still.matches && ((!move.hurry && isBehind(move)) || isGapBusy(move)))) {
      move.person.clip = move.way[0]().clip ?? 0;
      continue;
    }
    move.begun = true;
    if (advance(move, seconds)) continue;
    moves.delete(move);
    move.done(true);
  }
  const drawWalker = (person) => {
    const move = walking.get(person);
    if (move?.wait > 0) return;           // still outside
    ctx.save();
    if (person.clip) {          // behind the desk only the upper half shows
      ctx.beginPath();
      ctx.rect(0, 0, room.w, person.clip);
      ctx.clip();
    }
    art.drawPerson(ctx, lookOf(person), person.x, person.y,
      move ? { step: Math.floor(now / move.pace), sad: move.sad } : { face: person.face });
    if (person.file) art.drawFile(ctx, person.x + (person.face ? heldAt(person) : -1), person.y + 4, person.file);
    if (person.job?.workshop === "changing") art.drawCarriedHammer(ctx, person.look, person.x, person.y, tick);
    ctx.restore();
  };
  // Those who hand something over come last, so that nobody who walks past covers the file.
  const walkers = people.filter((person) => person.place === "moving").sort((a, b) => Math.abs(a.face) - Math.abs(b.face));
  walkers.filter((person) => !person.job?.workshop).forEach(drawWalker);
  if (cat.goal) art.drawCat(ctx, cat.x, cat.y, { left: cat.left, step: Math.floor(now / 140) });
  walkers.filter((person) => person.job?.workshop).forEach(drawWalker);       // nobody covers the hammer
  for (const { passing } of shows) if (passing) {
    const { file, giver, taker, part } = passing, from = giver.x + heldAt(giver), to = taker.x + heldAt(taker);
    art.drawFile(ctx, from + (to - from) * part, giver.y + 4, file);
  }
  for (const flight of flights) {
    flight.age += seconds / 0.6;
    const t = Math.min(1, flight.age), from = flight.from(), to = flight.to();
    art.drawFile(ctx, from.x - 1 + (to.x - from.x) * t, from.y - 1 + (to.y - from.y) * t - Math.sin(t * Math.PI) * 8, flight.file);
    if (t === 1) {
      flights.delete(flight);
      flight.done();
    }
  }
  for (const burst of bursts) if (!burst.draw(ctx, seconds)) bursts.delete(burst);
}

// ---- panels ----------------------------------------------------------------------------------------------------

let panel = null;                   // what the side panel shows: {kind, ...}

function openPanel(what) {
  panel = what;
  $("panel-title").textContent = "";
  $("panel-body").replaceChildren();
  if ($("panel").open) $("close").focus();
  else $("panel").showModal();
  fillPanel();
}

async function fillPanel() {
  const what = panel;
  if (!what) return;
  const body = make("div");
  const title = await PANELS[what.kind](body, what).catch(() => {
    body.append(make("p", "", say("panel.busy")));
    return $("panel-title").textContent;
  });
  if (panel !== what) return;       // closed or replaced in the meantime
  setText($("panel-title"), title);
  const old = $("panel-body").firstElementChild, controls = (element) => [...element.querySelectorAll("button, a")];
  if (old?.isEqualNode(body)) return;
  const focused = old ? controls(old).indexOf(document.activeElement) : -1;
  $("panel-body").replaceChildren(body);
  if (focused >= 0) (controls(body)[focused] ?? $("close")).focus();
}

function section(body, name, rows) {
  if (name) body.append(make("h3", "", say(name)));
  if (!rows.length) return body.append(make("p", "", say("panel.nothing")));
  const list = make("ul");
  for (const [text, note] of rows) {
    const item = make("li");
    item.append(text, make("small", "", note));
    list.append(item);
  }
  body.append(list);
}

function link(text, what) {
  const element = button("link", () => openPanel(what));
  element.textContent = text;
  element.dataset.opens = what.card ?? what.profile;      // two links with the same text are still not the same
  return element;
}

const cardLink = (id, title) => link(title, { kind: "card", card: id });

async function recentActivities(body, profile, sessions = []) {
  const query = new URLSearchParams([["profile", profile], ...sessions.map((session) => ["session", session])]);
  const answer = await get(`bot?${query}`).catch(() => null);
  if (answer) section(body, "panel.recent", answer.activities.map(({ activity, at }) => [say(`activity.${activity}`), clock(at)]));
  else body.append(make("h3", "", say("panel.recent")), make("p", "", say("panel.busy")));
}

function helperList(body, { helpers }) {
  if (!helpers.length) return;
  section(body, "panel.helpers", helpers.map((helper) => [activityOf(helper), duration(helper.since)]));
  body.append(make("p", "", say("panel.subagent")));
}

const PANELS = {
  async card(body, { card: id }) {
    const details = await get(`card?${new URLSearchParams({ id })}`);
    const recent = cardOf(id), card = recent ?? lines.stationOf(id), job = office.jobs.find((item) => item.card === id);
    if (card) {
      const stage = say(!recent && card.stage === "done" ? "stop.done" : `stage.${card.stage}`), rows = [["panel.project", boardOf(card.board).name],
        ["panel.stage", card.blocked ? `${stage}, ${say("card.blocked")}` : stage], ["panel.who", card.who || say("panel.nobody")]];
      if (job) rows.push(["panel.doing", activityOf(job)], ["panel.time", duration(job.since)]);
      facts(body, [...rows, ["panel.returned", say("panel.times", { n: details.returned })]]);
    }
    if (details.url) {
      const line = make("p"), ticket = make("a", "", say("panel.ticket", { ticket: details.ticket }));
      Object.assign(ticket, { href: details.url, target: "_blank", rel: "noopener noreferrer" });
      line.append(ticket);
      body.append(line);
    }
    const why = details.reason || (details.gave_up ? say("panel.gaveUp") : "");
    if (details.question) body.append(make("h3", "", say("panel.question")), make("p", "quote", details.question));
    if (why) body.append(make("h3", "", say("panel.why")), make("p", "quote", why));
    if (job) {
      helperList(body, job);
      if (job.session) await recentActivities(body, job.profile, [job.session]);
    }
    section(body, "panel.timeline", details.timeline.map(({ step, who, at }) =>
      [who ? `${say(`step.${step}`)} · ${who}` : say(`step.${step}`), clock(at)]));
    return details.title;
  },

  async chats(body, { profile }) {
    const job = jobsOf(profile).find((item) => !item.card);
    if (!job) return PANELS.team(body, { profile });
    if (job.workshop) body.append(make("p", "", say("panel.workshop")));
    section(body, "", job.chats.map((chat) => [`${chatName({ source: chat.source })} · ${activityOf(chat)}`, duration(chat.since)]));
    helperList(body, job);
    await recentActivities(body, profile, job.chats.map((chat) => chat.session));
    return `${teams.get(profile).name} · ${chatName(job)}`;
  },

  async team(body, { profile }) {
    const jobs = jobsOf(profile).sort((a, b) => b.active - a.active);
    if (jobs.length)
      section(body, "panel.jobs", jobs.map((job) => [
        job.card ? cardLink(job.card, cardOf(job.card)?.title ?? "") : link(chatName(job), { kind: "chats", profile }),
        `${activityOf(job)} · ${duration(job.since)}`]));
    else {
      facts(body, [["panel.doing", activityOf()]]);
      await recentActivities(body, profile);
    }
    return teams.get(profile).name;
  },

  async questions(body) {
    if (!office.questions.length) body.append(make("p", "", say("panel.nothing")));
    for (const { card, title, text, at } of office.questions) {
      const head = make("h3");
      head.append(cardLink(card, title));
      body.append(head, make("p", "quote", text), make("small", "", clock(at)));
    }
    return say("panel.questions");
  },

  said: (body, what) => meetings.saidPanel(body, what, get),
  alerts: async (body) => signals.alertPanel(body, office.signals),
  gauge: async (body, { id }) => signals.gaugePanel(body, office, id),

  async runs(body) {
    section(body, "", lines.others().map((run) => {
      const line = make("a", "", run.title);
      line.href = lines.linkTo(run);
      line.addEventListener("click", () => $("panel").close());
      return [line, lines.summaryOf(run)];
    }));
    return say("run.lines");
  },

  async stage(body, { stage }) {
    const cards = office.cards.filter((card) => card.stage === stage);
    section(body, "", cards.map((card) => [cardLink(card.id, card.title), boardOf(card.board).name]));
    return say(`stage.${stage}`);
  },
};

// ---- start -----------------------------------------------------------------------------------------------------

/** Mark a card and whoever has it, wherever both are shown. */
function light(id) {
  for (const element of $("scene").querySelectorAll("[data-card]"))
    element.classList.toggle("hot", Boolean(id) && element.dataset.card === id);
}

function listen() {
  const scene = $("scene"), under = (event) => light(event.target.closest?.("[data-card]")?.dataset.card);
  scene.addEventListener("pointerover", under);
  scene.addEventListener("focusin", under);
  scene.addEventListener("pointerleave", () => light(""));
  scene.addEventListener("focusout", () => light(""));
  for (const id of ["ask", "lead"]) $(id).addEventListener("click", () => openPanel({ kind: "questions" }));
  $("alerts").addEventListener("click", () => openPanel({ kind: "alerts" }));
  $("replay").addEventListener("click", toggleReplay);
  $("close").addEventListener("click", () => $("panel").close());
  $("panel").addEventListener("click", (event) => event.target === $("panel") && $("panel").close());
  $("panel").addEventListener("close", () => $("panel").open || (panel = null));      // the browser says it late, and it can be open again
  document.addEventListener("visibilitychange", () => {
    handoffs.lookAway();
    if (document.hidden) return;
    handoffs.readMemory();
    if (office) tidy();
    poll();
  });
  let width = innerWidth;
  addEventListener("resize", () => {
    if (!office) return;
    if (innerWidth !== width) tidy();       // a phone also "resizes" when its address bar hides
    width = innerWidth;
    render();
  });
}

let polling = false, timer = 0;

async function poll() {
  if (polling || document.hidden) return;
  polling = true;
  clearTimeout(timer);
  const next = await get("state").catch(() => null);
  polling = false;
  // Somebody on a break needs time to walk back, so the page looks more often for new work.
  timer = setTimeout(poll, people.some((person) => person.away) ? POLL_MS / 2 : POLL_MS);
  if (next) return apply(next);
  setText($("summary"), say("header.offline"));
  $("summary").classList.add("bad");
}

async function start() {
  const about = await get("text");
  speak(about);
  document.title = $("title").textContent = about.title;
  $("close").setAttribute("aria-label", say("panel.close"));
  $("summary").textContent = say("header.loading");
  $("idle").after(say("header.idle"));
  $("lead").append(make("span"));
  for (const stage of STAGES) {
    const column = make("section", "column");
    column.dataset.stage = stage;
    column.append(make("h2"), make("div", "papers"));
    $("wall").append(column);
  }
  listen();
  listenIdle();
  handoffs.readMemory();
  handoffs.listenMemory(() => office && renderHeader());
  lines.start({
    colorOf, lookOf: (profile) => teams.get(profile)?.look ?? art.looksOf(profile),
    openCard: (card) => openPanel({ kind: "card", card }), openRuns: () => openPanel({ kind: "runs" }),
  });
  meetings.start({
    lookOf: (profile) => teams.get(profile)?.look ?? art.looksOf(profile), nameOf: (profile) => teams.get(profile)?.name ?? profile,
    boardOf, colorOf, duration, openPanel, get lead() { return office.lead; },
  }, about.conclusions);
  await poll();
  lines.readAddress();
  meetings.readAddress();
  requestAnimationFrame(frame);
}

start();
