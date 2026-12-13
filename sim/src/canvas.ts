/* What the canvas view draws: systems, devices (J/B, joint and junction pins are pass-throughs, listed in `via`)
   and pin-to-pin links. Independent of options and power state; variant wires carry `cond`. */

import { Graph } from "./sim";
import { Dict, PASS, num, uniq, splitSystems } from "./util";

const NOT_PARTS = new Set([...PASS, "meta"]);

export interface CanvasSystem { name: string; pages: number[]; devices: string[] }
export interface CanvasPin {
  id: string; pin: string; connector: string; name?: string; dir?: "in" | "out"; systems: string[];
  role?: string;                     // a relay's or switch's lead: coil, COM, NO, NC
}
export interface CanvasBlock {       // drawn inside a device: modelled, not drawn as pins
  block: string; drawings: string[];                       // "Diode"; its component ids, one per page drawn
  terminals: { pin: string; reaches: string[]; joins: string[] }[];   // device pins / other blocks' terminals on its node
}
export interface CanvasDevice {
  id: string; name: string; type: string;
  connectors: string[]; pins: CanvasPin[];                 // external only: what you can probe
  inside: CanvasBlock[];
  systems: string[];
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

  // one device per name: a part's connectors (the ECM's A33-A36), and blocks drawn inside it ("Diode in X", modelled
  // in `inside`, not drawn)
  const comps = (Object.values(C) as any[]).filter(c => !NOT_PARTS.has(c.type)).sort((a, b) => num(a.id, b.id));
  const names = new Set(comps.map(c => squash(c.name || c.id)));
  const blockIn: Dict<Set<string>> = {};                     // "LED Driver" -> devices it's drawn inside
  for (const c of comps) {
    const m = / in (.+)$/.exec(squash(c.name || c.id));
    if (m && names.has(m[1])) (blockIn[squash(c.name || c.id).slice(0, -m[0].length)] ||= new Set()).add(m[1]);
  }
  const deviceOf = (c: any) => {
    const n = squash(c.name || c.id), m = / in (.+)$/.exec(n);
    if (m && names.has(m[1])) return m[1];
    // a page that names a block without its device ("LED Driver" on the meter's page 328): unnumbered pins only
    const hosts = blockIn[n];
    return hosts && hosts.size === 1 && (c.pins || []).length && c.pins.every((p: string) => (N[p] || {}).pin?.startsWith("*")) ? [...hosts][0] : n;
  };
  const byDevice: Dict<any[]> = {};
  for (const c of comps) push(byDevice, deviceOf(c), c);

  const sources = new Set(G.sources || []), adj: Dict<string[]> = {};
  for (const e of E) { push(adj, e.a, e.b); push(adj, e.b, e.a); }
  const pinOf = (p: string, c: any): CanvasPin => {
    const n = N[p], r: CanvasPin = { id: p, pin: n.pin || "", connector: c.id, systems: sysOf(uniq((n.at || []).map((a: any) => a[0]))) };
    const label = n.func || (n.sm && n.sm.symbol), dir = IO[((n.sm && n.sm.io) || "").toLowerCase()], role = roleOf(c.behavior, r.pin);
    if (label) r.name = label;
    if (role) r.role = role;
    else if (r.pin.startsWith("*") && sources.has(p)) r.role = "+";
    else if (r.pin.startsWith("*") && (adj[p] || []).length && adj[p].every(o => (N[o] || {}).kind === "ground")) r.role = "−";
    if (n.kind === "ground") r.name = "ground";
    if (dir) r.dir = dir;
    return r;
  };
  const blockPins: BlockPin[] = [];
  const devices: CanvasDevice[] = Object.entries(byDevice).map(([name, cs]) => {
    const pins: CanvasPin[] = [], connectors: string[] = [];
    for (const c of cs) {
      let ids: string[] = (c.pins || []).filter((p: string) => N[p]);
      if (!ids.length && (N[c.id] || {}).kind === "ground") ids = [c.id];
      if (squash(c.name || c.id) !== name) { ids.forEach(p => blockPins.push({ id: p, device: name, connector: c.id, pin: N[p].pin || "" })); continue; }
      connectors.push(c.id);
      ids.forEach(p => pins.push(pinOf(p, c)));
    }
    const pages: number[] = uniq(cs.flatMap(c => c.pages || []));
    const count: Dict<number> = {};
    for (const p of pages) if ((pageSys[p] || []).length) { const t = pageSys[p].join(" / "); count[t] = (count[t] || 0) + 1; }
    const titles = Object.keys(count).sort((a, b) => count[b] - count[a] || a.length - b.length || a.localeCompare(b));
    const types = uniq(cs.filter(c => connectors.includes(c.id)).map(c => c.type));
    return { id: name, name, type: types.length === 1 ? types[0] : "part", connectors, pins, inside: [], systems: sysOf(pages), titles };
  }).sort((a, b) => num(a.id, b.id));
  const inBlock = new Set(blockPins.map(b => b.id));
  const systems = Object.keys(sysPages).sort().map(name => ({
    name, pages: sysPages[name].sort((a, b) => a - b), devices: devices.filter(d => d.systems.includes(name)).map(d => d.id),
  }));

