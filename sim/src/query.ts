/* Questions about the car, answered from the graph and the simulation: the one place the viewer and an assistant
   (the MCP server in mcp.ts, or later a chat panel) look things up, so both give the same answers.

   Every function takes plain values and returns plain JSON-able objects. Answers say where each fact comes from:
   "wiring diagram" (read from the drawings), "repair manual" (its pin tables and test values), "assumed" (the body
   ECU / flasher rules wired/logic.py adds where the manuals don't say), or "your answer" (a decision you made). */

import { Graph, Model, Config, model, simulate, protects, edgeOK, ecuOutputs } from "./sim";
import { Dict, PASS, num, uniq, splitSystems } from "./util";

const STATES = ["OFF", "ACC", "ON", "START", "RUN"];

export interface Scenario {
  state?: string | null;           // OFF / ACC / ON / START / RUN
  inputs?: Dict<string>;           // driver inputs by id: {"brake": "pressed", "lights": "Head"}
  overrides?: Dict<string>;        // relay -> on/off, fuse -> blown, switch -> pressed/open/closed, "drive:<pin>" -> high/low/auto
  options?: Dict<boolean>;         // vehicle options; default: the car saved in the graph ("save as my car")
  seconds?: number;                // time since the state and inputs were set (blinking, pulses, timers)
}

export class Car {
  G: Graph & Dict<any>;
  m: Model;
  private _supply: Dict<string> | null = null;
  private _devices: Dict<string[]> | null = null;

  constructor(G: Graph) {
    this.G = G as any;
    this.m = model(G);
  }

  // ---------------------------------------------------------------- basics
  get car(): Dict<boolean> { return this.G.car || {}; }
  options(s?: Scenario): Dict<boolean> { return (s && s.options) || this.car; }
  node(id: string): any { return this.G.nodes[id]; }
  comp(id: string): any { return this.G.components[id]; }
  unitOf(pin: string): string { const n = this.node(pin) || {}, c = this.comp(n.connector); return c ? c.name || c.id : ""; }
  nameOf(pin: string): string { const n = this.node(pin) || {}; return n.func || (n.sm && n.sm.symbol) || ""; }
  pinRef(pin: string): Dict<any> {
    const r: Dict<any> = { pin, unit: this.unitOf(pin) };
    const nm = this.nameOf(pin); if (nm) r.name = nm;
    return r;
  }
  devices(): Dict<string[]> {                       // device name -> its connectors (the ECM: A33, A34, A35, A36)
    if (this._devices) return this._devices;
    const d: Dict<string[]> = {};
    for (const c of Object.values(this.G.components) as any[])
      if ((c.type === "part" || c.type === "junction") && c.pins) (d[c.name || c.id] = d[c.name || c.id] || []).push(c.id);
    for (const k in d) d[k].sort(num);
    return (this._devices = d);
  }
  private isStop(id: string): boolean {
    const n = this.node(id) || {};
    return n.kind === "ground" || n.kind === "shield" || (n.kind === "ref" && !n.link) || (n.kind === "pin" && !PASS.has(n.ctype));
  }
  /* the wires from a pin to the pins they end at, through splices, J/B pins, joints and in-line connectors */
  net(start: string, opts: Dict<boolean>, anyVariant = false) {
    const seen = new Set([start]), edges = new Set<number>(), ends: string[] = [], via: string[] = [], q = [start];
    while (q.length) {
      const c = q.shift() as string;
      for (const [nx, ei] of this.m.adj[c] || []) {
        if (!anyVariant && !edgeOK(this.m, opts, ei)) continue;
        edges.add(ei);
        if (seen.has(nx)) continue;
        seen.add(nx);
        if (this.isStop(nx)) ends.push(nx); else { q.push(nx); if ((this.node(nx) || {}).kind === "pin") via.push(nx); }
      }
    }
    return { ends, via, edges };
  }
  private colours(es: Set<number>) { return uniq([...es].map(i => this.G.edges[i].color).filter(Boolean)).sort(); }
  private pages(es: Set<number>) { return uniq([...es].map(i => this.G.edges[i].page)).sort((a, b) => a - b); }
  private endName(id: string): Dict<any> {
    const n = this.node(id) || {};
    if (n.kind === "pin") return this.pinRef(id);
    if (n.kind === "ground") return { ground: id };
    if (n.kind === "ref") return { reference: n.label || id, note: "continues on another system's page" };
    return { point: id, kind: n.kind };
  }

