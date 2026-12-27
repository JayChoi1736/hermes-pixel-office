// Watches one whole guided tour in headless Chrome: node office/tests/tour_check.mjs 1440x900 [--language ko] [--reduced] [--pictures DIR]
//
// Every scene has to show what SCENES says, in this order, and then the tour has to end. Meanwhile no text and no person may
// be covered, cut off or outside the window, and the page may not log an error. Exits with 0 or 1. Set CHROME if the browser
// is somewhere else. test_tour.py tries the check itself with tour_check_proof.mjs.
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readdirSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = resolve(fileURLToPath(import.meta.url), "../../..");
const LONGEST = 300;                // seconds for the whole tour
const LOOK_MS = 150;
const KITE = "Fold the box kite flat", BELL = "Softer bell at the cafe door";
export const SCENES = {
  wall: ["waiting: Count the reels", "development: Count the reels"],
  review: ["caption review_requested", `checker has ${KITE}`],
  returned: ["caption changes_requested", `maker has ${KITE}`],
  done: ["confetti", `done: ${BELL}`],
  helpers: ["subagents 3 +2", "subagents 0 +0"],
  runs: ["a train rides", "red signal"],
  question: ["lead at the door", "nobody at the door"],
  alert: ["an alert", "no alert"],
  gauges: ["gauges good low", "gauges good critical", "gauges good good"],
  clothes: ["work clothes"],
  meeting: ["the way to the meeting", "sign", "room: 3 think", "room: 2 think", "room: 1 think", "room: 0 think", "room: result", "office"],
  idle: ["a break"],
  replay: ["closed page", "missed hand-offs", "caption review_requested again"],
};
const MOTION = ["confetti", "a train rides", "the way to the meeting", "a break"];      // not there with reduced motion

// ---- in the page ---------------------------------------------------------------------------------------------------

