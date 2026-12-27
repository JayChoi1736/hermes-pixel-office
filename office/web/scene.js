// Pixel drawing. The characters, their colours and the desk come from teknium1/hermes-pixel-office (MIT, see LICENSE).
// Every unit here is one art pixel; the page scales the small canvases up without smoothing.

export const DESK = 30;          // width of a desk
export const ROW = 66;           // height of one row of desks, labels and the places of subagents included
export const CELL = 40;          // narrowest seat
export const SIGN = 10;          // height of a team's name sign
export const BREAK = 15;         // floor along the wall, where the coffee, the water cooler and the plant stand
export const WALKWAY = BREAK + 15;      // the same and the free floor before the first team, where everybody walks
export const PERSON_H = 13;
export const CAT = { w: 10, h: 6 };
export const PAPER = { w: 24, h: 10 };
export const FILE = { w: 10, h: 8 };     // in somebody's hands, one pixel wider than the body on each side
// Inside a seat: where the character's head, the desk top and the desk front begin.
export const HEAD = 9, DESK_TOP = 19, DESK_FRONT = 29, HELPERS_TOP = 40;
export const HELPER = { w: 5, h: 7, pitch: 8 };         // a subagent, and from one to the next below it

const SKIN = ["#f0c8a0", "#c68b59", "#8d5524", "#ffdbac", "#e0ac69", "#a1665e"];
const SHIRT = ["#4fa4d8", "#d84f6f", "#5fce7a", "#c9a227", "#9b6fd8", "#d87f4f", "#4fc4b8", "#c96fb0"];
const HAIR = ["#2b2b2b", "#5a3825", "#c9a227", "#8a8a8a", "#7a3030", "#4a6741"];
const CONFETTI = ["#e8c170", "#5fce7a", "#d84f6f", "#4fa4d8", "#cfc4e8"];

function hash(text) {
  let h = 0;
  for (const letter of text) h = (h * 31 + letter.codePointAt(0)) | 0;
  return Math.abs(h);
}

/** How a bot looks. All workers of a bot look alike; `team` gives the first eight teams different shirts. */
export function looksOf(name, team = hash(name)) {
  const h = hash(name);
  return {
    skin: SKIN[h % 6], shirt: SHIRT[team % 8], hair: HAIR[(h >> 6) % 6],
    glasses: h % 4 === 0, tall: h % 5 === 0, side: h % 3 === 0,
  };
}

export function rect(ctx, x, y, w, h, color) {
  ctx.fillStyle = color;
  ctx.fillRect(Math.round(x), Math.round(y), w, h);
}

export function drawRoom(ctx, room) {
  for (let y = 0; y < room.h; y += 8)
    for (let x = 0; x < room.w; x += 8) rect(ctx, x, y, 8, 8, ((x + y) / 8) % 2 ? "#2a2138" : "#251d31");
  rect(ctx, 0, 0, room.w, room.wall, "#3a2f4b");
  rect(ctx, 0, room.wall - 1, room.w, 1, "#1c1526");
  for (const x of room.windows) {
    const y = room.wall - 18;
    rect(ctx, x, y, 16, 11, "#151022");
    rect(ctx, x + 1, y + 1, 14, 9, "#3b5a8f");
    rect(ctx, x + 3, y + 3, 4, 1, "#7fa8d8");
    rect(ctx, x + 8, y + 1, 1, 9, "#151022");
  }
  for (const area of Object.values(room.areas)) {
    const x = room.x0 + area.column * room.cell + 1, w = area.across * room.cell - 2;
    rect(ctx, x, area.y, w, area.h - 2, area.color);
    rect(ctx, x + 1, area.y + 1, w - 2, area.h - 4, "#332a45");
  }
  const { x, y } = room.door;
  rect(ctx, x, y, 12, 17, "#54381f");
  rect(ctx, x + 1, y + 1, 10, 16, "#6b4a2f");
  rect(ctx, x + 3, y + 3, 6, 4, "#54381f");
  rect(ctx, x + 9, y + 10, 1, 1, "#e8c170");
  for (const [name, x] of Object.entries(room.furniture)) FURNITURE[name](ctx, x, room.wall + BREAK - 1);
}

export const FURNITURE_W = { coffee: 11, cooler: 6, cushion: 12, plant: 7 };

