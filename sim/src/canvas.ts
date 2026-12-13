/* What the canvas view draws: systems, devices (J/B, joint and junction pins are pass-throughs, listed in `via`)
   and pin-to-pin links. Independent of options and power state; variant wires carry `cond`. */

import { Graph } from "./sim";
import { Dict, PASS, num, uniq, splitSystems } from "./util";

const NOT_PARTS = new Set([...PASS, "meta"]);

export interface CanvasSystem { name: string; pages: number[]; devices: string[] }
export interface CanvasPin { id: string; pin: string; connector: string; name?: string; dir?: "in" | "out"; systems: string[] }
export interface CanvasDevice {
  id: string; name: string; type: string; connectors: string[]; pins: CanvasPin[]; systems: string[];
  titles: string[];                  // page titles it's drawn under ("ABS / TRAC / VSC"), most pages first
}
export interface CanvasNet { ends: string[]; via: string[]; edges: number[]; colours: string[]; pages: number[]; offpage?: string[] }
export interface CanvasLink {
  a: string; b: string; nets: number[];
  colours: string[]; pages: number[]; via: string[]; edges: number[];
  cond?: [string, boolean][];        // options every drawing of this link needs
  internal?: boolean;                // both ends on one device
}
export interface CanvasModel { systems: CanvasSystem[]; devices: CanvasDevice[]; links: CanvasLink[]; nets: CanvasNet[] }

const push = <T>(d: Dict<T[]>, k: string, v: T) => { (d[k] = d[k] || []).push(v); };
const IO: Dict<"in" | "out"> = { input: "in", output: "out" };
const squash = (s: string) => s.replace(/\s+/g, " ").trim();

export function canvasModel(G: Graph & Dict<any>): CanvasModel {
  const N = G.nodes, E = G.edges, C = G.components;

  const pageSys: Dict<string[]> = {}, sysPages: Dict<number[]> = {};
  for (const [p, pg] of Object.entries(G.pages || {}) as [string, any][]) {
    pageSys[p] = splitSystems(pg && pg.system);
    for (const s of pageSys[p]) push(sysPages, s, +p);
  }
  const sysOf = (pages: number[]) => uniq(pages.flatMap(p => pageSys[p] || [])).sort();

  // one device per name: a part's connectors (the ECM's A33-A36), and blocks drawn inside it ("Diode in X")
  const comps = (Object.values(C) as any[]).filter(c => !NOT_PARTS.has(c.type)).sort((a, b) => num(a.id, b.id));
  const names = new Set(comps.map(c => squash(c.name || c.id)));
  const deviceOf = (c: any) => {
    const n = squash(c.name || c.id), m = / in (.+)$/.exec(n);
    return m && names.has(m[1]) ? m[1] : n;
  };
  const byDevice: Dict<any[]> = {};
  for (const c of comps) push(byDevice, deviceOf(c), c);

  const devices: CanvasDevice[] = Object.entries(byDevice).map(([name, cs]) => {
    const pins: CanvasPin[] = [];
    for (const c of cs) {
      let ids: string[] = (c.pins || []).filter((p: string) => N[p]);
      if (!ids.length && (N[c.id] || {}).kind === "ground") ids = [c.id];
      for (const p of ids) {
        const n = N[p], r: CanvasPin = { id: p, pin: n.pin || "", connector: c.id, systems: sysOf(uniq((n.at || []).map((a: any) => a[0]))) };
        const label = n.func || (n.sm && n.sm.symbol), dir = IO[((n.sm && n.sm.io) || "").toLowerCase()];
        if (label) r.name = label;
        if (dir) r.dir = dir;
        pins.push(r);
      }
    }
    const pages: number[] = uniq(cs.flatMap(c => c.pages || []));
    const count: Dict<number> = {};
    for (const p of pages) if ((pageSys[p] || []).length) { const t = pageSys[p].join(" / "); count[t] = (count[t] || 0) + 1; }
    const titles = Object.keys(count).sort((a, b) => count[b] - count[a] || a.length - b.length || a.localeCompare(b));
    const types = uniq(cs.map(c => c.type));
    return { id: name, name, type: types.length === 1 ? types[0] : "part", connectors: cs.map(c => c.id), pins, systems: sysOf(pages), titles };
  }).sort((a, b) => num(a.id, b.id));
  const devOfPin: Dict<string> = {};
  for (const d of devices) for (const p of d.pins) devOfPin[p.id] = d.id;
  const systems = Object.keys(sysPages).sort().map(name => ({
    name, pages: sysPages[name].sort((a, b) => a - b), devices: devices.filter(d => d.systems.includes(name)).map(d => d.id),
  }));

  // nets: wires joined through every node that isn't an end (pin of a part, ground) or a dead end (unlinked ref)
  const isEnd = (id: string) => { const n = N[id] || {}; return n.kind === "ground" || (n.kind === "pin" && !PASS.has(n.ctype)); };
  const isDead = (id: string) => { const n = N[id] || {}; return n.kind === "ref" && !n.link; };
  const parent = E.map((_, i) => i);
  const find = (x: number): number => { while (parent[x] !== x) x = parent[x] = parent[parent[x]]; return x; };
  const through: Dict<number[]> = {};
  E.forEach((e, i) => { for (const v of [e.a, e.b]) if (!isEnd(v) && !isDead(v)) push(through, v, i); });
  for (const es of Object.values(through)) for (const i of es.slice(1)) parent[find(i)] = find(es[0]);
  const groups: Dict<number[]> = {};
  E.forEach((_, i) => push(groups, String(find(i)), i));

  const colours = (es: number[]) => uniq(es.map(i => E[i].color).filter(Boolean)).sort();
  const pages = (es: number[]) => uniq(es.map(i => E[i].page)).sort((a, b) => a - b);
  const passPins = (es: number[]) => uniq(es.flatMap(i => [E[i].a, E[i].b]).filter(v => (N[v] || {}).kind === "pin" && PASS.has(N[v].ctype))).sort(num);

  const nets: CanvasNet[] = [];
  const byPair = new Map<string, { a: string; b: string; nets: number[]; drawings: number[][] }>();
  for (const es of Object.values(groups)) {
    const ni = nets.length, vs = uniq(es.flatMap(i => [E[i].a, E[i].b]));
    const ends = vs.filter(isEnd).sort(num), dead = vs.filter(isDead);
    const net: CanvasNet = { ends, via: passPins(es), edges: es, colours: colours(es), pages: pages(es) };
    if (dead.length) net.offpage = uniq(dead.flatMap(d => N[d].dest || [N[d].label || d])).sort();
    nets.push(net);
    for (let k = 0; k < ends.length; k++) for (const b of ends.slice(k + 1)) {
      const a = ends[k], route = wiresBetween(E, es, a, b, new Set(ends));
      if (!route.length) continue;
      const key = a + "\u0000" + b, l = byPair.get(key);
      if (l) { l.nets.push(ni); l.drawings.push(route); } else byPair.set(key, { a, b, nets: [ni], drawings: [route] });
    }
  }

  const links: CanvasLink[] = [];
  for (const { a, b, nets: ns, drawings } of byPair.values()) {
    const es = uniq(drawings.flat()).sort((x, y) => x - y);
    const link: CanvasLink = { a, b, nets: ns, colours: colours(es), pages: pages(es), via: passPins(es), edges: es };
    const per = drawings.map(d => new Set(d.flatMap(i => (E[i].cond || []).map((c: any) => JSON.stringify(c)))));
    const cond = [...per[0]].filter(c => per.every(p => p.has(c))).sort().map(c => JSON.parse(c));
    if (cond.length) link.cond = cond;
    if (devOfPin[a] === devOfPin[b]) link.internal = true;
    links.push(link);
  }
  return { systems, devices, links, nets };
}

