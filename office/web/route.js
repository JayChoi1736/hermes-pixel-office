// Where the stations, tracks and trains of a run are. Nothing here touches the page.
// Lengths are CSS pixels, and `v` is one art pixel. A stop is {id, depth, after}: how many stops come before it on the
// longest way, and the stops it directly waits for. The last stop is the flag.
// Every layout is {v, w, h, train, lift, spots: stop -> {x, y, left}, links: [{from, to, points}]}. At a spot with `left`
// the train comes from the right. The wheels of the trains and the top of the marks are `lift` art pixels above the middle
// of the track, so that a train stands on the mark of its station.

/** The two trains in art pixels. `mid` is above the station, `pole` is from there to the flag, and `side` to its end. */
export const FULL = { w: 30, h: 18, mid: 12, pole: 13, side: 21 }, SMALL = { w: 16, h: 16, mid: 6, pole: 7, side: 14 };
export const LABEL = 128;           // width of the text below a station on the wide map
export const BACK = 5;              // how far a returned train rolls back, in art pixels
const RAIL = 4;                     // width of a track in art pixels

/** The full map for a window: from left to right, as large as it fits, or on a narrow one from top to bottom. */
export function mapFor(stops, width, height) {
  if (width < 640) return rows(stops, width, 2);
  const large = columns(stops, width, 3);
  return large.h <= height ? large : columns(stops, width, 2);
}

const mean = (numbers) => numbers.reduce((sum, number) => sum + number, 0) / numbers.length;

// ---- one line in the office --------------------------------------------------------------------------------------

/** All stops in their order. A line that is too long for its trains goes on below, back and forth. */
export function strip(stops, width, v) {
  const count = stops.length, room = (train) => width - 2 * train.side * v, step = (train) => (train.w + BACK + 1) * v;
  const train = room(FULL) >= (count - 1) * step(FULL) ? FULL : SMALL;
  const rows = Math.ceil(count / Math.max(1, Math.floor(room(train) / step(train)) + 1)), across = Math.ceil(count / rows);
  const gap = across > 1 ? room(train) / (across - 1) : 0, rowH = (train.h + 8) * v, spots = new Map(), links = [];
  stops.forEach(({ id }, index) => {
    const row = Math.floor(index / across), left = row % 2 === 1, column = left ? across - 1 - (index % across) : index % across;
    spots.set(id, { x: Math.floor(train.side + (column * gap) / v) * v, y: (row + 1) * rowH - 4 * v, left });
    if (index) links.push({ from: stops[index - 1].id, to: id, points: [spots.get(stops[index - 1].id), spots.get(id)] });
  });
  return { v, w: width, h: rows * rowH, train, lift: 3, spots, links };
}

const snap = (value, v) => Math.round(value / v) * v;

// ---- the wide map: one column per depth ----------------------------------------------------------------------------

/**
 * A link over several columns takes a place in each column between, so that no track runs through a station.
 * Columns that do not fit beside each other go on below, from right to left, and so on.
 */