/** Everything that stands along the wall, from its left edge and the line on the floor where it stands. */
const FURNITURE = {
  coffee(ctx, x, floor) {
    rect(ctx, x, floor - 6, 11, 6, "#7a5636");
    rect(ctx, x, floor - 6, 11, 1, "#a07c52");
    rect(ctx, x + 5, floor - 4, 1, 3, "#54381f");
    rect(ctx, x + 2, floor - 14, 7, 8, "#8b8598");
    rect(ctx, x + 3, floor - 11, 5, 4, "#191524");
    rect(ctx, x + 4, floor - 9, 3, 2, "#efe9fb");
    rect(ctx, x + 3, floor - 13, 1, 1, "#d84f6f");
  },
  cooler(ctx, x, floor) {
    rect(ctx, x + 1, floor - 9, 4, 4, "#7fc8f8");
    rect(ctx, x + 2, floor - 8, 1, 2, "#c4e6fc");
    rect(ctx, x, floor - 5, 6, 5, "#cfc4e8");
    rect(ctx, x + 2, floor - 4, 2, 1, "#4fa4d8");
    rect(ctx, x + 1, floor - 1, 4, 1, "#8b8598");
  },
  cushion(ctx, x, floor) {
    rect(ctx, x + 1, floor - 3, 10, 3, "#8c3b52");
    rect(ctx, x, floor - 2, 12, 1, "#8c3b52");
    rect(ctx, x + 1, floor - 3, 10, 1, "#b8506c");
  },
  plant(ctx, x, floor) {
    rect(ctx, x + 1, floor - 5, 5, 5, "#8d5524");
    rect(ctx, x + 1, floor - 5, 5, 1, "#b06d30");
    rect(ctx, x + 3, floor - 10, 1, 5, "#3a8a4c");
    rect(ctx, x + 1, floor - 13, 5, 5, "#4aa860");
    rect(ctx, x, floor - 10, 2, 3, "#5fce7a");
    rect(ctx, x + 5, floor - 11, 2, 3, "#5fce7a");
    rect(ctx, x + 2, floor - 14, 3, 2, "#5fce7a");
  },
};

const SCREENS = {
  run: (t) => (t % 4 < 2 ? "#1c7a3c" : "#12502a"), write: (t) => (t % 2 ? "#2c7a4c" : "#1c5a38"),
  research: (t) => (t % 6 < 3 ? "#3b6ab8" : "#4a7cc8"), github: (t) => (t % 6 < 3 ? "#3b6ab8" : "#4a7cc8"),
  read: () => "#8a7f5a", look: () => "#9b6fd8", idle: () => "#1f2430", quiet: () => "#1f2430",
};

export function drawDesk(ctx, x, y, activity, tick) {
  rect(ctx, x, y + DESK_TOP, DESK, 10, "#7a5636");
  rect(ctx, x, y + DESK_FRONT, DESK, 2, "#54381f");
  rect(ctx, x + 1, y + DESK_FRONT + 2, 2, 2, "#3c2814");
  rect(ctx, x + DESK - 3, y + DESK_FRONT + 2, 2, 2, "#3c2814");
  rect(ctx, x + 21, y + 11, 8, 8, "#191524");
  rect(ctx, x + 26, y + 19, 2, 2, "#4a4a5a");
  rect(ctx, x + 11, y + DESK_TOP - 1, 10, 1, "#4a4a5a");
  if (activity) rect(ctx, x + 22, y + 12, 6, 5, (SCREENS[activity] ?? (() => "#2f6b4a"))(tick));
}

/** pose: {step} while walking, {hands} while typing, {sad} for a slow walk back, {nap} with closed eyes, {face} -1 or 1 to one side. */
export function drawPerson(ctx, look, x, y, pose = {}) {
  const walking = pose.step !== undefined;
  const top = y + (walking && pose.step % 2 ? 1 : 0) + (pose.sad || pose.nap ? 1 : 0);
  rect(ctx, x + 2, top, 4, 3, look.hair);
  if (look.side) rect(ctx, x + 1, top + 1, 1, 2, look.hair);
  if (look.tall) rect(ctx, x + 2, top - 1, 4, 1, look.hair);
  rect(ctx, x + 2, top + 2, 4, 3, look.skin);
  const eyes = top + (pose.sad ? 4 : 3);
  if (look.glasses) rect(ctx, x + 2, eyes, 4, 1, "#222a44");
  else if (pose.nap) rect(ctx, x + 2, eyes, 4, 1, "#00000055");
  else for (const eye of pose.face ? [pose.face > 0 ? 5 : 2] : [3, 5]) rect(ctx, x + eye, eyes, 1, 1, "#111");
  if (pose.face) rect(ctx, pose.face > 0 ? x + 2 : x + 5, top + 2, 1, 2, look.hair);
  const body = y + 5 + (walking && pose.step % 2 ? 1 : 0);
  rect(ctx, x + 1, body, 6, 5, look.shirt);
  rect(ctx, x, body + 1, 1, 3, look.skin);
  rect(ctx, x + 7, body + 1, 1, 3, look.skin);
  if (look.workshop) drawWorkClothes(ctx, x, top, body, look.shirt);
  if (pose.hands) rect(ctx, x + 7, body + 3, 2, 1, look.skin);
  if (pose.face) rect(ctx, pose.face > 0 ? x + 7 : x - 2, body + 1, 3, 2, look.skin);
  const long = walking ? pose.step % 2 : -1;
  rect(ctx, x + 2, y + 10, 1, long === 1 ? 2 : 3, "#15131f");
  rect(ctx, x + 5, y + 10, 1, long === 0 ? 2 : 3, "#15131f");
}

