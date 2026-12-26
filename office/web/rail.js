// Tracks, trains, signals and the flag. Every unit is one art pixel, as in scene.js.
import { drawPerson, rect } from "./scene.js";

const DARK = "#15131f", TIES = "#3a2f33", AHEAD = "#5b4d78", PASSED = "#e8c170", POLE = "#cfc4e8";
const PUFFS = [[0, 0], [1, -1], [2, -2], [4, -3], [6, -4]];

/** `links` are lists of points on the grid. The ones in `passed` are gold and lie on top of the others. */
export function drawTracks(ctx, links, passed) {
  for (const points of links) eachPiece(points, (x, y, length, level) => {
    // The ties lie on one grid, so that those of two links on the same track cover each other.
    for (let at = -(level ? x : y) & 3; at < length; at += 4) level ? rect(ctx, x + at, y - 3, 2, 6, TIES) : rect(ctx, x - 3, y + at, 6, 2, TIES);
  });
  for (const [color, gold] of [[AHEAD, false], [PASSED, true]])
    for (const points of links) if (passed.has(points) === gold) eachPiece(points, (x, y, length, level) => {
      for (const rail of [-2, 1]) level ? rect(ctx, x - 2, y + rail, length + 4, 1, color) : rect(ctx, x + rail, y - 2, 1, length + 4, color);
    });
}

function eachPiece(points, draw) {
  points.slice(1).forEach((b, index) => {
    const a = points[index], length = Math.abs(b.x - a.x) + Math.abs(b.y - a.y);
    if (length) draw(Math.min(a.x, b.x), Math.min(a.y, b.y), length, a.y === b.y);
  });
}

/** The flag beside the end of a track. With `left` it stands on the left side. */
export function drawFlag(ctx, x, y, { pole }, left) {
  const out = left ? -1 : 1, at = x + out * pole;
  rect(ctx, at, y - 13, 1, 13, "#efe9fb");
  for (let row = 0; row < 3; row++)
    for (let column = 0; column < 3; column++)
      rect(ctx, at + (left ? -2 - column * 2 : 1 + column * 2), y - 13 + row * 2, 2, 2, (row + column) % 2 ? "#efe9fb" : DARK);
}

/** A train that goes to the right, with its driver. `smoke` counts the puffs, and nothing is a cold chimney. */
export function drawTrain(ctx, { h, small }, { color, look, smoke }) {
  const [chimney, top] = small ? [9, 7] : [17, 7];
  drawPerson(ctx, look, small ? 0 : 3, small ? 1 : 2);
  if (small) {
    rect(ctx, 0, 8, 8, 6, color);
    rect(ctx, 8, 10, 4, 4, color);
    rect(ctx, 1, 10, 6, 1, "#00000033");
  } else {
    rect(ctx, 0, 9, 13, 7, color);
    rect(ctx, 1, 11, 11, 1, "#00000033");
    rect(ctx, 13, 14, 2, 1, DARK);
    rect(ctx, 15, 11, 9, 5, color);
  }
  rect(ctx, chimney, top, 2, 4 - (small ? 1 : 0), "#4a4a5a");
  rect(ctx, small ? 11 : 23, small ? 11 : 12, 1, 2, "#fff3c4");
  for (const wheel of small ? [1, 5, 9] : [2, 9, 16, 21]) {
    rect(ctx, wheel, h - 2, 2, 2, "#4a4a5a");
    rect(ctx, wheel, h - 1, 1, 1, "#8b8598");
  }
  if (smoke !== undefined)
    PUFFS.slice(0, 2 + (smoke % 4)).forEach(([dx, dy], index) => rect(ctx, chimney + dx, top - 2 + dy, 1, 1, index % 2 ? "#8b8598" : "#cfc4e8"));
}

/** A red signal in front of the train, or alone where no train has come yet. */
export function drawSignal(ctx, { w, h }) {
  rect(ctx, w - 2, h - 9, 1, 9, POLE);
  rect(ctx, w - 3, h - 13, 3, 5, DARK);
  rect(ctx, w - 3, h - 12, 3, 3, "#e0241b");
  rect(ctx, w - 2, h - 11, 1, 1, "#ffb3ad");
}
