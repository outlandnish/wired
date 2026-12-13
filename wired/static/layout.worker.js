/* Canvas layout: {id, type: "layout", input: WiredSim.layoutInput(model)} -> {id, ok, layout, cached, ms}.
   Each home system is an ELK layered graph (pins as ports); systems are packed as boxes. Cached in IndexedDB by
   layout version + input hash. */

const LAYOUT_VERSION = 1;
const PIN_GAP = 13, HEAD = 26, CHAR = 6.2, KEEP = 4;
const OTHER = "(no system)";

const idb = () => new Promise((res, rej) => {
  const r = indexedDB.open("wired-layout", 1);
  r.onupgradeneeded = () => r.result.createObjectStore("layouts");
  r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error);
});
const req = r => new Promise((res, rej) => { r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error); });
const store = async mode => (await idb()).transaction("layouts", mode).objectStore("layouts");

async function cacheGet(key) {
  try { return await req((await store("readonly")).get(key)); } catch (e) { return undefined; }
}
async function cachePut(key, layout) {
  try {
    const st = await store("readwrite");
    const recent = [key, ...((await req(st.get("recent"))) || []).filter(k => k !== key)];
    recent.slice(KEEP).forEach(k => st.delete(k));
    st.put(recent.slice(0, KEEP), "recent");
    st.put(layout, key);
  } catch (e) { /* no cache: lay out again next time */ }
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

function elkGraph(input) {
  const partOf = {}, dirOf = {};
  for (const p of input.parts) for (const pin of p.pins) { partOf[pin.id] = p; dirOf[pin.id] = pin.dir; }
  const cluster = p => p.home || OTHER;
  // within a system, each net is a star from its most upstream end; edges point supply -> load -> ground
  const score = e => partOf[e].rank * 4 + (dirOf[e] === "out" ? -1 : dirOf[e] === "in" ? 1 : 0);
  const edges = new Map();
  for (const ends of input.nets) {
    for (const [c, es] of group(ends.filter(e => partOf[e]), e => cluster(partOf[e]))) {
      es.sort((x, y) => score(x) - score(y) || (x < y ? -1 : 1));
      for (const o of es.slice(1)) {
        if (partOf[o] === partOf[es[0]]) continue;
        const list = edges.get(c) || edges.set(c, []).get(c);
        list.push({ id: `e${list.length}`, sources: [es[0]], targets: [o] });
      }
    }
  }
  // sides set here: ELK 0.12's FREE port constraints crash on some graphs (the SRS cluster)
  const flow = {};
  for (const list of edges.values()) for (const e of list) {
    flow[e.sources[0]] = (flow[e.sources[0]] || 0) + 1;
    flow[e.targets[0]] = (flow[e.targets[0]] || 0) - 1;
  }
  const sides = p => {
    const side = {}, n = { WEST: 0, EAST: 0 };
    for (const x of p.pins) {
      const f = x.dir === "in" ? -1 : x.dir === "out" ? 1 : flow[x.id] || 0;
      if (f) n[side[x.id] = f > 0 ? "EAST" : "WEST"]++;
    }
    for (const x of p.pins) if (!side[x.id]) n[side[x.id] = n.WEST <= n.EAST ? "WEST" : "EAST"]++;
    return side;
  };
  const node = p => {
    const side = sides(p);
    const label = Math.max(0, ...p.pins.map(x => x.label.length));
    return {
      id: "P:" + p.id,
      width: Math.round(Math.max(96, Math.min(260, Math.max(p.name.length, p.id.length + 2) * CHAR + 16, label * CHAR * 2 + 40))),
      height: HEAD + 10,
      layoutOptions: {
        "elk.portConstraints": "FIXED_SIDE", "elk.nodeSize.constraints": "PORTS MINIMUM_SIZE",
        "elk.nodeSize.minimum": `(96, ${HEAD + 10})`, "elk.spacing.portPort": String(PIN_GAP),
        "elk.portAlignment.default": "BEGIN", "elk.padding": `[top=${HEAD},left=0,bottom=6,right=0]`,
      },
      ports: p.pins.map(x => ({ id: x.id, width: 4, height: 4, layoutOptions: { "elk.port.side": side[x.id] } })),
    };
  };
  return {
    id: "root",
    layoutOptions: {
      "elk.algorithm": "rectpacking", "elk.aspectRatio": "1.6", "elk.spacing.nodeNode": "120",
      "elk.padding": "[top=40,left=40,bottom=40,right=40]",
    },
    children: [...group(input.parts, cluster)].map(([c, ps]) => ({
      id: "C:" + c,
      layoutOptions: {
        "elk.algorithm": "layered", "elk.direction": "RIGHT", "elk.edgeRouting": "ORTHOGONAL",
        "elk.layered.spacing.nodeNodeBetweenLayers": "70", "elk.spacing.nodeNode": "24", "elk.spacing.edgeEdge": "6",
        "elk.layered.spacing.edgeNodeBetweenLayers": "14", "elk.padding": "[top=48,left=28,bottom=28,right=28]",
        "elk.separateConnectedComponents": "true", "elk.spacing.componentComponent": "40",
      },
      children: ps.map(node),
      edges: edges.get(c) || [],
    })),
  };
}

function flatten(g) {
  const out = { version: LAYOUT_VERSION, w: g.width, h: g.height, clusters: {}, parts: {}, ports: {}, routes: [] };
  const round = v => Math.round(v);
  for (const c of g.children) {
    const name = c.id.slice(2);
    out.clusters[name] = { x: c.x, y: c.y, w: c.width, h: c.height };
    for (const n of c.children) {
      const x = c.x + n.x, y = c.y + n.y;
      out.parts[n.id.slice(2)] = { x, y, w: n.width, h: n.height, cluster: name };
      for (const p of n.ports || []) {
        const px = p.x + p.width / 2, py = p.y + p.height / 2;
        out.ports[p.id] = { x: round(x + px), y: round(y + py), side: p.layoutOptions["elk.port.side"][0] };
      }
    }
    for (const e of c.edges || []) for (const s of e.sections || [])
      out.routes.push({ a: e.sources[0], b: e.targets[0], points: [s.startPoint, ...(s.bendPoints || []), s.endPoint].map(q => [round(c.x + q.x), round(c.y + q.y)]) });
  }
  return out;
}

async function layout(input) {
  const key = `v${LAYOUT_VERSION}:${hash(JSON.stringify(input))}`;
  const hit = await cacheGet(key);
  if (hit) return { layout: hit, cached: true, ms: 0 };
  const t = performance.now();
  const out = flatten(await new ELK().layout(elkGraph(input)));
  out.key = key;
  const ms = Math.round(performance.now() - t);
  await cachePut(key, out);
  return { layout: out, cached: false, ms };
}

if (typeof importScripts === "function") {
  importScripts("elk.bundled.js");
  self.onmessage = async ev => {
    const m = ev.data;
    try {
      if (m.type === "layout") self.postMessage({ id: m.id, ok: true, ...(await layout(m.input)) });
    } catch (e) {
      self.postMessage({ id: m.id, ok: false, error: String((e && e.message) || e) });
    }
  };
}
if (typeof module === "object") module.exports = { elkGraph, flatten, hash, LAYOUT_VERSION };
