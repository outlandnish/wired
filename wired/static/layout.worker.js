/* Canvas layout: {id, type: "layout", input: WiredSim.layoutInput(model), mode} -> {id, ok, layout, cached, ms}.
   mode "map": the whole car as one ELK layered graph. mode "regions": each page title's devices as a layered graph,
   packed around a band of devices shared by many titles. Devices are nodes, pins are ports. Cached in IndexedDB by
   layout version, mode and input hash. */

const LAYOUT_VERSION = 6;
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

// regions: a device drawn under this many page titles goes in the shared band
const HUB_TITLES = 3, SHARED = "Shared", GAP = 120;
const clusterOf = (d, mode) => mode === "map" ? "" : d.titles.length >= HUB_TITLES ? SHARED : d.titles[0] || OTHER;

/* each net as a star from its most upstream end (supply -> load -> ground; outputs before inputs), one star per
   cluster; stars in different clusters joined hub to hub (`cross`, drawn by the viewer, not routed) */
function wiring(input, mode) {
  const devOf = {}, dirOf = {};
  for (const d of input.devices) for (const pin of d.pins) { devOf[pin.id] = d; dirOf[pin.id] = pin.dir; }
  const score = e => devOf[e].rank * 4 + (dirOf[e] === "out" ? -1 : dirOf[e] === "in" ? 1 : 0);
  const inner = new Map(), cross = [];
  for (const ends of input.nets) {
    const hubs = [];
    for (const [c, es] of group(ends.filter(e => devOf[e]), e => clusterOf(devOf[e], mode))) {
      es.sort((x, y) => score(x) - score(y) || (x < y ? -1 : 1));
      hubs.push(es[0]);
      for (const o of es.slice(1)) {
        if (devOf[o] === devOf[es[0]]) continue;
        const list = inner.get(c) || inner.set(c, []).get(c);
        list.push({ id: `e${list.length}`, sources: [es[0]], targets: [o] });
      }
    }
    hubs.sort((x, y) => score(x) - score(y));
    for (const h of hubs.slice(1)) cross.push({ a: hubs[0], b: h });
  }
  const flow = {};
  const bump = (a, b) => { flow[a] = (flow[a] || 0) + 1; flow[b] = (flow[b] || 0) - 1; };
  for (const list of inner.values()) for (const e of list) bump(e.sources[0], e.targets[0]);
  for (const e of cross) bump(e.a, e.b);
  return { inner, cross, flow };
}

// ports placed here, in pin order below the name: ELK 0.12's FREE port constraints crash on the SRS cluster
function deviceNode(d, flow, facing) {
  const side = {}, n = { WEST: 0, EAST: 0 };
  for (const x of d.pins) {
    const f = facing[x.id] || (x.dir === "in" ? -1 : x.dir === "out" ? 1 : flow[x.id] || 0);
    if (f) n[side[x.id] = f > 0 ? "EAST" : "WEST"]++;
  }
  for (const x of d.pins) if (!side[x.id]) n[side[x.id] = n.WEST <= n.EAST ? "WEST" : "EAST"]++;
  const row = { WEST: 0, EAST: 0 };
  const label = Math.max(0, ...d.pins.map(x => x.label.length));
  const width = Math.round(Math.max(110, Math.min(300, d.name.length * CHAR + 16, label * CHAR * 2 + 40)));
  const ports = d.pins.map(x => {
    const s = side[x.id], i = row[s]++;
    return { id: x.id, width: 4, height: 4, x: s === "WEST" ? -2 : width - 2, y: HEAD + i * PIN_GAP - 2, layoutOptions: { "elk.port.side": s } };
  });
  return { id: "D:" + d.id, width, height: HEAD + Math.max(row.WEST, row.EAST, 1) * PIN_GAP, layoutOptions: { "elk.portConstraints": "FIXED_POS" }, ports };
}

