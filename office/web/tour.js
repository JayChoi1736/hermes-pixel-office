// The caption bar of the guided tour. Only the server of tour.py has this script, and runs it before office.js.
// The scenes themselves are records. This script does what a visitor would do: it scrolls, and it selects the buttons of the office.
import { $, button, make, say, setText, speak } from "./page.js";

const LOOK_MS = 400;
const SEED = 7;                     // the same idle life on every tour
const READ_MS = 2500;               // for the button with the missed hand-offs, before the tour selects it
const ROOMS = ["meeting", "map"];   // they cover the page, so the bar goes into them
const still = matchMedia("(prefers-reduced-motion: reduce)");
const isAway = Boolean($("away"));

/** What has to be on the screen in each scene. Everything else happens around the free floor below the wall. */
const PLACES = {
  wall: () => $("wall"), done: () => $("lines"), helpers: () => document.querySelector(".seat.helped"), runs: () => $("lines"), gauges: () => $("gauges"), alert: () => $("alerts"),
  clothes: () => document.querySelector(".team"), end: () => $("wall"),
};

const home = make("div"), bar = make("section"), number = make("b"), caption = make("p"), controls = make("div");
const [pause, next, again] = ["pause", "next", "again"].map((wish) => button("", () => press(wish)));
home.id = "tour-home";
bar.id = "tour";
caption.setAttribute("role", "status");
controls.append(pause, next, again);
bar.append(number, caption, controls);
home.append(bar);
document.body.prepend(home);

let tour = null;                    // the latest /tour
let turn = 0;                       // the last move of the view that this page has made
let lively = null;                  // what the "Idle life" switch was last set to
let since = 0;                      // when the button with the missed hand-offs appeared
let scrolled = "";                  // the scene that the page was last scrolled for

if (!isAway) forgetOtherTours(document.querySelector("meta[name=tour]").content);

/** An earlier tour on this port had other hand-offs with the same numbers. */
function forgetOtherTours(id) {
  history.replaceState(null, "", `?seed=${SEED}${location.hash}`);
  try {
    if (localStorage.getItem("pixel-office-tour") === id) return;
    localStorage.removeItem("pixel-office-handoffs");
    localStorage.setItem("pixel-office-tour", id);
  } catch { /* a browser without storage has nothing to forget */ }
}

async function press(wish) {
  await fetch(`/tour/${wish}`, { method: "POST" }).catch(() => {});
  look();
}

function show() {
  setText(number, `${tour.number}/${tour.total}`);
  setText(caption, say(`tour.${tour.scene}`, tour.names));
  setText(pause, say(tour.paused ? "tour.resume" : "tour.pause"));
  setText(next, say("tour.next"));
  setText(again, say(tour.ended ? "tour.restart" : "tour.again"));
  pause.disabled = next.disabled = tour.ended;
  bar.setAttribute("aria-label", say("tour.bar"));
}

/** What covers the page makes everything outside of it unusable, so the bar moves in. Its place stays free, or the office would change its size. */
function moveIn() {
  const place = ROOMS.map($).find((room) => room?.open) ?? home, focused = document.activeElement;
  if (bar.parentElement === place) return;
  place.prepend(bar);
  if (bar.contains(focused)) focused.focus({ preventScroll: true });
}

/** The switch, but without a change to what the browser remembers. */
function setIdleLife() {
  const wanted = tour.scene === "idle" || tour.ended;
  if (lively === wanted) return;
  lively = wanted;
  if ($("idle").checked !== wanted) $("idle").click();
  try {
    localStorage.removeItem("pixel-office-idle-life");
  } catch { /* as above */ }
}

/** Every move of the view happens once, so whoever goes elsewhere is not pulled back. */
function moveView() {
  if (turn === tour.turn) return;
  if (tour.view === "meeting") {
    if ($("meet").hidden) return;                 // it has not seen the meeting yet
    if (!$("meeting").open) $("meet").click();
  } else if (tour.view === "replay") {
    if ($("replay").hidden) return;
    since ||= Date.now();
    if (Date.now() - since < READ_MS) return;
    $("replay").click();
  } else if ($("meeting").open) $("leave").click();
  since = 0;
  turn = tour.turn;
}

function scroll() {
  const place = (PLACES[tour.scene] ?? (() => $("lines")))();
  const scene = `${tour.scene} ${tour.view}`;
  if (scrolled === scene || !place?.getClientRects().length) return;
  scrolled = scene;
  const { top, bottom } = place.getBoundingClientRect(), free = innerHeight - bar.offsetHeight;
  const above = bar.offsetHeight + (tour.scene in PLACES ? Math.max(8, (free - (bottom - top)) / 2) : 8);
  scrollTo({ top: scrollY + top - above, behavior: still.matches ? "auto" : "smooth" });
}

async function look() {
  const status = await fetch("/tour").then((answer) => answer.json()).catch(() => null);
  if (!status) return;
  tour = status;
  show();
  if (isAway) return tour.view === "away" || location.replace("/");
  if (tour.view === "away") return location.replace("/away");
  if (!$("title").textContent) return;            // office.js has not started yet
  setIdleLife();
  moveView();
  scroll();
}

const about = await fetch("/text").then((answer) => answer.json());
speak(about);
if (isAway) {
  document.title = about.title;
  setText($("away").firstElementChild, say("tour.away"));
} else {
  const watch = new MutationObserver(moveIn);
  for (const room of ROOMS) watch.observe($(room), { attributes: true, attributeFilter: ["open"] });
}
for (;;) {
  await look();
  await new Promise((done) => setTimeout(done, LOOK_MS));
}
