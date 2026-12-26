// Lays out invented runs of many shapes and sizes, and prints what overlaps, runs through a station or the flag, or leaves the page.
// test_runs.py starts it if this computer has Node.
import { readFile } from "node:fs/promises";

// Without a package.json, Node takes a .js file for an old kind of module. The page's own file is loaded as text instead.
const source = await readFile(new URL("../web/route.js", import.meta.url), "utf8");
const { LABEL, mapFor, strip, wayBetween } = await import(`data:text/javascript,${encodeURIComponent(source)}`);

let state = 23;                 // this start gives graphs in which a wrong order of the lanes is seen
const dice = () => ((state = (state * 48271) % 2147483647) / 2147483647);
const pick = (count) => Math.floor(dice() * count);

const SHAPES = {
  chain: (index) => (index ? [index - 1] : []),
  parallel: (index, count) => (index === 0 ? [] : index < count - 1 ? [0] : [...Array(count).keys()].slice(1, -1)),
  unlinked: () => [],
  layers: (index) => [...Array(index).keys()].filter((before) => Math.floor(before / 4) === Math.floor(index / 4) - 1 && dice() < 0.6),
  tangle: (index) => [...new Set(Array.from({ length: Math.min(index, pick(4)) }, () => Math.max(0, index - 1 - pick(7))))],
};

/** What the server sends for such a run: only direct links, sorted by depth, and the flag at the end. */
function stopsOf(shape, count, checked) {
  const stops = [], behind = new Map();
  for (let index = 0; index < count; index++) {
    const all = SHAPES[shape](index, count), implied = new Set(all.flatMap((before) => [...behind.get(before)]));
    behind.set(index, new Set([...all, ...implied]));
    const after = all.filter((before) => !implied.has(before));
    stops.push({ id: index, after, depth: 1 + Math.max(-1, ...after.map((before) => stops[before].depth)) });
  }
  const waited = new Set(stops.flatMap(({ after }) => after)), ends = stops.filter(({ id }) => !waited.has(id)).map(({ id }) => id);
  const depth = Math.max(...stops.map((stop) => stop.depth)) + 1, final = checked && stops.find(({ id }) => id === ends[0]);
  if (final) final.depth = depth - 1;         // the final check ends the line, also when a card was not linked to it
  stops.sort((a, b) => (a === final) - (b === final) || a.depth - b.depth || a.id - b.id);
  return [...stops, { id: "flag", after: final ? [final.id] : ends, depth }];
}

const box = (left, top, right, bottom) => ({ left, top, right, bottom });
const meet = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;

/** The place of a straight track without its ends, where others may turn off. */
function bed({ a, b }, v) {
  const [x, y] = a.x === b.x ? [v, -v] : [-v, v];
  return box(Math.min(a.x, b.x) - x, Math.min(a.y, b.y) - y, Math.max(a.x, b.x) + x, Math.max(a.y, b.y) + y);
}

