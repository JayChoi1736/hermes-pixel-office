// Runs as railway lines: the strip in the office, the full map, and the trains that move on both.
import { $, button, clock, make, say, setText, shortTitle, sync } from "./page.js";
import { drawFlag, drawSignal, drawTracks, drawTrain } from "./rail.js";
import { along, BACK, LABEL, mapFor, shortOf, SMALL, strip, wayBetween } from "./route.js";
import { Confetti } from "./scene.js";

const MOST_LINES = 3;               // in the office; the rest is behind "+N"
const CATCH_UP = 900;               // after more seconds without a look the trains just stand where they are now
const FLAG = "flag";
const SECONDS = { go: 2.6, finish: 2.6, leave: 2.6, back: 1.8 };        // for a ride of each kind
const LEAVES_UNTIL = 0.6;           // a train without a next card fades out on this part of its way
const STATES = ["done", "development", "review", "blocked", "waiting"];
const STUCK = ["question", "blocked"];
const EDGE = 2;                     // the golden line above the strip, in CSS pixels
const BURST = { w: 100, h: 70 };    // room for the confetti, in art pixels
const still = matchMedia("(prefers-reduced-motion: reduce)");

let hooks = null;                   // {colorOf, lookOf, openCard, openRuns}, from the office
let ruler = null;                   // measures texts
let runs = [], lastLook = 0;        // the `riders` of a run are the cards whose trains ride to the flag when they are done
let openRun = null;                 // the id of the run on the map
let lastTick = -1;
const tracks = new Map();           // run -> its Track in the office
let mapTrack = null;
/**
 * {run, train, kind, from, to, age, card}. A ride goes from one stop to another, or back a little and forth again. `age`
 * goes from 0 to 1. `card` is the one whose hand-off it belongs to, if it belongs to one.
 */
const rides = new Set();
const sparks = new Set();           // the confetti after a ride to the flag: that ride with {view, canvas, confetti}

// ---- what the records say ------------------------------------------------------------------------------------------

export const stationOf = (id) => runs.flatMap((run) => run.stations).find((station) => station.id === id);
export const linkTo = (run) => `#${new URLSearchParams({ run: run.id })}`;
export const others = () => runs.slice(MOST_LINES);
const countOf = (run, ...states) => run.stations.filter(({ state }) => states.includes(state)).length;
const doneOf = (run) => say("run.done", { done: countOf(run, "done"), total: run.stations.length });
const haltOf = ({ status }) => (["stalled", "stopped"].includes(status) ? say(`run.${status}`) : "");
const isReached = ({ state, train }) => train || state === "done";
const isShown = (run) => run.id === openRun || runs.indexOf(run) < MOST_LINES;

export const summaryOf = (run) => [doneOf(run), haltOf(run)].filter(Boolean).join(" · ");

function stopsOf({ stations, final }) {
  const waited = new Set(stations.flatMap(({ after }) => after));
  const ends = final ? [final] : stations.map(({ id }) => id).filter((id) => !waited.has(id));
  return [...stations, { id: FLAG, depth: Math.max(...stations.map(({ depth }) => depth)) + 1, after: ends }];
}

/**
 * What the line in the office names: a card that is stuck, else one in progress, else the next one. Nothing, if all cards
 * are done and the state file names a final check that is not one of them.
 */
function currentOf(run) {
  const moving = run.stations.filter(({ train }) => train);
  const found = STUCK.map((state) => run.stations.find((station) => station.state === state)).find(Boolean) ?? moving[0];
  return { card: found ?? run.stations.find(({ state }) => state === "waiting"), more: moving.filter((station) => station !== found).length };
}

function stateText({ state, who, train }) {
  const text = say(`stop.${state}`);
  return train && who ? `${text} · ${who}` : text;
}

const returnedText = ({ returned }) => (returned ? say("stop.returned", { n: returned }) : "");
const sentence = (...parts) => parts.filter(Boolean).join(". ");

// ---- rides ---------------------------------------------------------------------------------------------------------

/** How many rides are running besides the hand-offs of the cards in `travelling`. */
export const riding = (travelling) => [...rides].filter(({ card }) => !travelling.has(card)).length;