/** What somebody can see now: {number, ended, marks, wrong}. It runs in the page and gets the inside of office.js. */
function lookAround(inside) {
  const $ = (id) => document.getElementById(id), all = (selector, root = document) => [...root.querySelectorAll(selector)];
  const bar = $("tour"), marks = [], wrong = [];
  if (!bar?.querySelector("b").textContent) return null;
  const boxOf = (element) => {
    const { left, right, top, bottom } = element.getBoundingClientRect();
    return { left, right, top, bottom };
  };
  const isShown = (element) => element.getClientRects().length > 0 && element.checkVisibility({ opacityProperty: true, visibilityProperty: true });
  const hit = (a, b, spare = 1) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > spare && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > spare;
  const barBox = boxOf(bar), nameOf = (element) => `${element.className || element.id || element.tagName} "${element.textContent.trim().slice(0, 40)}"`;
  const isOnScreen = ({ left, right, top, bottom }) => left >= -1 && right <= innerWidth + 1 && top >= barBox.bottom - 1 && bottom <= innerHeight + 1;
  const sees = (element) => Boolean(element) && isShown(element) && isOnScreen(boxOf(element));
  const isCut = (element) => element.scrollWidth > element.clientWidth + 1 || element.scrollHeight > element.clientHeight + 2;
  const isWithin = (box, frame, axis = "xy") => (!axis.includes("x") || (box.left >= frame.left - 1 && box.right <= frame.right + 1))
    && (!axis.includes("y") || (box.top >= frame.top - 1 && box.bottom <= frame.bottom + 1));

  // elementsFromPoint leaves out what takes no clicks, but that can cover something too.
  if (!globalThis.takesClicks) {
    globalThis.takesClicks = new CSSStyleSheet();
    globalThis.takesClicks.replaceSync("*{pointer-events:auto!important}");
    document.adoptedStyleSheets.push(globalThis.takesClicks);
  }
  const isPainted = (element) => {
    const { backgroundColor, backgroundImage } = getComputedStyle(element);
    return element.matches("img, svg, video") || backgroundImage !== "none" || !/^rgba\(.*, 0\)$/.test(backgroundColor);
  };
  const painted = all("body *").filter((element) => isShown(element) && isPainted(element)).map((element) => ({ element, box: boxOf(element) }));
  /** Reports what is painted over this box, which belongs to `owner`. What has scrolled below the bar does not count. */
  const findCovers = (name, box, owner) => {
    const frame = { left: 0, right: innerWidth, top: bar.contains(owner) ? 0 : barBox.bottom, bottom: innerHeight };
    for (const { element, box: other } of painted) {
      if (element.contains(owner) || owner.contains(element)) continue;
      const left = Math.max(box.left, other.left, frame.left), right = Math.min(box.right, other.right, frame.right);
      const top = Math.max(box.top, other.top, frame.top), bottom = Math.min(box.bottom, other.bottom, frame.bottom);
      if (right - left <= 1 || bottom - top <= 1) continue;
      const isAbove = [1, 3, 5].some((x) => [1, 3, 5].some((y) => {
        const stack = document.elementsFromPoint(left + (right - left) * x / 6, top + (bottom - top) * y / 6);
        const over = stack.indexOf(element), own = stack.findIndex((item) => owner.contains(item));
        return over >= 0 && over < own;
      }));
      if (isAbove) wrong.push(`${nameOf(element)} covers ${name}`);
    }
  };
  /** The same for an element, which can also be cut off by the edge of what it is in. */
  const inspect = (element) => {
    findCovers(nameOf(element), boxOf(element), element);
    for (let parent = element.parentElement; parent && parent !== document.body; parent = parent.parentElement) {
      const { overflowX, overflowY } = getComputedStyle(parent), hides = (overflow) => ["hidden", "clip"].includes(overflow);
      const axis = `${hides(overflowX) ? "x" : ""}${hides(overflowY) ? "y" : ""}`;
      if (!isWithin(boxOf(element), boxOf(parent), axis)) wrong.push(`cut off by ${parent.id || parent.className}: ${nameOf(element)}`);
    }
  };

  const number = Number.parseInt(bar.querySelector("b").textContent, 10), parts = [...all("b, p, button", bar)];
  const ended = parts.filter((part) => part.disabled).length === 2 && !$("away");        // only "again" is left
  for (const part of parts) if (!isShown(part) || isCut(part)) wrong.push(`cut off in the bar: ${nameOf(part)}`);
  const isSliding = document.getAnimations().some(({ transitionProperty, effect }) => transitionProperty === "transform" && effect.target.matches("#meeting, #scene, #gauges, header"));
  const isAside = !$("meeting")?.open && all("body>header, #gauges, #scene").some((element) => getComputedStyle(element).transform !== "none");
  if (isSliding || isAside) return { number, ended, marks, wrong };            // on the way to the other room
  if (barBox.top < -1 || barBox.left < -1 || barBox.right > innerWidth + 1) wrong.push("the bar is outside the window");
  parts.forEach(inspect);
  if (!$("meeting")?.open && document.documentElement.scrollWidth > innerWidth) wrong.push("the page is wider than the window");
  if ($("away")) {
    inspect($("away").firstElementChild);
    return { number, ended, marks: sees($("away").firstElementChild) ? ["closed page"] : [], wrong };
  }
  if (!inside?.room) return { number, ended, marks, wrong };

  const apart = (elements) => elements.forEach((a, index) => {
    for (const b of elements.slice(index + 1))
      if (!a.contains(b) && !b.contains(a) && hit(boxOf(a), boxOf(b))) wrong.push(`${nameOf(a)} covers ${nameOf(b)}`);
  });

  if ($("meeting").open) {
    const things = all(".speech, .figure, #board, #leave, #meeting-title, #tour", $("meeting")).filter(isShown);
    apart(things);
    [...things, ...all(".gist, .speech strong, .name, .figure canvas, #topic, #result", $("meeting")).filter(isShown)].forEach(inspect);
    for (const thing of things) {
      const { left, right, top, bottom } = boxOf(thing);
      if (left < -1 || right > innerWidth + 1) wrong.push(`outside the window: ${nameOf(thing)}`);
      if (top < -1 || bottom > innerHeight + 1) wrong.push(`below the window: ${nameOf(thing)}`);
    }
    for (const text of all(".gist, .speech strong, .name, #topic, #result", $("meeting")).filter(isShown)) if (isCut(text)) wrong.push(`cut off: ${nameOf(text)}`);
    marks.push(sees($("result")) && $("result").textContent.includes("yes") ? "room: result" : `room: ${all(".thinks", $("meeting")).filter(isShown).length} think`);
    return { number, ended, marks, wrong };
  }

  // The office: people on two canvases, and texts above them. Everything in pixels of the window.
  const { people, moves, bursts, room, spotOf, art } = inside, size = room.size, scene = boxOf($("scene"));
  const toWindow = ({ x, y, w, h }) => ({ left: scene.left + x * size, right: scene.left + (x + w) * size, top: scene.top + y * size, bottom: scene.top + (y + h) * size });
  const figures = [];
  for (const person of people) {
    const move = [...moves].find((item) => item.person === person), who = person.profile;
    if (person.place === "gate" || person.place === "area" || move?.wait > 0) continue;
    const spot = spotOf(who, person.sits), stands = { break: room.stands[person.stand], door: room.waiting }[person.place];
    const { x, y } = person.place === "desk" ? { x: spot.sitX, y: spot.sitY } : stands ?? person;
    const clip = move && !move.begun ? move.way[0]?.().clip : person.clip, end = person.place === "desk" ? spot.top : clip || Infinity, h = Math.min(art.PERSON_H, end - y);
    if (h > 0) figures.push({ person, who, box: toWindow({ x, y, w: 8, h }), x, y });
  }
  const labels = all("#wall h2, #wall .paper, .bubble, .words .ticket, .words .title, .seat .paper, .sign, .team>.more, .says, .others, .caption, #lead span, "
    + "#meet>span, .gauge, #lines, header h1, header button, #summary, header label, #projects li")
    .filter((element) => isShown(element) && element.textContent.trim());
  apart(labels);
  labels.forEach(inspect);
  for (const label of labels) {
    const box = boxOf(label);
    if (box.left < -1 || box.right > innerWidth + 1) wrong.push(`outside the window: ${nameOf(label)}`);
    if (label.matches(".bubble, .says, .others, .caption, .sign .name, #lead span, #meet>span, .gauge, header button, #summary") && isCut(label)) wrong.push(`cut off: ${nameOf(label)}`);
    for (const { who, box: figure } of figures) if (hit(box, figure)) wrong.push(`${who} and ${nameOf(label)} cover each other`);
  }
  for (const text of all("#lines .name, #lines .title, #lines .count, #lines .halted").filter((element) => isShown(element) && element.textContent))
    if (text.scrollWidth > text.clientWidth + 1 && !text.closest("#lines.narrow")) wrong.push(`cut off: ${nameOf(text)}`);
  for (const caption of all(".caption").filter(isShown))
    for (const [name, x] of Object.entries(room.furniture))
      if (hit(boxOf(caption), toWindow({ x, y: room.wall + (name === "cushion" ? 11 : name === "cooler" ? 5 : 0), w: art.FURNITURE_W[name], h: name === "cushion" ? 3 : name === "cooler" ? 9 : 14 })))
        wrong.push(`${nameOf(caption)} covers the ${name}`);
  const canvas = boxOf($("room"));
  const drawn = { left: Math.max(scene.left, canvas.left), right: Math.min(scene.right, canvas.right), top: Math.max(scene.top, canvas.top), bottom: Math.min(scene.bottom, canvas.bottom) };
  for (const { person, who, box } of figures) {
    if (!isWithin(box, drawn)) wrong.push(`${who} is cut off by the edge of the room`);
    findCovers(who, box, $(person.place === "moving" ? "moving" : "room"));
  }
  const resting = figures.filter(({ person }) => person.place !== "moving" || person.face);
  resting.forEach((a, index) => {
    for (const b of resting.slice(index + 1)) if (hit(a.box, b.box)) wrong.push(`${a.who} and ${b.who} stand on one spot`);
  });

  // What the scenes wait for.
  for (const column of all("#wall .column"))
    for (const paper of all(".paper:not(.more)", column)) if (sees(paper)) marks.push(`${column.dataset.stage}: ${paper.querySelector(".title").textContent}`);
  const canSee = (person) => figures.some((figure) => figure.person === person && isOnScreen(figure.box));
  for (const person of people) {
    const card = person.job?.card && document.querySelector(`.seat[data-card="${person.job.card}"] .paper:not(.away) .title`);
    if (person.place === "desk" && card && canSee(person)) marks.push(`${person.profile} has ${card.textContent}`);
    if (person.place === "break" && canSee(person)) marks.push("a break");
    if (person.meeting && person.place === "moving" && canSee(person)) marks.push("the way to the meeting");
    if (person.job?.workshop === "changing" && canSee(person) && person.place === "desk") {
      const { sitX, sitY } = spotOf(person.profile, person.sits), { data } = $("room").getContext("2d").getImageData(sitX, sitY, 8, 10);
      if (Array.from({ length: 80 }, (_, at) => data.slice(at * 4, at * 4 + 3).join()).includes("255,122,26")) marks.push("work clothes");
    }
  }
  for (const caption of all(".caption").filter(sees)) marks.push(`caption ${caption.className.split(" ").filter((name) => !["caption", "single"].includes(name)).join(" ")}`);
  if (bursts.size) marks.push("confetti");
  const slots = all(".helper").filter(sees).length, others = all(".others").filter(sees).reduce((sum, { textContent }) => sum + Number(textContent), 0);
  marks.push(`subagents ${slots} +${others}`);
  const trains = new Map(all("#lines .train").filter(sees).map((train) => [train.dataset.key, train.style.transform])), old = globalThis.oldTrains;
  if (old && [...trains].some(([key, place]) => old.has(key) && old.get(key) !== place)) marks.push("a train rides");
  globalThis.oldTrains = trains;
  if (all("#lines .stuck").some(sees)) marks.push("red signal");
  const isAtDoor = sees($("lead").firstElementChild) && people.some((person) => person.place === "door" && canSee(person));
  marks.push(isAtDoor ? "lead at the door" : $("lead").hidden ? "nobody at the door" : "");
  marks.push(sees($("alerts")) ? "an alert" : $("alerts").hidden ? "no alert" : "");
  const gauges = all(".gauge").filter(sees);
  marks.push(`gauges ${gauges.map((gauge) => ["low", "critical"].find((name) => gauge.classList.contains(name)) ?? "good").join(" ")}`);
  marks.push(sees($("meet").firstElementChild ?? $("meet")) ? "sign" : "", sees($("replay")) ? "missed hand-offs" : "", "office");
  return { number, ended, marks: marks.filter(Boolean), wrong };
}

