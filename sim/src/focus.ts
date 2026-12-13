/* Focused views: the few devices and wires behind one signal, one power feed or one bus, laid out on their own
   instead of the whole car. focusInput(model, car, seed, view) -> {input (for the layout worker), title, buses}.
   seed: an external pin, a device id, or a bus name (bus view) or system name (system view). */

import { CanvasModel, CanvasSystem, LayoutInput, layoutDevice } from "./canvas";
import { Car } from "./query";
import { Dict, uniq } from "./util";

export type FocusView = "signal" | "power" | "bus" | "system";
export interface Focus {
  input: LayoutInput; title: string; view: FocusView; buses: string[];
  feeds: boolean;                    // the seed has a feed from the battery (a power view has something to show)
}

export function focusInput(m: CanvasModel, car: Car, seed: string, view: FocusView, hops = 1, options: Dict<boolean> = {}): Focus {
  const devOf: Dict<string> = {}, netsOf: Dict<number[]> = {}, byId: Dict<any> = {};
  for (const d of m.devices) { byId[d.id] = d; for (const x of d.pins) devOf[x.id] = d.id; }
  const nets = liveNets(m, car.G, options).filter(ends => ends.length > 1);
  nets.forEach((ends, i) => ends.forEach(p => (netsOf[p] = netsOf[p] || []).push(i)));
  const isDevice = !!byId[seed], seedPins: string[] = isDevice ? byId[seed].pins.map((x: any) => x.id) : devOf[seed] ? [seed] : [];
  const buses = (car.G.buses || []).filter((b: any) => (b.pins || []).some((p: string) => seedPins.includes(p)) || b.name === seed).map((b: any) => b.name);

  const pins = new Set<string>(), used = new Set<number>();
  const take = (i: number, keep: (p: string) => boolean = () => true) => {
    const ends = nets[i].filter(keep);
    if (ends.length < 2 && !ends.some(p => pins.has(p))) return;
    used.add(i); ends.forEach(p => pins.add(p));
  };
  let title = "";

  if (view === "system") {
    // its devices, the pins drawn on its pages, and the wires between them
    const sys = m.systems.find(x => x.name === seed);
    if (sys) {
      const on = new Set(m.devices.filter(d => sys.devices.includes(d.id)).flatMap(d => d.pins.filter(x => x.systems.includes(seed)).map(x => x.id)));
      on.forEach(p => (netsOf[p] || []).forEach(i => take(i, q => on.has(q))));
      title = `${seed} · ${uniq([...pins].map(p => devOf[p])).length} devices`;
    }
  } else if (view === "bus") {
    const bus = (car.G.buses || []).find((b: any) => b.name === seed) || (car.G.buses || []).find((b: any) => buses.includes(b.name));
    if (bus) {
      const on = new Set<string>([...bus.pins, ...(bus.odd || [])].filter((p: string) => devOf[p]));
      on.forEach(p => { if (netsOf[p]) pins.add(p); });
      on.forEach(p => (netsOf[p] || []).forEach(i => take(i, q => on.has(q))));
      title = `${bus.name} · ${(bus.lines || []).join(" / ")} · ${bus.devices.length} devices`;
    }
  } else if (view === "power") {
    // the chain from the battery to each pin that has a feed: fuses, relay contacts, switches
    const chain = new Set<string>(devOf[seed] ? [devOf[seed]] : isDevice ? [seed] : []);
    const fed = seedPins.filter(p => car.supply()[p]).slice(0, 8);
    for (const p of fed) {
      const f: any = car.feed(p);
      if (f.source && devOf[f.source]) chain.add(devOf[f.source]);
      for (const h of f.through || []) { const d = m.devices.find(x => x.connectors.includes(h.part)); if (d) chain.add(d.id); }
      for (const q of f.path || []) if (devOf[q]) chain.add(devOf[q]);      // pins it passes (the fusible link block's A76-1)
    }
    // between chain devices; at the seed, only its fed pins (not the sensor or relay-drive wires to the same devices)
    const seedSet = new Set(seedPins), fedSet = new Set(fed);
    nets.forEach((ends, i) => {
      if (new Set(ends.map(p => devOf[p]).filter(d => chain.has(d))).size < 2) return;
      if (ends.some(p => seedSet.has(p)) && !ends.some(p => fedSet.has(p))) return;
      take(i, p => chain.has(devOf[p]) && (!seedSet.has(p) || fedSet.has(p)));
    });
    title = `Power to ${isDevice ? seed : seed + " " + (byId[devOf[seed]] || {}).name}`;
  } else {
    // the signal: the seed's nets, then through the devices at their far ends (a switch, a relay) `hops` times
    let frontier = seedPins;
    for (let h = 0; h <= hops && frontier.length; h++) {
      const before = new Set(pins);
      frontier.forEach(p => { pins.add(p); (netsOf[p] || []).forEach(i => take(i)); });
      if (h === hops) break;
      frontier = [...pins].filter(p => !before.has(p) && !seedPins.includes(p))
        .flatMap(p => { const n = car.node(p) || {}; return car.through(n.connector, p).map(o => o.pin); })
        .filter(p => devOf[p] && !pins.has(p));
    }
    title = isDevice ? `Signals of ${seed}` : `Signal from ${seed} ${(byId[devOf[seed]] || {}).name || ""}`;
  }
  if (!isDevice && devOf[seed]) pins.add(seed);

  const devices = uniq([...pins].map(p => devOf[p]).filter(Boolean));
  return {
    input: { devices: devices.map(d => layoutDevice(byId[d], pins)), nets: [...used].sort((a, b) => a - b).map(i => nets[i].filter(p => pins.has(p))).filter(n => n.length > 1) },
    title: title.trim(), view, buses, feeds: seedPins.some(p => !!car.supply()[p]),
  };
}