  // nets: wires joined through every node that isn't an end (pin of a part, ground) or a dead end (unlinked ref)
  // block terminals are nodes inside a device: wires pass through them to the device's pins
  const isEnd = (id: string) => { const n = N[id] || {}; return !inBlock.has(id) && (n.kind === "ground" || (n.kind === "pin" && !PASS.has(n.ctype))); };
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
  for (const es of Object.values(groups)) {
    const vs = uniq(es.flatMap(i => [E[i].a, E[i].b]));
    const net: CanvasNet = { ends: vs.filter(isEnd).sort(num), via: passPins(es), edges: es, colours: colours(es), pages: pages(es) };
    const dead = vs.filter(isDead);
    if (dead.length) net.offpage = uniq(dead.flatMap(d => N[d].dest || [N[d].label || d])).sort();
    nets.push(net);
  }

  // a block terminal's node: the other block terminals and the device pins on its net
  const onNet: Dict<string[]> = {};
  nets.forEach(n => {
    const blocks = uniq(n.edges.flatMap(i => [E[i].a, E[i].b])).filter(v => inBlock.has(v));
    for (const p of blocks) onNet[p] = [...n.ends, ...blocks.filter(q => q !== p)];
  });
  const alias = copiesOf(G, blockPins, onNet);
  const byDev: Dict<CanvasDevice> = {};
  for (const d of devices) byDev[d.id] = d;
  const kept: Dict<BlockPin[]> = {};                    // kept component -> its kept terminals
  for (const b of blockPins) if (!alias[b.id]) push(kept, b.connector, b);
  const copies: Dict<string[]> = {};
  for (const b of blockPins) push(copies, alias[b.id] || b.id, b.id);
  for (const [cid, ts] of Object.entries(kept).sort(([a], [b]) => num(a, b))) {
    const drawings = uniq(ts.flatMap(t => copies[t.id].map(p => N[p].connector))).sort(num);
    byDev[ts[0].device].inside.push({
      block: squash(C[cid].name || cid).replace(/ in .+$/, ""), drawings,
      terminals: ts.map(t => {
        const near = uniq(copies[t.id].flatMap(p => onNet[p] || []));
        return { pin: t.pin.startsWith("*") ? "" : t.pin, reaches: near.filter(q => !inBlock.has(q)).sort(num),
                 joins: uniq(near.filter(q => inBlock.has(q)).map(q => alias[q] || q)).filter(q => q !== t.id).sort(num) };
      }),
    });
  }
  // a lead the manual doesn't number, drawn again on another page (the battery's negative on pages 52, 61, 86, 90)
  const lead: Dict<string> = {};
  const endsOf: Dict<Set<string>> = {};
  for (const n of nets) for (const e of n.ends) n.ends.forEach(o => { if (o !== e) (endsOf[e] ||= new Set()).add(o); });
  const pagesOf = (p: string) => new Set((N[p].at || []).map((a: any) => a[0]));
  for (const d of devices) {
    const un = d.pins.filter(x => x.pin.startsWith("*"));
    for (let i = 0; i < un.length; i++) for (const y of un.slice(i + 1)) {
      const x = un[i], a = lead[x.id] || x.id, pa = pagesOf(a);
      if (lead[y.id] || x.connector !== y.connector || [...pagesOf(y.id)].some(g => pa.has(g))) continue;
      if (![...(endsOf[y.id] || [])].some(o => o !== a && (endsOf[a] || new Set()).has(o))) continue;
      lead[y.id] = a;
      const keptPin = d.pins.find(z => z.id === a) as CanvasPin;
      keptPin.systems = uniq([...keptPin.systems, ...y.systems]).sort();
    }
    d.pins = d.pins.filter(x => !lead[x.id]);
  }
  const keep = (p: string) => lead[p] || p;
  for (const n of nets) n.ends = uniq(n.ends.map(keep)).sort(num);
  const devOfPin: Dict<string> = {};
  for (const d of devices) for (const p of d.pins) devOfPin[p.id] = d.id;

