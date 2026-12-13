/* The power simulation: one copy, used by the viewer (wired/static/sim.js) and by Python (wired/sim.py runs the
   same bundle in an embedded V8), so the model and `wired validate` can never disagree with what you see.

   simulate(model(graph), {state: "ON", options, inputs: {brake: "pressed"}, overrides}) ->
     {live, gnd, rel, why, liveEdges, autoPins, manual}

   How it works, in order:
   - ground spreads first, then live, which stops where a net is grounded (a load or a short);
   - devices pass current by their behaviour: fuses both ways, diodes anode -> cathode only, resistors / lamps /
     loads / chokes pass a feed but not ground, relays by their contacts (and their coil passes a feed to the ECU
     side), switches by your setting or a driver input, key switches by the power state, position tables by the
     chosen position;
   - relays pull in when one coil end is live and the other grounded, repeated until nothing changes;
   - ECU outputs: the power chart's (push-start ACC / IG relays, ECM main relays), the repair manual's per-state
     readings (graph.ecu_rules) and the body ECU's assumed reactions (graph.ecu_logic). */

import { Dict, PASS, num } from "./util";

// the graph is wired/build.py's graph.json; only the fields the simulation reads are typed
export interface Graph {
  nodes: Dict<any>;
  edges: any[];
  components: Dict<any>;
  sources?: string[];
  inputs?: any[];
  ecu_rules?: Dict<any>;
  ecu_logic?: any[];
  section_variants?: [string, string, string, boolean][];
}

export interface Config {
  state?: string | null;                 // OFF / ACC / ON / START / RUN, or none (no power state)
  options?: Dict<boolean>;               // vehicle options: {"Automatic transmission (A/T)": false, ...}
  overrides?: Dict<string>;              // set by hand: relay id -> on/off, fuse id -> blown, "drive:<pin>" -> high/low/auto,
                                         // "<cid>" / "<cid>@k" -> pressed/open/closed/to:<pin>, "<cid>#t" -> position
  inputs?: Dict<string>;                 // driver inputs: {"brake": "pressed", "lights": "Head", ...}
  noEcu?: boolean;                       // power modes only: no ECU decisions (internal grounds stay)
  // time: what happened when (seconds), and the moment to show. State and inputs at `now` are the events' up to
  // then, applied in order; timed rules (blinking, pulses, timers, delays) are judged from when their conditions
  // came and went. Without it, timed rules act as if steadily on (a blinking lamp shows lit).
  timeline?: Timeline;
  gates?: Dict<boolean>;                 // (worked out from the timeline) rule index -> acting now
}

export interface Timeline { now: number; events: { t: number; state?: string | null; inputs?: Dict<string> }[] }

export interface Result {
  live: Set<string>;
  gnd: Set<string>;
  rel: Dict<boolean>;
  why: Dict<string>;
  liveEdges: Set<number>;
  autoPins: Set<string>;
  manual: Set<string>;                   // pins whose level came from the manual's ECU rules
  logic: number[];                       // the graph.ecu_logic rules acting (indexes)
  iterations: number;
}

const KEYPOS: Dict<string> = { OFF: "LOCK", ACC: "ACC", ON: "ON", START: "START", RUN: "ON" };
const REST = /^(off|free|lock)$/i;

export interface EcuOutput { relay: string; coilPin: string; otherPin: string; driver: string }

export interface Model {
  G: Graph;
  adj: Dict<[string, number][]>;
  relays: any[];
  grounds: string[];
  ecuOutputs: EcuOutput[];
}

/* the graph with what every run needs worked out once */
export function model(G: Graph): Model {
  const adj: Dict<[string, number][]> = {};
  G.edges.forEach((e, i) => {
    (adj[e.a] = adj[e.a] || []).push([e.b, i]);
    (adj[e.b] = adj[e.b] || []).push([e.a, i]);
  });
  return {
    G, adj,
    relays: Object.values(G.components).filter((c: any) => c.behavior && c.behavior.kind === "relay"),
    grounds: Object.keys(G.nodes).filter(k => G.nodes[k].kind === "ground"),
    ecuOutputs: findEcuOutputs(G),
  };
}