function columns(stops, width, v) {
  const above = (FULL.h + 5) * v, below = 5 * v + 74, row = snap(above + below + 8, v);
  const gapOf = (a, b) => (a.stop && b.stop ? row : a.stop || b.stop ? Math.max(above, below) + 8 : (RAIL + 2) * v);
  const { layers, items, ways } = layersOf(stops);
  settle(layers, gapOf);
  setApart(layers, gapOf, v);

  const hops = layers.slice(1).map((layer) => layer.flatMap((to) => to.before.map((from) => ({ from, to }))));
  const step = (RAIL + 2) * v, lanes = Math.max(1, ...hops.flatMap(trunksOf).map((trunk) => trunk.lane + 1));
  const pitch = LABEL + 16 + lanes * step, side = LABEL / 2 + 8;
  const fits = (turn) => Math.max(1, Math.floor((width - 2 * (side + turn)) / pitch) + 1);
  // Outside the tracks of a turn there is room for half a train.
  const outside = Math.max(...hops.map((gap) => groupsOf(gap).size)) * step + FULL.mid * v;
  const turn = fits(0) >= layers.length ? 0 : outside, bands = Math.ceil(layers.length / fits(turn));
  const across = Math.ceil(layers.length / bands), free = width - 2 * (side + turn);
  const apart = across > 1 ? Math.min(pitch + 70, free / (across - 1)) : 0, start = side + turn + (free - (across - 1) * apart) / 2;

  let bottom = 0;
  for (let band = 0; band < bands; band++) {
    const mine = layers.slice(band * across, (band + 1) * across), left = band % 2 === 1;
    for (const item of mine.flat()) if (left) item.y = -item.y;       // so that the tracks of a turn lie inside each other
    const top = Math.min(...mine.flat().map((item) => item.y)), base = bottom + above - top;
    mine.forEach((layer, index) => layer.forEach((item) =>
      Object.assign(item, { x: snap(start + (left ? across - 1 - index : index) * apart, v), y: snap(base + item.y, v), left })));
    bottom = Math.max(...mine.flat().map((item) => item.y)) + below + 16;
  }

  for (const trunks of hops.map(trunksOf)) {
    const last = Math.max(...trunks.map((trunk) => trunk.lane));
    for (const { lane, members } of trunks)
      for (const hop of members) {
        const { from, to } = hop, out = from.left ? -1 : 1;
        hop.x = snap(from.x === to.x ? from.x + out * (side + (lane + 0.5) * step)
          : (from.x + to.x) / 2 + out * (lane - last / 2) * step, v);
      }
  }
  const hopOf = new Map(hops.flat().map((hop) => [`${hop.from.key} ${hop.to.key}`, hop]));
  const links = ways.map((way) => ({
    from: way[0].key, to: way.at(-1).key, points: way.slice(1).flatMap((to, index) => {
      const from = way[index], { x } = hopOf.get(`${from.key} ${to.key}`);
      return from.y === to.y ? [from, to] : [from, { x, y: from.y }, { x, y: to.y }, to];
    }).map(({ x, y }) => ({ x, y })),
  }));
  const spots = new Map(stops.map(({ id }) => [id, (({ x, y, left }) => ({ x, y, left }))(items.get(id))]));
  return { v, w: width, h: bottom, train: FULL, lift: 4, spots, links };
}

/** The columns with their stops and the places of long links, and the way of each link over them. */
function layersOf(stops) {
  const items = new Map(), layers = [], ways = [], depthOf = new Map(stops.map(({ id, depth }) => [id, depth]));
  const at = (key, depth, stop) => {
    if (items.has(key)) return items.get(key);
    const item = { key, stop, before: [], next: [], x: 0, y: 0, left: false };
    (layers[depth] ??= []).push(item);
    items.set(key, item);
    return item;
  };
  for (const { id, depth, after } of stops) {
    at(id, depth, true);
    for (const parent of after) {
      // Long links that leave one stop share their places until they part, and those that only meet share them from there.
      const splits = stops.filter((stop) => stop.after.includes(parent)).length > 1, way = [items.get(parent)];
      for (let between = depthOf.get(parent) + 1; between < depth; between++)
        way.push(at(`${splits ? `from ${parent}` : `to ${id}`} ${between}`, between, false));
      ways.push([...way, items.get(id)]);
    }
  }
  for (const way of ways)
    way.slice(1).forEach((item, index) => {
      if (item.before.includes(way[index])) return;
      item.before.push(way[index]);
      way[index].next.push(item);
    });
  return { layers, items, ways };
}

/** Gives every item its `y`: close to what it is linked with, and with few crossings. The best of a few passes wins. */
function settle(layers, gapOf) {
  const forward = () => layers.slice(1).forEach((layer) => place(layer, "before", gapOf));
  const back = () => layers.slice(0, -1).reverse().forEach((layer) => place(layer, "next", gapOf));
  let best = null;
  place(layers[0], "before", gapOf);
  forward();
  for (let pass = 0; pass < 6; pass++) {
    const crossings = crossingsOf(layers);
    if (!best || crossings < best.crossings) best = { crossings, y: layers.flat().map((item) => item.y) };
    back();
    forward();
  }
  layers.flat().forEach((item, index) => (item.y = best.y[index]));
  for (const layer of layers) layer.sort((a, b) => a.y - b.y);
}

/**
 * Where the track to one stop would begin in that of an unlinked stop at the same height, they would seem to be linked. The
 * order of the lanes avoids most of these places. At the others the stop behind moves down. The positions are whole steps of
 * `v`, as in the picture, because the order of the lanes depends on them.
 */
function setApart(layers, gapOf, v) {
  const room = (RAIL + 2) * v;
  for (const layer of layers) {
    place(layer, "before", gapOf);
    for (let pass = 0; pass < 40; pass++) {
      for (const item of layer) item.y = snap(item.y, v);
      const trunks = trunksOf(layer.flatMap((to) => to.before.map((from) => ({ from, to }))));
      const wrong = trunks.flatMap((trunk) => trunk.members.map(({ to }) => to).filter(({ y }) =>
        trunks.some((other) => other !== trunk && other.lane >= trunk.lane && other.ins.some((from) => Math.abs(from - y) < room))));
      if (!wrong.length) break;
      for (const item of new Set(wrong)) item.y += room;
      place(layer, null, gapOf);
    }
  }
}

