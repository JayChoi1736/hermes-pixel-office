// The office page. It polls /state, seats everybody, and plays each hand-off that happens while the page is open.
// Card text only ever reaches the page through textContent.
import * as art from "./scene.js";

const POLL_MS = 2000;
const MAX_PLAYS = 3;                // hand-offs that may be on their way at the same time; the rest apply at once
const STAGES = ["waiting", "development", "review", "done"];
const PAPERS = ["#f2c14e", "#7fc8f8", "#a8e6a1", "#ff9aa2", "#cdb4f6", "#ffb677", "#8fe3d9", "#e6e6a8"];
const SOURCES = ["cron", "discord", "slack", "telegram"];
const still = matchMedia("(prefers-reduced-motion: reduce)");
const $ = (id) => document.getElementById(id);

let texts = {}, language = "en";
let office = null;                  // the latest /state
let room = null;                    // where everything is in this window, in art pixels
let backdrop = null;                // the empty room, drawn once per layout
const people = [];                  // {profile, name, look, seat, bot, place, x, y, helpers, leaving}
const seen = new Map();             // board -> newest event this page has dealt with
const travelling = new Map();       // card -> number of hand-offs that carry it right now
const queues = new Map();           // person or card -> the last job that needs it
const moves = new Set(), flights = new Set(), bursts = new Set();
let playing = 0;

// ---- small helpers ---------------------------------------------------------------------------------------------

function say(key, values = {}) {
  return (texts[key] ?? key).replace(/\{(\w+)\}/g, (_, name) => values[name] ?? "");
}

function make(tag, className = "", text = "") {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  if (tag === "button") element.type = "button";
  return element;
}

async function get(path) {
  const answer = await fetch(path);
  if (answer.status === 401) location.assign("/login");
  if (!answer.ok) throw new Error(`${path}: ${answer.status}`);
  return answer.json();
}

/** Make the children of `container` match `items`, keeping elements (and with them the keyboard focus) alive. */
function sync(container, items, keyOf, create, update) {
  const wanted = new Set(items.map(keyOf));
  const old = new Map();
  for (const child of [...container.children])
    if (wanted.has(child.dataset.key)) old.set(child.dataset.key, child);
    else child.remove();
  let next = container.firstElementChild;
  for (const item of items) {
    const key = keyOf(item), element = old.get(key) ?? create(item);
    element.dataset.key = key;
    update(element, item);
    if (element === next) next = next.nextElementSibling;
    else container.insertBefore(element, next);
  }
}

function setText(element, text) {
  if (element.textContent !== text) element.textContent = text;
}

const unit = (value, name) => new Intl.NumberFormat(language, { style: "unit", unit: name, unitDisplay: "short" }).format(value);

function duration(seconds) {
  const minutes = Math.floor(seconds / 60);
  if (minutes < 1) return unit(Math.max(0, Math.floor(seconds)), "second");
  return minutes < 60 ? unit(minutes, "minute") : `${unit(Math.floor(minutes / 60), "hour")} ${unit(minutes % 60, "minute")}`;
}

function clock(at) {
  const when = new Date(at * 1000), today = when.toDateString() === new Date().toDateString();
  return new Intl.DateTimeFormat(language, {
    hour: "2-digit", minute: "2-digit", ...(today ? {} : { month: "short", day: "numeric" }),
  }).format(when);
}

// ---- what the records say --------------------------------------------------------------------------------------

const cardOf = (id) => office.cards.find((card) => card.id === id);
const boardOf = (slug) => office.boards.find((board) => board.slug === slug);
const holderOf = (id) => people.find((person) => person.bot?.card === id && !person.leaving);
const shortTitle = (title) => title.replace(/^(\[[^\]]*\]\s*)+/, "") || title;

function colorOf(slug) {
  const index = office.boards.findIndex((board) => board.slug === slug);
  return office.boards[index]?.color || PAPERS[Math.max(0, index) % PAPERS.length];
}