/* ECU pins that switch a relay coil: [{relay, coilPin, otherPin, driver}] */
function findEcuOutputs(G: Graph): EcuOutput[] {
  const out: EcuOutput[] = [];
  for (const c of Object.values(G.components) as any[]) {
    const b = c.behavior;
    if (c.type !== "relay" || !b || b.kind !== "relay" || (b.coil || []).length !== 2) continue;
    for (const [p, ds] of Object.entries(b.coil_drivers || {}) as [string, string[]][]) {
      // a shared supply / ground net, not a control line (other relays' coils on the same line don't count:
      // the ECU drives ACC1 and ACC2 together)
      if (ds.filter(d => !d.startsWith("RELAY:")).length > 4) continue;
      for (const d of ds) {
        const dn = G.nodes[d] || {}, dc = G.components[dn.connector] || {};
        if (dn.kind !== "pin" || !["part", "junction"].includes(dc.type) || !dn.func || dc.behavior) continue;
        out.push({ relay: c.id, coilPin: `${c.id}-${p}`, otherPin: `${c.id}-${b.coil.find((x: string) => x !== p)}`, driver: d });
      }
    }
  }
  return out.sort((a, b) => num(a.relay, b.relay) || num(a.driver, b.driver));
}

/* repair manual sections written for one variant (graph.section_variants, from wired/sim.py) */
export function sectionApplies(G: Graph, system: string, options: Dict<boolean>): boolean {
  return (G.section_variants || []).every(([rx, flags, f, v]) =>
    !(new RegExp(rx, flags).test(system || "") && f in options && options[f] !== v));
}

export function ecuOutputs(m: Model): EcuOutput[] {
  return m.ecuOutputs;
}

/* an edge belongs to this car (its option tags agree with the chosen options) */
export function edgeOK(m: Model, options: Dict<boolean>, ei: number): boolean {
  for (const [f, v] of m.G.edges[ei].cond || []) if (f in options && options[f] !== v) return false;
  return true;
}

/* the switch settings the driver inputs (and the power state) imply: {override key: value} */
export function inputOverrides(G: Graph, inputs: Dict<string>, state?: string | null): Dict<string> {
  const out: Dict<string> = {};
  for (const inp of G.inputs || []) {
    const s = inputs[inp.id] || (inp.by_state || {})[state || ""] || inp.default;
    for (const p of inp.parts) { const kv = p.map[s]; if (kv) out[kv[0]] = kv[1]; }
  }
  return out;
}

/* contacts a switch blade closes: as drawn (normally-closed / a selector's resting contact), "pressed" (the
   normally-open ones instead), "to:<pin>", "open", "closed" (all) */
export function switchClosed(sw: any, st?: string): string[] {
  const all: string[] = [...(sw.no || []), ...(sw.nc || []), ...(sw.reach || [])];
  if (st === "closed") return all;
  if (st === "open") return [];
  if (st === "pressed") return sw.no || [];
  if (st && st.startsWith("to:")) return all.includes(st.slice(3)) ? [st.slice(3)] : [];
  return [...(sw.nc || []), ...(sw.at_rest || [])];
}

/* one run */
class Run {
  G: Graph;
  options: Dict<boolean>;
  ovr: Dict<string>;          // by hand, then driver inputs
  hand: Dict<string>;         // by hand only (relay overrides, drives the manual's rules step aside for)
  state: string | null;
  inputs: Dict<string>;
  noEcu: boolean;
  gates: Dict<boolean> | null;
  mode: "live" | "gnd" = "live";
  ruled: Dict<string> = {};   // relay-coil outputs the manual sets in this state: pin -> high / low
  pullups: string[] = [];     // unit inputs pulled up inside: high unless something grounds them

  constructor(public m: Model, cfg: Config) {
    this.G = m.G;
    this.options = cfg.options || {};
    this.hand = cfg.overrides || {};
    this.state = cfg.state || null;
    this.inputs = cfg.inputs || {};
    this.noEcu = !!cfg.noEcu;
    this.gates = cfg.gates || null;
    this.ovr = { ...inputOverrides(this.G, this.inputs, this.state), ...this.hand };
  }

  edgeOK(ei: number) { return edgeOK(this.m, this.options, ei); }

