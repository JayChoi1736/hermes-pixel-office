// Shows states of the office to the alert button, the gauges and their panels without a browser, and prints what each says.
// test_signals.py starts it if this computer has Node: play_signals.mjs <copy of office/web with a package.json> < states
import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";

/** As much of an element as signals.js uses. */
class Element {
  children = [];
  dataset = {};
  attributes = {};
  className = "";
  textContent = "";
  hidden = false;
  offsetTop = 0;
  style = { setProperty() {} };
  classList = { toggle: (name, on) => (this.className = on ? name : "") };

  get firstElementChild() { return this.children[0] ?? null; }
  get nextElementSibling() { return this.parent.children[this.parent.children.indexOf(this) + 1] ?? null; }
  append(...items) { for (const item of items) this.insertBefore(item, null); }
  insertBefore(item, next) {
    item.remove();
    item.parent = this;
    this.children.splice(next ? this.children.indexOf(next) : this.children.length, 0, item);
  }
  remove() { this.parent?.children.splice(this.parent.children.indexOf(this), 1); }
  contains() { return false; }
  setAttribute(name, value) { this.attributes[name] = value; }
  addEventListener() {}
  getContext() { return { measureText: (text) => ({ width: 60 * text.length }) }; }
}

const places = { alerts: new Element(), gauges: new Element(), scene: new Element() };
globalThis.getComputedStyle = () => ({ fontFamily: "monospace" });
globalThis.document = { documentElement: {}, activeElement: null, createElement: () => new Element(), getElementById: (id) => places[id] };
const page = await import(pathToFileURL(`${process.argv[2]}/page.js`)), signals = await import(pathToFileURL(`${process.argv[2]}/signals.js`));
page.speak({ language: "en", text: JSON.parse(readFileSync(new URL("../lang/en.json", import.meta.url), "utf8")) });

const textsOf = (element) => (element.children.length ? element.children.flatMap(textsOf) : [element.textContent]);
const panelOf = (fill) => {
  const body = new Element(), title = fill(body);
  return [title, ...textsOf(body)];
};

const shown = JSON.parse(readFileSync(0, "utf8")).map((state) => {
  signals.renderAlerts(state.signals);
  signals.renderGauges(state, { size: 4 }, 30, () => {});
  return {
    button: places.alerts.hidden ? null : places.alerts.textContent,
    alerts: panelOf((body) => signals.alertPanel(body, state.signals)),
    gauges: places.gauges.children.map((gauge) => {
      const [name, left, bar, checked] = gauge.children;
      return { look: gauge.className, name: name.textContent, left: left.textContent, bar: bar.hidden ? null : bar.children[0].style.width,
        time: !checked.hidden, label: gauge.attributes["aria-label"], panel: panelOf((body) => signals.gaugePanel(body, state, gauge.dataset.key)) };
    }),
  };
});
const heights = [[3, 18, 4, 82], [3, 18, 3, 82], [3, 60, 3, 82], [12, 60, 3, 82], [3, 60, 3, 19.96], [3, 60, 3, 19.963217]].map(([count, y, size, left]) =>
  signals.heightOnWall(Array(count).fill({ name: "Falcon", remaining_percent: left }), { door: { y }, size }));
console.log(JSON.stringify({ shown, heights }));
