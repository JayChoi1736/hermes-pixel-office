// Subagents: small figures with a place of their own in front of the desk of the job that started them. The first three of a
// job are visible, and the others are behind a "+N". Whoever has not left the desk yet counts for the "+N", so that figures and
// "+N" are always as many as /state says. Whoever goes back has given up the badge and counts no more.
import { button, make, say, setText, sync } from "./page.js";
import { DESK_FRONT, drawHelper, drawSlip, HELPER, HELPERS_TOP, looksOf, rect } from "./scene.js";

const SHOWN = 3;
const SPEED = 40;                   // art pixels per second
const SPACE = 12;                   // between two on the way, so that they do not meet at a corner either
const HANDS = 5;                    // from the start of the way to where somebody hands the slip back
const HAND_SECONDS = 0.6;

/** Takes the helpers of the job from the new state. A figure is {look, slot, at: how far it is on its way, goesBack, handed: 0 to 1}.
 *  Without a job all of them go back, and whoever had it waits for them at the desk. */
export function follow(person, inPlace) {
  const figures = person.helpers, live = [...(person.job?.helpers ?? [])].sort((a, b) => a.since - b.since);
  for (const [id, figure] of figures) {
    const isLive = live.some((helper) => helper.id === id);
    if (figure.goesBack ? isLive : !isLive && !isOut(figure)) figures.delete(id);
    figure.goesBack = !isLive;
  }
  const slotsOf = (goesBack) => [...figures.values()].filter((figure) => figure.goesBack === goesBack).map(({ slot }) => slot);
  const taken = slotsOf(false), left = slotsOf(true);
  const free = Array.from({ length: SHOWN }, (_, slot) => slot).filter((slot) => !taken.includes(slot))
    .sort((a, b) => left.includes(a) - left.includes(b));
  for (const { id } of live)
    if (free.length && !figures.has(id))
      figures.set(id, { look: { ...looksOf(id), shirt: person.look.shirt }, slot: free.shift(), at: inPlace ? Infinity : 0, goesBack: false, handed: 0 });
}

const isOut = ({ at }) => at > 0;

/** The subagents of the job that somebody can see now, without those who go back. */
export const visible = ({ helpers }) => [...helpers].filter(([, figure]) => isOut(figure) && !figure.goesBack);

/** Has everybody who finished given the slip back? */
export const areBack = ({ helpers }) => ![...helpers.values()].some(({ goesBack }) => goesBack);

// ---- the way -------------------------------------------------------------------------------------------------------

/** Behind the desk to its left end, down beside it, and one step to the right. */
function wayTo({ x, y, desk, top }, slot) {
  const behind = top - HELPER.h + 1, place = y + HELPERS_TOP + slot * HELPER.pitch;
  return [{ x: desk + 6, y: behind }, { x: x - 1, y: behind }, { x: x - 1, y: place }, { x: x + 5, y: place }];
}

const distance = (from, to) => Math.abs(to.x - from.x) + Math.abs(to.y - from.y);
const lengthOf = (way) => way.slice(1).reduce((sum, point, index) => sum + distance(way[index], point), 0);

/** Where somebody is after `at` art pixels, and on which part of the way. */
export function positionOf({ at, slot }, spot) {
  const way = wayTo(spot, slot);
  for (let part = 1; part < way.length; part++) {
    const [from, to] = [way[part - 1], way[part]], length = distance(from, to);
    if (at < length) return { x: from.x + ((to.x - from.x) * at) / length, y: from.y + ((to.y - from.y) * at) / length, part };
    at -= length;
  }
  return { ...way.at(-1), part: way.length };
}

/** Is one of them in the gap beside the desk, or about to be there? */
export const areInGap = ({ helpers }, spot) => [...helpers.values()].some((figure) =>
  isOut(figure) && figure.at < lengthOf(wayTo(spot, figure.slot)) && !(figure.goesBack && figure.at <= HANDS));