  conducts(ei: number): boolean {
    const e = this.G.edges[ei];
    if (!this.edgeOK(ei) || e.kind === "drain") return false;
    if (e.kind === "internal") {          // a short inside a J/B / junction connector, not a load inside a device
      const a = this.G.nodes[e.a] || {}, z = this.G.nodes[e.b] || {};
      return PASS.has(a.ctype) || PASS.has(z.ctype);
    }
    return true;
  }

  /* which other pins of a device current passes to from `pin`, now */
  deviceLinks(cid: string, pin: string, rel: Dict<boolean>): string[] {
    const G = this.G, c = G.components[cid];
    if (!c) return [];
    const ep = pin.slice(pin.lastIndexOf("-") + 1), full = (p: string) => `${cid}-${p}`;
    if (c.type === "fuse") return this.ovr[cid] === "blown" ? [] : c.pins.filter((p: string) => p !== pin);
    const b = c.behavior;
    // a load (valve, injector, motor...) or a choke inside a part: a feed shows through, ground doesn't flow back
    if (!b) return this.mode !== "live" ? [] : c.load ? c.pins.filter((p: string) => p !== pin)
      : ([] as string[]).concat(...(c.passes || []).filter((pr: string[]) => pr.includes(pin))).filter(q => q !== pin);
    if (b.kind === "diode") return this.mode === "live" && ep === "A" ? [full("K")] : [];
    // a resistor or lamp passes a feed but not ground: a tail lamp's LED resistor between its feed and ground
    // must not ground the whole tail feed
    if (b.kind === "resistor") return this.mode === "gnd" ? [] : c.pins.filter((p: string) => p !== pin);
    const out: string[] = [];
    const pairs = (closed: [string, string][]) => {
      for (const [a, z] of closed) { if (a === ep) out.push(full(z)); if (z === ep) out.push(full(a)); }
    };
    if (b.kind === "relay") {
      // the coil passes a feed through to the ECU side (a meter reads battery voltage there until it switches)
      if (this.mode === "live" && (b.coil || []).includes(ep)) b.coil.filter((p: string) => p !== ep).forEach((p: string) => out.push(full(p)));
      for (const sw of b.switches) {
        const cont: string[] = rel[cid] ? sw.no : sw.nc;
        if (sw.common === ep) cont.forEach(p => out.push(full(p)));
        if (cont.includes(ep)) out.push(full(sw.common));
      }
    } else if (b.positions) {
      const want = this.ovr[cid] || (this.state ? KEYPOS[this.state] : "LOCK");
      const pos = b.positions.find((p: any) => p.name === want);
      if (pos) pairs(pos.closed);
    } else if (!b.tables) {
      b.switches.forEach((sw: any, k: number) => {
        const closed = switchClosed(sw, this.ovr[`${cid}@${k}`] || this.ovr[cid]);
        if (sw.common === ep) closed.forEach(p => out.push(full(p)));
        if (closed.includes(ep)) out.push(full(sw.common));
      });
    }
    (b.tables || []).forEach((tb: any, ti: number) => {
      const rest = tb.positions.find((p: any) => REST.test(p.name));
      const want = this.ovr[`${cid}#${ti}`] || (rest ? rest.name : null);
      const pos = tb.positions.find((p: any) => p.name === want);
      if (pos) pairs(pos.closed);
    });
    return out.filter(p => G.nodes[p]);
  }

  spread(seeds: string[], rel: Dict<boolean>, mode: "live" | "gnd", blocked?: Set<string>): Set<string> {
    this.mode = mode;
    const G = this.G, adj = this.m.adj;
    const seen = new Set(seeds.filter(x => G.nodes[x])), q = [...seen];
    while (q.length) {
      const cur = q.pop() as string, n = G.nodes[cur] || {};
      for (const [nx, ei] of adj[cur] || [])
        if (!seen.has(nx) && this.conducts(ei) && !(blocked && blocked.has(nx))) { seen.add(nx); q.push(nx); }
      if (n.kind === "pin" && !PASS.has(n.ctype))
        for (const nx of this.deviceLinks(n.connector, cur, rel))
          if (!seen.has(nx) && !(blocked && blocked.has(nx))) { seen.add(nx); q.push(nx); }
    }
    return seen;
  }

  /* repair manual sections written for one variant (graph.section_variants, from wired/sim.py) */
  sectionApplies(system: string): boolean { return sectionApplies(this.G, system, this.options); }