function inkOn(color) {
  const [r, g, b] = [1, 3, 5].map((at) => parseInt(color.slice(at, at + 2), 16));
  return r * 0.299 + g * 0.587 + b * 0.114 > 120 ? "#1a1423" : "#ffffff";
}

const activityOf = (person) => person.bot?.activity ?? "idle";

function noteOf(person) {
  if (!person.bot) return person.place === "door" ? say("bot.atDoor") : "";
  const card = person.bot.card && cardOf(person.bot.card);
  if (card) return shortTitle(card.title);
  return person.bot.card ? "" : say(`source.${SOURCES.includes(person.bot.source) ? person.bot.source : "other"}`);
}

/** Somebody of this profile: whoever has the card, else somebody free, else anybody. */
function personFor(profile, card) {
  const all = people.filter((person) => person.profile === profile && !person.leaving);
  return all.find((person) => person.bot?.card === card) ?? all.find((person) => !person.bot) ?? all[0];
}

function leadAtDoor() {
  if (!office.questions.length) return undefined;
  const all = people.filter((person) => person.profile === office.lead && !person.leaving);
  return all.find((person) => person.place === "door") ?? all.find((person) => !person.bot) ?? all[0];
}

// ---- layout ----------------------------------------------------------------------------------------------------

function plan(size, width, narrow, seats, most) {
  const w = Math.floor(width / size), columns = narrow ? 2 : 4, left = narrow ? 2 : 36;
  const boardW = w - left - 2, columnW = Math.floor((boardW - 1 - columns) / columns);
  const perRow = Math.max(1, Math.floor((columnW - 1) / 19));
  const rows = Math.min(3, Math.max(2, Math.ceil(most / perRow)));
  const columnH = 6 + rows * 9 + 1, boardH = 2 + (narrow ? 2 * columnH + 1 : columnH);
  const wall = boardH + 4 + (narrow ? 20 : 0);
  const perLine = Math.max(1, Math.floor((w - 8) / art.CELL)), cell = Math.min(56, Math.floor((w - 8) / perLine));
  const door = { x: 6, y: wall - 17 };
  const windows = narrow ? Array.from({ length: Math.floor((w - 44) / 24) }, (_, index) => 40 + index * 24) : [];
  return {
    size, w, h: wall + art.WALKWAY + Math.ceil(seats / perLine) * art.ROW + 2, wall, door, windows, columns, columnW, columnH,
    board: { x: left, y: 2, w: boardW, h: boardH }, slots: perRow * rows, perLine, cell,
    x0: Math.floor((w - perLine * cell) / 2), walkY: wall + 3, gate: { x: door.x + 2, y: wall + 2 },
    lead: { x: door.x + 15, y: wall + 3 },
  };
}

function layout() {
  const scene = $("scene"), width = scene.clientWidth, narrow = width < 640;
  const above = Math.ceil(scene.getBoundingClientRect().top + scrollY);
  const seats = Math.max(1, ...people.filter((person) => !person.leaving).map((person) => person.seat + 1));
  const most = Math.max(...STAGES.map((stage) => office.stages[stage]));
  let next;
  for (let size = narrow ? 3 : 6; size >= 3; size--) {        // the largest pixels that need no scrolling
    next = plan(size, width, narrow, seats, most);
    if (above + next.h * size <= innerHeight) break;
  }
  next.h = Math.max(next.h, Math.floor((innerHeight - above) / next.size));      // floor down to the edge
  if (JSON.stringify(next) === JSON.stringify(room)) return;
  const moved = room && ["size", "wall", "perLine", "cell", "x0"].some((key) => room[key] !== next[key]);
  room = next;
  if (moved) arriveNow();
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
  put($("lead"), room.lead.x - 8, room.wall - 6, 24, 23);
  drawn = -1;
}