  // ---------------------------------------------------------------- find
  find(query: string, limit = 15) {
    const q = query.trim().toLowerCase(), toks = q.split(/\s+/).filter(Boolean);
    const match = (s: string) => toks.every(t => s.toLowerCase().includes(t));
    const exact = (s: string) => s.toLowerCase().replace(/ /g, "") === q.replace(/ /g, "");
    const out: Dict<any> = {};
    const devs = Object.entries(this.devices()).filter(([n]) => match(n));
    if (devs.length) out.devices = devs.slice(0, limit).map(([name, conns]) => ({ name, connectors: conns }));
    const comps = (Object.values(this.G.components) as any[])
      .filter(c => c.type !== "meta" && c.pins && match(`${c.id} ${c.name || ""} ${c.type}`))
      .sort((a, b) => (exact(b.id) ? 1 : 0) - (exact(a.id) ? 1 : 0) || num(a.id, b.id));
    if (comps.length) out.parts = comps.slice(0, limit).map(c => ({ id: c.id, name: c.name, type: c.type }));
    if (comps.length > limit) out.more_parts = comps.length - limit;
    // pins: by id ("A23-1"), or by what they're called ("VC2", "CANH", "STSW")
    const pins = (Object.values(this.G.nodes) as any[]).filter(n => n.kind === "pin" && (
      n.id.toLowerCase() === q || (q.includes("-") && n.id.toLowerCase().startsWith(q)) ||
      (n.func && exact(n.func)) || (n.sm && n.sm.symbol && exact(n.sm.symbol))));
    if (pins.length) out.pins = pins.sort((a, b) => num(a.id, b.id)).slice(0, limit * 2).map(n => this.pinRef(n.id));
    const descs = (Object.values(this.G.nodes) as any[]).filter(n => n.kind === "pin" && n.sm && n.sm.desc && match(n.sm.desc) && !pins.includes(n));
    if (descs.length) out.pins_described_as = descs.slice(0, limit).map(n => ({ ...this.pinRef(n.id), description: n.sm.desc }));
    const terms = Object.entries(this.G.terms || {}).filter(([k, v]: [string, any]) => exact(k) || match(v.words || ""));
    if (terms.length) out.terms = terms.slice(0, limit).map(([k, v]: [string, any]) => ({ term: k, means: v.words, source: "repair manual" }));
    const systems = this.systems().filter(s => match(s.system));
    if (systems.length) out.systems = systems.slice(0, limit);
    const buses = (this.G.buses || []).filter((b: any) => match(`${b.name} ${b.kind} ${(b.lines || []).join(" ")}`));
    if (buses.length) out.buses = buses.map((b: any) => ({ name: b.name, kind: b.kind, lines: b.lines, units: b.devices }));
    if (!Object.keys(out).length) out.nothing = `nothing matches "${query}"`;
    return out;
  }