/** One frame for the helpers of one job. `isClear` says whether nobody walks through the gap beside the desk. Returns whether something moved. */
export function step({ helpers }, spot, seconds, isClear) {
  const figures = [...helpers.values()], stride = SPEED * seconds;
  let moved = false;
  for (const [id, figure] of helpers) {
    const end = lengthOf(wayTo(spot, figure.slot)), others = figures.filter((other) => other !== figure);
    const at = figure.at = Math.min(figure.at, end);
    if (seconds === Infinity) {
      if (figure.goesBack) helpers.delete(id);
      moved ||= figure.goesBack || at < end;
      figure.at = end;
    } else if (figure.goesBack && at <= HANDS) {
      figure.handed += seconds / HAND_SECONDS;
      if (figure.handed >= 1) helpers.delete(id);
      moved = true;
    } else if (figure.goesBack) {
      const isOnTheWay = (other) => !other.goesBack && other.at > 0 && other.at < lengthOf(wayTo(spot, other.slot));
      const isInFront = (other) => other.goesBack && other.handed < 1 && other.at < at && at - stride - other.at < SPACE;
      if (others.some(isInFront) || (at === end && (others.some(isOnTheWay) || !isClear()))) continue;
      figure.at = Math.max(HANDS, at - stride);
      moved = true;
    } else if (at < end) {
      const isInTheWay = (other) => (other.goesBack ? other.handed < 1 : other.at > 0 && other.at < SPACE + stride);
      if (at === 0 && (others.some(isInTheWay) || !isClear())) continue;
      figure.at = at + stride;
      moved = true;
    }
  }
  return moved;
}

// ---- drawing -------------------------------------------------------------------------------------------------------

/** Before the desk is drawn, because some of them are behind it. */
export function draw(ctx, { helpers }, spot, tick) {
  const figures = [...helpers.values()].filter(isOut), lowest = Math.max(-1, ...figures.filter(({ goesBack }) => !goesBack).map(({ slot }) => slot));
  const line = spot.x + 4, from = spot.y + DESK_FRONT + 1;
  if (lowest >= 0) {
    for (let x = spot.desk - 1; x > line; x -= 2) rect(ctx, x, from, 1, 1, "#e8c170");
    for (let y = from; y < spot.y + HELPERS_TOP + lowest * HELPER.pitch + 5; y += 2) rect(ctx, line, y, 1, 1, "#e8c170");
  }
  for (const figure of figures) {
    const { x, y, part } = positionOf(figure, spot), stands = part === 4, handed = Math.min(1, figure.handed);
    ctx.save();
    if (part === 1) {
      ctx.beginPath();
      ctx.rect(spot.x - 4, spot.y, spot.desk + 30 - spot.x, spot.top - spot.y);
      ctx.clip();
    }
    drawHelper(ctx, figure.look, x, y + Math.max(0, handed - 0.5) * 2 * HELPER.h, {
      step: stands || handed ? undefined : tick, slip: !handed && (!stands || figure.goesBack), isDone: figure.goesBack, works: stands && (tick + figure.slot) % 6 < 3,
    });
    ctx.restore();
    if (handed) drawSlip(ctx, x + (spot.desk + 12 - x) * Math.min(1, handed * 2), y + 2, true);
  }
}

// ---- labels --------------------------------------------------------------------------------------------------------

/** What each visible one does, and how many more there are. `open` shows the panel of the job with the whole list. */
export function render(container, person, name, open) {
  const live = new Map((person.job?.helpers ?? []).map((helper) => [helper.id, helper]));
  const shown = visible(person).sort(([, a], [, b]) => a.slot - b.slot)
    .map(([id, { slot }]) => ({ ...live.get(id), slot }));
  const more = live.size - shown.length;
  sync(container, more ? [...shown, { id: "more", more }] : shown, ({ id }) => id, (item) => {
    const element = button(item.more ? "others" : "helper", open);
    if (!item.more) element.append(make("span"));
    return element;
  }, (element, { slot, activity, more: count }) => {
    if (count) {
      setText(element, `+${count}`);
      return element.setAttribute("aria-label", say("helper.more", { n: count, name }));
    }
    const text = say(`activity.${activity}`);
    element.style.setProperty("--slot", slot);
    element.firstElementChild.className = `says ${activity}`;
    setText(element.firstElementChild, text);
    element.setAttribute("aria-label", say("helper.label", { name, activity: text }));
  });
  return more;
}