function put(element, x, y, w, h) {
  Object.assign(element.style, {
    left: `${x * room.size}px`, top: `${y * room.size}px`, width: `${w * room.size}px`, height: `${h * room.size}px`,
  });
}

function spotOf(seat) {
  const x = room.x0 + (seat % room.perLine) * room.cell;
  const y = room.wall + art.WALKWAY + Math.floor(seat / room.perLine) * art.ROW;
  const desk = x + Math.floor((room.cell - art.DESK) / 2);
  return { x, y, desk, sitX: desk + 12, sitY: y + art.HEAD, gapX: x - 4, top: y + art.DESK_TOP };
}

// ---- drawing the page ------------------------------------------------------------------------------------------

function render() {
  renderHeader();
  layout();
  for (const [index, stage] of STAGES.entries()) renderColumn($("wall").children[index], stage);
  sync($("desks"), people.filter((person) => !person.leaving).sort((a, b) => a.seat - b.seat),
    (person) => String(person.key), createPlace, updatePlace);
  const lead = leadAtDoor();
  $("lead").hidden = !lead;
  if (lead) {
    $("lead").firstElementChild.textContent = `! ${office.questions.length}`;
    $("lead").setAttribute("aria-label", `${lead.name}. ${say("header.questions", { n: office.questions.length })}`);
  }
}

function renderHeader() {
  const working = people.filter((person) => person.bot && !person.leaving);
  const helpers = working.reduce((sum, person) => sum + person.bot.helpers.length, 0);
  setText($("summary"), `${say("header.working", { n: working.length })} · ${say("header.helpers", { n: helpers })}`);
  $("summary").classList.remove("bad");
  $("ask").hidden = !office.questions.length;
  setText($("ask"), say("header.questions", { n: office.questions.length }));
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
    (item) => (item.more ? createMore(stage) : createPaper()), (element, item) => {
      if (item.more) {
        setText(element, `+${item.more}`);
        element.setAttribute("aria-label", say("stage.more", { n: item.more, stage: say(`stage.${stage}`) }));
      } else updatePaper(element, item, travelling.has(item.id) || Boolean(holderOf(item.id)));
    });
}

function createMore(stage) {
  const button = make("button", "paper more");
  button.addEventListener("click", () => openPanel({ kind: "stage", stage }));
  return button;
}

function createPaper() {
  const button = make("button", "paper");
  button.append(make("span"));
  button.addEventListener("click", () => openPanel({ kind: "card", card: button.dataset.card }));
  return button;
}

function updatePaper(button, card, away) {
  const color = colorOf(card.board);
  button.dataset.card = card.id;
  button.style.setProperty("--paper", color);
  button.style.setProperty("--text", inkOn(color));
  setText(button.firstElementChild, card.ticket);
  button.classList.toggle("plain", !card.ticket);
  button.classList.toggle("blocked", card.blocked);
  button.classList.toggle("away", away);
  button.title = card.title;
  const label = say("card.label", {
    ticket: "", title: card.title, project: boardOf(card.board)?.name, stage: say(`stage.${card.stage}`),
  }).trim();
  button.setAttribute("aria-label", card.blocked ? `${label} ${say("card.blocked")}` : label);
}

function createPlace(person) {
  const place = make("div", "place"), bot = make("button", "bot"), words = make("span", "words");
  words.append(make("span", "name"), make("span", "note"));
  bot.append(make("span", "bubble"), words);
  bot.addEventListener("click", () => openPanel({ kind: "person", person }));
  const paper = createPaper();
  place.append(bot, paper);
  return place;
}