  // ---------------------------------------------------------------- systems and pages
  systems() {
    const by: Dict<number[]> = {};
    for (const [p, pg] of Object.entries(this.G.pages || {}) as [string, any][])
      for (const s of splitSystems(pg.system)) (by[s] = by[s] || []).push(+p);
    return Object.entries(by).sort(([a], [b]) => a.localeCompare(b)).map(([system, pages]) => ({ system, pages: pages.sort((a, b) => a - b) }));
  }
  system(name: string) {
    const all = this.systems();
    const hit = all.find(s => s.system.toLowerCase() === name.toLowerCase()) || all.find(s => s.system.toLowerCase().includes(name.toLowerCase()));
    if (!hit) return { error: `no system called "${name}"`, systems: all.map(s => s.system) };
    const parts = new Set<string>();
    for (const n of Object.values(this.G.nodes) as any[])
      if (n.kind === "pin" && (n.at || []).some((a: any) => hit.pages.includes(a[0]))) parts.add(n.connector);
    const list = [...parts].map(id => this.comp(id)).filter(Boolean).sort((a, b) => num(a.id, b.id));
    const kind = (t: string) => list.filter(c => c.type === t).map(c => ({ id: c.id, name: c.name }));
    return {
      system: hit.system, pages: hit.pages, source: "wiring diagram",
      devices: uniq(list.filter(c => c.type === "part").map(c => c.name || c.id)).sort(),
      fuses: kind("fuse"), relays: kind("relay"), grounds: list.filter(c => c.type === "ground").map(c => c.id),
    };
  }

  // ---------------------------------------------------------------- one pin
  pin(id: string, s: Scenario = {}) {
    const n = this.node(id);
    if (!n || n.kind !== "pin") return { error: `no pin "${id}"`, try: this.find(id, 5) };
    const opts = this.options(s), c = this.comp(n.connector) || {};
    const { ends, via, edges } = this.net(id, opts);
    const all = this.net(id, opts, true);
    const out: Dict<any> = { pin: id, unit: c.name || c.id, connector: n.connector };
    if (n.func) out.name = n.func;
    if (n.sm) {
      out.repair_manual = {
        symbol: n.sm.symbol, description: n.sm.desc, io: n.sm.io || undefined, system: n.sm.system, page: n.sm.page,
        test_values: (n.sm.checks || []).map((k: any) => ({ condition: k.cond, value: k.value, measured_against: k.ref, variant: k.variant || undefined, page: k.page })),
      };
      if (n.func && n.sm.symbol && n.func.replace(/ /g, "") !== n.sm.symbol.replace(/ /g, ""))
        out.repair_manual.note = `the wiring diagram calls it ${n.func}`;
    }
    const term = (this.G.terms || {})[out.name || ""]; if (term) out.name_means = term.words;
    const rule = (this.G.ecu_rules || {})[id];
    if (rule) out.unit_behaviour = rule.gnd ? "grounded inside the unit (from the repair manual's test values)"
      : "the unit drives it: " + Object.entries(rule.drive).map(([st, v]) => `${st} ${v}`).join(", ") + " (from the repair manual's test values)";
    out.wire_colours = this.colours(edges);
    out.connects_to = ends.map(e => this.endName(e));
    if (via.length) out.passes_through = via.map(v => this.pinRef(v));
    const hidden = all.ends.filter(e => !ends.includes(e));
    if (hidden.length) out.only_with_other_options = hidden.map(e => this.endName(e));
    out.pages = this.pages(edges);
    if (c.where) out.location = uniq(c.where.map((w: any) => w.area)).join(", ");
    const sup = this.supply()[id]; if (sup) out.supply = sup;
    if ((this.G.conflicts || []).some((q: any) => q.pin === id)) out.open_question = "drawn in two colours on different pages; not yet answered";
    return out;
  }