  pinInCar(pid: string): boolean {
    const mine = (this.m.adj[pid] || []).map(([, i]) => i);
    return !mine.length || mine.some(i => this.edgeOK(i));
  }

  /* the power chart's outputs on in this state (graph.components._power_states) */
  stateDrive(): string[] {
    const ps = this.G.components._power_states;
    if (!ps || !this.state || !ps.states) return [];
    const st = ps.states.find((x: any) => x.name === this.state);
    return st ? (st.drive || []).filter((d: string) => !(this.noEcu && (st.ecu || []).includes(d))) : [];
  }

  /* what the repair manual's test values say the units do with their own pins in this state */
  ecuRules() {
    const src: string[] = [], gnd: string[] = [], sink: string[] = [];
    this.ruled = {}; this.pullups = [];
    const coil = new Set(this.m.ecuOutputs.map(o => o.driver));
    for (const [pid, r] of Object.entries(this.G.ecu_rules || {}) as [string, any][]) {
      if (this.ovr["drive:" + pid] || !this.G.nodes[pid] || !this.pinInCar(pid)) continue;
      if (r.pullup) this.pullups.push(pid);
      else if (r.gnd) gnd.push(pid);
      else if (!this.noEcu && this.state && this.sectionApplies(r.system)) {
        const lvl = (r.drive || {})[this.state];
        // a relay-coil output: "high" may be sourcing it or just the coil's pull-up, so it goes with the coil drivers
        if (lvl && coil.has(pid)) this.ruled[pid] = lvl;
        else if (lvl === "high") src.push(pid); else if (lvl === "low") sink.push(pid);
      }
    }
    return { src, gnd, sink };
  }

  /* internal grounds first; then an output the manual reads high that nothing in the wiring feeds is the unit
     sourcing it, and one read low that the wiring pulls up is the unit sinking it (a low-side driver) */
  run(): Result {
    const r = this.ecuRules();
    const ruled = Object.keys(this.ruled);
    const first = this.solve([], r.gnd, new Set([...r.gnd, ...ruled]));
    const feed = r.src.filter(p => !first.live.has(p)), pulled = r.sink.filter(p => first.live.has(p));
    if (!feed.length && !pulled.length) return first;
    return this.solve(feed, r.gnd.concat(pulled), new Set([...r.gnd, ...feed, ...pulled, ...ruled]));
  }