function updatePlace(place, person) {
  const spot = spotOf(person.seat), activity = activityOf(person), card = person.bot?.card && cardOf(person.bot.card);
  put(place, spot.x + 1, spot.y, room.cell - 2, art.ROW - 1);
  place.style.setProperty("--desk", `${(spot.desk - spot.x) * room.size}px`);
  place.dataset.card = person.bot?.card ?? "";
  const [bot, paper] = place.children, [bubble, words] = bot.children, [name, note] = words.children;
  bubble.className = `bubble ${activity}`;
  bubble.hidden = !person.bot && person.place !== "desk";
  setText(bubble, say(`activity.${activity}`));
  setText(name, person.name);
  setText(note, noteOf(person));
  bot.setAttribute("aria-label", say("bot.label", { name: person.name, activity: bubble.textContent, note: note.textContent }));
  paper.hidden = !card;
  if (card) updatePaper(paper, card, travelling.has(card.id));
}

// ---- people ----------------------------------------------------------------------------------------------------

let nextKey = 1;

function join(profile, name, atDesk) {
  const taken = new Set(people.filter((person) => !person.leaving).map((person) => person.seat));
  let seat = 0;
  while (taken.has(seat)) seat++;
  const person = {
    key: nextKey++, profile, name, look: art.looksOf(profile), seat, bot: null, place: atDesk ? "desk" : "gate",
    x: 0, y: 0, helpers: new Map(), leaving: false,
  };
  people.push(person);
  return person;
}

/** Give every running piece of work a person. A bot that works on three cards is there three times. */
function seatPeople(first) {
  const work = new Map(office.bots.map((bot) => [bot.id, bot]));
  for (const person of people) person.bot = work.get(person.bot?.id) ?? null;
  for (const { profile, name } of office.residents)
    if (!people.some((person) => person.profile === profile && !person.leaving)) join(profile, name, first);
  const given = new Set(people.map((person) => person.bot?.id));
  for (const bot of office.bots) {
    if (given.has(bot.id)) continue;
    const free = people.find((person) => person.profile === bot.profile && !person.bot && !person.leaving);
    (free ?? join(bot.profile, bot.name, first)).bot = bot;
  }
  for (const person of people) {
    const resident = office.residents.some(({ profile }) => profile === person.profile);
    const colleague = people.some((other) => other !== person && other.profile === person.profile && !other.leaving);
    if (!person.bot && (!resident || colleague)) person.leaving = true;
    const helpers = new Map((person.bot?.helpers ?? []).map((helper) => [helper.id, helper]));
    for (const id of helpers.keys())
      if (!person.helpers.has(id)) person.helpers.set(id, { look: art.looksOf(id), out: first ? 1 : 0, here: true });
    for (const [id, helper] of person.helpers) helper.here = helpers.has(id);
  }
}

/** Run `job` when everything it needs is free. Jobs for the same person or card run one after the other. */
function queue(needs, job) {
  const turn = Promise.all(needs.map((need) => queues.get(need))).then(job).catch(console.error).finally(() => {
    for (const need of needs) if (queues.get(need) === turn) queues.delete(need);
  });
  for (const need of needs) queues.set(need, turn);
  return turn;
}

/** Everybody goes where they belong: out of the door, to the door with a question, or to the desk. */
function settle(person) {
  const goalNow = () => (person.leaving ? "gate" : person === leadAtDoor() ? "door" : "desk");
  if (!person.leaving && person.place === goalNow() && !queues.has(person)) return;
  queue([person], async () => {
    const goal = goalNow();
    if (person.place !== goal) {
      await walk(person, [...wayOut(person), ...wayTo(person, goal)]);
      person.place = goal;
    }
    if (person.leaving && people.includes(person)) people.splice(people.indexOf(person), 1);
    render();
  });
}

// ---- walking ---------------------------------------------------------------------------------------------------
// People leave their desk through the gap beside it, use the free floor below the wall, and enter the next gap.

function position(person) {
  if (person.place === "desk") return { x: spotOf(person.seat).sitX, y: spotOf(person.seat).sitY };
  return { gate: room.gate, door: room.lead }[person.place] ?? { x: person.x, y: person.y };
}