// ---- the tour and the browser --------------------------------------------------------------------------------------

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));
export const wrong = new Map();     // what went wrong -> the scene in which it was first seen
const report = (scene, what) => wrong.has(what) || wrong.set(what, scene);

const folders = [];                 // all of them are gone when this process ends, however it ends
function newFolder(name) {
  folders.push(mkdtempSync(join(tmpdir(), name)));
  return folders.at(-1);
}

/** Ends a program and waits for it, because until then it can still write into its folder. */
function kill(program) {
  program.kill("SIGKILL");
  const isRunning = () => program.pid && spawnSync("ps", ["-o", "stat=", "-p", String(program.pid)], { encoding: "utf8" }).stdout?.trim().match(/^[^Z]/);
  for (let turn = 0; turn < 50 && isRunning(); turn++) Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 100);
}

/** `programs` returns what ends the programs that run by then. */
export function cleanUpAtExit(programs) {
  process.on("exit", () => {
    for (const end of programs()) end?.();
    for (const folder of folders) rmSync(folder, { recursive: true, force: true, maxRetries: 10, retryDelay: 200 });
  });
  for (const name of ["SIGINT", "SIGTERM", "SIGHUP"]) process.on(name, () => process.exit(1));
}

/** Starts the tour on a free port: {address, stop, kill}, with a promise of the address. */
export function startTour(language) {
  const folder = newFolder("tour-check-");
  const python = spawn(process.env.PYTHON ?? "python3", ["-m", "office.demo", "--tour", "--port", "0", "--language", language],
    { cwd: ROOT, env: { ...process.env, TMPDIR: folder, PYTHONDONTWRITEBYTECODE: "1" }, stdio: ["ignore", "pipe", "inherit"] });
  const ended = new Promise((done) => python.on("exit", done).on("error", done));
  const address = new Promise((done, fail) => {
    let text = "";
    python.stdout.on("data", (part) => {
      text += part;
      const found = text.match(/http:\/\/\S+/);
      if (found) done(found[0]);
    });
    ended.then(() => fail(new Error("the tour did not start")));
  });
  /** Ctrl-C. Resolves to what the tour has left in its folder. */
  const stop = async () => {
    python.kill("SIGINT");
    await Promise.race([ended, sleep(10000)]);
    return readdirSync(folder);
  };
  return { address, stop, kill: () => kill(python) };
}