  const byPair = new Map<string, { a: string; b: string; nets: number[]; drawings: number[][] }>();
  nets.forEach((net, ni) => {
    const ends = uniq(net.edges.flatMap(i => [E[i].a, E[i].b])).filter(isEnd).sort(num), endSet = new Set(ends);
    for (let k = 0; k < ends.length; k++) for (const o of ends.slice(k + 1)) {
      const [a, b] = [keep(ends[k]), keep(o)].sort(num);
      if (a === b) continue;
      const route = wiresBetween(E, net.edges, ends[k], o, endSet);
      if (!route.length) continue;
      const key = a + "\u0000" + b, l = byPair.get(key);
      if (l) { l.nets.push(ni); l.drawings.push(route); } else byPair.set(key, { a, b, nets: [ni], drawings: [route] });
    }
  });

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


interface BlockPin { id: string; device: string; connector: string; pin: string }

/* Blocks drawn inside a device (an LED, a resistor, "Buzzer in Combination Meter Assembly") get a new id, or new
   unnumbered pins (*p84T1), on every page that draws them. Two drawings of a terminal are one when they share a
   neighbour (they're on the same electrical node): unnumbered terminals one by one, numbered blocks (a diode's
   A and K) whole. A merged terminal never holds two of one drawing. `next`: terminal -> what's on its node.
   Returns copy terminal -> kept terminal. */
function copiesOf(G: Graph & Dict<any>, terminals: BlockPin[], next: Dict<string[]>): Dict<string> {
  const C = G.components, isBlock = new Set(terminals.map(t => t.id));

  const page: Dict<number> = {}, drawing: Dict<string> = {}, role: Dict<string> = {};
  const byComp: Dict<string[]> = {}, byName: Dict<Dict<string[]>> = {};        // device+name -> drawing -> pins
  const channels: Dict<string[]> = {};
  for (const x of terminals) {
    const c = C[x.connector], name = x.device + "\u0000" + (c.name || c.id);
    const m = /-\*p(\d+)(\.\d+)?([A-Z])\d+$/.exec(x.id);             // *p179.1T1: page 179, channel 1, top
    page[x.id] = m ? +m[1] : (c.pages || [0])[0];
    drawing[x.id] = (c.name || c.id) + "@" + page[x.id];          // two blocks of one name on one page: two parts
    if (x.pin.startsWith("*")) {
      push(byComp, x.connector, x.id);
      if (m) { role[x.id] = m[3]; push(channels, name + "\u0000" + x.connector + "@" + m[1] + (m[2] || ""), x.id); }
    } else {
      role[x.id] = x.pin;
      (byName[name] = byName[name] || {}); push(byName[name], x.connector + "@" + page[x.id], x.id);
    }
  }
  // a two-terminal channel of a block (one I/F line: top to the CPU, bottom to a meter pin) matches as a whole
  for (const [k, pins] of Object.entries(channels)) {
    if (pins.length !== 2 || role[pins[0]] === role[pins[1]]) continue;
    const [name, key] = [k.slice(0, k.lastIndexOf("\u0000")), k.slice(k.lastIndexOf("\u0000") + 1)];
    (byName[name] = byName[name] || {}); byName[name][key] = pins;
  }

  const parent: Dict<string> = {}, holds: Dict<Set<string>> = {};
  const find = (p: string): string => { while (parent[p] && parent[p] !== p) p = parent[p]; return p; };
  const classOf = (p: string) => { const r = find(p); return holds[r] || (holds[r] = new Set([drawing[p]])); };
  const shareNeighbour = (p: string, q: string) => {
    const a = new Set((next[p] || []).map(find));
    return (next[q] || []).some(o => a.has(find(o)));
  };
  // both wired to device pins, but not the same ones: different parts
  const outside = (p: string) => new Set((next[p] || []).filter(o => !isBlock.has(o)));
  const clash = (p: string, q: string) => { const a = outside(p), b = outside(q); return a.size > 0 && b.size > 0 && ![...a].some(o => b.has(o)); };
  const canJoin = (p: string, q: string) => {
    const a = classOf(p), b = classOf(q);
    return find(p) !== find(q) && ![...a].some(x => b.has(x));
  };
  const join = (p: string, q: string) => {
    const a = find(p), b = find(q), sa = classOf(p), sb = classOf(q);
    const [keep, drop] = page[a] < page[b] || (page[a] === page[b] && num(a, b) < 0) ? [a, b] : [b, a];
    parent[drop] = keep; parent[keep] = keep;
    holds[keep] = new Set([...sa, ...sb]);
  };

  const unnumbered = () => {
    let changed = false;
    for (const pins of Object.values(byComp))
      for (let i = 0; i < pins.length; i++) for (const q of pins.slice(i + 1))
        if (page[pins[i]] !== page[q] && canJoin(pins[i], q) && !clash(pins[i], q) && shareNeighbour(pins[i], q)) { join(pins[i], q); changed = true; }
    return changed;
  };
  // strict: every pin wired on both pages shares a neighbour; loose: one does (pins wired only inside the block
  // differ by page until what they touch has merged)
  const numbered = (strict: boolean) => {
    let changed = false;
    for (const drs of Object.values(byName)) {
      const list = Object.entries(drs);
      for (let i = 0; i < list.length; i++) for (const [, pb] of list.slice(i + 1)) {
        const pa = list[i][1];
        if (page[pa[0]] === page[pb[0]]) continue;
        const pairs = pa.map(p => [p, pb.find(q => role[q] === role[p])]).filter(([, q]) => q) as [string, string][];
        const open = pairs.filter(([p, q]) => find(p) !== find(q));
        if (!open.length || open.some(([p, q]) => !canJoin(p, q) || clash(p, q))) continue;
        const same = ([p, q]: string[]) => find(p) === find(q) || shareNeighbour(p, q);
        const touching = pairs.filter(([p, q]) => find(p) === find(q) || ((next[p] || []).length && (next[q] || []).length));
        const shared = touching.filter(same).length;
        if (!shared || (strict && shared < touching.length)) continue;
        open.forEach(([p, q]) => join(p, q));
        changed = true;
      }
    }
    return changed;
  };
  for (let round = 0; round < 10; round++) {
    const a = unnumbered(), b = numbered(true);
    if (!a && !b && !numbered(false)) break;
  }
  const alias: Dict<string> = {};
  for (const p of Object.keys(page)) { const r = find(p); if (r !== p) alias[p] = r; }
  return alias;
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

export interface LayoutDevice {
  id: string; name: string; titles: string[]; rank: number;
  pins: { id: string; label: string; dir?: "in" | "out" }[];
  more?: number;                     // pins left out (a focused view shows only the ones involved)
}
export interface LayoutInput { devices: LayoutDevice[]; nets: string[][] }
const RANK: Dict<number> = { fuse: 0, relay: 1, ground: 3 };       // supply on the left, ground on the right

/* what the layout worker needs: positions depend on nothing else, so this is also its cache key */
export function layoutInput(m: CanvasModel): LayoutInput {
  return { devices: m.devices.map(d => layoutDevice(d)), nets: m.nets.filter(n => n.ends.length > 1).map(n => n.ends) };
}

/* one device for the layout; with `only`, just those pins and a count of the rest */
export function layoutDevice(d: CanvasDevice, only?: Set<string>): LayoutDevice {
  const pins = only ? d.pins.filter(x => only.has(x.id)) : d.pins;
  const out: LayoutDevice = {
    id: d.id, name: d.name, titles: d.titles, rank: RANK[d.type] ?? 2,
    pins: pins.map(x => ({ id: x.id, label: pinLabel(x, d.connectors.length > 1), ...(x.dir ? { dir: x.dir } : {}) })),
  };
  if (pins.length < d.pins.length) out.more = d.pins.length - pins.length;
  return out;
}

function roleOf(b: any, pin: string): string {
  if (!b) return "";
  if ((b.coil || []).includes(pin)) return "coil";
  for (const sw of b.switches || []) {
    if (sw.common === pin) return "COM";
    if ((sw.no || []).includes(pin)) return "NO";
    if ((sw.nc || []).includes(pin)) return "NC";
  }
  return "";
}

/* "1 +B2", "A33-1 +B2" on a device with several connectors, "5 NO" on a relay; leads the manual doesn't number
   (*p78T1, the extractor's id) show only their role or name */
export function pinLabel(x: CanvasPin, withConnector: boolean): string {
  const num = x.pin.startsWith("*") ? "" : withConnector ? `${x.connector}-${x.pin}` : x.pin;
  return [num, x.role, x.name].filter(Boolean).join(" ");
}

export function canvasModelJSON(G: Graph): string {
  return JSON.stringify(canvasModel(G));
}
