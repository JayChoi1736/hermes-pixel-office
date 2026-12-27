// Open alerts and AI quota: the button in the header, the gauges on the wall, and what the side panel says about both.
import { $, button, clock, facts, language, make, say, setText, sync } from "./page.js";

const OLD_CHECK_SECONDS = 7 * 3600;
const LOW = 20, CRITICAL = 5;       // percent
const WIDTH = 32, TALLEST = 11;     // of a gauge on the wall, in art pixels
const SMALLEST = 21;                // height in which two lines can be read, in pixels of the screen
const SMALLEST_TEXT = 11, LARGEST_TEXT = 16, BESIDE_TEXT = 13;      // BESIDE_TEXT: padding and gap of a gauge in office.css, and one to spare
const ROW_HEIGHT = 34, ROW_GAP = 6, ROW_EDGES = 24, WIDEST_IN_ROW = 200;      // as in office.css

/** "off" without a source, "unknown" when the source is old, "none" or "open". */
export function alertState(signals) {
  if (!signals) return "off";
  return signals.old ? "unknown" : signals.alerts.length ? "open" : "none";
}

export function gaugeState({ remaining_percent: left, checked_at: at }, now) {
  if (now - at > OLD_CHECK_SECONDS) return "old";
  return left < CRITICAL ? "critical" : left < LOW ? "low" : "good";
}

/** As the source has it: 19.96 does not read as 20 beside the colour of less than 20. */
const percentOf = (gauge) => `${new Intl.NumberFormat(language, { maximumFractionDigits: 20 }).format(gauge.remaining_percent)}%`;

/** Font size with which name and percent of every gauge fit side by side into `width`. It can be too small to read. */
function textSize(gauges, width, height) {
  const pen = make("canvas").getContext("2d");
  pen.font = `bold 100px ${getComputedStyle(document.body).fontFamily}`;
  const longest = Math.max(...gauges.map((gauge) => pen.measureText(gauge.name + percentOf(gauge)).width)) / 100;
  return Math.min(LARGEST_TEXT, Math.max(SMALLEST_TEXT, height * 0.42), Math.floor((10 * (width - BESIDE_TEXT)) / longest) / 10);
}

/** Height of one gauge between the ceiling and the door in pixels of the screen, or 0 if they cannot all be read there. */
export function heightOnWall(gauges, { door, size }) {
  const height = Math.min(TALLEST * size, Math.floor(((door.y - 2) * size) / gauges.length));
  return height < SMALLEST || textSize(gauges, WIDTH * size, height) < SMALLEST_TEXT ? 0 : height;
}

export function renderAlerts(signals) {
  const element = $("alerts"), state = alertState(signals);
  element.hidden = state === "off" || state === "none";
  element.classList.toggle("unknown", state === "unknown");
  setText(element, state === "unknown" ? say("alerts.unknown") : say("alerts.open", { n: signals?.alerts.length }));
}

/** `room` is where everything is in the scene. With a `height` the gauges hang on its wall, and else they are a row below the header. */
export function renderGauges({ signals, now }, room, height, open) {
  const box = $("gauges"), { size } = room, gauges = signals?.gauges ?? [];
  box.setAttribute("aria-label", say("gauge.all"));
  box.style.setProperty("--h", height ? `${height}px` : "");
  Object.assign(box.style, height
    ? { left: `${2 * size}px`, top: `${$("scene").offsetTop + size}px`, width: `${WIDTH * size}px` } : { left: "", top: "", width: "" });
  if (gauges.length) {
    const inRow = Math.min(WIDEST_IN_ROW, (box.clientWidth - ROW_EDGES - ROW_GAP * (gauges.length - 1)) / gauges.length);
    const text = height ? textSize(gauges, WIDTH * size, height) : Math.max(SMALLEST_TEXT, textSize(gauges, inRow, ROW_HEIGHT));
    box.style.setProperty("--text", `${text}px`);
  }
  sync(box, gauges, (gauge) => gauge.id, () => createGauge(open), (element, gauge) => updateGauge(element, gauge, now));
}

function createGauge(open) {
  const element = button("gauge", () => open(element.dataset.key)), bar = make("span", "bar");
  bar.append(make("i"));
  element.append(make("span", "name"), make("span", "left"), bar, make("span", "checked"));
  return element;
}

function updateGauge(element, gauge, now) {
  const [name, left, bar, checked] = element.children, state = gaugeState(gauge, now), percent = percentOf(gauge);
  element.className = `gauge ${state}`;
  setText(name, gauge.name);
  setText(left, percent);
  bar.firstElementChild.style.width = `${gauge.remaining_percent}%`;
  bar.hidden = state === "old";
  checked.hidden = state !== "old";
  setText(checked, clock(gauge.checked_at));
  element.setAttribute("aria-label",
    say("gauge.label", { name: gauge.name, left: percent.slice(0, -1), state: say(`gauge.${state}`), at: clock(gauge.checked_at) }));
}

/** Each fills the body of the side panel and returns its title. */
export function alertPanel(body, signals) {
  const state = alertState(signals), alerts = signals?.alerts ?? [];
  if (state === "unknown") {
    body.append(make("p", "", signals.updated === null ? say("alerts.unreadable") : say("alerts.old", { at: clock(signals.updated) })));
    if (alerts.length) body.append(make("p", "", say("alerts.before")));
  } else if (!alerts.length) body.append(make("p", "", say("alerts.none")));
  for (const { title, detail, level, since } of alerts) {
    body.append(make("h3", `alert ${level}`, `${say(`alerts.${level}`)} · ${title}`), make("p", "quote", detail),
      make("small", "", since === null ? say("alerts.sinceUnknown") : say("alerts.since", { at: clock(since) })));
  }
  return say("alerts.title");
}

export function gaugePanel(body, { signals, now }, id) {
  const gauge = signals?.gauges.find((item) => item.id === id);
  if (!gauge) {
    body.append(make("p", "", say("panel.nothing")));
    return say("gauge.all");
  }
  facts(body, [["gauge.left", percentOf(gauge)], ["gauge.state", say(`gauge.${gaugeState(gauge, now)}`)],
    ["gauge.reset", gauge.reset_at === null ? say("gauge.unknown") : clock(gauge.reset_at)], ["gauge.checked", clock(gauge.checked_at)]]);
  return `${say("gauge.all")} · ${gauge.name}`;
}
