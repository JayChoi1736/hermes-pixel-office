// Plays states of the office to the whole page without a browser, on a clock of its own. For each step it prints the captions,
// what somebody did with a file, how many seconds that took with its confetti, the new lines of the log, the button for missed hand-offs, and what must never happen.
// test_handoffs.py starts it if this computer has Node: play_office.mjs <copy of office/web that exports its inside> < steps
// A step is {state, seconds, press, hidden, open}, where `open` is the address after the #. The storage of the browser goes in and out, so that the next page can have it.
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

const { steps, storage, width, reduced } = JSON.parse(readFileSync(0, "utf8"));
const SIZE = 3;

/** As much of an element as the page uses. */
class Element {
  children = [];
  dataset = {};
  listeners = {};
  className = "";
  style = { setProperty() {} };
  clientWidth = width;
  classList = { toggle() {}, remove() {}, add() {} };
  own = "";

  constructor(tag = "div") { this.tag = tag; }
  get textContent() { return this.own + this.children.map((child) => child.textContent).join(" "); }
  set textContent(text) { this.children = []; this.own = String(text); }
  get firstElementChild() { return this.children[0] ?? null; }
  get lastElementChild() { return this.children.at(-1) ?? null; }
  get parentElement() { return this.parent ?? page; }
  get nextElementSibling() { return this.parent.children[this.parent.children.indexOf(this) + 1] ?? null; }
  append(...items) { for (const item of items) if (item instanceof Element) this.insertBefore(item, null); else this.own += item; }
  after() {}
  insertBefore(item, next) {
    item.remove();
    item.parent = this;
    this.children.splice(next ? this.children.indexOf(next) : this.children.length, 0, item);
  }
  remove() { this.parent?.children.splice(this.parent.children.indexOf(this), 1); this.parent = null; }
  matches(selector) { return selector[0] === "." ? this.className.split(" ").includes(selector.slice(1)) : this.tag === selector; }
  querySelectorAll(selector) { return this.children.flatMap((child) => [...(child.matches(selector) ? [child] : []), ...child.querySelectorAll(selector)]); }
  querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
  contains() { return false; }
  setAttribute() {}
  showModal() { this.open = true; }
  close() {
    if (!this.open) return;
    this.open = false;
    this.listeners.close?.();
  }
  addEventListener(name, listener) { this.listeners[name] = listener; }
  getContext() { return new Proxy({ fillRect(x, y, w, h) { if (this.fillStyle === "#ffe14d" && w === 2 && h === 2) badges++; },
    drawImage() { badges = 0; }, measureText(text) { return { width: text.length * parseFloat(this.font.split(" ")[1]) * 0.6 }; } }, { get: (target, name) => target[name] ?? (() => {}) }); }
  /** Only the columns of the wall have a place: they stand beside each other. */
  getBoundingClientRect() {
    const column = this.parent?.parent?.children.indexOf(this.parent) ?? 0;
    return { left: this.tag === "h2" ? (40 + column * 40) * SIZE : 0, top: 0, bottom: 0, width: 30 * SIZE, height: 0 };
  }
}

let badges = 0;                     // of subagents in the last picture of the room
const byId = new Map(), page = new Element();
let next = null, frame = null, now = 1000;
Object.assign(globalThis, {
  matchMedia: () => ({ matches: reduced }), getComputedStyle: () => ({}), addEventListener() {}, setTimeout: () => 0, clearTimeout() {},
  innerWidth: width, innerHeight: 700, scrollY: 0, location: { search: "?seed=1", hash: "", pathname: "/" },
  history: { replaceState: () => (location.hash = "") },
  requestAnimationFrame: (step) => (frame = step),
  localStorage: { getItem: (key) => storage[key] ?? null, setItem: (key, value) => (storage[key] = value) },
  document: Object.assign(page, {
    documentElement: new Element(), body: new Element(), activeElement: null, hidden: false, createElement: (tag) => new Element(tag),
    getElementById: (id) => byId.get(id) ?? byId.set(id, new Element()).get(id),
  }),
  fetch: async (path) => ({ ok: true, json: async () => (path === "text"
    ? { title: "", language: "en", conclusions: ["yes", "no", "owner decides"], text: JSON.parse(readFileSync(new URL("../lang/en.json", import.meta.url), "utf8")) } : next) }),
});
const settled = () => new Promise((done) => setImmediate(done));