/* the wires of one net that can carry a to b: drop the other ends, prune loose stubs (to arrows, shields, nothing),
   keep what still joins a to b. Keeps parallel routes where a wire is drawn on several pages. */
function wiresBetween(E: any[], es: number[], a: string, b: string, ends: Set<string>): number[] {
  const keep = new Set(es.filter(i => [E[i].a, E[i].b].every(v => v === a || v === b || !ends.has(v))));
  const at: Dict<number[]> = {};
  keep.forEach(i => { push(at, E[i].a, i); if (E[i].b !== E[i].a) push(at, E[i].b, i); });
  const live = (v: string) => (at[v] || []).filter(i => keep.has(i));
  const q = Object.keys(at).filter(v => v !== a && v !== b && live(v).length < 2);
  while (q.length) {
    const v = q.pop() as string;
    for (const i of live(v)) {
      keep.delete(i);
      const o = E[i].a === v ? E[i].b : E[i].a;
      if (o !== a && o !== b && live(o).length < 2) q.push(o);
    }
  }
  const seen = new Set([a]), stack = [a];
  while (stack.length) for (const i of live(stack.pop() as string)) for (const v of [E[i].a, E[i].b]) if (!seen.has(v)) { seen.add(v); stack.push(v); }
  return seen.has(b) ? [...keep].filter(i => seen.has(E[i].a)).sort((x, y) => x - y) : [];
}

export interface LayoutInput {
  devices: { id: string; name: string; titles: string[]; rank: number; pins: { id: string; label: string; dir?: "in" | "out" }[] }[];
  nets: string[][];
}
const RANK: Dict<number> = { fuse: 0, relay: 1, ground: 3 };       // supply on the left, ground on the right

/* what the layout worker needs: positions depend on nothing else, so this is also its cache key */
export function layoutInput(m: CanvasModel): LayoutInput {
  return {
    devices: m.devices.map(d => ({
      id: d.id, name: d.name, titles: d.titles, rank: RANK[d.type] ?? 2,
      pins: d.pins.map(x => ({ id: x.id, label: pinLabel(x, d.connectors.length > 1), ...(x.dir ? { dir: x.dir } : {}) })),
    })),
    nets: m.nets.filter(n => n.ends.length > 1).map(n => n.ends),
  };
}

/* "1 +B2", or "A33-1 +B2" on a device with several connectors; unnumbered pins ("*p327T6") by name only */
export function pinLabel(x: CanvasPin, withConnector: boolean): string {
  const num = x.pin.startsWith("*") ? "" : withConnector ? `${x.connector}-${x.pin}` : x.pin;
  return [num, x.name].filter(Boolean).join(" ");
}

export function canvasModelJSON(G: Graph): string {
  return JSON.stringify(canvasModel(G));
}