export function findChrome() {
  const places = [process.env.CHROME, "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome", "/usr/bin/google-chrome-stable", "/usr/bin/chromium", "/usr/bin/chromium-browser",
    `${process.env.PROGRAMFILES}\\Google\\Chrome\\Application\\chrome.exe`];
  const found = places.find((place) => place && existsSync(place));
  if (!found) throw new Error("Chrome was not found. Set CHROME to its path.");
  return found;
}

/** A Chrome with a profile of its own, over a pipe: {send, on, close}. */
export function openChrome() {
  const program = findChrome(), profile = newFolder("tour-check-chrome-");
  const chrome = spawn(program, ["--headless=new", "--remote-debugging-pipe", `--user-data-dir=${profile}`, "--no-first-run", "--hide-scrollbars", "about:blank"],
    { stdio: ["ignore", "ignore", "ignore", "pipe", "pipe"] });
  const waiting = new Map(), listeners = [];
  let last = 0, text = "", hasEnded = false;
  chrome.stdio[4].setEncoding("utf8").on("data", (part) => {
    const messages = (text + part).split("\0");
    text = messages.pop();
    for (const message of messages.map((item) => JSON.parse(item))) {
      if (message.id) waiting.get(message.id)?.(message);
      else for (const listener of listeners) listener(message);
      waiting.delete(message.id);
    }
  });
  chrome.stdio[3].on("error", () => {});
  const end = () => {
    hasEnded = true;
    for (const answer of waiting.values()) answer({ error: { message: "Chrome has ended" } });
  };
  chrome.on("exit", end).on("error", end);
  const send = (method, params = {}, sessionId = undefined) => new Promise((done, fail) => {
    if (hasEnded) return fail(new Error(`${method}: Chrome has ended`));
    waiting.set(++last, ({ error, result }) => (error ? fail(new Error(`${method}: ${error.message}`)) : done(result)));
    chrome.stdio[3].write(`${JSON.stringify({ id: last, method, params, sessionId })}\0`);
  });
  return { send, on: (listener) => listeners.push(listener), close: () => kill(chrome) };
}

