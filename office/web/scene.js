// Pixel drawing. The characters, their colours and the desk come from teknium1/hermes-pixel-office (MIT, see LICENSE).
// Every unit here is one art pixel; the page scales the small canvases up without smoothing.

export const DESK = 30;          // width of a desk
export const ROW = 47;           // height of one row of desks, labels included
export const CELL = 40;          // narrowest seat
export const SIGN = 10;          // height of a team's name sign
export const WALKWAY = 18;       // free floor between the wall and the first team
export const PAPER = { w: 24, h: 10 };
// Inside a seat: where the character's head, the desk top and the desk front begin.
export const HEAD = 9, DESK_TOP = 19, DESK_FRONT = 29;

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

function rect(ctx, x, y, w, h, color) {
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
  const plant = room.w - 7;
  rect(ctx, plant, room.wall - 1, 4, 4, "#5fce7a");
  rect(ctx, plant - 1, room.wall - 3, 2, 3, "#4aa860");
  rect(ctx, plant + 3, room.wall - 2, 2, 3, "#4aa860");
  rect(ctx, plant, room.wall + 3, 4, 3, "#8d5524");
}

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
  if (activity) rect(ctx, x + 22, y + 12, 6, 5, (SCREENS[activity] ?? (() => "#2f6b4a"))(tick));
}

/** pose: {step} while walking, {hands} while typing, {sad} for a slow walk back. */
export function drawPerson(ctx, look, x, y, pose = {}) {
  const walking = pose.step !== undefined;
  const top = y + (walking && pose.step % 2 ? 1 : 0) + (pose.sad ? 1 : 0);
  rect(ctx, x + 2, top, 4, 3, look.hair);
  if (look.side) rect(ctx, x + 1, top + 1, 1, 2, look.hair);
  if (look.tall) rect(ctx, x + 2, top - 1, 4, 1, look.hair);
  rect(ctx, x + 2, top + 2, 4, 3, look.skin);
  const eyes = top + (pose.sad ? 4 : 3);
  if (look.glasses) rect(ctx, x + 2, eyes, 4, 1, "#222a44");
  else for (const eye of [3, 5]) rect(ctx, x + eye, eyes, 1, 1, "#111");
  const body = y + 5 + (walking && pose.step % 2 ? 1 : 0);
  rect(ctx, x + 1, body, 6, 5, look.shirt);
  rect(ctx, x, body + 1, 1, 3, look.skin);
  rect(ctx, x + 7, body + 1, 1, 3, look.skin);
  if (pose.hands) rect(ctx, x + 7, body + 3, 2, 1, look.skin);
  const long = walking ? pose.step % 2 : -1;
  rect(ctx, x + 2, y + 10, 1, long === 1 ? 2 : 3, "#15131f");
  rect(ctx, x + 5, y + 10, 1, long === 0 ? 2 : 3, "#15131f");
}

/** A helper rises from behind the desk: `out` goes from 0 (hidden) to 1. */
export function drawHelper(ctx, look, x, deskTop, out, bob) {
  const height = Math.round(7 * out);
  if (!height) return;
  ctx.save();
  ctx.beginPath();
  ctx.rect(x, deskTop - 8, 5, 8);
  ctx.clip();
  const y = deskTop - height + bob;
  rect(ctx, x + 1, y, 3, 2, look.hair);
  rect(ctx, x + 1, y + 2, 3, 2, look.skin);
  rect(ctx, x + 1, y + 2, 1, 1, "#111");
  rect(ctx, x + 3, y + 2, 1, 1, "#111");
  rect(ctx, x, y + 4, 5, 5, look.shirt);
  rect(ctx, x, y + 4, 5, 1, "#e8c170");
  ctx.restore();
}

const DIGITS = {
  0: [7, 5, 5, 5, 7], 1: [2, 6, 2, 2, 7], 2: [7, 1, 7, 4, 7], 3: [7, 1, 7, 1, 7], 4: [5, 5, 7, 1, 1],
  5: [7, 4, 7, 1, 7], 6: [7, 4, 7, 5, 7], 7: [7, 1, 1, 1, 1], 8: [7, 5, 7, 5, 7], 9: [7, 5, 7, 1, 7], "+": [0, 2, 7, 2, 0],
};

export function drawNumber(ctx, text, x, y, color) {
  for (const [index, letter] of [...text].entries())
    DIGITS[letter].forEach((bits, row) => {
      for (let column = 0; column < 3; column++)
        if (bits & (4 >> column)) rect(ctx, x + index * 4 + column, y + row, 1, 1, color);
    });
}

export function drawPaper(ctx, x, y, color) {
  rect(ctx, x, y, 7, 5, "#15131f");
  rect(ctx, x + 1, y, 5, 5, color);
  rect(ctx, x + 2, y + 1, 3, 1, "#00000055");
  rect(ctx, x + 2, y + 3, 2, 1, "#00000055");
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