/* The overview: one box per system (systems drawn on exactly the same pages share a box), joined where wires run
   between them. Ground nets and nets with more than OVERVIEW_ENDS ends (power feeds, buses) join almost everything,
   so they're left out. Systems the car's options rule out aren't shown. */
const OVERVIEW_ENDS = 4;
export interface OverviewBox { id: string; systems: string[]; devices: string[] }
export interface Overview { boxes: OverviewBox[]; links: { a: string; b: string; n: number }[] }

export function systemsOverview(m: CanvasModel, G: any, options: Dict<boolean>): Overview {
  const byPages: Dict<any[]> = {};
  for (const s of m.systems) if (systemApplies(G, s, options)) (byPages[s.pages.join(",")] = byPages[s.pages.join(",")] || []).push(s);
  const boxes: OverviewBox[] = Object.values(byPages).map(ss => ({
    id: ss.map(s => s.name).join(" / "), systems: ss.map(s => s.name), devices: uniq(ss.flatMap(s => s.devices)),
  })).sort((a, b) => a.id.localeCompare(b.id));
  const boxOf: Dict<string> = {};
  boxes.forEach(b => b.systems.forEach(s => { boxOf[s] = b.id; }));
  const on: Dict<Set<string>> = {};
  for (const d of m.devices) for (const x of d.pins) on[x.id] = new Set(x.systems.map(s => boxOf[s]).filter(Boolean));
  const count: Dict<number> = {};
  for (const ends of liveNets(m, G, options)) {
    if (ends.length < 2 || ends.length > OVERVIEW_ENDS || ends.some(e => (G.nodes[e] || {}).kind === "ground")) continue;
    const pairs = new Set<string>();
    // a wire from a pin drawn in one system to a pin drawn in another
    for (const p of ends) for (const q of ends) {
      if (p >= q) continue;
      const A = on[p] || new Set(), B = on[q] || new Set();
      for (const a of A) if (!B.has(a)) for (const b of B) if (!A.has(b)) pairs.add([a, b].sort().join("\u0000"));
    }
    pairs.forEach(k => { count[k] = (count[k] || 0) + 1; });
  }
  return { boxes, links: Object.entries(count).map(([k, n]) => { const [a, b] = k.split("\u0000"); return { a, b, n }; }) };
}

/* a system applies to a car when one of its pages does: the wiring diagram marks pages drawn for one variant
   (page.cond, e.g. [["Automatic A/C", false]] for "Air Conditioning (Manual A/C)"); an option not chosen matches */
export function systemApplies(G: any, s: CanvasSystem, options: Dict<boolean>): boolean {
  return s.pages.some(p => fits((G.pages[p] || {}).cond, options));
}

const fits = (cond: [string, boolean][] | undefined, options: Dict<boolean>) => (cond || []).every(([f, v]) => !(f in options) || options[f] === v);

/* each net's ends over only the wires that fit the car. The diagram marks wires drawn for one variant (the TCM's for
   A/T); an end goes when every wire of the net reaching it is ruled out. A device goes when its marked wires are all
   ruled out and are at least half its wires (the TCM's CAN wires aren't marked). Aligned with m.nets. */
export function liveNets(m: CanvasModel, G: any, options: Dict<boolean>): string[][] {
  const E = G.edges, devOf: Dict<string> = {};
  for (const d of m.devices) for (const x of d.pins) devOf[x.id] = d.id;
  const tally: Dict<{ all: number; marked: number; out: number }> = {};
  E.forEach((e: any) => {
    for (const d of uniq([devOf[e.a], devOf[e.b]].filter(Boolean))) {
      const t = tally[d] ||= { all: 0, marked: 0, out: 0 };
      t.all++;
      if (e.cond && e.cond.length) { t.marked++; if (!fits(e.cond, options)) t.out++; }
    }
  });
  const gone = (p: string) => { const t = tally[devOf[p]]; return !!t && t.out > 0 && t.out === t.marked && 2 * t.marked >= t.all; };
  return m.nets.map(n => {
    const out = n.edges.filter(i => !fits(E[i].cond, options));
    if (out.length === n.edges.length && out.length) return [];
    const live = new Set(n.edges.filter(i => fits(E[i].cond, options)).flatMap(i => [E[i].a, E[i].b]));
    const dead = new Set(out.flatMap(i => [E[i].a, E[i].b]).filter(v => !live.has(v)));
    return n.ends.filter(p => !dead.has(p) && !gone(p));
  });
}