  // ---------------------------------------------------------------- a part, or a device by name
  part(id: string, s: Scenario = {}) {
    const devs = this.devices();
    const devName = Object.keys(devs).find(k => k.toLowerCase() === id.toLowerCase());
    if (!this.comp(id) && devName && devs[devName].length > 1) return this.device(devName, s);
    const c = this.comp(id) || this.comp(id.toUpperCase());
    if (!c) return { error: `no part "${id}"`, try: this.find(id, 5) };
    const opts = this.options(s);
    const out: Dict<any> = { id: c.id, name: c.name, type: c.type, source: "wiring diagram" };
    if (c.rating) out.rating = c.rating;
    if (c.box) out.box = c.box;
    if (c.where) out.location = c.where.map((w: any) => [w.area, w.what, w.box].filter(Boolean).join(" · "));
    if (c.fed_from) out.fed_from = c.fed_from.map((f: any) => f.name);
    if (c.powers_pages) out.powers_systems = uniq(c.powers_pages.flatMap((p: number) => splitSystems((this.G.pages[p] || {}).system)));
    if (c.behavior) out.behaviour = this.behaviour(c);
    out.pages = c.pages;
    if (c.name && devs[c.name] && devs[c.name].length > 1) out.device = { name: c.name, connectors: devs[c.name] };
    out.pins = c.pins.map((p: string) => {
      const r: Dict<any> = { pin: p }; const nm = this.nameOf(p); if (nm) r.name = nm;
      const sup = this.supply()[p]; if (sup) r.supply = sup;
      const { ends } = this.net(p, opts);
      r.to = ends.slice(0, 6).map(e => { const x = this.endName(e); return x.pin ? `${x.pin} ${x.unit}${x.name ? " " + x.name : ""}` : x.ground || x.reference || x.point; });
      if (ends.length > 6) r.more = ends.length - 6;
      return r;
    });
    return out;
  }
  device(name: string, s: Scenario = {}) {
    const conns = this.devices()[name] || [];
    const out: Dict<any> = { device: name, connectors: conns, source: "wiring diagram" };
    const buses = (this.G.network || {}).units || {};
    if (buses[name]) out.buses = buses[name];
    const inner = (Object.values(this.G.components) as any[]).filter(c => / in (.+)$/.test(c.id) && c.id.endsWith(" in " + name));
    if (inner.length) out.inside = inner.map(c => ({ id: c.id, pages: c.pages }));
    out.parts = conns.map(id => this.part(id, s));
    return out;
  }
  private behaviour(c: any) {
    const b = c.behavior, full = (p: string) => `${c.id}-${p}`;
    if (b.kind === "relay") return {
      kind: "relay", coil: (b.coil || []).map(full),
      contacts: (b.switches || []).map((sw: any) => ({ common: full(sw.common), closed_when_energised: sw.no.map(full), closed_at_rest: sw.nc.map(full) })),
      coil_switched_by: Object.values(b.coil_drivers || {}).flat().filter((d: any) => ecuOutputs(this.m).some(o => o.driver === d)),
      source: "wiring diagram",
    };
    if (b.kind === "diode" || b.kind === "resistor") return { kind: b.kind };
    const out: Dict<any> = { kind: b.kind, source: "wiring diagram" };
    if (b.positions) out.positions = b.positions.map((p: any) => ({ position: p.name, connects: p.closed.map(([a, z]: string[]) => `${full(a)}–${full(z)}`) }));
    if (b.tables) out.position_tables = b.tables.map((t: any) => t.positions.map((p: any) => ({ position: p.name, connects: p.closed.map(([a, z]: string[]) => `${full(a)}–${full(z)}`) })));
    if (b.switches && b.switches.length) out.contacts = b.switches.map((sw: any) => ({
      common: full(sw.common), closed_at_rest: (sw.nc || []).map(full), closed_when_pressed: (sw.no || []).map(full), other: (sw.reach || []).map(full),
    }));
    return out;
  }

