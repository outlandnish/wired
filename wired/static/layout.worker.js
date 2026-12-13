/* Canvas layout: {id, type: "layout", input: WiredSim.layoutInput(model), mode, peek} -> {id, ok, layout, cached, ms}.
   Modes "map", "regions", "skeleton" and "focus" (a focused view's few devices; see elkLayout). Devices are nodes, pins are ports. Cached in IndexedDB by
   layout version, mode and input hash; `peek` answers from the cache only ({layout: null} on a miss). */

const LAYOUT_VERSION = 11;
const PIN_GAP = 13, HEAD = 32, CHAR = 6.2, KEEP = 6;
const OTHER = "(no system)";

let db = null, elk = null, queue = Promise.resolve();
const idb = () => db || (db = new Promise((res, rej) => {
  const r = indexedDB.open("wired-layout", 1);
  r.onupgradeneeded = () => r.result.createObjectStore("layouts");
  r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error);
}));

function cacheGet(key) {
  return idb().then(d => new Promise(res => {
    const r = d.transaction("layouts").objectStore("layouts").get(key);
    r.onsuccess = () => res(r.result); r.onerror = () => res(undefined);
  })).catch(() => undefined);
}
function cachePut(key, layout) {
  return idb().then(d => new Promise(res => {
    const tx = d.transaction("layouts", "readwrite"), st = tx.objectStore("layouts"), r = st.get("recent");
    r.onsuccess = () => {
      const recent = [key, ...(r.result || []).filter(k => k !== key)];
      recent.slice(KEEP).forEach(k => st.delete(k));
      st.put(recent.slice(0, KEEP), "recent");
      st.put(layout, key);
    };
    tx.oncomplete = tx.onerror = tx.onabort = () => res();
  })).catch(() => {});        // no cache: lay out again next time
}

function hash(s) {
  let h1 = 0x811c9dc5, h2 = 0x01000193 ^ s.length;
  for (let i = 0; i < s.length; i++) {
    const c = s.charCodeAt(i);
    h1 = Math.imul(h1 ^ c, 0x01000193) >>> 0;
    h2 = Math.imul(h2 ^ c, 0x5bd1e995) >>> 0;
  }
  return h1.toString(16).padStart(8, "0") + h2.toString(16).padStart(8, "0");
}

const group = (xs, key) => xs.reduce((m, x) => { const k = key(x); m.has(k) ? m.get(k).push(x) : m.set(k, [x]); return m; }, new Map());

// regions: a device drawn under this many page titles goes in the shared region
const HUB_TITLES = 3, SHARED = "Shared", GAP = 120;
const regionOf = d => d.titles.length >= HUB_TITLES ? SHARED : d.titles[0] || OTHER;

/* each net as a star from its most upstream end (supply -> load -> ground; outputs before inputs). ELK routes the
   edges leaving one port as one hyperedge, so wires from one pin share a trunk. Where a net reaches several pins of
   one device (the ECM's +B and +B2), one wire runs to a junction beside it and branches there. `key` splits nets
   into separately laid out groups (the skeleton's regions); edges across groups are left out. */