  solve(ecuSrc: string[], ecuGnd: string[], manual: Set<string>): Result {
    const G = this.G, rel: Dict<boolean> = {}, why: Dict<string> = {};
    // overrides are final; every other relay pulls in from its coil
    for (const c of this.m.relays) if (c.id in this.hand) { rel[c.id] = this.hand[c.id] === "on"; why[c.id] = "override"; }
    const driven = (lvl: string) => Object.entries(this.ovr).filter(([k, v]) => k.startsWith("drive:") && v === lvl).map(([k]) => k.slice(6));
    const baseG = this.m.grounds.concat(driven("low"), ecuGnd);
    const baseS = (G.sources || []).concat(driven("high"), ecuSrc);
    // an output switching a relay coil sources it when the coil's far end is grounded and sinks it when that's
    // live; the manual's reading (where it has one) says which the unit does now, else the power chart's outputs
    // (and outputs you trigger, "auto") do either
    const allow: Dict<string> = {};
    for (const d of driven("auto")) allow[d] = "both";
    for (const d of this.stateDrive()) if (!this.ovr["drive:" + d] && !(d in this.ruled)) allow[d] = "both";
    for (const [d, lvl] of Object.entries(this.ruled)) allow[d] = lvl === "high" ? "src" : "gnd";
    const autoPins = new Set(Object.keys(allow));
    const autos = ([] as { d: string; o: EcuOutput; a: string }[]).concat(...[...autoPins].map(d =>
      this.m.ecuOutputs.filter(x => x.driver === d).map(o => ({ d, o, a: allow[d] }))));
    // the body ECU's (and flasher's) reaction to the switches it reads: assumed usual rules, wired/logic.py
    const logic = this.noEcu ? [] : (G.ecu_logic || []);
    let live = new Set<string>(), gnd = new Set<string>(), it = 0;
    let lSink: string[] = [], lFeed: string[] = [], lRel = new Map<string, string>(), actIdx: number[] = [];
    for (; it < 16; it++) {
      const srcs = baseS.concat(autos.filter(a => a.a !== "gnd" && gnd.has(a.o.otherPin) && !live.has(a.o.otherPin)).map(a => a.d));
      const grounds = baseG.concat(autos.filter(a => a.a !== "src" && live.has(a.o.otherPin)).map(a => a.d), lSink);
      const prevL = live.size, prevG = gnd.size;
      gnd = this.spread(grounds, rel, "gnd");
      live = this.spread(srcs.concat(this.pullups.filter(p => !gnd.has(p)), lFeed), rel, "live", gnd);
      const raw = (r: any) => (!r.any_gnd.length || r.any_gnd.some((p: string) => gnd.has(p)))
        && r.all_gnd.every((p: string) => gnd.has(p)) && (r.all_live || []).every((p: string) => live.has(p))
        && (!r.when || this.inputs[r.when[0]] === r.when[1]) && (!r.states || r.states.includes(this.state));
      // a timed rule follows its gate (blinking, a pulse, a timer, a delay) when there's a timeline
      actIdx = logic.map((r: any, i: number) => i).filter((i: number) =>
        this.gates && logic[i].timing && i in this.gates ? this.gates[i] : raw(logic[i]));
      const act = actIdx.map((i: number) => logic[i]);
      lSink = ([] as string[]).concat(...act.map((r: any) => r.sink));
      lFeed = ([] as string[]).concat(...act.map((r: any) => r.feed || []));
      lRel = new Map();
      for (const r of act) for (const x of r.relays) lRel.set(x, r.label);
      let changed = false;
      for (const c of this.m.relays) {
        if (why[c.id] === "override") continue;
        const [a, z] = (c.behavior.coil || []).map((p: string) => `${c.id}-${p}`);
        const on = lRel.has(c.id) || !!(a && z && ((live.has(a) && gnd.has(z)) || (live.has(z) && gnd.has(a))));
        const w = lRel.has(c.id) ? `body ECU: ${lRel.get(c.id)} (assumed)` : "coil";
        if (!!rel[c.id] !== on || (on && why[c.id] !== w)) {
          if (!!rel[c.id] !== on) changed = true;
          rel[c.id] = on; why[c.id] = w;
        }
      }
      if (!changed && live.size === prevL && gnd.size === prevG && lSink.every(p => gnd.has(p)) && lFeed.every(p => live.has(p))) break;
    }
    const liveEdges = new Set<number>();
    G.edges.forEach((e, i) => { if (live.has(e.a) && live.has(e.b) && this.conducts(i)) liveEdges.add(i); });
    return { live, gnd, rel, why, liveEdges, autoPins, manual, logic: actIdx, iterations: it + 1 };
  }
}

export function simulate(m: Model, cfg: Config): Result {
  if (!cfg.timeline) return new Run(m, cfg).run();
  const { state, inputs } = at(cfg, cfg.timeline.now);
  return new Run(m, { ...cfg, state, inputs, gates: timedGates(m, cfg).gates }).run();
}

/* state and inputs at time t: the events up to then, applied in order (with no events, cfg's own) */
function at(cfg: Config, t: number) {
  const evs = [...(cfg.timeline as Timeline).events].sort((a, b) => a.t - b.t);
  let state: string | null = evs.length ? null : (cfg.state || null);
  let inputs: Dict<string> = evs.length ? {} : { ...(cfg.inputs || {}) };
  for (const e of evs) {
    if (e.t > t) break;
    if (e.state !== undefined) state = e.state;
    if (e.inputs) inputs = { ...inputs, ...e.inputs };
  }
  for (const k of Object.keys(inputs)) if (!inputs[k]) delete inputs[k];
  return { state, inputs };
}

/* When each timed rule acts at timeline.now, and how long until one of them changes (for a viewer's clock).
   Conditions only change at events, so each event is simulated once (without timing) to see which rules'
   conditions hold from then on; those snapshots are kept on the model. */