next = steps[0].state;
storage["pixel-office-idle-life"] = "off";
const { inside } = await import(new URL("office.js", pathToFileURL(`${process.argv[2]}/`)));
const { FURNITURE_W, HELPER } = await import(new URL("scene.js", pathToFileURL(`${process.argv[2]}/`)));
const { readAddress } = await import(new URL("meetings.js", pathToFileURL(`${process.argv[2]}/`)));
const { positionOf } = await import(new URL("helpers.js", pathToFileURL(`${process.argv[2]}/`)));
while (!frame) await settled();

const nameOf = (person) => `${person.profile}#${person.key}`;

/** The labels of the subagents of each job, and whether they, the drawn badges and every "+N" are as many as the state says. */
function helpersOn({ people, room, spotOf }, wrong) {
  const numbers = document.getElementById("teams").children.flatMap((team) => [team.children[1].children[1], ...team.querySelectorAll(".others")]);
  const behind = numbers.reduce((sum, { textContent }) => sum + Number(textContent), 0), all = next.jobs.reduce((sum, job) => sum + job.helpers.length, 0);
  if (badges + behind !== all) wrong.add(`${badges} drawn subagents +${behind} instead of ${all}`);
  const seats = new Map(document.getElementById("teams").children.flatMap((team) => team.children[2].children).map((seat) => [seat.dataset.key, seat]));
  const found = {};
  for (const person of people.filter(({ job, leaving, meeting, seat }) => job && !leaving && !meeting && seat !== undefined)) {
    const [worker, , places] = seats.get(person.key).children, labels = places.children.filter(({ className }) => className === "helper");
    const more = places.children.find(({ className }) => className === "others")?.textContent ?? "", live = person.job.helpers.length;
    if (labels.length > 3 || labels.length + Number(more) !== live) wrong.add(`${labels.length} subagents ${more} instead of ${live}`);
    if (live || person.helpers.size) found[person.job.card] = { says: labels.map(({ textContent }) => textContent), more, parent: worker.children[0].textContent, below: worker.children[1].children[1].textContent };
    const spot = spotOf(person.profile, person.seat);
    const boxes = [...person.helpers.values()].filter(({ at, handed }) => at && !handed).map((figure) => positionOf(figure, spot));
    for (const [index, box] of boxes.entries()) {
      if (box.x < spot.x - 1 || box.x + HELPER.w > spot.x + room.cell || box.y + HELPER.h > spot.y + 64) wrong.add(`a subagent is at ${box.x}, ${box.y}`);
      for (const other of boxes.slice(index + 1))
        if (Math.abs(box.x - other.x) < HELPER.w - 0.01 && Math.abs(box.y - other.y) < HELPER.h - 0.01) wrong.add("two subagents overlap");
      for (const walker of people.filter(({ place }) => place === "moving"))
        if (box.x < walker.x + 8 && walker.x < box.x + HELPER.w && box.y < walker.y + 13 && walker.y < box.y + HELPER.h && !walker.clip) wrong.add("somebody walks through a subagent");
    }
  }
  return found;
}

/** Whoever waits for the others in front of the door stands beside them, and nobody is taken from a card. */
function guestsOn({ people, moves, room }, wrong) {
  const waiting = people.filter((person) => person.meeting && person.place === "moving" && ![...moves].some((move) => move.person === person));
  for (const [index, person] of waiting.entries()) {
    if (person.x < 0 || person.x + 8 > 38) wrong.add(`${nameOf(person)} waits at ${person.x}`);
    if (waiting.slice(index + 1).some((other) => Math.abs(other.x - person.x) < 8)) wrong.add(`${nameOf(person)} waits in somebody else`);
  }
  if (people.some(({ meeting, job }) => meeting && job?.card)) wrong.add("somebody left a card for a meeting");
  return waiting.length;
}

function roomOf() {
  if (!document.getElementById("meeting").open) return null;
  const text = (id) => document.getElementById(id).textContent, guests = document.getElementById("guests").children;
  return { topic: text("topic"), project: text("project"), lasts: text("lasts"), result: document.getElementById("result").hidden ? "" : text("result"),
    host: document.getElementById("host").children.length, tabs: document.getElementById("tabs").hidden ? 0 : document.getElementById("tabs").children.length,
    guests: guests.map((guest) => [guest.dataset.key, guest.className.split(" ")[1], guest.children[0].className.split(" ")[1] ?? "", ...guest.children[0].children.map(({ textContent }) => textContent)]) };
}