function wiring(input, key) {
  const devOf = {}, dirOf = {};
  for (const d of input.devices) for (const pin of d.pins) { devOf[pin.id] = d; dirOf[pin.id] = pin.dir; }
  const score = e => devOf[e].rank * 4 + (dirOf[e] === "out" ? -1 : dirOf[e] === "in" ? 1 : 0);
  const edges = new Map(), flow = {}, junctions = {};          // junction id -> {device, pins}
  let n = 0;
  const add = (g, a, b, ni) => {                           // the id carries the net: n<net>.<edge>
    (edges.get(g) || edges.set(g, []).get(g)).push({ id: `n${ni}.${n++}`, sources: [a], targets: [b] });
    flow[a] = (flow[a] || 0) + 1; flow[b] = (flow[b] || 0) - 1;
  };
  input.nets.forEach((ends, ni) => {
    for (const [g, es] of group(ends.filter(e => devOf[e]), e => key(devOf[e]))) {
      es.sort((x, y) => score(x) - score(y) || (x < y ? -1 : 1));
      const hub = es[0];
      for (const [dev, pins] of group(es.slice(1).filter(o => devOf[o] !== devOf[hub]), o => devOf[o].id)) {
        if (pins.length === 1) { add(g, hub, pins[0], ni); continue; }
        const j = `J:${ni}:${dev}`;
        junctions[j] = { device: devOf[pins[0]], pins };
        add(g, hub, j, ni);
        pins.forEach(p => add(g, j, p, ni));
      }
    }
  });
  return { edges, flow, junctions };
}
const junctionNode = id => ({ id, width: 2, height: 2 });
const junctionsIn = (junctions, test) => Object.keys(junctions).filter(j => test(junctions[j].device)).map(junctionNode);

/* ports placed here (ELK 0.12's FREE port constraints crash on the SRS cluster): inputs left, outputs right, in pin
   order below the name. A large device keeps a quarter of its pins on each of those sides; the rest go on its top
   and bottom, labels turned in a band of BAND px, so it's closer to square than a tall column. */
const BIG = 12, BAND = 56, MORE = 14;           // MORE: room for "+N more pins" in a focused view
function deviceNode(d, flow) {
  const side = {}, n = { WEST: 0, EAST: 0 };
  for (const x of d.pins) {
    const f = x.dir === "in" ? -1 : x.dir === "out" ? 1 : flow[x.id] || 0;
    if (f) n[side[x.id] = f > 0 ? "EAST" : "WEST"]++;
  }
  for (const x of d.pins) if (!side[x.id]) n[side[x.id] = n.WEST <= n.EAST ? "WEST" : "EAST"]++;
  if (d.pins.length > BIG) {
    const cap = Math.ceil(d.pins.length / 4);
    for (const [from, to] of [["WEST", "NORTH"], ["EAST", "SOUTH"]])
      d.pins.filter(x => side[x.id] === from).slice(cap).forEach(x => { side[x.id] = to; });
  }
  const count = s => d.pins.filter(x => side[x.id] === s).length;
  const rows = Math.max(count("WEST"), count("EAST"), 1), cols = Math.max(count("NORTH"), count("SOUTH"));
  const label = Math.max(0, ...d.pins.filter(x => side[x.id] === "WEST" || side[x.id] === "EAST").map(x => x.label.length));
  const width = Math.round(Math.max(110, Math.min(300, d.name.length * CHAR + 16, label * CHAR * 2 + 40), 24 + cols * PIN_GAP));
  const top = count("NORTH") ? BAND : 0, height = top + HEAD + rows * PIN_GAP + (count("SOUTH") ? BAND : 0) + (d.more ? MORE : 0);
  const at = { WEST: 0, EAST: 0, NORTH: 0, SOUTH: 0 };
  const ports = d.pins.map(x => {
    const s = side[x.id], i = at[s]++;
    const [px, py] = s === "WEST" ? [-2, top + HEAD + i * PIN_GAP - 2] : s === "EAST" ? [width - 2, top + HEAD + i * PIN_GAP - 2]
      : [12 + i * PIN_GAP - 2, s === "NORTH" ? -2 : height - 2];
    return { id: x.id, width: 4, height: 4, x: px, y: py, layoutOptions: { "elk.port.side": s } };
  });
  return { id: "D:" + d.id, width, height, layoutOptions: { "elk.portConstraints": "FIXED_POS" }, ports };
}