/** A yellow helmet, and an open orange vest with a light stripe. */
function drawWorkClothes(ctx, x, top, body, shirt) {
  rect(ctx, x + 2, top - 1, 4, 1, "#ffd83d");
  rect(ctx, x + 1, top, 6, 1, "#ffd83d");
  rect(ctx, x + 3, top - 1, 1, 2, "#fff3b0");
  rect(ctx, x, top + 1, 8, 1, "#d9a514");
  rect(ctx, x + 1, body, 6, 5, "#ff7a1a");
  rect(ctx, x + 3, body, 2, 2, shirt);
  rect(ctx, x + 1, body + 2, 6, 1, "#fff6c2");
}

/** The hammer in the right hand of the person at `x` and `y`: up, and then down for a moment. */
export function drawHammer(ctx, look, x, y, tick) {
  const up = tick % 8 < 5;
  rect(ctx, x + 7, y + 6, 2, 2, look.skin);
  if (up) {
    rect(ctx, x + 9, y + 2, 1, 6, "#b06d30");
    rect(ctx, x + 8, y, 4, 2, "#c9d3e0");
  } else {
    rect(ctx, x + 9, y + 7, 4, 1, "#b06d30");
    rect(ctx, x + 12, y + 5, 2, 4, "#c9d3e0");
  }
}

/** The same hammer on the way: it goes up and down close to the body, because bubbles stand on both sides of the path. */
export function drawCarriedHammer(ctx, look, x, y, tick) {
  const top = y + (tick % 8 < 5 ? 2 : 5);
  rect(ctx, x + 7, top + 2, 1, 4, "#b06d30");
  rect(ctx, x + 6, top, 3, 2, "#c9d3e0");
  rect(ctx, x + 6, top + 3, 2, 2, look.skin);
}

/** A subagent: smaller than a worker, in the shirt of its team and with a yellow badge until it {isDone}. pose: {step} while walking, {slip}, {works}. */
export function drawHelper(ctx, look, x, y, { step, slip = false, works = false, isDone = false }) {
  const top = y + (works ? 1 : 0);
  rect(ctx, x + 1, top, 3, 1, look.hair);
  rect(ctx, x + 1, top + 1, 3, 2, look.skin);
  for (const eye of [1, 3]) rect(ctx, x + eye, top + 1, 1, 1, "#111");
  rect(ctx, x, y + 3, HELPER.w, 3, look.shirt);
  if (!isDone) rect(ctx, x + 1, y + 3, 2, 2, "#ffe14d");
  for (const leg of [1, 3]) if (step === undefined || step % 2 === leg >> 1) rect(ctx, x + leg, y + 6, 1, 1, "#efe9fb");
  if (slip) drawSlip(ctx, x + 4, y + 2, isDone);
}

/** The slip of paper with the part of the task that a subagent gets. It is green when that part is over. */
export function drawSlip(ctx, x, y, isDone = false) {
  rect(ctx, x, y, 3, 3, isDone ? "#7ee08f" : "#fffaf0");
  rect(ctx, x, y + 1, 2, 1, isDone ? "#1c7a3c" : "#6b6478");
}

/** What somebody at the coffee machine or the plant holds. `x` and `y` are those of the person. */
export const HOLDS = {
  coffee(ctx, x, y, tick) {
    rect(ctx, x + 7, y + 7, 3, 3, "#efe9fb");
    rect(ctx, x + 7, y + 7, 3, 1, "#6b4a2f");
    const steam = (tick >> 1) % 4;
    if (steam < 3) rect(ctx, x + 8 + (steam % 2), y + 5 - steam, 1, 1, "#ffffff88");
  },
  plant(ctx, x, y, tick) {
    rect(ctx, x + 8, y + 5, 4, 3, "#8fa3b8");
    rect(ctx, x + 9, y + 4, 2, 1, "#8fa3b8");
    rect(ctx, x + 12, y + 5, 1, 1, "#8fa3b8");
    for (const drop of [0, 2]) rect(ctx, x + 13, y + 6 + ((tick + drop) % 4), 1, 1, "#7fc8f8");
  },
};