/**
 * Takes the runs of a new state. `played` says which hand-offs the office plays now (card -> kind), and `spare` how many
 * animations may start besides. Everything else is just drawn where it is now. The runs of a board in `unread` stay as
 * they were, until it can be read again.
 */
export function follow(next, now, played, spare, unread) {
  const old = new Map(runs.map((run) => [run.id, run])), recent = now - lastLook < CATCH_UP;
  const kept = runs.filter(({ board }) => unread.has(board));
  runs = kept.length || isCelebrating(next, old, played) ? inOldOrder([...next, ...kept], [...old.keys()]) : next;
  lastLook = now;
  // A card can be in several runs, and its hand-off is played in the first of them: in the one on the open map.
  const watched = runs.filter((run) => old.has(run.id) && isShown(run)).sort((a, b) => (b.id === openRun) - (a.id === openRun));
  const toFlag = new Set(watched.flatMap(({ riders }) => riders));
  if (recent && !still.matches)
    for (const run of watched) spare -= startRides(old.get(run.id), run, played, spare, toFlag);
  for (const ride of rides) if (!canGoOn(ride)) rides.delete(ride);
}

/**
 * Both stops are still there, and no signal is red: the train of a card that is stuck stands at its station. On the way
 * to the flag only the card it comes from counts.
 */
function canGoOn(ride) {
  const run = runs.find(({ id }) => id === ride.run);
  const [from, to] = [ride.from, ride.to].map((stop) => run?.stations.find(({ id }) => id === stop));
  return Boolean(from) && (ride.to === FLAG ? from.state === "done" : Boolean(to) && !STUCK.includes(to.state));
}

/** A run that is finished or stopped goes to the end, or behind the "+N". Not before everybody has seen its train at the flag. */
function isCelebrating(next, old, played) {
  const passes = ({ riders }) => riders.some((id) => played.get(id) === "completed");
  return sparks.size > 0 || [...rides].some(({ kind }) => kind === "finish")
    || next.some((run) => old.has(run.id) && (passes(run) || (run.finished && !old.get(run.id).finished)));
}

function inOldOrder(next, ids) {
  const placeOf = ({ id }) => (ids.includes(id) ? ids.indexOf(id) : ids.length);
  return [...next].sort((a, b) => placeOf(a) - placeOf(b));
}

/**
 * Returns how many of the `spare` animations it used. The hand-off of a card in several runs is played only once. The
 * trains of the cards in `toFlag` ride to the flag, and not on in another run.
 */
function startRides(old, run, played, spare, toFlag) {
  const was = new Map(old.stations.map((station) => [station.id, station]));
  const started = run.stations.filter(({ id, train }) => train && !was.get(id)?.train);
  const start = (ride) => {
    for (const other of rides) if (other.run === run.id && other.train === ride.train) rides.delete(other);
    rides.add({ run: run.id, age: 0, ...ride });
    played.delete(ride.card);
  };
  const goOn = (station, from, card) => {
    const leaving = [...rides].find((ride) => ride.run === run.id && ride.kind === "leave" && ride.from === from);
    if (leaving) rides.delete(leaving);
    start({ kind: "go", train: station.id, from, to: station.id, card, age: leaving?.to === station.id ? leaving.age : 0 });
  };
  for (const { id, train, state } of run.stations) {
    const kind = played.get(id);
    if (kind === "changes_requested" && train) start({ kind: "back", train: id, from: id, to: id, card: id });
    if (kind !== "completed" || state !== "done") continue;         // it can be open again since then
    const next = started.findIndex(({ after }) => after.includes(id));
    const ahead = run.stations.find(({ state, after }) => state !== "done" && after.includes(id));
    if (run.riders.includes(id)) start({ kind: "finish", train: FLAG, from: id, to: FLAG, card: id });
    else if (toFlag.has(id)) continue;
    else if (next >= 0) goOn(started.splice(next, 1)[0], id, id);
    else if (ahead) start({ kind: "leave", train: `${id} leaves`, from: id, to: ahead.id, card: id });
  }
  const done = new Set(run.stations.filter(({ state }) => state === "done").map(({ id }) => id));
  // A card that was not on the line at the last look may have been in progress for long.
  const onTheWay = new Set([...rides].filter(({ kind }) => kind === "go").map(({ to }) => to));
  const going = started.filter(({ id }) => was.has(id) && !onTheWay.has(id))
    .map((station) => [station, station.after.filter((id) => done.has(id)).at(-1)]).filter(([, from]) => from);
  const chosen = going.slice(0, Math.max(0, spare));
  for (const [station, from] of chosen) goOn(station, from);
  return chosen.length;
}