const LAYERED = {
  "elk.algorithm": "layered", "elk.direction": "RIGHT", "elk.edgeRouting": "ORTHOGONAL",
  "elk.layered.spacing.nodeNodeBetweenLayers": "70", "elk.spacing.nodeNode": "24", "elk.spacing.edgeEdge": "6",
  "elk.layered.spacing.edgeNodeBetweenLayers": "14", "elk.aspectRatio": "1.6",
  // Brandes-Koepf spreads wide fan-outs (one J/B, sixty fuses) into a column 2x taller than wide
  "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX", "elk.layered.thoroughness": "1",
};
const region = (name, devices, w, edges = []) => ({
  id: "C:" + name, layoutOptions: { ...LAYERED, "elk.padding": "[top=48,left=28,bottom=28,right=28]",
    "elk.separateConnectedComponents": "true", "elk.spacing.componentComponent": "40" },
  children: [...devices.map(d => deviceNode(d, w.flow)), ...junctionsIn(w.junctions, d => regionOf(d) === name)], edges,
});

/* map / focus: the whole car, or a focused view's devices, as one layered graph. regions: page-title regions as nested boxes in one layered graph, every
   wire routed (~30 s on the BRZ). skeleton: each region laid out alone and packed, wires inside regions only
   (~1 s), shown while regions runs. */
async function elkLayout(input, mode, elk) {
  if (mode === "map" || mode === "focus") {
    const w = wiring(input, () => "");
    const g = await elk.layout({ id: "root", layoutOptions: { ...LAYERED, "elk.padding": "[top=40,left=40,bottom=40,right=40]",
      "elk.separateConnectedComponents": "true" },
      children: [...input.devices.map(d => deviceNode(d, w.flow)), ...junctionsIn(w.junctions, () => true)], edges: w.edges.get("") || [] });
    return flatten(g, [{ id: "", x: 0, y: 0, children: g.children }], mode, w.junctions);
  }
  if (mode === "regions") {
    const w = wiring(input, () => "");
    const g = await elk.layout({ id: "root", layoutOptions: { ...LAYERED, "elk.hierarchyHandling": "INCLUDE_CHILDREN",
      "elk.padding": "[top=40,left=40,bottom=40,right=40]", "elk.spacing.nodeNode": "60",
      // Shared feeds every region: unbounded, they'd all stack in the one column after it
      "elk.layered.layering.strategy": "COFFMAN_GRAHAM", "elk.layered.layering.coffmanGraham.layerBound": "4" },
      children: [...group(input.devices, regionOf)].map(([c, ds]) => region(c, ds, w)), edges: w.edges.get("") || [] });
    return flatten(g, g.children, mode, w.junctions);
  }
  const w = wiring(input, regionOf);
  const boxes = await Promise.all([...group(input.devices, regionOf)].map(([c, ds]) => elk.layout(region(c, ds, w, w.edges.get(c) || []))));
  return flatten(pack(boxes), boxes, mode, w.junctions);
}

/* skeleton: regions around the shared one, in shelves above and below it */
function pack(boxes) {
  const hub = boxes.find(b => b.id === "C:" + SHARED), rest = boxes.filter(b => b !== hub).sort((a, b) => b.height - a.height);
  const area = boxes.reduce((s, b) => s + (b.width + GAP) * (b.height + GAP), 0);
  const W = Math.max(hub ? hub.width : 0, Math.sqrt(area * 2.6), ...rest.map(b => b.width));
  const sides = [{ dir: -1, rows: [] }, { dir: 1, rows: [] }];
  const height = sd => sd.rows.reduce((s, r) => s + r.h + GAP, 0);
  for (const b of rest) {
    const sd = height(sides[0]) <= height(sides[1]) ? sides[0] : sides[1];
    let row = sd.rows[sd.rows.length - 1];
    if (!row || row.x + b.width > W) sd.rows.push(row = { x: 0, h: 0, items: [] });
    row.items.push([b, row.x]); row.x += b.width + GAP; row.h = Math.max(row.h, b.height);
  }
  const hubH = hub ? hub.height : 0;
  if (hub) { hub.x = (W - hub.width) / 2; hub.y = 0; }
  for (const sd of sides) {
    let y = sd.dir < 0 ? -GAP : hubH + GAP;
    for (const r of sd.rows) {
      const top = sd.dir < 0 ? y - r.h : y;
      const left = (W - (r.x - GAP)) / 2;
      for (const [b, x] of r.items) { b.x = left + x; b.y = sd.dir < 0 ? top + r.h - b.height : top; }
      y = sd.dir < 0 ? top - GAP : top + r.h + GAP;
    }
  }
  const x0 = Math.min(...boxes.map(b => b.x)), y0 = Math.min(...boxes.map(b => b.y));
  for (const b of boxes) { b.x += 40 - x0; b.y += 40 - y0; }
  return { width: Math.max(...boxes.map(b => b.x + b.width)) + 40, height: Math.max(...boxes.map(b => b.y + b.height)) + 40 };
}