function clusterGraph(name, devices, edges, flow, facing) {
  return {
    id: "C:" + name,
    layoutOptions: {
      "elk.algorithm": "layered", "elk.direction": "RIGHT", "elk.edgeRouting": "ORTHOGONAL",
      "elk.layered.spacing.nodeNodeBetweenLayers": "70", "elk.spacing.nodeNode": "24", "elk.spacing.edgeEdge": "6",
      "elk.layered.spacing.edgeNodeBetweenLayers": "14", "elk.padding": "[top=48,left=28,bottom=28,right=28]",
      "elk.separateConnectedComponents": "true", "elk.spacing.componentComponent": "40", "elk.aspectRatio": "1.6",
      // Brandes-Koepf spreads wide fan-outs (one J/B, sixty fuses) into a column 2x taller than wide
      "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX", "elk.layered.thoroughness": "1",
    },
    children: devices.map(d => deviceNode(d, flow, facing)),
    edges: edges.map(e => ({ id: e.id, sources: e.sources, targets: e.targets })),     // ELK writes into them
  };
}

/* regions around the shared band: shelves above and below it, each region on the shorter side */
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

async function elkLayout(input, mode, elk) {
  const { inner, cross, flow } = wiring(input, mode);
  const clusters = [...group(input.devices, d => clusterOf(d, mode))];
  const run = async facing => {
    const boxes = await Promise.all(clusters.map(([c, ds]) => elk.layout(clusterGraph(c, ds, inner.get(c) || [], flow, facing))));
    return { boxes, size: pack(boxes) };
  };
  let r = await run({});
  // pins wired only to other clusters: once placed, turn each toward what it connects to and lay out again
  if (cross.length) r = await run(facingSides(r.boxes, input, inner, cross));
  return flatten(r.boxes, r.size, cross, mode);
}

function facingSides(boxes, input, inner, cross) {
  const cx = {}, devOf = {};
  for (const c of boxes) for (const n of c.children) cx[n.id.slice(2)] = c.x + n.x + n.width / 2;
  for (const d of input.devices) for (const x of d.pins) devOf[x.id] = d.id;
  const routed = new Set([...inner.values()].flat().flatMap(e => [e.sources[0], e.targets[0]]));
  const vote = {};
  for (const { a, b } of cross) {
    vote[a] = (vote[a] || 0) + Math.sign(cx[devOf[b]] - cx[devOf[a]]);
    vote[b] = (vote[b] || 0) + Math.sign(cx[devOf[a]] - cx[devOf[b]]);
  }
  const facing = {};
  for (const [p, v] of Object.entries(vote)) if (v && !routed.has(p)) facing[p] = v;
  return facing;
}

function flatten(boxes, size, cross, mode) {
  const out = { version: LAYOUT_VERSION, mode, w: size.width, h: size.height, clusters: {}, devices: {}, ports: {}, routes: [], cross };
  const round = v => Math.round(v);
  for (const c of boxes) {
    const name = c.id.slice(2);
    if (name) out.clusters[name] = { x: c.x, y: c.y, w: c.width, h: c.height };
    for (const n of c.children) {
      const x = c.x + n.x, y = c.y + n.y;
      out.devices[n.id.slice(2)] = { x, y, w: n.width, h: n.height, cluster: name };
      for (const p of n.ports || [])
        out.ports[p.id] = { x: round(x + p.x + p.width / 2), y: round(y + p.y + p.height / 2), side: p.layoutOptions["elk.port.side"][0] };
    }
    for (const e of c.edges || []) for (const s of e.sections || [])
      out.routes.push({ a: e.sources[0], b: e.targets[0], points: [s.startPoint, ...(s.bendPoints || []), s.endPoint].map(q => [round(c.x + q.x), round(c.y + q.y)]) });
  }
  return out;
}

async function layout(input, mode) {
  const key = `v${LAYOUT_VERSION}:${mode}:${hash(JSON.stringify(input))}`;
  const hit = await cacheGet(key);
  if (hit) return { layout: hit, cached: true, ms: 0 };
  const t = performance.now();
  const out = await elkLayout(input, mode, elk);
  out.key = key;
  const ms = Math.round(performance.now() - t);
  await cachePut(key, out);
  return { layout: out, cached: false, ms };
}

if (typeof importScripts === "function") {
  importScripts("elk.bundled.js");
  elk = new ELK();                 // before our handler: constructing ELK in a worker replaces self.onmessage
  self.onmessage = ev => {
    const m = ev.data;
    if (m.type !== "layout") return;
    queue = queue.then(() => layout(m.input, m.mode))
      .then(r => self.postMessage({ id: m.id, ok: true, ...r }), e => self.postMessage({ id: m.id, ok: false, error: String((e && e.message) || e) }));
  };
}
if (typeof module === "object") module.exports = { elkLayout, hash, LAYOUT_VERSION };