/** Everything that is or moves on the tracks of a run. */
function trainsOf(run) {
  const trains = run.stations.filter(({ train, state }) => train || STUCK.includes(state))
    .map((station) => ({ key: station.id, at: station.id, station, train: station.train, stuck: STUCK.includes(station.state) }));
  const station = (id) => run.stations.find((item) => item.id === id);
  const passing = [...rides, ...sparks].find((ride) => ride.run === run.id && ride.train === FLAG && station(ride.from)?.state === "done");
  const rider = station(passing?.from) ?? run.riders.map(station).findLast(Boolean) ?? run.stations.at(-1);
  if (run.finished || passing) trains.push({ key: FLAG, at: FLAG, station: rider, train: true });
  for (const ride of rides)
    if (ride.run === run.id && ride.kind === "leave" && station(ride.from))
      trains.push({ key: ride.train, at: ride.from, station: station(ride.from), train: true });
  return trains;
}

// ---- drawing -------------------------------------------------------------------------------------------------------

/** Only a new class is written, because the office marks what the mouse is on with one more. */
function setClass(element, name) {
  if (element.dataset.class !== name) element.className = element.dataset.class = name;
}

/** One run drawn into a box: rails, one element per stop, and one small canvas per train. */
class Track {
  constructor(box) {
    this.box = box;
    box.className = "track";
    this.rails = make("canvas", "rails");
    this.stops = make("span", "stops");
    this.trains = make("span", "trains");
    // A train on its way passes behind the marks and texts of the stations.
    box.append(this.rails, this.trains, this.stops);
  }

  show(run, layout, createStop, updateStop) {
    Object.assign(this, { run, layout, color: hooks.colorOf(run.board) });
    const { v, w, h, spots, links, train } = layout, scaled = ({ x, y }) => ({ x: Math.round(x / v), y: Math.round(y / v) });
    const reached = new Map(run.stations.map((station) => [station.id, station]));
    const lines = links.map(({ from, to, points }) => ({ points: points.map(scaled),
      passed: reached.get(from).state === "done" && (to === FLAG ? run.finished > 0 || run.riders.includes(from) : isReached(reached.get(to))) }));
    this.box.style.setProperty("--v", `${v}px`);
    this.box.style.width = `${w}px`;
    this.box.style.height = `${h}px`;
    Object.assign(this.rails, { width: Math.floor(w / v), height: Math.ceil(h / v) });
    Object.assign(this.rails.style, { width: `${this.rails.width * v}px`, height: `${this.rails.height * v}px` });
    const ctx = this.rails.getContext("2d"), end = scaled(spots.get(FLAG));
    drawTracks(ctx, lines.map(({ points }) => points), new Set(lines.filter(({ passed }) => passed).map(({ points }) => points)));
    drawFlag(ctx, end.x, end.y, train, spots.get(FLAG).left);
    sync(this.stops, run.stations, ({ id }) => id, createStop, (element, station) => {
      setClass(element, `stop ${station.state}`);
      updateStop(element, station, spots.get(station.id));
    });
    this.move(lastTick);
    this.placeSparks();
  }

  move(tick) {
    const { v, train, lift } = this.layout, list = trainsOf(this.run);
    list.forEach((item) => Object.assign(item, this.positionOf(item)));
    sync(this.trains, list, ({ key }) => key, () => make("canvas"), (canvas, item) => {
      const { station } = item, className = `${item.train ? "train" : "signal"}${item.stuck ? " stuck" : ""}`;
      setClass(canvas, className);
      if (canvas.width !== train.w || canvas.height !== train.h) Object.assign(canvas, { width: train.w, height: train.h, drawn: "" });
      canvas.dataset.card = station.id;
      canvas.title = sentence(shortTitle(station.title), stateText(station));
      const { x, y, left } = item, start = left ? x - (train.w - train.mid) * v : x - train.mid * v;
      canvas.style.transform = `translate(${start}px, ${y - (train.h + lift) * v}px)${left ? " scaleX(-1)" : ""}`;
      const seen = this.opacityOf(item, list);
      Object.assign(canvas.style, { opacity: seen, visibility: seen ? "" : "hidden" });       // what nobody sees takes no click
      const works = !item.stuck && item.key !== FLAG && this.run.status === "running" && !still.matches;
      const pose = { color: this.color, look: hooks.lookOf(station.profile), smoke: works ? tick >> 2 : undefined };
      const drawn = JSON.stringify([className, pose]);
      if (canvas.drawn === drawn) return;
      canvas.drawn = drawn;
      const ctx = canvas.getContext("2d");
      ctx.clearRect(0, 0, train.w, train.h);
      if (item.train) drawTrain(ctx, { h: train.h, small: train === SMALL }, pose);
      if (item.stuck) drawSignal(ctx, train);
    });
  }

