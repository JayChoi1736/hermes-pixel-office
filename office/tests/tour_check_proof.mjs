// Tries tour_check.mjs itself: node office/tests/tour_check_proof.mjs
//
// It covers and cuts off things in a real tour page, and lets a tour stop before its end. The check has to find each of them, and
// nothing before and after. Exits with 0 or 1, or with 77 without Chrome.
import { SCENES, check, cleanUpAtExit, findChrome, openChrome, openPage, startTour, wrong } from "./tour_check.mjs";

const SIZE = { width: 1280, height: 720, reduced: true };           // nobody walks, so every look sees the same office
let failed = 0, chrome = null, tour = null;
const prove = (name, isTrue, found) => {
  console.log(`${isTrue ? "ok" : "FAIL"}  ${name}${isTrue ? "" : `: ${JSON.stringify(found)}`}`);
  failed += !isTrue;
};
const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

try {
  findChrome();
} catch (error) {
  console.log(error.message);
  process.exit(77);
}
cleanUpAtExit(() => [chrome?.close, tour?.kill]);
tour = startTour("en");
const address = await tour.address;
chrome = openChrome();
const page = await openPage(chrome, address, SIZE, () => "proof");

async function waitFor(name, isThere) {
  for (let turn = 0; turn < 150; turn++) {
    const seen = await page.look().catch(() => null);
    if (seen && isThere(seen)) return;
    await sleep(100);
  }
  throw new Error(`${name} did not come`);
}

/** `spoil` is a function body in the page. It returns a function body that makes it good again. */
async function find(name, spoil, expected) {
  const before = (await page.look()).wrong;
  await page.run(`globalThis.repair = (() => { ${spoil} })(); 0`);
  const found = (await page.look()).wrong;
  await page.run("globalThis.repair(); 0");
  const after = (await page.look()).wrong;
  prove(`${name}: nothing before and after`, !before.length && !after.length, { before, after });
  prove(`${name}: found`, found.some((what) => expected.test(what)), found);
}

const cover = (box, style = "", parent = "document.body") => `
  const { left, top, width, height } = ${box}, mask = document.createElement("div");
  mask.id = "mask";
  mask.style.cssText = \`position:fixed;z-index:30;background:#000;left:\${left}px;top:\${top}px;width:\${width}px;height:\${height}px;${style}\`;
  ${parent}.append(mask);
  return () => mask.remove();`;
const sitting = `(() => {
  const { people, spotOf, room } = inside, scene = document.getElementById("scene").getBoundingClientRect();
  const person = people.find(({ place }) => place === "desk"), { sitX, sitY } = spotOf(person.profile, person.sits);
  return { left: scene.left + sitX * room.size, top: scene.top + sitY * room.size, width: 8 * room.size, height: 6 * room.size };
})()`;
const boxOf = (selector) => `document.querySelector("${selector}").getBoundingClientRect()`;

await waitFor("the office", ({ marks }) => marks.includes("development: Count the reels"));
await page.run('fetch("/tour/pause", { method: "POST" }).then(() => 0)');
await sleep(1500);
await find("a covered text", cover(boxOf("#summary")), /mask.* covers summary/);
await find("a cover that takes no clicks", cover(boxOf("#summary"), "pointer-events:none"), /mask.* covers summary/);
await find("a covered corner of a text", cover(boxOf(".bubble"), "width:5px;height:5px"), /mask.* covers bubble/);
await find("a covered person", cover(sitting), /mask.* covers (lead|maker|checker|artist|writer|scout)$/);
await find("a covered button of the bar", cover(boxOf("#tour button")), /mask.* covers BUTTON/);
await find("a person cut off by the canvas", `
  const canvas = document.getElementById("room"), { height } = canvas.style, { top } = ${sitting};
  canvas.style.height = \`\${top + 4 - canvas.getBoundingClientRect().top}px\`;
  return () => { canvas.style.height = height; };`, /is cut off by the edge of the room/);
await find("a text cut off by the scene", `
  const scene = document.getElementById("scene"), { height } = scene.style, { top } = ${boxOf(".bubble")};
  scene.style.height = \`\${top + 4 - scene.getBoundingClientRect().top}px\`;
  return () => { scene.style.height = height; };`, /cut off by scene: bubble/);

for (let scene = 1; scene < Object.keys(SCENES).indexOf("meeting") + 1; scene++) {
  await page.run('fetch("/tour/next", { method: "POST" }).then(() => 0)');
  await waitFor(`scene ${scene + 1}`, ({ number }) => number === scene + 1);
}
await waitFor("the meeting room", ({ marks }) => marks.some((mark) => mark.startsWith("room: ")));
await page.run('fetch("/tour/pause", { method: "POST" }).then(() => 0)');
await sleep(500);
await find("a covered person in the meeting room", cover(boxOf("#guests .figure canvas"), "", 'document.getElementById("meeting")'), /mask.* covers figure/);

// The end. These looks do not come from a page.
const looks = Object.values(SCENES).map((marks, index) => ({ number: index + 1, ended: false, marks, wrong: [] }));
async function watch(story) {
  wrong.clear();
  const rest = [...story], { log } = console;
  console.log = () => {};
  await check({ reduced: false, pictures: "" }, { look: async () => (rest.length > 1 ? rest.shift() : rest[0]) }, () => {}, 3);
  console.log = log;
  return [...wrong].map(([what, scene]) => `${scene}: ${what}`);
}
const unexpected = [...wrong.keys()];
prove("the page logged no error", !unexpected.length, unexpected);
const whole = await watch([...looks, { ...looks.at(-1), ended: true }]);
prove("a tour with its end is fine", !whole.length, whole);
const stuck = await watch(looks);
prove("a tour that stays in its last scene fails", stuck.join() === "replay: the tour did not come to its end", stuck);
const early = await watch([...looks.slice(0, 5), { ...looks[4], ended: true }]);
prove("a tour that ends early fails", early.includes("alert: did not appear: an alert"), early);

console.log(failed ? `BAD ${failed}` : "ALL OK");
process.exit(failed ? 1 : 0);