function wayOut(person) {
  if (person.place !== "desk") return [{ x: position(person).x, y: room.walkY }];
  const spot = spotOf(person.seat);
  return [{ x: spot.gapX, y: spot.sitY, clip: spot.top }, { x: spot.gapX, y: room.walkY }];
}

function wayTo(person, goal) {
  if (goal !== "desk") return [{ ...(goal === "door" ? room.lead : room.gate) }];
  const spot = spotOf(person.seat);
  return [...wayBeside(person), { x: spot.sitX, y: spot.sitY, clip: spot.top }];
}

function wayBeside(person) {
  const spot = spotOf(person.seat);
  return [{ x: spot.gapX, y: room.walkY }, { x: spot.gapX, y: spot.sitY }];
}

const wayBelow = (stage) => [{ x: columnSpot(stage).x - 4, y: room.walkY }];

function walk(person, points, { paper = null, sad = false } = {}) {
  Object.assign(person, position(person), { place: "moving", clip: 0 });
  const end = points.at(-1);
  render();
  if (still.matches) {
    Object.assign(person, { x: end.x, y: end.y });
    return Promise.resolve();
  }
  let length = 0, from = person;
  for (const point of points) {
    length += Math.hypot(point.x - from.x, point.y - from.y);
    from = point;
  }
  const speed = Math.max(45, length / 5) * (sad ? 0.55 : 1);
  return new Promise((done) => moves.add({ person, points: [...points], speed, paper, sad, done }));
}

function fly(from, to, color) {
  if (still.matches) return Promise.resolve();
  return new Promise((done) => flights.add({ from, to, color, age: 0, done }));
}

/** After a change of the window everything on its way is where it was going. */
function arriveNow() {
  for (const { person, points, done } of moves) {
    Object.assign(person, { x: points.at(-1).x, y: points.at(-1).y });
    done();
  }
  for (const { done } of flights) done();
  moves.clear();
  flights.clear();
  bursts.clear();
}

// ---- hand-offs -------------------------------------------------------------------------------------------------

function centerOf(element) {
  const box = element.getBoundingClientRect(), scene = $("scene").getBoundingClientRect();
  return {
    x: (box.left + box.width / 2 - scene.left) / room.size - 3, y: (box.top + box.height / 2 - scene.top) / room.size - 2,
  };
}

const columnSpot = (stage) => centerOf($("wall").children[STAGES.indexOf(stage)].querySelector("h2"));
const deskSpot = (person) => ({ x: spotOf(person.seat).desk + 7, y: spotOf(person.seat).top + 3 });

/** Where the records say the paper is now: on a desk, on the wall, or behind the "+N" of its column. */
function paperSpot(id, stage) {
  const holder = holderOf(id);
  if (holder) return deskSpot(holder);
  const papers = [...$("wall").querySelectorAll(".paper")];
  const column = $("wall").children[STAGES.indexOf(cardOf(id)?.stage ?? stage)];
  const element = papers.find((paper) => paper.dataset.card === id) ?? column.querySelector(".more") ?? column.querySelector("h2");
  return centerOf(element);
}

const PLAYS = {
  async review_requested(event, color, giver) {
    const taker = personFor(event.to, event.card);
    let at = columnSpot("development");
    if (giver) {
      await walk(giver, [...wayOut(giver), ...(taker ? wayBeside(taker) : wayBelow("review"))], { paper: color });
      at = { x: giver.x + 6, y: giver.y + 6 };
    }
    if (taker) {
      await fly(at, deskSpot(taker), color);
      at = deskSpot(taker);
    }
    if (!taker || holderOf(event.card) !== taker) await fly(at, paperSpot(event.card, "review"), color);
  },

  async changes_requested(event, color, reviewer) {
    const maker = personFor(event.to, event.card);
    if (!maker) return fly(reviewer ? deskSpot(reviewer) : columnSpot("review"), paperSpot(event.card, "waiting"), color);
    await walk(maker, [...wayOut(maker), ...(reviewer ? wayBeside(reviewer) : wayBelow("review"))]);
    await walk(maker, [...wayOut(maker), ...wayTo(maker, "desk")], { paper: color, sad: true });
    maker.place = "desk";
    if (holderOf(event.card) !== maker) await fly(deskSpot(maker), paperSpot(event.card, "waiting"), color);
  },

  async completed(event, color, giver) {
    let at = columnSpot("review");
    if (giver) {
      await walk(giver, [...wayOut(giver), ...wayBelow("done")], { paper: color });
      at = { x: giver.x + 6, y: giver.y + 6 };
    }
    const goal = paperSpot(event.card, "done");
    await fly(at, goal, color);
    if (!still.matches) bursts.add(new art.Confetti(goal.x + 3, goal.y));
  },
};