  positionOf({ key, at }) {
    const spot = this.layout.spots.get(at), ride = this.rideOf(key);
    if (!ride) return spot;
    if (ride.kind === "back") return shortOf(this.layout, at, Math.sin(ride.age * Math.PI) * BACK * this.layout.v);
    return along(wayBetween(this.layout, ride.from, ride.to), ride.age * ride.age * (3 - 2 * ride.age));
  }

  /** A train that goes on is out of sight while it passes another one, because they share one track. */
  opacityOf(item, list) {
    const ride = this.rideOf(item.key), { v, train } = this.layout;
    const goesOn = ({ key }) => ["go", "finish", "leave"].includes(this.rideOf(key)?.kind);
    if (!goesOn(item)) return 1;
    const others = list.filter((other, index) => other !== item && (index < list.indexOf(item) || !goesOn(other)));
    const apart = others.map(({ x, y }) => Math.max(Math.abs(x - item.x) / train.w, Math.abs(y - item.y) / train.h) / v);
    return Math.max(0, Math.min(1, 5 * (Math.min(...apart) - 1), ride.kind === "leave" ? 1 - ride.age / LEAVES_UNTIL : 1));
  }

  rideOf(key) {
    return [...rides].find((ride) => ride.run === this.run.id && ride.train === key);
  }

  celebrate(ride) {
    const canvas = Object.assign(make("canvas", "sparks"), { width: BURST.w, height: BURST.h });
    this.box.append(canvas);
    sparks.add({ ...ride, view: this, canvas, confetti: new Confetti(BURST.w / 2, BURST.h / 2 - 12) });
    this.placeSparks();
  }

  placeSparks() {
    const { v, spots } = this.layout, { x, y } = spots.get(FLAG);
    for (const { view, canvas } of sparks)
      if (view === this) Object.assign(canvas.style, { left: `${x - (BURST.w / 2) * v}px`, top: `${y - (BURST.h / 2) * v}px` });
  }
}

export function frame(seconds, tick) {
  const moving = new Set([...rides, ...sparks].map(({ run }) => run)), views = [...tracks.values(), ...(mapTrack?.run.id === openRun ? [mapTrack] : [])];
  for (const ride of rides) {
    ride.age += seconds / SECONDS[ride.kind];
    if (ride.age < (ride.kind === "leave" ? LEAVES_UNTIL : 1) && !still.matches) continue;
    rides.delete(ride);
    if (ride.kind === "finish" && !still.matches)
      for (const view of views) if (view.run.id === ride.run) view.celebrate(ride);
  }
  for (const spark of sparks) {
    const ctx = spark.canvas.getContext("2d");
    ctx.clearRect(0, 0, BURST.w, BURST.h);
    if (!still.matches && spark.view.run.id === spark.run && spark.confetti.draw(ctx, seconds)) continue;
    spark.canvas.remove();
    sparks.delete(spark);
  }
  for (const view of views) if (tick !== lastTick || moving.has(view.run.id)) view.move(tick);
  lastTick = tick;
}

// ---- the strip in the office ---------------------------------------------------------------------------------------