/** The page of the tour in a window of this size: {look, run, picture}. */
export async function openPage(chrome, address, { width, height, reduced }, currentScene) {
  const { targetInfos } = await chrome.send("Target.getTargets");
  const { sessionId } = await chrome.send("Target.attachToTarget", { targetId: targetInfos.find(({ type }) => type === "page").targetId, flatten: true });
  const send = (method, params) => chrome.send(method, params, sessionId);
  const INSIDE = "\nimport { FURNITURE_W, PERSON_H } from './scene.js';\nglobalThis.inside = { people, moves, bursts, spotOf, art: { FURNITURE_W, PERSON_H }, get room() { return room; } };\n";
  chrome.on(async ({ method, params }) => {
    if (method === "Runtime.exceptionThrown") report(currentScene(), `page error: ${params.exceptionDetails.exception?.description ?? params.exceptionDetails.text}`);
    if (method === "Runtime.consoleAPICalled" && ["error", "assert"].includes(params.type)) report(currentScene(), `page error: ${params.args.map(({ value, description }) => value ?? description).join(" ")}`);
    if (method === "Log.entryAdded" && params.entry.level === "error") report(currentScene(), `page error: ${params.entry.text} ${params.entry.url ?? ""}`);
    if (method !== "Fetch.requestPaused") return;
    try {
      const { body, base64Encoded } = await send("Fetch.getResponseBody", { requestId: params.requestId });
      const script = Buffer.from(body, base64Encoded ? "base64" : "utf8") + INSIDE;
      await send("Fetch.fulfillRequest", { requestId: params.requestId, responseCode: 200, responseHeaders: [{ name: "Content-Type", value: "text/javascript" }], body: Buffer.from(script).toString("base64") });
    } catch { /* the page has gone elsewhere */ }
  });
  for (const domain of ["Page", "Runtime", "Log"]) await send(`${domain}.enable`);
  await send("Fetch.enable", { patterns: [{ urlPattern: "*/office.js", requestStage: "Response" }] });
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: width < 640 });
  if (reduced) await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
  await send("Page.navigate", { url: address });
  const run = async (expression) => {
    const { result, exceptionDetails } = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
    return result.value;
  };
  const look = () => run(`(${lookAround})(globalThis.inside)`);
  const picture = async (path) => writeFileSync(path, Buffer.from((await send("Page.captureScreenshot", { format: "png" })).data, "base64"));
  return { look, run, picture };
}