/** Positions as close as possible to those of the stops on one side, or to the present ones, that keep their distance:
 * neighbours that are too close move as one. */
function place(layer, side, gapOf) {
  const wanted = new Map(layer.map((item) => [item, item[side]?.length ? mean(item[side].map(({ y }) => y)) : item.y]));
  const order = [...layer].sort((a, b) => wanted.get(a) - wanted.get(b)), blocks = [];
  let offset = 0;
  order.forEach((item, index) => {
    if (index) offset += gapOf(order[index - 1], item);
    let block = { at: wanted.get(item) - offset, items: [[item, offset]] };
    while (blocks.length && blocks.at(-1).at > block.at) {
      const last = blocks.pop(), count = last.items.length + block.items.length;
      block = { at: (last.at * last.items.length + block.at * block.items.length) / count, items: [...last.items, ...block.items] };
    }
    blocks.push(block);
  });
  for (const { at, items } of blocks) for (const [item, moved] of items) item.y = at + moved;
}

function crossingsOf(layers) {
  let count = 0;
  for (const layer of layers.slice(1)) {
    const hops = layer.flatMap((to) => to.before.map((from) => [from.y, to.y]));
    hops.forEach(([a, b], index) => {
      for (const [c, d] of hops.slice(index + 1)) if ((a - c) * (b - d) < 0) count++;
    });
  }
  return count;
}

/** Tracks between two columns that share their vertical part: all that leave one stop, and all that only meet at one. */
function groupsOf(hops) {
  const groups = new Map();
  for (const hop of hops) {
    const key = hop.from.next.length > 1 ? hop.from : hop.to;
    groups.set(key, [...(groups.get(key) ?? []), hop]);
  }
  return groups;
}

/** The vertical tracks between two columns, each in a lane where it touches no other. */
function trunksOf(hops) {
  const trunks = [...groupsOf(hops).values()].map((members) => {
    const ins = members.map(({ from }) => from.y), outs = members.map(({ to }) => to.y);
    return { members, ins, outs, top: Math.min(...ins, ...outs), bottom: Math.max(...ins, ...outs), lane: 0 };
  }).filter(({ top, bottom }) => top < bottom);
  // What it costs to have `a` before `b`: tracks that cross, and worse, tracks that would seem to be one.
  const touch = (y, { top, bottom }) => (y > top && y < bottom ? 1 : y === top || y === bottom ? 3 : 0);
  const cost = (a, b) => b.ins.reduce((sum, y) => sum + touch(y, a), 0) + a.outs.reduce((sum, y) => sum + touch(y, b), 0);
  const ordered = [];
  for (const trunk of trunks) {
    let at = ordered.length;
    while (at && cost(ordered[at - 1], trunk) > cost(trunk, ordered[at - 1])) at--;
    ordered.splice(at, 0, trunk);
  }
  ordered.forEach((trunk, index) => {
    const beside = ordered.slice(0, index).filter((other) => other.top <= trunk.bottom && other.bottom >= trunk.top);
    trunk.lane = Math.max(-1, ...beside.map((other) => other.lane)) + 1;
  });
  return ordered;
}

// ---- the narrow map: one row per station ---------------------------------------------------------------------------