/** The strip for this width, in CSS pixels, with `u` pixels to an art pixel of the office. */
function planStrip(width, u) {
  const narrow = width < 560, v = u >= 5 && !narrow ? 3 : 2, text = 11 * v, pad = 4 * v;
  const name = narrow ? 0 : Math.round(Math.min(240, width * 0.17)), now = narrow ? 0 : Math.round(Math.min(320, width * 0.22));
  const lines = runs.slice(0, MOST_LINES).map((run) => {
    const layout = strip(stopsOf(run), width - 2 * pad - name - now, v);
    return { run, layout, h: 2 * v + (narrow ? 2 * text + layout.h : Math.max(2 * text, layout.h)) };
  });
  const more = others().length ? text + 2 * v : 0;
  return { narrow, v, text, pad, name, now, lines, h: lines.reduce((sum, { h }) => sum + h, EDGE + more) };
}

export const heightOf = (width, u) => (runs.length ? planStrip(width, u).h : 0);

export function renderStrip(width, u) {
  const plan = planStrip(width, u), box = $("lines"), hidden = others().length;
  box.hidden = !runs.length;
  box.classList.toggle("narrow", plan.narrow);
  for (const [name, value] of Object.entries({ v: plan.v, text: plan.text, pad: plan.pad, name: plan.name, now: plan.now }))
    box.style.setProperty(`--${name}`, `${value}px`);
  sync(box, [...plan.lines, ...(hidden ? [{ more: hidden }] : [])], ({ run }) => run?.id ?? "more",
    ({ run }) => (run ? createLine() : button("more", () => hooks.openRuns())), (element, { run, layout, h, more }) => {
      if (run) return updateLine(element, run, layout, h, plan.narrow);
      setText(element, `+${more}`);
      element.setAttribute("aria-label", say("run.more", { n: more }));
    });
  for (const id of tracks.keys()) if (!plan.lines.some(({ run }) => run.id === id)) tracks.delete(id);
}

/** In em, in the font of the page. */
const widthOf = (text) => ruler.measureText(text).width / 100;

function createLine() {
  const line = button("line", (event) => {
    const stuck = event.target.closest(".stuck");
    if (stuck) hooks.openCard(stuck.dataset.card);
    else location.hash = linkTo({ id: line.dataset.key });
  });
  line.append(make("span", "head"), make("span", "track"), make("span", "title"), make("span", "state"));
  line.firstElementChild.append(make("span", "name"), make("span", "count"), make("span", "halted"));
  line.lastElementChild.append(make("span"), make("span", "returned"), make("span", "also"));
  return line;
}

function updateLine(line, run, layout, h, narrow) {
  if (!tracks.has(run.id)) tracks.set(run.id, new Track(line.querySelector(".track")));
  const [head, , title, state] = line.children, { card, more } = run.finished ? {} : currentOf(run);
  const words = card ? [shortTitle(card.title), card.state === "waiting" ? say("run.next") : stateText(card)]
    : run.finished ? [say("run.finished"), clock(run.finished)] : [say("run.check"), say("run.missing")];
  const also = more ? say("run.also", { n: more }) : "", returned = card ? returnedText(card) : "";
  line.style.height = `${h}px`;
  line.style.setProperty("--paper", hooks.colorOf(run.board));
  const texts = [run.title, doneOf(run), haltOf(run)];
  texts.forEach((text, index) => setText(head.children[index], text));
  head.style.setProperty("--em", Math.max(...texts.slice(1).map(widthOf)));
  setText(title, words[0]);
  title.title = card ? words[0] : "";
  state.className = `state ${card?.state ?? (run.finished ? "done" : "waiting")}`;
  [words[1], returned && `↩${card.returned}`, narrow ? "" : also].forEach((text, index) => setText(state.children[index], text));
  line.setAttribute("aria-label", say("run.open", { name: sentence(run.title, summaryOf(run), ...words, returned, also) }));
  tracks.get(run.id).show(run, layout, () => make("i"), (stop, station, { x, y }) => {
    Object.assign(stop.style, { left: `${x}px`, top: `${y}px` });
    stop.dataset.card = station.id;
    stop.title = sentence(shortTitle(station.title), stateText(station), returnedText(station));
  });
}

// ---- the full map --------------------------------------------------------------------------------------------------

export function renderMap() {
  if (!openRun) return;
  const run = runs.find(({ id }) => id === openRun), field = $("field");
  setText($("map-title"), run ? run.title : say("run.gone"));
  $("map-title").style.setProperty("--paper", run ? hooks.colorOf(run.board) : "transparent");
  setText($("map-summary"), run ? headline(run) : "");
  field.hidden = $("legend").hidden = !run;
  if (!run) return;
  const layout = mapFor(stopsOf(run), field.clientWidth, field.clientHeight);
  mapTrack ??= new Track(field.firstElementChild);
  mapTrack.show(run, layout, createStation, (element, station, spot) => updateStation(element, run, station, spot, layout));
}