// ---- the check -----------------------------------------------------------------------------------------------------

function readOptions([size = "", ...rest]) {
  const [, width, height] = size.match(/^(\d+)x(\d+)$/) ?? [], options = { width: Number(width), height: Number(height), language: "en", reduced: false, pictures: "" };
  while (rest.length) {
    const name = rest.shift();
    if (name === "--reduced") options.reduced = true;
    else if (["--language", "--pictures"].includes(name) && rest.length) options[name.slice(2)] = rest.shift();
    else options.width = 0;
  }
  const languages = readdirSync(join(ROOT, "office/lang")).map((name) => name.replace(".json", ""));
  if (options.width && options.height && languages.includes(options.language)) return options;
  console.error(`Usage: node office/tests/tour_check.mjs WIDTHxHEIGHT [--language ${languages.join("|")}] [--reduced] [--pictures DIR]`);
  return process.exit(1);
}

/** Watches until the page shows the end of the tour, but not longer than `longest` seconds. */
export async function check(options, page, onScene, longest = LONGEST) {
  const names = Object.keys(SCENES), left = new Map(names.map((name) => [name, SCENES[name].filter((mark) => !options.reduced || !MOTION.includes(mark))]));
  const begin = Date.now();
  let scene = "", looks = 0, since = begin, shown = begin;
  const tell = () => console.log(`${left.get(scene).length ? "MISSING" : "ok"}  ${scene}, all there after ${((shown - since) / 1000).toFixed(1)} of ${((Date.now() - since) / 1000).toFixed(1)} seconds`);
  for (;;) {
    if (Date.now() - begin > longest * 1000) {
      report(scene, "the tour did not come to its end");
      break;
    }
    const seen = await page.look().catch((error) => {
      if (!/context|navigat/i.test(error.message)) throw error;         // between two pages
    });
    await sleep(LOOK_MS);
    if (!seen) continue;
    looks++;
    const next = names[seen.number - 1];
    if (next !== scene) {
      if (names.indexOf(next) !== names.indexOf(scene) + 1) report(scene, `after "${scene}" comes "${next}"`);
      if (scene) tell();
      onScene(scene = next);
      since = shown = Date.now();
    }
    const wanted = left.get(scene), before = wanted.length;
    while (wanted.length && seen.marks.includes(wanted[0])) wanted.shift();
    if (wanted.length < before) shown = Date.now();
    if (wanted.length < before && options.pictures) await page.picture(join(options.pictures, `${String(seen.number).padStart(2, "0")}-${scene}-${SCENES[scene].length - wanted.length}.png`));
    for (const what of seen.wrong) {
      if (!wrong.has(what) && options.pictures) await page.picture(join(options.pictures, `wrong-${wrong.size + 1}.png`));
      report(scene, what);
    }
    if (seen.ended) break;
  }
  if (scene) tell();
  for (const [name, marks] of left) if (marks.length) report(name, `did not appear: ${marks[0]}`);
  console.log(`${looks} looks in ${Math.round((Date.now() - begin) / 1000)} seconds`);
}

async function main() {
  const options = readOptions(process.argv.slice(2));
  if (options.pictures) mkdirSync(options.pictures, { recursive: true });
  let scene = "start", chrome = null, tour = null;
  cleanUpAtExit(() => [chrome?.close, tour?.kill]);
  try {
    tour = startTour(options.language);
    const address = await tour.address;
    chrome = openChrome();
    await check(options, await openPage(chrome, address, options, () => scene), (next) => (scene = next));
  } catch (error) {
    report(scene, error.stack);
  }
  chrome?.close();
  const rest = await tour?.stop();
  if (rest?.length) report("end", `the tour left its data: ${rest}`);
  for (const [what, where] of wrong) console.log(`FAIL  ${where}: ${what}`);
  console.log(wrong.size ? `BAD ${wrong.size}` : "ALL OK");
  process.exit(wrong.size ? 1 : 0);
}

if (realpathSync(process.argv[1]) === realpathSync(fileURLToPath(import.meta.url))) await main();