/* absolute coordinates. `size`: the whole graph's {width, height} (and its root edges, routed by ELK across
   regions); `boxes`: regions (an unnamed one for the map), each with its devices and the edges inside it */
function flatten(size, boxes, mode, junctions) {
  const out = { version: LAYOUT_VERSION, mode, band: BAND, w: size.width, h: size.height, clusters: {}, devices: {}, ports: {}, routes: [], junctions: {} };
  const round = v => Math.round(v);
  const route = (e, dx, dy) => { for (const s of e.sections || [])
    out.routes.push({ a: e.sources[0], b: e.targets[0], net: +e.id.slice(1, e.id.indexOf(".")), points: [s.startPoint, ...(s.bendPoints || []), s.endPoint].map(q => [round(dx + q.x), round(dy + q.y)]) }); };
  for (const c of boxes) {
    const name = c.id.slice(2);
    if (name) out.clusters[name] = { x: c.x, y: c.y, w: c.width, h: c.height };
    for (const n of c.children) {
      const x = c.x + n.x, y = c.y + n.y;
      if (junctions[n.id]) { out.junctions[n.id] = { x: round(x + n.width / 2), y: round(y + n.height / 2), pins: junctions[n.id].pins }; continue; }
      out.devices[n.id.slice(2)] = { x, y, w: n.width, h: n.height, cluster: name };
      for (const p of n.ports || [])
        out.ports[p.id] = { x: round(x + p.x + p.width / 2), y: round(y + p.y + p.height / 2), side: p.layoutOptions["elk.port.side"][0] };
    }
    if (c !== size) for (const e of c.edges || []) route(e, c.x, c.y);
  }
  const at = {};                                    // ELK gives a wire's points relative to its innermost container
  for (const c of boxes) at[c.id] = c;
  for (const e of size.edges || []) { const c = at[e.container]; route(e, c ? c.x : 0, c ? c.y : 0); }
  return out;
}

async function layout(input, mode, peek) {
  const key = `v${LAYOUT_VERSION}:${mode}:${hash(JSON.stringify(input))}`, keep = mode !== "focus";   // focus: small, not kept
  const hit = keep && await cacheGet(key);
  if (hit) return { layout: hit, cached: true, ms: 0 };
  if (peek) return { layout: null };
  const t = performance.now();
  const out = await elkLayout(input, mode, elk);
  out.key = key;
  const ms = Math.round(performance.now() - t);
  if (keep) await cachePut(key, out);
  return { layout: out, cached: false, ms };
}

if (typeof importScripts === "function") {
  importScripts("elk.bundled.js");
  elk = new ELK();                 // before our handler: constructing ELK in a worker replaces self.onmessage
  self.onmessage = ev => {
    const m = ev.data;
    if (m.type !== "layout") return;
    // a cache look-up doesn't wait behind a layout that's running
    const run = () => layout(m.input, m.mode, m.peek);
    const job = m.peek ? run() : (queue = queue.then(run));
    job
      .then(r => self.postMessage({ id: m.id, ok: true, ...r }), e => self.postMessage({ id: m.id, ok: false, error: String((e && e.message) || e) }));
  };
}
if (typeof module === "object") module.exports = { elkLayout, hash, LAYOUT_VERSION };