function headline(run) {
  const waits = run.stations.filter(({ state }) => state === "waiting");
  const reached = new Set(run.stations.filter(isReached).map(({ id }) => id));
  const next = waits.filter(({ after }) => after.every((id) => reached.has(id))).length;
  const parts = [["development"], ["review"], STUCK].map((states) => [states.at(-1), countOf(run, ...states)]);
  const end = run.finished ? say("run.finished") : next ? say("run.start", { n: next })
    : currentOf(run).card ? "" : `${say("run.check")}: ${say("run.missing")}`;
  return [summaryOf(run), ...parts.filter(([, count]) => count).map(([state, count]) => `${say(`stop.${state}`)} ${count}`), end]
    .filter(Boolean).join(" · ");
}

function createStation() {
  const stop = button("stop", () => hooks.openCard(stop.dataset.card));
  stop.append(make("i"), make("span", "label"));
  stop.lastElementChild.append(...["title", "state", "who", "returned"].map((name) => make("span", name)));
  return stop;
}

function updateStation(stop, run, station, { x, y }, { v, w, lift, label }) {
  // The button is the mark, and the texts hang on it. Trains pass between them, and take the click there.
  const left = x - (9 * v) / 2, box = stop.lastElementChild, [title, state, who, returned] = box.children;
  Object.assign(stop.style, { left: `${left}px`, top: `${y - lift * v}px` });
  stop.classList.toggle("beside", Boolean(label));
  Object.assign(box.style, label ? { left: `${label - left}px`, width: `${w - label - 8}px` } : { left: "", width: `${LABEL}px` });
  stop.dataset.card = station.id;
  stop.title = station.title;
  setText(title, shortTitle(station.title));
  const quiet = ["done", "waiting"].includes(station.state);
  state.className = `state ${station.state}`;
  setText(state, quiet ? "" : say(`stop.${station.state}`));
  setText(who, !quiet && station.train ? station.who : "");
  setText(returned, station.returned ? `↩${station.returned}` : "");
  const after = station.after.map((id) => shortTitle(run.stations.find((item) => item.id === id).title));
  stop.setAttribute("aria-label", sentence(shortTitle(station.title), stateText(station), returnedText(station),
    after.length && say("stop.after", { cards: after.join(", ") })));
}

/** The address decides what is open, so that a run has a link and the way back is the browser's as well. */
export function readAddress() {
  const map = $("map");
  openRun = new URLSearchParams(location.hash.slice(1)).get("run");
  $("panel").close();                 // it belongs to what was open before, and a map would cover it
  if (!openRun) return map.close();
  if (!map.open) map.showModal();
  renderMap();
  const run = runs.find(({ id }) => id === openRun), current = run && currentOf(run).card?.id;
  [...$("field").querySelectorAll(".stop")].find((stop) => stop.dataset.card === current)?.scrollIntoView({ block: "nearest" });
}

export function start(given) {
  hooks = given;
  ruler = make("canvas").getContext("2d");
  ruler.font = `100px ${getComputedStyle(document.body).fontFamily}`;
  const map = $("map"), legend = $("legend");
  $("lines").setAttribute("aria-label", say("run.lines"));
  setText($("back"), `← ${say("run.back")}`);
  for (const state of STATES) {
    const item = make("li");
    item.append(make("i", state), state === "blocked" ? STUCK.map((name) => say(`stop.${name}`)).reverse().join(" · ") : say(`stop.${state}`));
    legend.append(item);
  }
  const returned = make("li");
  returned.append(make("span", "returned", "↩2"), say("run.returned"));
  legend.append(returned);
  $("back").addEventListener("click", () => map.close());
  map.addEventListener("close", () => {
    if (map.open) return;             // the browser says it late, and the map can be open again
    if (openRun) history.replaceState(null, "", location.pathname + location.search);
    openRun = null;
  });
  $("field").addEventListener("click", ({ target }) => target.matches(".train, .signal") && hooks.openCard(target.dataset.card));
  addEventListener("hashchange", readAddress);
}
