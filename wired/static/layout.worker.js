/* Canvas layout: {id, type: "layout", input, mode} -> {id, ok, layout, ms}.
   mode "focus": a focused view's devices (pins as ports) and wires, routed (elk layered).
   mode "overview": system boxes and the links between them (elk force). */

const PIN_GAP = 13, HEAD = 32, CHAR = 6.2;
let elk = null, queue = Promise.resolve();

const group = (xs, key) => xs.reduce((m, x) => { const k = key(x); m.has(k) ? m.get(k).push(x) : m.set(k, [x]); return m; }, new Map());

/* each net as a star from its most upstream end (supply -> load -> ground; outputs before inputs). ELK routes the
   edges leaving one port as one hyperedge, so wires from one pin share a trunk. Where a net reaches several pins of
   one device (the ECM's +B and +B2), one wire runs to a junction beside it and branches there. */
function wiring(input) {
  const devOf = {}, dirOf = {};
  for (const d of input.devices) for (const pin of d.pins) { devOf[pin.id] = d; dirOf[pin.id] = pin.dir; }
  const score = e => devOf[e].rank * 4 + (dirOf[e] === "out" ? -1 : dirOf[e] === "in" ? 1 : 0);
  const edges = [], flow = {}, junctions = {};          // junction id -> pins
  const add = (a, b, ni) => {                           // the id carries the net: n<net>.<edge>
    edges.push({ id: `n${ni}.${edges.length}`, sources: [a], targets: [b] });
    flow[a] = (flow[a] || 0) + 1; flow[b] = (flow[b] || 0) - 1;
  };
  input.nets.forEach((ends, ni) => {
    const es = ends.filter(e => devOf[e]).sort((x, y) => score(x) - score(y) || (x < y ? -1 : 1)), hub = es[0];
    for (const [dev, pins] of group(es.slice(1).filter(o => devOf[o] !== devOf[hub]), o => devOf[o].id)) {
      if (pins.length === 1) { add(hub, pins[0], ni); continue; }
      const j = `J:${ni}:${dev}`;
      junctions[j] = pins;
      add(hub, j, ni);
      pins.forEach(p => add(j, p, ni));
    }
  });
  return { edges, flow, junctions };
}

/* ports placed here (ELK 0.12's FREE port constraints crash on the SRS cluster): inputs left, outputs right, in pin
   order below the name. A large device keeps a quarter of its pins on each of those sides; the rest go on its top
   and bottom, labels turned in a band of BAND px, so it's closer to square than a tall column. */
const BIG = 12, BAND = 56, MORE = 14;           // MORE: room for "+N more pins"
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
  "elk.layered.spacing.edgeNodeBetweenLayers": "14", "elk.aspectRatio": "1.6", "elk.separateConnectedComponents": "true",
  // Brandes-Koepf spreads wide fan-outs (one J/B, sixty fuses) into a column 2x taller than wide
  "elk.layered.nodePlacement.strategy": "NETWORK_SIMPLEX", "elk.layered.thoroughness": "1",
  "elk.padding": "[top=40,left=40,bottom=40,right=40]",
};

async function elkLayout(input, mode, elk) {
  if (mode === "overview") {
    const g = await elk.layout({ id: "root", layoutOptions: { "elk.algorithm": "force", "elk.spacing.nodeNode": "60", "elk.force.iterations": "300",
      "elk.padding": "[top=40,left=40,bottom=40,right=40]" },
      children: input.boxes.map(b => ({ id: b.id, width: b.w, height: b.h })),
      edges: input.links.map((l, i) => ({ id: "l" + i, sources: [l.a], targets: [l.b] })) });
    return compact(g.children);
  }
  const w = wiring(input);
  const g = await elk.layout({ id: "root", layoutOptions: LAYERED,
    children: [...input.devices.map(d => deviceNode(d, w.flow)), ...Object.keys(w.junctions).map(id => ({ id, width: 2, height: 2 }))],
    edges: w.edges });
  return flatten(g, w.junctions);
}

/* force layout leaves ~95% of its area empty: pull the boxes in to SHRINK of their spread, then push overlapping
   pairs apart along whichever axis needs the smaller move, until none overlap */
const SHRINK = 0.35, BOX_GAP = 30, PAD = 40;
function compact(nodes) {
  const c = nodes.map(n => ({ id: n.id, cx: (n.x + n.width / 2) * SHRINK, cy: (n.y + n.height / 2) * SHRINK, w: n.width, h: n.height }));
  for (let it = 0, moved = true; moved && it < 1000; it++) {
    moved = false;
    for (let i = 0; i < c.length; i++) for (let j = i + 1; j < c.length; j++) {
      const a = c[i], b = c[j], ox = (a.w + b.w) / 2 + BOX_GAP - Math.abs(a.cx - b.cx), oy = (a.h + b.h) / 2 + BOX_GAP - Math.abs(a.cy - b.cy);
      if (ox <= 0 || oy <= 0) continue;
      moved = true;
      if (ox < oy) { const d = (a.cx < b.cx ? -1 : 1) * (ox / 2 + .5); a.cx += d; b.cx -= d; }
      else { const d = (a.cy < b.cy ? -1 : 1) * (oy / 2 + .5); a.cy += d; b.cy -= d; }
    }
  }
  const x0 = Math.min(...c.map(n => n.cx - n.w / 2)) - PAD, y0 = Math.min(...c.map(n => n.cy - n.h / 2)) - PAD;
  const boxes = Object.fromEntries(c.map(n => [n.id, { x: n.cx - n.w / 2 - x0, y: n.cy - n.h / 2 - y0, w: n.w, h: n.h }]));
  const bs = Object.values(boxes);
  return { mode: "overview", w: Math.max(...bs.map(b => b.x + b.w)) + PAD, h: Math.max(...bs.map(b => b.y + b.h)) + PAD, boxes };
}

/* absolute coordinates: devices, ports, junctions and routed wires */
function flatten(g, junctions) {
  const out = { mode: "focus", band: BAND, w: g.width, h: g.height, devices: {}, ports: {}, routes: [], junctions: {} };
  const round = v => Math.round(v);
  for (const n of g.children) {
    if (junctions[n.id]) { out.junctions[n.id] = { x: round(n.x + n.width / 2), y: round(n.y + n.height / 2), pins: junctions[n.id] }; continue; }
    out.devices[n.id.slice(2)] = { x: n.x, y: n.y, w: n.width, h: n.height };
    for (const p of n.ports || [])
      out.ports[p.id] = { x: round(n.x + p.x + p.width / 2), y: round(n.y + p.y + p.height / 2), side: p.layoutOptions["elk.port.side"][0] };
  }
  for (const e of g.edges || []) for (const s of e.sections || [])
    out.routes.push({ a: e.sources[0], b: e.targets[0], net: +e.id.slice(1, e.id.indexOf(".")),
      points: [s.startPoint, ...(s.bendPoints || []), s.endPoint].map(q => [round(q.x), round(q.y)]) });
  return out;
}

async function layout(input, mode) {
  const t = performance.now();
  const out = await elkLayout(input, mode, elk);
  return { layout: out, ms: Math.round(performance.now() - t) };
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
if (typeof module === "object") module.exports = { elkLayout };