  // ---------------------------------------------------------------- how a device passes a signal on
  /* the other pins of a device a signal at `entry` can reach, and when (any state) */
  through(cid: string, entry: string): { pin: string; when: string; kind: string }[] {
    const c = this.comp(cid), b = c && c.behavior, ep = entry.slice(entry.lastIndexOf("-") + 1), full = (p: string) => `${cid}-${p}`;
    const out: { pin: string; when: string; kind: string }[] = [];
    if (!c) return out;
    if (c.type === "fuse") return c.pins.filter((p: string) => p !== entry).map((p: string) => ({ pin: p, when: "unless blown", kind: "fuse" }));
    if (!b) {
      // a choke or link inside a part (the stop lamp noise filter), or a load (an injector, a motor)
      for (const pr of c.passes || []) if (pr.includes(entry)) pr.filter((q: string) => q !== entry).forEach((q: string) => out.push({ pin: q, when: "inside the part", kind: "passes" }));
      if (c.load) c.pins.filter((p: string) => p !== entry).forEach((p: string) => out.push({ pin: p, when: "through the load", kind: "load" }));
      return out.filter(o => this.node(o.pin));
    }
    if (b.kind === "diode") { if (ep === "A") c.pins.filter((p: string) => p !== entry).forEach((p: string) => out.push({ pin: p, when: "anode to cathode", kind: "diode" })); return out; }
    if (b.kind === "resistor") return c.pins.filter((p: string) => p !== entry).map((p: string) => ({ pin: p, when: "through a resistor", kind: "resistor" }));
    for (const sw of b.switches || []) {
      const on = b.kind === "relay" ? "when energised" : "when pressed / switched", rest = b.kind === "relay" ? "at rest" : "at rest (as drawn)";
      if (sw.common === ep) {
        (sw.no || []).forEach((p: string) => out.push({ pin: full(p), when: on, kind: b.kind }));
        (sw.nc || []).forEach((p: string) => out.push({ pin: full(p), when: rest, kind: b.kind }));
        (sw.reach || []).forEach((p: string) => out.push({ pin: full(p), when: "switched", kind: b.kind }));
      }
      if ((sw.no || []).includes(ep)) out.push({ pin: full(sw.common), when: on, kind: b.kind });
      if ((sw.nc || []).includes(ep)) out.push({ pin: full(sw.common), when: rest, kind: b.kind });
      if ((sw.reach || []).includes(ep)) out.push({ pin: full(sw.common), when: "switched", kind: b.kind });
    }
    const pos = (list: any[]) => {
      const by: Dict<string[]> = {};
      for (const p of list) for (const [a, z] of p.closed) { const o = a === ep ? z : z === ep ? a : null; if (o) (by[o] = by[o] || []).push(p.name); }
      for (const [p, names] of Object.entries(by)) out.push({ pin: full(p), when: "in " + names.join(" / "), kind: b.kind });
    };
    if (b.positions) pos(b.positions);
    for (const t of b.tables || []) pos(t.positions);
    return out.filter(o => this.node(o.pin));
  }

  // ---------------------------------------------------------------- trace a circuit
  /* where a pin's wires go, continuing through switches, relays, fuses and diodes `hops` times */
  trace(id: string, hops = 1, s: Scenario = {}) {
    if (!this.node(id)) return { error: `no pin "${id}"`, try: this.find(id, 5) };
    const opts = this.options(s), seen = new Set<string>();
    const walk = (pin: string, left: number): Dict<any> => {
      seen.add(pin);
      const { ends, via, edges } = this.net(pin, opts);
      const node: Dict<any> = { ...this.pinRef(pin), wire_colours: this.colours(edges), pages: this.pages(edges) };
      if (via.length) node.passes_through = via;
      node.ends = ends.map(e => {
        const x: Dict<any> = this.endName(e);
        const cid = (this.node(e) || {}).connector;
        if (left > 0 && cid && !seen.has(e)) {
          const on = this.through(cid, e).filter(o => !seen.has(o.pin));
          if (on.length) { seen.add(e); x.then = on.map(o => ({ when: o.when, ...walk(o.pin, left - 1) })); }
        }
        return x;
      });
      return node;
    };
    return { ...walk(id, Math.max(0, Math.min(hops, 3))), source: "wiring diagram" };
  }