function problemsOf({ v, w, h, train, lift, spots, links, label }, stops, dot, kind) {
  const problems = [], boxes = [];
  for (const { id } of stops) {
    const { x, y, left } = spots.get(id), ahead = left ? train.mid : train.w - train.mid, half = (dot * v) / 2, top = y - lift * v;
    boxes.push([id, "train", box(x - (train.w - ahead) * v, top - train.h * v, x + ahead * v, top)]);
    if (id === "flag") {
      const pole = left ? x - (train.pole + 6) * v : x + train.pole * v;
      boxes.push([id, "flag", box(pole, y - 13 * v, pole + 7 * v, y)]);
      continue;
    }
    boxes.push([id, "station", box(x - half, top, x + half, top + dot * v)]);
    if (kind === "columns") boxes.push([id, "text", box(x - LABEL / 2, top + dot * v, x + LABEL / 2, top + dot * v + 73)]);
    if (kind === "rows") boxes.push([id, "text", box(label, top + half - 26, w - 8, top + half + 26)]);
  }
  boxes.forEach(([id, name, a], index) => {
    if (a.left < 0 || a.right > w || a.top < 0 || a.bottom > h) problems.push(`${name} ${id} is not on the page`);
    for (const [other, otherName, b] of boxes.slice(index + 1))
      if ((id !== other || otherName !== "flag") && meet(a, b)) problems.push(`${name} ${id} on ${otherName} ${other}`);
  });
  const tracks = links.flatMap(({ from, to, points }) => points.slice(1).map((b, index) => ({ from, to, a: points[index], b })))
    .filter(({ a, b }) => a.x !== b.x || a.y !== b.y);
  tracks.forEach((one, index) => {
    const { from, to, a, b } = one;
    if (a.x === b.x && (a.x < train.mid * v || a.x > w - train.mid * v))
      problems.push(`a train from ${from} to ${to} leaves the page`);
    for (const other of tracks.slice(index + 1))
      if ((a.x === b.x) === (other.a.x === other.b.x) && new Set([from, to, other.from, other.to]).size === 4 && meet(bed(one, v), bed(other, v)))
        problems.push(`links ${from} ${to} and ${other.from} ${other.to} are on one track`);
  });
  const toFlag = new Set(["flag"]);
  for (const { id } of [...stops].reverse()) if (stops.some((next) => toFlag.has(next.id) && next.after.includes(id))) toFlag.add(id);
  for (const id of toFlag) {
    const way = wayBetween({ spots, links }, id, "flag");
    if (way.some(({ x, y }, index) => index && x !== way[index - 1].x && y !== way[index - 1].y))
      problems.push(`the way from ${id} to the flag leaves the track`);
  }
  if (kind === "rows" && stops.some(({ id }) => id !== "flag" && spots.get(id).y >= spots.get("flag").y))
    problems.push("the flag is not at the end");
  const count = stops.reduce((sum, { after }) => sum + after.length, 0);
  if (kind !== "strip" && links.length !== count) problems.push(`${links.length} links instead of ${count}`);
  for (const { from, to, points } of links) {
    const [first, last] = [points[0], points.at(-1)], [a, b] = [spots.get(from), spots.get(to)];
    if (first.x !== a.x || first.y !== a.y || last.x !== b.x || last.y !== b.y) problems.push(`link ${from} ${to} has loose ends`);
    points.slice(1).forEach((point, index) => {
      const before = points[index], thin = box(Math.min(before.x, point.x) - 1, Math.min(before.y, point.y) - 1,
        Math.max(before.x, point.x) + 1, Math.max(before.y, point.y) + 1);
      if (before.x !== point.x && before.y !== point.y) problems.push(`link ${from} ${to} is not straight`);
      if (thin.left < 0 || thin.right > w) problems.push(`link ${from} ${to} is not on the page`);
      for (const [id, name, other] of boxes)
        if (name !== "train" && (name === "flag" || (id !== from && id !== to)) && meet(thin, other))
          problems.push(`link ${from} ${to} runs through ${name} ${id}`);
    });
  }
  return problems;
}

let checked = 0;
for (const shape of Object.keys(SHAPES))
  for (const count of [1, 2, 3, 5, 8, 11, 15, 22, 30, 45])
    for (let round = 0; round < (["layers", "tangle"].includes(shape) ? 14 : 2); round++) {
      const stops = stopsOf(shape, count, round % 2 === 1), layouts = [];
      for (const width of [300, 366, 700, 760, 1100]) for (const v of [2, 3]) layouts.push([`strip ${width} ${v}`, strip(stops, width, v), 7, "strip"]);
      const small = count > 30 ? [] : [320];               // the smallest phone has no room for 45
      for (const width of [...small, 390, 639, 640, 844, 1280, 1440, 1920])
        layouts.push([`map ${width}`, mapFor(stops, width, width * 0.6), 9, width < 640 ? "rows" : "columns"]);
      for (const [name, layout, dot, kind] of layouts) {
        checked++;
        for (const problem of new Set(problemsOf(layout, stops, dot, kind))) console.log(`${shape} of ${count}, ${name}: ${problem}`);
      }
    }
console.log(`${checked} layouts`);