/** From top to bottom, with the texts to the right (from `label` on). Cards that can run in parallel hang between two tracks. */
function rows(stops, width, v) {
  const order = rowOrder(stops), rowOf = new Map(order.map(({ id }, index) => [id, index]));
  const children = new Map(stops.map(({ id }) => [id, stops.filter(({ after }) => after.includes(id)).map((stop) => stop.id)]));
  const trunks = new Map();
  for (const { id, after } of order)
    for (const parent of after) {
      const key = children.get(parent).length > 1 ? `from ${parent}` : `to ${id}`;
      const trunk = trunks.get(key) ?? { from: [], to: [], lane: -1 };
      trunk.from.push(parent);
      trunk.to.push(id);
      trunks.set(key, trunk);
    }
  for (const trunk of trunks.values())
    trunk.rows = [...trunk.from, ...trunk.to].map((id) => rowOf.get(id)).sort((a, b) => a - b);

  const lanes = new Map(), busy = (lane, row) =>
    [...trunks.values()].some((trunk) => trunk.lane === lane && trunk.rows[0] <= row && trunk.rows.at(-1) >= row);
  const firstFree = (row, taken = -1) => {
    let lane = 0;
    while (lane === taken || busy(lane, row)) lane++;
    return lane;
  };
  order.forEach(({ id }, row) => {
    const mine = [...trunks.values()].filter(({ from, to }) => from.includes(id) || to.includes(id));
    const alone = mine.find(({ from, to }) => to.includes(id) && from.length === 1 && to.length === 1);
    lanes.set(id, alone ? alone.lane : firstFree(row));
    for (const trunk of mine)
      if (trunk.lane < 0) trunk.lane = new Set(trunk.from).size === 1 ? lanes.get(id) : firstFree(row, lanes.get(id));
  });

  const count = Math.max(...lanes.values(), ...[...trunks.values()].map(({ lane }) => lane)) + 1, side = SMALL.side * v;
  // Tracks lie as far apart as the texts allow. With very many, the texts give way until a track just misses a station.
  const laneW = (part) => (width * part - side) / count, pitch = Math.min(15 * v, Math.max(laneW(0.42), Math.min(5.5 * v, laneW(0.6))));
  const rowH = (SMALL.h + 13) * v, top = (SMALL.h + 4) * v;
  const xOf = (lane) => snap(side + lane * pitch, v), spots = new Map();
  order.forEach(({ id }, row) => spots.set(id, { x: xOf(lanes.get(id)), y: top + row * rowH, left: false }));
  const links = [...trunks.values()].flatMap(({ from, to, lane }) => from.flatMap((parent, index) => {
    const a = spots.get(parent), b = spots.get(to[index]), x = xOf(lane);
    return { from: parent, to: to[index], points: [{ x: a.x, y: a.y }, { x, y: a.y }, { x, y: b.y }, { x: b.x, y: b.y }] };
  }));
  const flag = order.at(-1).id, end = spots.get(flag);
  end.left = links.some(({ to, points }) => to === flag && points[1].x > end.x);
  return { v, w: width, h: top + (order.length - 1) * rowH + 9 * v, train: SMALL, lift: 4, spots, links, label: xOf(count - 1) + side + 4 * v };
}

/** An order in which what follows a stop comes right after it, as far as nothing else is missing. The end comes last. */
function rowOrder(stops) {
  const order = [], left = [...stops], { id: flag, after: ends } = stops.at(-1);
  const isEnd = ({ id }) => id === flag || (ends.length === 1 && id === ends[0]);
  let last = null;
  while (left.length) {
    const free = left.filter(({ after }) => after.every((id) => order.some((stop) => stop.id === id)));
    const ready = free.some((stop) => !isEnd(stop)) ? free.filter((stop) => !isEnd(stop)) : free;
    last = ready.find(({ after }) => after.includes(last?.id)) ?? ready[0];
    left.splice(left.indexOf(last), 1);
    order.push(last);
  }
  return order;
}

// ---- on the way ----------------------------------------------------------------------------------------------------

/** The points between two stops: over their link, or over the stops between them. */
export function wayBetween({ spots, links }, from, to) {
  const reached = new Map([[from, null]]);        // stop -> the link that leads to it. The loop also visits what it adds.
  for (const stop of reached.keys())
    for (const link of links) if (link.from === stop && !reached.has(link.to)) reached.set(link.to, link);
  const way = [];
  for (let link = reached.get(to); link; link = reached.get(link.from)) way.unshift(...link.points);
  return way.length ? way : [spots.get(from), spots.get(to)];
}

/** The point after the part `t` of the way, and whether it goes to the left there. */
export function along(points, t) {
  const lengths = points.slice(1).map((point, index) => Math.hypot(point.x - points[index].x, point.y - points[index].y));
  let rest = lengths.reduce((sum, length) => sum + length, 0) * t, left = false;
  for (const [index, length] of lengths.entries()) {
    const a = points[index], b = points[index + 1];
    if (a.x !== b.x) left = b.x < a.x;
    if (rest <= length && length) return { x: a.x + ((b.x - a.x) * rest) / length, y: a.y + ((b.y - a.y) * rest) / length, left };
    rest -= length;
  }
  return { ...points.at(-1), left };
}

/** The point a little before a stop, on the track that leads to it. */
export function shortOf({ spots, links }, id, distance) {
  const spot = spots.get(id), last = links.find((link) => link.to === id)?.points.findLast(({ x, y }) => x !== spot.x || y !== spot.y);
  const { x, y } = last ?? { x: spot.x + (spot.left ? 1 : -1), y: spot.y }, part = distance / Math.hypot(x - spot.x, y - spot.y);
  return { ...spot, x: spot.x + (x - spot.x) * part, y: spot.y + (y - spot.y) * part };
}