export function timedGates(m: Model, cfg: Config): { gates: Dict<boolean>; next: number | null } {
  const tl = cfg.timeline as Timeline, logic = m.G.ecu_logic || [];
  const timed = logic.map((r: any, i: number) => i).filter((i: number) => logic[i].timing);
  const gates: Dict<boolean> = {};
  if (!timed.length) return { gates, next: null };
  const times = [...new Set([0, ...tl.events.map(e => e.t)])].filter(t => t <= tl.now).sort((a, b) => a - b);
  const cache = ((m as any)._raw = (m as any)._raw || new Map<string, Set<number>>());
  const rawAt = times.map(t => {
    const { state, inputs } = at(cfg, t);
    const key = JSON.stringify([state, inputs, cfg.options || {}, cfg.overrides || {}, !!cfg.noEcu]);
    if (!cache.has(key)) {
      if (cache.size > 200) cache.clear();
      cache.set(key, new Set(new Run(m, { ...cfg, state, inputs, timeline: undefined, gates: undefined }).run().logic));
    }
    return cache.get(key) as Set<number>;
  });
  const now = tl.now;
  let next: number | null = null;
  const soon = (dt: number) => { if (dt > 1e-9 && (next === null || dt < next)) next = dt; };
  for (const i of timed) {
    const tm = logic[i].timing;
    // when its condition last came on, and last went off (before now)
    let rise: number | null = null, fall: number | null = null, on = false;
    for (let k = 0; k < rawAt.length; k++) {
      const v = rawAt[k].has(i);
      if (v && !on) rise = times[k];
      if (!v && on) fall = times[k];
      on = v;
    }
    let g = false;
    if (tm.kind === "blink") {
      const per = tm.period || 0.8, duty = tm.duty || 0.5;
      if (on && rise !== null) {
        const ph = ((now - rise) % per + per) % per;
        g = ph < per * duty;
        soon(g ? per * duty - ph : per - ph);
      }
    } else if (tm.kind === "pulse" || tm.kind === "timer") {
      g = on && rise !== null && now - rise < tm.s;
      if (g && rise !== null) soon(tm.s - (now - rise));
    } else if (tm.kind === "hold") {
      g = on || (fall !== null && now - fall < tm.s);
      if (!on && g && fall !== null) soon(tm.s - (now - fall));
    } else g = on;
    gates[i] = g;
  }
  return { gates, next };
}

/* What a fuse protects: what loses its feed when it blows, in the power states given (default OFF, ACC, ON,
   RUN), with the switches and driver inputs as set. A part counts when any of its pins loses its feed; parts
   behind a relay the fuse feeds (or whose coil it feeds) count too. */
export interface Protects { fuse: string; states: Dict<string[]>; parts: Dict<string[]> }
export function protects(m: Model, cfg: Config, fuse: string, states?: string[]): Protects {
  const G = m.G, out: Protects = { fuse, states: {}, parts: {} };
  const skip = (cid: string) => !cid || cid === fuse || ["jb", "joint", "junction"].includes((G.components[cid] || {}).type);
  for (const st of states || ["OFF", "ACC", "ON", "RUN"]) {
    const a = simulate(m, { ...cfg, state: st });
    const b = simulate(m, { ...cfg, state: st, overrides: { ...(cfg.overrides || {}), [fuse]: "blown" } });
    const lost: string[] = [];
    a.live.forEach(p => { if (!b.live.has(p) && (G.nodes[p] || {}).kind === "pin") lost.push(p); });
    out.states[st] = lost.sort();
    for (const p of lost) {
      const cid = G.nodes[p].connector;
      if (skip(cid)) continue;
      (out.parts[cid] = out.parts[cid] || []);
      if (!out.parts[cid].includes(st)) out.parts[cid].push(st);
    }
  }
  return out;
}

/* for Python: plain lists in, plain lists out */
export function protectsJSON(m: Model, cfg: Config, fuse: string, states?: string[]): string {
  return JSON.stringify(protects(m, cfg, fuse, states));
}

export function simulateJSON(m: Model, cfg: Config): string {
  const r = simulate(m, cfg);
  return JSON.stringify({
    logic: r.logic,
    live: [...r.live].sort(), gnd: [...r.gnd].sort(), rel: r.rel, why: r.why, manual: [...r.manual].sort(),
    autoPins: [...r.autoPins].sort(),
  });
}