const HEART = [0b01010, 0b11111, 0b01110, 0b00100], NOTE = [0b00111, 0b00101, 0b01101, 0b01100], SUN = [0b10101, 0b01110, 0b11111, 0b10101];
const TOPICS = [[HEART, "#d84f6f"], [NOTE, "#4fa4d8"], [SUN, "#c9a227"]];
const Z = [0b1111, 0b0010, 0b0100, 0b1111];

function drawBits(ctx, rows, width, x, y, color) {
  rows.forEach((bits, row) => {
    for (let column = 0; column < width; column++)
      if (bits & (1 << (width - 1 - column))) rect(ctx, x + column, y + row, 1, 1, color);
  });
}

/** Small talk over the water cooler: a picture instead of words, from one side and then from the other. */
export function drawTalk(ctx, x, floor, tick) {
  const turn = tick >> 4, [picture, color] = TOPICS[turn % TOPICS.length];
  rect(ctx, x - 1, floor - 16, 8, 6, "#efe9fb");
  rect(ctx, turn % 2 ? x + 6 : x - 1, floor - 10, 1, 1, "#efe9fb");
  drawBits(ctx, picture, 5, x + (turn % 2 ? 1 : 0), floor - 15, color);
}

/** Zs that rise beside the head of somebody who dozes. */
export function drawZs(ctx, x, y, tick) {
  const step = (tick >> 2) % 6;
  if (step < 5) drawBits(ctx, Z, 4, x - 6 - (step % 2), y + 5 - step, "#b3a7cc");
}

const FUR = "#f2a24a", STRIPE = "#b4622b", MUZZLE = "#fbe9cf";

/** The office cat in a box of CAT.w by CAT.h. pose: {step} while walking, {left} for its direction, {nap} with closed eyes. */
export function drawCat(ctx, x, y, { step, left = false, nap = false, tail = false } = {}) {
  const part = (dx, dy, w, h, color) => rect(ctx, x + (left ? CAT.w - dx - w : dx), y + dy, w, h, color);
  const lies = step === undefined;
  if (lies) {
    part(1, 3, 6, 3, FUR);
    for (const stripe of [2, 4]) part(stripe, 3, 1, 2, STRIPE);
    part(0, tail ? 3 : 5, 1, 1, STRIPE);
    part(0, 4, 1, 1, STRIPE);
  } else {
    part(1, 2, 6, 2, FUR);
    for (const stripe of [2, 4]) part(stripe, 2, 1, 1, STRIPE);
    part(0, step % 4 < 2 ? 0 : 1, 1, 2, STRIPE);
    for (const leg of step % 2 ? [1, 5] : [2, 6]) part(leg, 4, 1, 2, FUR);
  }
  const head = lies ? 1 : 0;
  part(5, head, 1, 1, STRIPE);
  part(9, head, 1, 1, STRIPE);
  part(5, head + 1, 5, 2, FUR);
  part(6, head + 3, 4, 1, MUZZLE);
  for (const eye of [6, 9]) part(eye, head + 2, 1, 1, nap ? STRIPE : "#1a1423");
}

/** A card on its way, in the colour of its board. A returned one has a red mark. */
export function drawFile(ctx, x, y, { color, returned = false }) {
  rect(ctx, x, y, FILE.w, FILE.h, "#15131f");
  rect(ctx, x + 1, y + 1, FILE.w - 2, FILE.h - 2, "#fffaf0");
  rect(ctx, x + 1, y + 1, FILE.w - 2, 2, color);
  rect(ctx, x + 2, y + 4, 5, 1, "#6b6478");
  rect(ctx, x + 2, y + 6, 3, 1, "#6b6478");
  if (returned) rect(ctx, x + 6, y + 4, 3, 3, "#e0241b");
}

export class Confetti {
  constructor(x, y) {
    this.age = 0;
    this.pieces = Array.from({ length: 42 }, (_, i) => ({
      x, y, vx: (Math.random() - 0.5) * 70, vy: -Math.random() * 45 - 5, color: CONFETTI[i % CONFETTI.length],
    }));
  }

  /** Moves and draws the pieces. Returns false when the burst is over. */
  draw(ctx, seconds) {
    this.age += seconds;
    for (const piece of this.pieces) {
      piece.vy += 90 * seconds;
      piece.x += piece.vx * seconds;
      piece.y += piece.vy * seconds;
      rect(ctx, piece.x, piece.y, 1, 1, piece.color);
    }
    return this.age < 1.5;
  }
}
