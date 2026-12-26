// Plays states of the office to the lines without a browser. For each state it prints what every line says, the text in each
// of its places, its layers from back to front, how often confetti began during the next second, and for each train its card,
// whether it has a red signal, and in how many places it was.
// test_runs.py starts it if this computer has Node: play_lines.mjs <copy of office/web with a package.json> < states
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

/** As much of an element as the lines use. */
class Element {
  children = [];
  dataset = {};
  attributes = {};
  className = "";
  style = { setProperty() {} };
  classList = { toggle() {} };

  get firstElementChild() { return this.children[0] ?? null; }
  get lastElementChild() { return this.children.at(-1) ?? null; }
  get nextElementSibling() { return this.parent.children[this.parent.children.indexOf(this) + 1] ?? null; }
  append(...items) { for (const item of items) if (item instanceof Element) this.insertBefore(item, null); }
  insertBefore(item, next) {
    item.remove();
    item.parent = this;
    this.children.splice(next ? this.children.indexOf(next) : this.children.length, 0, item);
  }
  remove() { this.parent?.children.splice(this.parent.children.indexOf(this), 1); this.parent = null; }
  querySelector(selector) {
    for (const child of this.children) {
      const found = child.className.split(" ").includes(selector.slice(1)) ? child : child.querySelector(selector);
      if (found) return found;
    }
    return null;
  }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener() {}
  getContext() { return { clearRect() {}, fillRect() {}, measureText: () => ({ width: 0 }) }; }
}

const byId = new Map();
globalThis.matchMedia = () => ({ matches: false });
globalThis.getComputedStyle = () => ({});
globalThis.addEventListener = () => {};
globalThis.document = {
  documentElement: new Element(), activeElement: null, createElement: () => new Element(),
  getElementById: (id) => byId.get(id) ?? byId.set(id, new Element()).get(id),
};

const web = pathToFileURL(`${process.argv[2]}/`);
const { speak } = await import(new URL("page.js", web)), lines = await import(new URL("lines.js", web));
speak({ language: "en", text: JSON.parse(readFileSync(new URL("../lang/en.json", import.meta.url), "utf8")) });
lines.start({ colorOf: () => "#ffffff", lookOf: () => ({}), openCard() {}, openRuns() {} });

const MOST = 3;                 // animations at once, as in office.js
const bursts = new Set();         // that are counted
const textsOf = (element) => [element.textContent, ...element.children.map(textsOf)].flat().filter(Boolean);
let tick = 0;
const shown = JSON.parse(readFileSync(0, "utf8")).map(({ state, played }) => {
  const kinds = new Map(Object.entries(played));
  lines.follow(state.lines, state.now, kinds, Math.max(0, MOST - kinds.size - lines.riding(new Set())), new Set());
  lines.renderStrip(1200, 4);
  const places = new Map(), rows = document.getElementById("lines").children.filter(({ dataset }) => dataset.key !== "more");
  const trainsOf = (row) => row.querySelector(".trains").children, confetti = new Map();
  for (let step = 0; step <= 10; step++) {
    if (step) lines.frame(0.1, tick++);
    for (const train of rows.flatMap(trainsOf)) places.set(train, (places.get(train) ?? new Set()).add(train.style.transform));
    for (const row of rows)
      for (const burst of row.querySelector(".track").children.filter((child) => child.className === "sparks" && !bursts.has(child))) {
        bursts.add(burst);
        confetti.set(row, (confetti.get(row) ?? 0) + 1);
      }
  }
  return Object.fromEntries(rows.map((row) => [row.dataset.key, { says: row.attributes["aria-label"], texts: textsOf(row), confetti: confetti.get(row) ?? 0,
    layers: row.querySelector(".track").children.map(({ className }) => className).filter((name) => name !== "sparks"), trains: Object.fromEntries(
    trainsOf(row).map((train) => [train.dataset.key, { card: train.dataset.card, red: train.className.includes("stuck"), places: places.get(train).size }])) }]));
});
console.log(JSON.stringify(shown));