  // ---------------------------------------------------------------- where the power comes from
  /* the shortest chain from the battery to a pin: fuses, relay contacts and switches on the way (wires are free,
     each device crossed costs one), and the power states the pin is live in */
  feed(id: string, s: Scenario = {}) {
    if (!this.node(id)) return { error: `no pin "${id}"`, try: this.find(id, 5) };
    const opts = this.options(s), src = new Set(this.G.sources || []);
    const prev = new Map<string, { from: string; hop?: { part: string; when: string; kind: string } }>([[id, { from: "" }]]);
    const dq: [string, number][] = [[id, 0]], dist = new Map<string, number>([[id, 0]]);
    let found = "";
    while (dq.length) {
      const [cur, d] = dq.shift() as [string, number];
      if (d > (dist.get(cur) as number)) continue;
      if (src.has(cur)) { found = cur; break; }
      const relax = (nx: string, nd: number, hop?: { part: string; when: string; kind: string }) => {
        if (dist.has(nx) && (dist.get(nx) as number) <= nd) return;
        dist.set(nx, nd); prev.set(nx, { from: cur, hop });
        if (nd === d) dq.unshift([nx, nd]); else dq.push([nx, nd]);
      };
      for (const [nx, ei] of this.m.adj[cur] || []) if (edgeOK(this.m, opts, ei)) relax(nx, d);
      const n = this.node(cur) || {};
      if (n.kind === "pin" && !PASS.has(n.ctype))
        for (const o of this.through(n.connector, cur)) {
          if (o.kind === "resistor" || o.kind === "diode" || o.kind === "load") continue;    // loads aren't feeds; diodes below
          relax(o.pin, d + 1, { part: n.connector, when: o.when, kind: o.kind });
        }
      // diodes walked backwards: entering at the cathode, the feed came from the anode
      if (n.kind === "pin" && /-K$/.test(cur)) { const a = cur.replace(/-K$/, "-A"); if (this.node(a)) relax(a, d + 1, { part: n.connector, when: "anode to cathode", kind: "diode" }); }
    }
    if (!found) return { pin: id, unit: this.unitOf(id), feed: "no path from the battery (fed by an ECU output, a sensor, or ground only)", supply: this.supply()[id] };
    const chain: Dict<any>[] = [], path: string[] = [];
    for (let k = found; k && k !== id;) {
      const p = prev.get(k) as any;
      if ((this.node(k) || {}).kind === "pin") path.push(k);
      if (p.hop) {
        const c = this.comp(p.hop.part) || {};
        chain.push({ part: p.hop.part, name: c.name, ...(c.rating ? { rating: c.rating } : {}), passes: p.hop.when, ...(c.where ? { location: c.where[0].box || c.where[0].area } : {}) });
      }
      k = p.from;
    }
    const live: string[] = [];
    for (const st of ["OFF", "ACC", "ON", "START"]) if (simulate(this.m, this.cfg({ ...s, state: st })).live.has(id)) live.push(st);
    return {
      pin: id, unit: this.unitOf(id), from: "battery", source: found, through: chain.filter(h => !["junction"].includes((this.comp(h.part) || {}).type)),
      path,                                                // pins from the battery up to the pin, as walked
      live_in: live, supply: this.supply()[id],
      note: "the shortest path from the battery; a pin can have other feeds. live_in is simulated with your switches and driver inputs as given.",
    };
  }