/** Hand-offs that happened since the last look. The first look at a board only remembers where it stands. */
function newHandoffs() {
  const fresh = office.handoffs.filter((event) => seen.has(event.board) && event.event > seen.get(event.board));
  for (const [board, newest] of Object.entries(office.cursors)) seen.set(board, newest);
  return fresh;
}

function play(event, giver) {
  const needs = [event.card, event.kind === "changes_requested" ? personFor(event.to, event.card) : giver].filter(Boolean);
  const title = shortTitle(cardOf(event.card)?.title ?? "");
  const names = [event.from, event.to].map((profile) => people.find((person) => person.profile === profile)?.name ?? profile);
  playing++;
  travelling.set(event.card, (travelling.get(event.card) ?? 0) + 1);
  $("log").append(make("p", "", say(`log.${event.kind}`, { from: names[0], to: names[1], card: title })));
  while ($("log").children.length > 20) $("log").firstElementChild.remove();
  queue(needs, () => PLAYS[event.kind](event, colorOf(event.board), giver)).then(() => {
    playing--;
    const left = travelling.get(event.card) - 1;
    if (left) travelling.set(event.card, left);
    else travelling.delete(event.card);
    render();
  });
}

function apply(next) {
  const first = !office;
  office = next;
  const fresh = newHandoffs(), free = MAX_PLAYS - playing;
  const chosen = free > 0 ? fresh.slice(-free) : [];
  // Whoever gives a paper away is found before the new state takes it off their desk.
  const givers = chosen.map((event) => personFor(event.from, event.card));
  seatPeople(first);
  if (first) {
    render();
    const lead = leadAtDoor();
    if (lead) lead.place = "door";
  }
  chosen.forEach((event, index) => play(event, givers[index]));
  render();
  for (const person of people) settle(person);
  fillPanel();
}

// ---- animation -------------------------------------------------------------------------------------------------

let last = 0, drawn = -1, movingDrawn = false;

function frame(now) {
  requestAnimationFrame(frame);
  if (!room) return;
  const seconds = Math.min(0.1, (now - last) / 1000), tick = still.matches ? 0 : Math.floor(now / 130);
  last = now;
  const growing = growHelpers(seconds);
  if (tick !== drawn || growing) drawSeated(tick);
  drawn = tick;
  const moving = moves.size || flights.size || bursts.size || people.some((person) => person.place === "moving");
  if (moving || movingDrawn) drawMoving(seconds, now);
  movingDrawn = Boolean(moving);
}

function growHelpers(seconds) {
  let changed = false;
  for (const person of people)
    for (const [id, helper] of person.helpers) {
      const goal = helper.here ? 1 : 0;
      if (helper.out !== goal) {
        const step = still.matches ? 1 : seconds * 2;
        helper.out = helper.here ? Math.min(1, helper.out + step) : Math.max(0, helper.out - step);
        changed = true;
      } else if (!helper.here) person.helpers.delete(id);
    }
  return changed;
}

