// Hand-offs as scenes: where on the free floor each one has room, the caption above it, and which ones nobody has seen yet.
import { $, clock, make, say, setText, sync } from "./page.js";

const MEMORY = "pixel-office-handoffs";
const DOOR = 38;                    // left of it stands the lead with the open questions, in art pixels
const GAP = 12;                     // between two hand-offs, where the floor is wide enough
const WIDE = 36, WIDEST = 68, NARROW = 14;      // a pair with its caption, the same with the time of a replay, one person without a caption

// ---- where they happen ---------------------------------------------------------------------------------------------

/** {show, middle, width, caption, x, key, shown}. `middle` is a function that says where it should be, and `x` its left edge. */
const scenes = new Set();
let waiting = [];                   // functions to call when a place gets free
let lastKey = 0, floor = 0;         // the width of the floor that the places are for

/** The left edge closest to `wanted` with `width` free pixels between `from` and `to`, or undefined. `taken` is a list of [left, right]. */
export function freePlace(wanted, width, from, to, taken) {
  const isFree = (x) => x >= from && x + width <= to && taken.every(([left, right]) => x + width <= left || x >= right);
  const edges = [wanted, from, to - width, ...taken.flatMap(([left, right]) => [left - width, right])];
  return edges.filter(isFree).sort((a, b) => Math.abs(a - wanted) - Math.abs(b - wanted))[0];
}

function placeFor({ middle, width }, others) {
  const wanted = Math.round(middle() - width / 2);
  const placeWith = (gap) => freePlace(wanted, width, DOOR, floor, others.map((other) => [other.x - gap, other.x + other.width + gap]));
  return placeWith(GAP) ?? placeWith(0) ?? (others.length ? undefined : Math.max(0, floor - width));
}

/** Waits until there is room beside the others. `floorOf` says how wide the floor is then. */
export async function openScene(show, middle, caption, floorOf) {
  const scene = { show, middle, caption, width: caption?.width ?? NARROW, x: 0, key: String(++lastKey), shown: false };
  for (;;) {
    floor = floorOf();
    const x = placeFor(scene, [...scenes]);
    if (x !== undefined) {
      scene.x = x;
      scenes.add(scene);
      return scene;
    }
    await new Promise((free) => waiting.push(free));
  }
}

export function closeScene(scene) {
  scenes.delete(scene);
  for (const free of waiting.splice(0)) free();
}

/** New places after the window changed its width. Returns the scenes that have no room any more. */
export function moveScenes(width) {
  if (width === floor) return [];
  floor = width;
  const placed = [], crowded = [];
  for (const scene of scenes) {
    const x = placeFor(scene, placed);
    if (x === undefined) crowded.push(scene);
    else placed.push(Object.assign(scene, { x }));
  }
  return crowded;
}

export const middleOf = ({ x, width }) => x + width / 2;

// ---- what stands above them ----------------------------------------------------------------------------------------

/** Nothing for a card that is done now: it has the confetti. */
export function captionOf({ kind, returned, at }, again) {
  if (kind === "completed" && !again) return null;
  return {
    text: say(`handoff.${kind}`, { n: returned }), note: again ? say("handoff.again", { time: clock(at) }) : "",
    kind: `${kind}${again ? " again" : ""}`, width: again ? WIDEST : WIDE,
  };
}

export function showCaptions({ size, wall }) {
  const shown = [...scenes].filter(({ caption, shown }) => caption && shown);
  sync($("captions"), shown, ({ key }) => key, ({ caption }) => {
    const element = make("p", `caption ${caption.kind}`);
    element.append(make("span", "note"), make("span"));
    return element;
  }, (element, scene) => {
    setText(element.firstElementChild, scene.caption.note);
    setText(element.lastElementChild, scene.caption.text);
    Object.assign(element.style, { left: `${middleOf(scene) * size}px`, top: `${(wall + 13) * size}px` });
  });
}

// ---- which ones nobody has seen ------------------------------------------------------------------------------------

/** {cursors: board -> newest event, missed: keys of hand-offs}, as it is in the storage of the browser. Null on the first visit. */
let memory = null;
let known = new Map();              // key -> hand-off, of the last 24 hours
const looked = new Set();           // boards that were read since the page was opened or came back

const keyOf = ({ board, event }) => `${board}:${event}`;
const boardOf = (key) => key.slice(0, key.lastIndexOf(":"));

function recall() {
  try {
    const found = JSON.parse(localStorage.getItem(MEMORY));
    return found?.cursors && Array.isArray(found.missed) ? found : null;
  } catch {
    return null;
  }
}

function remember(next) {
  if (JSON.stringify(next) === JSON.stringify(memory)) return;
  memory = next;
  try {
    localStorage.setItem(MEMORY, JSON.stringify(memory));
  } catch { /* a browser without storage forgets them */ }
}

/** The page is visible again, or another window has shown some. */
export function readMemory() {
  memory = recall() ?? memory;
}

export const lookAway = () => looked.clear();

/** Whether hand-offs on this board happened in front of an open page. Without `replay` in the settings nobody can see them later. */
export const isWatched = (board, { replay }) => !replay || looked.has(board);

/** Takes the hand-offs of a new state. What happened on a board since somebody last looked at it is missed. */
export function takeNote({ replay, cursors }) {
  if (!replay) return;
  known = new Map(replay.map((event) => [keyOf(event), event]));
  const isLate = ({ board, event }) => !looked.has(board) && event > (memory?.cursors[board] ?? Infinity);
  const kept = (memory?.missed ?? []).filter((key) => known.has(key) || !(boardOf(key) in cursors));
  const late = replay.filter(isLate).map(keyOf).filter((key) => !kept.includes(key));
  remember({ cursors: { ...memory?.cursors, ...cursors }, missed: [...kept, ...late] });
  for (const board of Object.keys(cursors)) looked.add(board);
}

/** The missed hand-offs, oldest first. */
export const missed = () => [...known].filter(([key]) => memory?.missed.includes(key)).map(([, event]) => event);

export function markSeen(events) {
  const seen = new Set(events.map(keyOf));
  remember({ ...memory, missed: memory.missed.filter((key) => !seen.has(key)) });
}

export function listenMemory(changed) {
  addEventListener("storage", ({ key }) => {
    if (key !== MEMORY) return;
    readMemory();
    changed();
  });
}