const shown = [];
let told = 0;
for (const [index, step] of steps.entries()) {
  if (step.hidden) {
    document.hidden = true;
    page.listeners.visibilitychange();
  }
  if (index && step.state) {
    next = step.state;
    document.hidden = false;
    if (step.hidden) page.listeners.visibilitychange();
    else inside().poll();
    await settled();
  }
  if (step.open !== undefined) {
    location.hash = `#${step.open}`;
    readAddress();
  }
  if (step.press) document.getElementById("replay").listeners.click();
  const captions = new Set(), files = [], wrong = new Set(), noteFile = (text) => files.at(-1) === text || files.push(text);
  let scenes = 0, helpers = {}, walked = false, slips = 0, gathered = 0, lasted = 0;
  const inDoor = new Set();
  for (let time = 0; time < step.seconds; time += 0.1) {
    now += 100;
    frame(now);
    for (let turn = 0; turn < 30; turn++) await null;
    helpers = helpersOn(inside(), wrong);
    gathered = Math.max(gathered, guestsOn(inside(), wrong));
    for (const { person } of inside().moves) if (person.x === inside().room.gate.x && person.y < inside().room.walkY && person.y > inside().room.gate.y) inDoor.add(person.profile);
    const { people, moves, room, flights, spotOf } = inside(), above = document.getElementById("captions").children;
    scenes = Math.max(scenes, above.length);
    for (const caption of above) {
      captions.add(caption.textContent.trim());
      const [note, text] = caption.children.map((line) => line.textContent.length * Math.max(11 / room.size, 3.5) * 0.6), isLine = room.captionY < room.wall;
      const half = (isLine ? note + text : Math.max(note, text)) / 2, middle = parseFloat(caption.style.left) / room.size;
      const bottom = parseFloat(caption.style.top) / room.size, top = bottom - (isLine ? 4.5 : note ? 12 : 6);
      for (const [name, x] of Object.entries(room.furniture))
        if (middle + half > x && middle - half < x + FURNITURE_W[name] && bottom > room.wall) wrong.add(`a caption covers the ${name}`);
      if (isLine && top < room.wall - 7) wrong.add("a caption covers a window");
      if (middle - half < 38 || middle + half > room.w) wrong.add("a caption is outside the floor");
    }
    const giving = people.filter((person) => [...person.helpers.values()].some(({ handed }) => handed));
    slips = Math.max(slips, giving.length);
    if (giving.some(({ place }) => place !== "desk")) wrong.add("nobody is there to take a slip");
    walked ||= people.some((person) => [...person.helpers.values()].some((figure) => positionOf(figure, spotOf(person.profile, person.seat)).part < 4));
    for (const person of people) if (person.file) noteFile(`${person.profile} ${person.face ? "holds" : "walks with"}${person.file.returned ? " returned" : ""}`);
    if (flights.size) noteFile("flies");
    if (flights.size || inside().bursts.size || people.some(({ file }) => file)) lasted = time + 0.1;
    const carriers = people.filter(({ file }) => file).map(({ profile }) => profile);
    if (new Set(carriers).size < carriers.length) wrong.add("two workers of one bot carry a file");
    for (const { person } of moves) if (!people.includes(person)) wrong.add(`${nameOf(person)} walks and is not there`);
    const pair = people.filter(({ face }) => face);
    for (const person of pair) {
      if (person.y !== room.walkY || person.x < 38 || person.x + 8 > room.w) wrong.add(`${nameOf(person)} stands at ${person.x}, ${person.y}`);
      if (pair.some((other) => other !== person && Math.abs(other.x - person.x) < 20)) wrong.add(`${nameOf(person)} stands too close`);
    }
    const seats = people.filter(({ leaving, seat }) => !leaving && seat !== undefined).map(({ profile, seat }) => `${profile} ${seat}`);
    if (new Set(seats).size < seats.length) wrong.add("two have one seat");
  }
  const { people, tracks } = inside(), log = document.getElementById("log").children.map((line) => line.textContent);
  const button = document.getElementById("replay");
  shown.push({
    captions: [...captions], scenes, files, lasted, wrong: [...wrong], log: log.slice(told), button: button.hidden ? "" : button.textContent,
    desks: people.filter(({ place, job }) => job && place === "desk").map(({ job, sits }) => [job.card, sits]), tracks: tracks.length,
    moving: people.filter(({ place }) => place === "moving").length, helpers, walked, slips, areas: inside().room.areas,
    gathered, inDoor: [...inDoor].sort(), away: people.filter(({ meeting, place }) => meeting && place === "gate").map(({ profile }) => profile).sort(),
    sign: document.getElementById("meet").hidden ? "" : document.getElementById("meet").textContent.trim(), room: roomOf(), size: people.length,
    figures: people.reduce((sum, person) => sum + person.helpers.size, 0),
  });
  told = log.length;
}
console.log(JSON.stringify({ shown, storage }));
