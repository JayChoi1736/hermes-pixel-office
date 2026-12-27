// What every part of the page uses: texts in the chosen language, and elements that are kept instead of made anew.
// Card text only ever reaches the page through textContent.

let texts = {};
export let language = "en";

export function speak(about) {
  texts = about.text;
  language = document.documentElement.lang = about.language;
}

export const $ = (id) => document.getElementById(id);

export function say(key, values = {}) {
  return (texts[key] ?? key).replace(/\{(\w+)\}/g, (_, name) => values[name] ?? "");
}

export function make(tag, className = "", text = "") {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  return element;
}

export function button(className, onClick) {
  const element = make("button", className);
  element.type = "button";
  element.addEventListener("click", onClick);
  return element;
}

/** Make the children of `container` match `items`, keeping elements (and with them the keyboard focus) alive. */
export function sync(container, items, keyOf, create, update) {
  const wanted = new Set(items.map(keyOf)), focused = document.activeElement;
  const old = new Map();
  for (const child of [...container.children])
    if (wanted.has(child.dataset.key)) old.set(child.dataset.key, child);
    else child.remove();
  let next = container.firstElementChild;
  for (const item of items) {
    const key = keyOf(item), element = old.get(key) ?? create(item);
    element.dataset.key = key;
    update(element, item);
    if (element === next) next = next.nextElementSibling;
    else container.insertBefore(element, next);
  }
  if (focused !== document.activeElement && container.contains(focused)) focused.focus({ preventScroll: true });
}

export function facts(body, rows) {
  const list = make("dl");
  for (const [name, value] of rows) list.append(make("dt", "", say(name)), make("dd", "", value));
  body.append(list);
}

export function setText(element, text) {
  if (element.textContent !== text) element.textContent = text;
}

export function clock(at) {
  const when = new Date(at * 1000), today = when.toDateString() === new Date().toDateString();
  return new Intl.DateTimeFormat(language, {
    hour: "2-digit", minute: "2-digit", ...(today ? {} : { month: "short", day: "numeric" }),
  }).format(when);
}

export const shortTitle = (title) => title.replace(/^(\[[^\]]*\]\s*)+/, "") || title;