  /* supply class of every pin from the circuit alone: battery (live with the car off), ACC, IG, START, or behind a relay */
  supply(): Dict<string> {
    if (this._supply) return this._supply;
    const seen: Dict<Set<string>> = {}, base: Config = { options: this.car, noEcu: true };
    for (const st of ["OFF", "ACC", "ON", "START"]) simulate(this.m, { ...base, state: st }).live.forEach(k => { (seen[k] = seen[k] || new Set()).add(st); });
    const on = simulate(this.m, { ...base, state: "ON" });
    for (const c of this.m.relays) {
      if (on.rel[c.id]) continue;
      simulate(this.m, { ...base, state: "ON", overrides: { [c.id]: "on" } }).live.forEach(k => { if (!seen[k]) seen[k] = new Set(["relay:" + c.id]); });
    }
    const out: Dict<string> = {};
    for (const [k, v] of Object.entries(seen)) {
      if ((this.node(k) || {}).kind !== "pin") continue;
      const r = [...v].find(x => x.startsWith("relay:"));
      out[k] = r ? `via ${r.slice(12)} relay` : v.has("OFF") ? "battery (always live)" : v.has("ACC") && !v.has("START") ? "ACC"
        : v.has("ON") && v.has("START") ? "IG" : v.has("START") && !v.has("ON") ? "START" : [...v].join("/");
    }
    return (this._supply = out);
  }

  // ---------------------------------------------------------------- simulate
  cfg(s: Scenario): Config {
    const cfg: Config = { state: s.state || null, options: this.options(s), inputs: s.inputs || {}, overrides: s.overrides || {} };
    if (s.seconds !== undefined) cfg.timeline = { now: s.seconds, events: [{ t: 0, state: s.state || null, inputs: s.inputs || {} }] };
    return cfg;
  }
  simulate(s: Scenario, pins: string[] = []) {
    const bad = this.checkScenario(s); if (bad) return bad;
    const r = simulate(this.m, this.cfg(s)), logic = this.G.ecu_logic || [];
    const out: Dict<any> = { scenario: { state: s.state || "none", inputs: s.inputs || {}, overrides: s.overrides || {}, ...(s.seconds !== undefined ? { seconds: s.seconds } : {}) } };
    if (pins.length) out.pins = pins.map(p => {
      if (!this.node(p)) return { pin: p, error: "no such pin" };
      const st = r.live.has(p) ? "live (battery voltage)" : r.gnd.has(p) ? "grounded" : "no power (floating, or a signal the simulation doesn't model)";
      return { ...this.pinRef(p), state: st, ...(r.manual.has(p) ? { level_from: "repair manual's test values" } : {}) };
    });
    out.relays_energised = Object.entries(r.rel).filter(([, v]) => v).map(([k]) => ({ relay: k, why: r.why[k] || "" }));
    out.body_ecu_rules_acting = r.logic.map(i => ({ rule: logic[i].label, unit: logic[i].unit, source: logic[i].source === "assumed" ? "assumed" : logic[i].source }));
    out.live_fuses = (Object.values(this.G.components) as any[]).filter(c => c.type === "fuse" && c.pins.some((p: string) => r.live.has(p))).map(c => c.id.replace(/^FUSE:/, "")).sort(num);
    const powered = new Set<string>();
    r.live.forEach(p => { const c = this.comp((this.node(p) || {}).connector); if (c && c.type === "part") powered.add(c.name || c.id); });
    out.powered_devices = [...powered].sort();
    out.note = "a DC model: live means connected to battery voltage, grounded means connected to ground. Analogue sensor voltages, bus traffic and PWM aren't modelled.";
    return out;
  }
  private checkScenario(s: Scenario) {
    if (s.state && !STATES.includes(s.state)) return { error: `state must be one of ${STATES.join(", ")}` };
    for (const [k, v] of Object.entries(s.inputs || {})) {
      const inp = (this.G.inputs || []).find((i: any) => i.id === k);
      if (!inp) return { error: `no driver input "${k}"`, inputs: this.inputs() };
      if (!inp.settings.includes(v)) return { error: `input "${k}" can be ${inp.settings.join(" / ")}` };
    }
    return null;
  }
  inputs() {
    return {
      states: STATES, driver_inputs: (this.G.inputs || []).map((i: any) => ({ id: i.id, label: i.label, settings: i.settings, default: i.default })),
      overrides: {
        "<relay id, e.g. RELAY:HORN>": "on / off", "<fuse id, e.g. FUSE:STOP>": "blown",
        "<switch id, e.g. A22>": "pressed / open / closed / to:<pin>", "drive:<ECU pin>": "high / low / auto",
      },
      vehicle_options: this.car,
    };
  }

