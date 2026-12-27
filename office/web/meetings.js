// Meetings: which ones go on, the lit sign at the door, and the room behind it. Everything that somebody says there is in the
// records. office.js moves the people to the door and back.
import { $, button, clock, make, say, setText, shortTitle, sync } from "./page.js";
import { drawPerson } from "./scene.js";

const PATIENCE = 3;                 // looks without a meeting until it counts as over: a busy database hides it for a moment
const SIGN = { x: 5, w: 30, h: 10 };        // the sign and the door beside it, in art pixels
const FIGURE = { w: 14, h: 17 };    // somebody with a chair
const TONES = ["yes", "no", "owner"];       // the colours of the first three `conclusions` in the settings

let hooks = null;                   // {lookOf, nameOf, boardOf, colorOf, duration, openPanel, lead}, from the office
let conclusions = [];               // in small letters
let known = new Map();              // id -> {meeting, phase: "running", "result" or "over", missing: looks without it}
let openId = null;                  // of the meeting in the open room

const linkTo = (id) => `#${new URLSearchParams({ meeting: id })}`;
const slugOf = ({ card }) => card?.slice(0, card.lastIndexOf("/"));
const titleOf = ({ title }) => title || say("meeting.noCard");

/** Takes the meetings of a new state and returns the ids of those that have just ended. */
export function follow(meetings, unread) {
  const ended = [], next = new Map(meetings.map((meeting) => [meeting.id, { meeting, missing: 0 }]));
  for (const [id, old] of known) {
    if (next.has(id)) continue;
    if (old.phase === "running" && !unread.has(slugOf(old.meeting))) old.missing++;
    if (old.phase !== "over" || id === openId) next.set(id, old);
  }
  for (const [id, item] of next) {
    const was = known.get(id)?.phase, runs = item.missing ? item.missing < PATIENCE && was === "running" : item.meeting.end === null;
    item.phase = runs ? "running" : was === "running" ? "result" : was === "result" ? "result" : "over";
    if (was === "running" && !runs) ended.push(id);
  }
  known = next;
  return ended;
}

/** The result was on the board long enough. Returns false if the meeting goes on again. */
export function finish(id) {
  const item = known.get(id);
  if (item?.phase === "running") return false;
  if (item) item.phase = "over";
  return true;
}

export const isRunning = (id) => known.get(id)?.phase === "running";
export const running = () => [...known.values()].filter(({ phase }) => phase === "running").map(({ meeting }) => meeting);
const lit = () => [...known.values()].filter(({ phase }) => phase !== "over").map(({ meeting }) => meeting);

/** A card meeting is led by the lead. Whether somebody leads a meeting without a card is in no record. */
const hasHost = ({ card, participants }) => Boolean(hooks.lead) && (Boolean(card) || participants.includes(hooks.lead));
const guestsOf = ({ participants }) => participants.filter((profile) => profile !== hooks.lead);
export const membersOf = (meeting) => [...(hasHost(meeting) ? [hooks.lead] : []), ...guestsOf(meeting)];

// ---- the sign at the door ------------------------------------------------------------------------------------------

export function renderSign({ wall, size }) {
  const sign = $("meet"), count = lit().length;
  sign.hidden = !count;
  if (!count) return;
  Object.assign(sign.style, { left: `${SIGN.x * size}px`, top: `${(wall - 17) * size}px`, width: `${SIGN.w * size}px`, height: `${SIGN.h * size}px` });
  setText(sign.firstElementChild.firstElementChild, say("meeting.sign"));
  setText(sign.firstElementChild.lastElementChild, count > 1 ? `×${count}` : "");
  sign.setAttribute("aria-label", say("meeting.enter", { n: count }));
}

// ---- the room ------------------------------------------------------------------------------------------------------

export function renderRoom() {
  const item = known.get(openId);
  if (!item) return;
  const { meeting, phase } = item, { card, start, end, result } = meeting, isOver = phase !== "running";
  $("meeting").classList.toggle("over", phase === "over");
  const tabs = lit().some(({ id }) => id === openId) ? lit() : [meeting, ...lit()];
  $("tabs").hidden = tabs.length < 2;
  sync($("tabs"), tabs, ({ id }) => id, () => {
    const tab = button("tab", () => location.replace(linkTo(tab.dataset.key)));
    return tab;
  }, (tab, other) => {
    setText(tab, shortTitle(titleOf(other)));
    tab.title = titleOf(other);
    tab.setAttribute("aria-pressed", String(other.id === openId));
  });

  setText($("topic"), titleOf(meeting));
  $("topic").title = titleOf(meeting);
  $("topic").disabled = !card;
  const slug = slugOf(meeting), time = hooks.duration(start, end ?? undefined);
  $("project").hidden = !card;
  setText($("project"), card ? hooks.boardOf(slug)?.name ?? slug : "");
  $("project").style.setProperty("--paper", card ? hooks.colorOf(slug) : "transparent");
  setText($("lasts"), say(isOver ? "meeting.over" : "meeting.running", { time }));
  $("result").hidden = !isOver;
  setText($("result"), result ? say("meeting.result", { text: result }) : say("meeting.noResult"));

  sync($("host"), hasHost(meeting) ? [hooks.lead] : [], (profile) => profile, createGuest, (element, profile) => updateGuest(element, item, profile, 1));
  sync($("guests"), guestsOf(meeting), (profile) => profile, createGuest,
    (element, profile) => updateGuest(element, item, profile, guestsOf(meeting).indexOf(profile) % 2 ? -1 : 1));
}