function drawSeated(tick) {
  const ctx = $("room").getContext("2d");
  ctx.drawImage(backdrop, 0, 0);
  for (const person of people) {
    if (person.place === "door") art.drawPerson(ctx, person.look, room.lead.x, room.lead.y);
    if (person.leaving) continue;
    const spot = spotOf(person.seat), activity = activityOf(person), awake = !["idle", "quiet"].includes(activity);
    if (person.place === "desk") {
      const beat = tick + person.key;
      art.drawPerson(ctx, person.look, spot.sitX, spot.sitY + (awake && beat % 8 < 4 ? 1 : 0),
        { hands: ["run", "write"].includes(activity) && beat % 2 });
    }
    const helpers = [...person.helpers.values()];
    helpers.slice(0, 2).forEach((helper, index) =>
      art.drawHelper(ctx, helper.look, spot.desk + index * 6, spot.top, helper.out, (tick >> 2) % 2 === index ? 1 : 0));
    if (helpers.length > 2) art.drawNumber(ctx, `+${helpers.length - 2}`, spot.desk, spot.y + 7, "#e8c170");
    art.drawDesk(ctx, spot.desk, spot.y, activity, tick);
  }
}

function drawMoving(seconds, now) {
  const ctx = $("moving").getContext("2d");
  ctx.clearRect(0, 0, room.w, room.h);
  const carried = new Map();
  for (const move of moves) {
    const { person, points } = move;
    let way = move.speed * seconds;
    while (points.length) {
      const [point] = points, distance = Math.hypot(point.x - person.x, point.y - person.y);
      person.clip = point.clip ?? 0;
      if (distance > way) {
        person.x += ((point.x - person.x) / distance) * way;
        person.y += ((point.y - person.y) / distance) * way;
        break;
      }
      Object.assign(person, { x: point.x, y: point.y });
      way -= distance;
      points.shift();
    }
    carried.set(person, move);
    if (!points.length) {
      moves.delete(move);
      move.done();
    }
  }
  for (const person of people) {
    if (person.place !== "moving") continue;
    const move = carried.get(person);
    ctx.save();
    if (person.clip) {          // behind the desk only the upper half shows
      ctx.beginPath();
      ctx.rect(0, 0, room.w, person.clip);
      ctx.clip();
    }
    art.drawPerson(ctx, person.look, person.x, person.y,
      move ? { step: Math.floor(now / (move.sad ? 280 : 130)), sad: move.sad } : {});
    if (move?.paper) art.drawPaper(ctx, person.x + 4, person.y + 6, move.paper);
    ctx.restore();
  }
  for (const flight of flights) {
    flight.age += seconds / 0.6;
    const t = Math.min(1, flight.age), { from, to } = flight;
    art.drawPaper(ctx, from.x + (to.x - from.x) * t, from.y + (to.y - from.y) * t - Math.sin(t * Math.PI) * 8, flight.color);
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
  if (!$("panel").open) $("panel").showModal();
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
  const old = $("panel-body").firstElementChild;
  if (old?.isEqualNode(body)) return;
  const focused = old?.contains(document.activeElement);
  $("panel-body").replaceChildren(body);
  if (focused) $("close").focus();
}

function facts(body, rows) {
  const list = make("dl");
  for (const [name, value] of rows) {
    const cell = make("dd");
    cell.append(value);
    list.append(make("dt", "", say(name)), cell);
  }
  body.append(list);
}

function section(body, name, rows) {
  body.append(make("h3", "", say(name)));
  if (!rows.length) return body.append(make("p", "", say("panel.nothing")));
  const list = make("ul");
  for (const [text, time] of rows) {
    const item = make("li");
    item.append(text, make("time", "", time));
    list.append(item);
  }
  body.append(list);
}

function cardLink(id, title) {
  const button = make("button", "link", title);
  button.addEventListener("click", () => openPanel({ kind: "card", card: id }));
  return button;
}

const PANELS = {
  async person(body, { person }) {
    const { bot, profile } = person, card = bot?.card && cardOf(bot.card);
    const recent = get(`bot?${new URLSearchParams({ profile, session: bot?.session ?? "" })}`);
    const rows = [["panel.doing", say(`activity.${activityOf(person)}`)]];
    if (card) {
      const details = await get(`card?${new URLSearchParams({ id: card.id })}`);
      rows.unshift(["panel.task", cardLink(card.id, card.title)], ["panel.project", boardOf(card.board).name],
        ["panel.stage", say(`stage.${card.stage}`)]);
      rows.push(["panel.time", duration(office.now - bot.since)],
        ["panel.returned", say("panel.times", { n: details.returned })]);
    } else if (bot) rows.unshift(["panel.task", noteOf(person)]);
    facts(body, rows);
    if (bot?.helpers.length)
      section(body, "panel.helpers", bot.helpers.map((helper) => [say(`activity.${helper.activity}`), duration(office.now - helper.since)]));
    section(body, "panel.recent", (await recent).activities.map(({ activity, at }) => [say(`activity.${activity}`), clock(at)]));
    return person.name;
  },

  async card(body, { card: id }) {
    const details = await get(`card?${new URLSearchParams({ id })}`), card = cardOf(id);
    if (card) {
      const stage = say(`stage.${card.stage}`);
      facts(body, [["panel.project", boardOf(card.board).name],
        ["panel.stage", card.blocked ? `${stage}, ${say("card.blocked")}` : stage],
        ["panel.who", card.who || say("panel.nobody")], ["panel.returned", say("panel.times", { n: details.returned })]]);
    }
    if (details.url) {
      const link = make("a", "", say("panel.ticket", { ticket: details.ticket }));
      Object.assign(link, { href: details.url, target: "_blank", rel: "noopener noreferrer" });
      const line = make("p");
      line.append(link);
      body.append(line);
    }
    if (details.reason) body.append(make("h3", "", say("panel.why")), make("p", "quote", details.reason));
    section(body, "panel.timeline", details.timeline.map(({ step, who, at }) =>
      [who ? `${say(`step.${step}`)} · ${who}` : say(`step.${step}`), clock(at)]));
    return details.title;
  },

  async questions(body) {
    if (!office.questions.length) body.append(make("p", "", say("panel.nothing")));
    for (const { card, title, text, at } of office.questions) {
      const head = make("h3");
      head.append(cardLink(card, title));
      body.append(head, make("p", "quote", text), make("time", "", clock(at)));
    }
    return say("panel.questions");
  },

  async stage(body, { stage }) {
    const list = make("ul");
    for (const card of office.cards.filter((item) => item.stage === stage)) {
      const item = make("li");
      item.append(cardLink(card.id, card.title), make("time", "", boardOf(card.board).name));
      list.append(item);
    }
    body.append(list);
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
  $("close").addEventListener("click", () => $("panel").close());
  $("panel").addEventListener("click", (event) => event.target === $("panel") && $("panel").close());
  $("panel").addEventListener("close", () => (panel = null));
  document.addEventListener("visibilitychange", poll);
  addEventListener("resize", () => office && render());
}

let polling = false, timer = 0;

async function poll() {
  if (polling || document.hidden) return;
  polling = true;
  clearTimeout(timer);
  const next = await get("state").catch(() => null);
  polling = false;
  timer = setTimeout(poll, POLL_MS);
  if (next) return apply(next);
  setText($("summary"), say("header.offline"));
  $("summary").classList.add("bad");
}

async function start() {
  const about = await get("text");
  texts = about.text;
  language = document.documentElement.lang = about.language;
  document.title = $("title").textContent = about.title;
  $("close").setAttribute("aria-label", say("panel.close"));
  $("summary").textContent = say("header.loading");
  $("lead").append(make("span"));
  for (const stage of STAGES) {
    const column = make("section", "column");
    column.dataset.stage = stage;
    column.append(make("h2"), make("div", "papers"));
    $("wall").append(column);
  }
  listen();
  await poll();
  requestAnimationFrame(frame);
}

start();