  // ---------------------------------------------------------------- if a fuse blows
  ifBlown(fuse: string, s: Scenario = {}, everythingOn = false) {
    const id = this.comp(fuse) ? fuse : this.comp("FUSE:" + fuse) ? "FUSE:" + fuse : "";
    if (!id || this.comp(id).type !== "fuse") return { error: `no fuse "${fuse}"`, try: this.find(fuse, 5) };
    const inputs = everythingOn ? { ...(this.G.inputs_all_on || {}) } : s.inputs || {};
    const p = protects(this.m, { options: this.options(s), inputs, overrides: s.overrides || {} }, id);
    const c = this.comp(id);
    return {
      fuse: id, rating: c.rating, box: c.box, with: everythingOn ? "every switch and driver input on" : "your driver inputs",
      loses_power: Object.entries(p.parts).sort(([a], [b]) => num(a, b)).map(([cid, sts]) => ({ part: cid, name: (this.comp(cid) || {}).name, in_states: sts })),
    };
  }

  // ---------------------------------------------------------------- network and checks
  network() {
    const nw = this.G.network || {};
    return {
      buses: (this.G.buses || []).map((b: any) => ({ name: b.name, kind: b.kind, lines: b.lines, units: b.devices })),
      gateways: nw.gateways || {}, source: "wiring diagram",
    };
  }
  known_issues() {
    const m = this.G.merge;
    return {
      ...(m ? {
        harness_boundary: {
          about: `this car is ${m.base_publication || m.base} with the engine bay (harnesses ${m.harnesses.join(", ")}) from ${m.swap_publication || m.swap}; these are the pins where the swapped harness meets the body and doesn't line up`,
          pins: m.boundary.filter((r: any) => r.issue && !r.answer),
          answered_by_owner: m.boundary.filter((r: any) => r.answer).map((r: any) => ({ pin: r.pin, answer: r.answer, was: r.issue })),
          colours_only: m.boundary.filter((r: any) => !r.issue).map((r: any) => ({ pin: r.pin, colours: r.colours })),
          engine_bay_parts_the_body_car_had_that_the_swap_doesnt: m.parts.dropped_from_base,
        },
      } : {}),
      name_differences: (this.G.name_differences || []).map(([pin, wd, rm]: string[]) => ({ pin, wiring_diagram: wd, repair_manual: rm })),
      open_colour_questions: (this.G.conflicts || []).map((q: any) => ({ pin: q.pin, colours: q.colors || q.colours, pages: q.pages })),
      assumed_rules: (this.G.ecu_logic || []).filter((r: any) => r.source === "assumed").map((r: any) => ({ rule: r.label, unit: r.unit, timing: r.timing })),
    };
  }
  summary() {
    const pins = (Object.values(this.G.nodes) as any[]).filter(n => n.kind === "pin").length;
    return {
      manual: this.G.source, publication: this.G.publication, built: this.G.built,
      ...(this.G.merge ? { merged: {
        body_from: this.G.merge.base, engine_bay_from: this.G.merge.swap, harnesses_swapped: this.G.merge.harnesses,
        pages: `pages ${this.G.merge.page_offset} and up are the engine bay manual's (page 1052 is its page 52)`,
        boundary_pins_to_check: this.G.merge.boundary.filter((r: any) => r.issue && !r.answer).length,
      } } : {}),
      counts: { parts: Object.keys(this.G.components).length, pins, wire_segments: this.G.edges.length, pages: Object.keys(this.G.pages).length },
      your_car: this.car, systems: this.systems().map(s => s.system),
    };
  }
}

export function car(G: Graph): Car { return new Car(G); }