const saidBy = ({ statements }, profile) => statements.filter(({ who }) => who === profile);

/** The colour of a conclusion. The words are always beside it. */
function toneOf(conclusion) {
  if (!conclusion) return "";
  return TONES[conclusions.indexOf(conclusion.toLowerCase())] ?? "other";
}

function createGuest(profile) {
  const guest = button("guest", () => hooks.openPanel({ kind: "said", meeting: openId, who: profile }));
  const bubble = make("span", "speech"), figure = make("span", "figure");
  bubble.append(make("span", "gist"), make("strong"));
  figure.append(make("canvas"), make("span", "name"));
  guest.append(bubble, figure);
  return guest;
}

/** `side` is where somebody looks to: 1 to the right, -1 to the left. */
function updateGuest(guest, { meeting, phase }, profile, side) {
  const [bubble, figure] = guest.children, [gist, conclusion] = bubble.children, isHost = profile === hooks.lead;
  const latest = saidBy(meeting, profile).at(-1), silent = say(phase === "running" ? "meeting.thinking" : "meeting.silent");
  guest.className = `guest ${side > 0 ? "left" : "right"}`;
  bubble.hidden = isHost && !latest;
  bubble.className = `speech ${latest ? toneOf(latest.conclusion) : phase === "running" ? "thinks" : "silent"}`;
  setText(gist, latest ? latest.gist : phase === "running" ? "• • •" : silent);
  setText(conclusion, latest?.conclusion ? say("meeting.conclusion", { text: latest.conclusion }) : "");
  const name = hooks.nameOf(profile);
  setText(figure.lastElementChild, name);
  guest.setAttribute("aria-label", [isHost ? `${name}, ${say("meeting.host")}` : name, latest ? latest.gist : isHost ? "" : silent, conclusion.textContent]
    .filter(Boolean).join(". "));
  drawFigure(figure.firstElementChild, hooks.lookOf(profile), side, !isHost, phase !== "over");
}

function drawFigure(canvas, look, side, sits, isThere) {
  const drawn = JSON.stringify([look, side, sits, isThere]);
  if (canvas.drawn === drawn) return;
  Object.assign(canvas, { width: FIGURE.w, height: FIGURE.h, drawn });
  const ctx = canvas.getContext("2d"), paint = (x, y, w, h, color) => {
    ctx.fillStyle = color;
    ctx.fillRect(side > 0 ? x : FIGURE.w - x - w, y, w, h);
  };
  if (sits) {
    paint(0, 4, 2, 13, "#54381f");
    paint(1, 11, 9, 2, "#7a5636");
    paint(8, 13, 2, 4, "#54381f");
  }
  if (isThere) drawPerson(ctx, look, 3, sits ? 1 : 4, { face: side });
}

// ---- the side panel ------------------------------------------------------------------------------------------------

const texts = new Map();            // meeting and statement -> the full text, also after the server has let the meeting go

/** Fills the panel with everything that somebody said in a meeting, the newest first, and returns its title. */
export async function saidPanel(body, { meeting: id, who }, get) {
  const item = known.get(id), said = item ? saidBy(item.meeting, who).reverse() : [];
  if (!said.length) body.append(make("p", "", say(item?.phase === "running" ? "meeting.thinking" : "meeting.silent")));
  for (const { id: statement, at, gist, conclusion } of said) {
    const query = new URLSearchParams({ meeting: id, id: statement }), key = String(query);
    if (!texts.has(key)) await get(`statement?${query}`).then(({ text }) => texts.set(key, text)).catch(() => {});
    body.append(make("h3", "", clock(at)));
    if (conclusion) body.append(make("p", `verdict ${toneOf(conclusion)}`, say("meeting.conclusion", { text: conclusion })));
    body.append(make("p", "quote", texts.get(key) ?? gist));
    if (!texts.has(key)) body.append(make("p", "", say("panel.busy")));
  }
  return `${hooks.nameOf(who)} · ${say("meeting.said")}`;
}

// ---- the way in and out --------------------------------------------------------------------------------------------

/** As for the map of a run, the address decides what is open. Nobody comes into the room of a meeting that is over, but whoever is there can stay. */
export function readAddress() {
  const room = $("meeting"), id = new URLSearchParams(location.hash.slice(1)).get("meeting");
  const isInside = room.open && id === openId, canEnter = lit().some((meeting) => meeting.id === id);
  openId = isInside || canEnter ? id : null;
  if (id && !openId) forgetAddress();
  if (!openId) return room.close();
  renderRoom();
  if (!room.open) room.showModal();
}

const forgetAddress = () => history.replaceState(null, "", location.pathname + location.search);

export function start(given, order) {
  hooks = given;
  conclusions = order.map((text) => text.toLowerCase());
  const room = $("meeting"), sign = make("span");
  sign.append(make("span"), make("b"));
  $("meet").append(sign);
  $("meet").addEventListener("click", () => (location.hash = linkTo(lit()[0].id)));
  setText($("meeting-title"), say("meeting.room"));
  $("tabs").setAttribute("aria-label", say("meeting.switch"));
  setText($("leave"), `${say("meeting.back")} →`);
  $("leave").addEventListener("click", () => room.close());
  $("topic").addEventListener("click", () => hooks.openPanel({ kind: "card", card: known.get(openId).meeting.card }));
  room.addEventListener("close", () => {
    if (room.open) return;            // the browser says it late, and the room can be open again
    if (openId) forgetAddress();
    openId = null;
  });
  addEventListener("hashchange", readAddress);
}
