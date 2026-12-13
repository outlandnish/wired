"use strict";
var WiredSim = (() => {
  var __defProp = Object.defineProperty;
  var __getOwnPropDesc = Object.getOwnPropertyDescriptor;
  var __getOwnPropNames = Object.getOwnPropertyNames;
  var __hasOwnProp = Object.prototype.hasOwnProperty;
  var __export = (target, all) => {
    for (var name in all)
      __defProp(target, name, { get: all[name], enumerable: true });
  };
  var __copyProps = (to, from, except, desc) => {
    if (from && typeof from === "object" || typeof from === "function") {
      for (let key of __getOwnPropNames(from))
        if (!__hasOwnProp.call(to, key) && key !== except)
          __defProp(to, key, { get: () => from[key], enumerable: !(desc = __getOwnPropDesc(from, key)) || desc.enumerable });
    }
    return to;
  };
  var __toCommonJS = (mod) => __copyProps(__defProp({}, "__esModule", { value: true }), mod);

  // src/index.ts
  var index_exports = {};
  __export(index_exports, {
    Car: () => Car,
    canvasModel: () => canvasModel,
    canvasModelJSON: () => canvasModelJSON,
    car: () => car,
    ecuOutputs: () => ecuOutputs,
    edgeOK: () => edgeOK,
    focusInput: () => focusInput,
    inputOverrides: () => inputOverrides,
    layoutDevice: () => layoutDevice,
    layoutInput: () => layoutInput,
    liveNets: () => liveNets,
    model: () => model,
    pinLabel: () => pinLabel,
    protects: () => protects,
    protectsJSON: () => protectsJSON,
    sectionApplies: () => sectionApplies,
    simulate: () => simulate,
    simulateJSON: () => simulateJSON,
    switchClosed: () => switchClosed,
    systemApplies: () => systemApplies,
    systemsOverview: () => systemsOverview,
    timedGates: () => timedGates
  });

  // src/util.ts
  var PASS = /* @__PURE__ */ new Set(["jb", "joint", "junction"]);
  var num = (a, b) => a.localeCompare(b, void 0, { numeric: true });
  var uniq = (xs) => [...new Set(xs)];
  var splitSystems = (title) => uniq((title || "").split(" / ").map((s) => s.trim()).filter(Boolean));

  // src/sim.ts
  var KEYPOS = { OFF: "LOCK", ACC: "ACC", ON: "ON", START: "START", RUN: "ON" };
  var REST = /^(off|free|lock)$/i;
  function model(G) {
    const adj = {};
    G.edges.forEach((e, i) => {
      (adj[e.a] = adj[e.a] || []).push([e.b, i]);
      (adj[e.b] = adj[e.b] || []).push([e.a, i]);
    });
    return {
      G,
      adj,
      relays: Object.values(G.components).filter((c) => c.behavior && c.behavior.kind === "relay"),
      grounds: Object.keys(G.nodes).filter((k) => G.nodes[k].kind === "ground"),
      ecuOutputs: findEcuOutputs(G)
    };
  }
  function findEcuOutputs(G) {
    const out = [];
    for (const c of Object.values(G.components)) {
      const b = c.behavior;
      if (c.type !== "relay" || !b || b.kind !== "relay" || (b.coil || []).length !== 2) continue;
      for (const [p, ds] of Object.entries(b.coil_drivers || {})) {
        if (ds.filter((d) => !d.startsWith("RELAY:")).length > 4) continue;
        for (const d of ds) {
          const dn = G.nodes[d] || {}, dc = G.components[dn.connector] || {};
          if (dn.kind !== "pin" || !["part", "junction"].includes(dc.type) || !dn.func || dc.behavior) continue;
          out.push({ relay: c.id, coilPin: `${c.id}-${p}`, otherPin: `${c.id}-${b.coil.find((x) => x !== p)}`, driver: d });
        }
      }
    }
    return out.sort((a, b) => num(a.relay, b.relay) || num(a.driver, b.driver));
  }
  function sectionApplies(G, system, options) {
    return (G.section_variants || []).every(([rx, flags, f, v]) => !(new RegExp(rx, flags).test(system || "") && f in options && options[f] !== v));
  }
  function ecuOutputs(m) {
    return m.ecuOutputs;
  }
  function edgeOK(m, options, ei) {
    for (const [f, v] of m.G.edges[ei].cond || []) if (f in options && options[f] !== v) return false;
    return true;
  }
  function inputOverrides(G, inputs, state) {
    const out = {};
    for (const inp of G.inputs || []) {
      const s = inputs[inp.id] || (inp.by_state || {})[state || ""] || inp.default;
      for (const p of inp.parts) {
        const kv = p.map[s];
        if (kv) out[kv[0]] = kv[1];
      }
    }
    return out;
  }
  function switchClosed(sw, st) {
    const all = [...sw.no || [], ...sw.nc || [], ...sw.reach || []];
    if (st === "closed") return all;
    if (st === "open") return [];
    if (st === "pressed") return sw.no || [];
    if (st && st.startsWith("to:")) return all.includes(st.slice(3)) ? [st.slice(3)] : [];
    return [...sw.nc || [], ...sw.at_rest || []];
  }
  var Run = class {
    // unit inputs pulled up inside: high unless something grounds them
    constructor(m, cfg) {
      this.m = m;
      this.mode = "live";
      this.ruled = {};
      // relay-coil outputs the manual sets in this state: pin -> high / low
      this.pullups = [];
      this.G = m.G;
      this.options = cfg.options || {};
      this.hand = cfg.overrides || {};
      this.state = cfg.state || null;
      this.inputs = cfg.inputs || {};
      this.noEcu = !!cfg.noEcu;
      this.gates = cfg.gates || null;
      this.ovr = { ...inputOverrides(this.G, this.inputs, this.state), ...this.hand };
    }
    edgeOK(ei) {
      return edgeOK(this.m, this.options, ei);
    }
    conducts(ei) {
      const e = this.G.edges[ei];
      if (!this.edgeOK(ei) || e.kind === "drain") return false;
      if (e.kind === "internal") {
        const a = this.G.nodes[e.a] || {}, z = this.G.nodes[e.b] || {};
        return PASS.has(a.ctype) || PASS.has(z.ctype);
      }
      return true;
    }
    /* which other pins of a device current passes to from `pin`, now */
    deviceLinks(cid, pin, rel) {
      const G = this.G, c = G.components[cid];
      if (!c) return [];
      const ep = pin.slice(pin.lastIndexOf("-") + 1), full = (p) => `${cid}-${p}`;
      if (c.type === "fuse") return this.ovr[cid] === "blown" ? [] : c.pins.filter((p) => p !== pin);
      const b = c.behavior;
      if (!b) return this.mode !== "live" ? [] : c.load ? c.pins.filter((p) => p !== pin) : [].concat(...(c.passes || []).filter((pr) => pr.includes(pin))).filter((q) => q !== pin);
      if (b.kind === "diode") return this.mode === "live" && ep === "A" ? [full("K")] : [];
      if (b.kind === "resistor") return this.mode === "gnd" ? [] : c.pins.filter((p) => p !== pin);
      const out = [];
      const pairs = (closed) => {
        for (const [a, z] of closed) {
          if (a === ep) out.push(full(z));
          if (z === ep) out.push(full(a));
        }
      };
      if (b.kind === "relay") {
        if (this.mode === "live" && (b.coil || []).includes(ep)) b.coil.filter((p) => p !== ep).forEach((p) => out.push(full(p)));
        for (const sw of b.switches) {
          const cont = rel[cid] ? sw.no : sw.nc;
          if (sw.common === ep) cont.forEach((p) => out.push(full(p)));
          if (cont.includes(ep)) out.push(full(sw.common));
        }
      } else if (b.positions) {
        const want = this.ovr[cid] || (this.state ? KEYPOS[this.state] : "LOCK");
        const pos = b.positions.find((p) => p.name === want);
        if (pos) pairs(pos.closed);
      } else if (!b.tables) {
        b.switches.forEach((sw, k) => {
          const closed = switchClosed(sw, this.ovr[`${cid}@${k}`] || this.ovr[cid]);
          if (sw.common === ep) closed.forEach((p) => out.push(full(p)));
          if (closed.includes(ep)) out.push(full(sw.common));
        });
      }
      (b.tables || []).forEach((tb, ti) => {
        const rest = tb.positions.find((p) => REST.test(p.name));
        const want = this.ovr[`${cid}#${ti}`] || (rest ? rest.name : null);
        const pos = tb.positions.find((p) => p.name === want);
        if (pos) pairs(pos.closed);
      });
      return out.filter((p) => G.nodes[p]);
    }
    spread(seeds, rel, mode, blocked) {
      this.mode = mode;
      const G = this.G, adj = this.m.adj;
      const seen = new Set(seeds.filter((x) => G.nodes[x])), q = [...seen];
      while (q.length) {
        const cur = q.pop(), n = G.nodes[cur] || {};
        for (const [nx, ei] of adj[cur] || [])
          if (!seen.has(nx) && this.conducts(ei) && !(blocked && blocked.has(nx))) {
            seen.add(nx);
            q.push(nx);
          }
        if (n.kind === "pin" && !PASS.has(n.ctype)) {
          for (const nx of this.deviceLinks(n.connector, cur, rel))
            if (!seen.has(nx) && !(blocked && blocked.has(nx))) {
              seen.add(nx);
              q.push(nx);
            }
        }
      }
      return seen;
    }
    /* repair manual sections written for one variant (graph.section_variants, from wired/sim.py) */
    sectionApplies(system) {
      return sectionApplies(this.G, system, this.options);
    }
    pinInCar(pid) {
      const mine = (this.m.adj[pid] || []).map(([, i]) => i);
      return !mine.length || mine.some((i) => this.edgeOK(i));
    }
    /* the power chart's outputs on in this state (graph.components._power_states) */
    stateDrive() {
      const ps = this.G.components._power_states;
      if (!ps || !this.state || !ps.states) return [];
      const st = ps.states.find((x) => x.name === this.state);
      return st ? (st.drive || []).filter((d) => !(this.noEcu && (st.ecu || []).includes(d))) : [];
    }
    /* what the repair manual's test values say the units do with their own pins in this state */
    ecuRules() {
      const src = [], gnd = [], sink = [];
      this.ruled = {};
      this.pullups = [];
      const coil = new Set(this.m.ecuOutputs.map((o) => o.driver));
      for (const [pid, r] of Object.entries(this.G.ecu_rules || {})) {
        if (this.ovr["drive:" + pid] || !this.G.nodes[pid] || !this.pinInCar(pid)) continue;
        if (r.pullup) this.pullups.push(pid);
        else if (r.gnd) gnd.push(pid);
        else if (!this.noEcu && this.state && this.sectionApplies(r.system)) {
          const lvl = (r.drive || {})[this.state];
          if (lvl && coil.has(pid)) this.ruled[pid] = lvl;
          else if (lvl === "high") src.push(pid);
          else if (lvl === "low") sink.push(pid);
        }
      }
      return { src, gnd, sink };
    }
    /* internal grounds first; then an output the manual reads high that nothing in the wiring feeds is the unit
       sourcing it, and one read low that the wiring pulls up is the unit sinking it (a low-side driver) */
    run() {
      const r = this.ecuRules();
      const ruled = Object.keys(this.ruled);
      const first = this.solve([], r.gnd, /* @__PURE__ */ new Set([...r.gnd, ...ruled]));
      const feed = r.src.filter((p) => !first.live.has(p)), pulled = r.sink.filter((p) => first.live.has(p));
      if (!feed.length && !pulled.length) return first;
      return this.solve(feed, r.gnd.concat(pulled), /* @__PURE__ */ new Set([...r.gnd, ...feed, ...pulled, ...ruled]));
    }
    solve(ecuSrc, ecuGnd, manual) {
      const G = this.G, rel = {}, why = {};
      for (const c of this.m.relays) if (c.id in this.hand) {
        rel[c.id] = this.hand[c.id] === "on";
        why[c.id] = "override";
      }
      const driven = (lvl) => Object.entries(this.ovr).filter(([k, v]) => k.startsWith("drive:") && v === lvl).map(([k]) => k.slice(6));
      const baseG = this.m.grounds.concat(driven("low"), ecuGnd);
      const baseS = (G.sources || []).concat(driven("high"), ecuSrc);
      const allow = {};
      for (const d of driven("auto")) allow[d] = "both";
      for (const d of this.stateDrive()) if (!this.ovr["drive:" + d] && !(d in this.ruled)) allow[d] = "both";
      for (const [d, lvl] of Object.entries(this.ruled)) allow[d] = lvl === "high" ? "src" : "gnd";
      const autoPins = new Set(Object.keys(allow));
      const autos = [].concat(...[...autoPins].map((d) => this.m.ecuOutputs.filter((x) => x.driver === d).map((o) => ({ d, o, a: allow[d] }))));
      const logic = this.noEcu ? [] : G.ecu_logic || [];
      let live = /* @__PURE__ */ new Set(), gnd = /* @__PURE__ */ new Set(), it = 0;
      let lSink = [], lFeed = [], lRel = /* @__PURE__ */ new Map(), actIdx = [];
      for (; it < 16; it++) {
        const srcs = baseS.concat(autos.filter((a) => a.a !== "gnd" && gnd.has(a.o.otherPin) && !live.has(a.o.otherPin)).map((a) => a.d));
        const grounds = baseG.concat(autos.filter((a) => a.a !== "src" && live.has(a.o.otherPin)).map((a) => a.d), lSink);
        const prevL = live.size, prevG = gnd.size;
        gnd = this.spread(grounds, rel, "gnd");
        live = this.spread(srcs.concat(this.pullups.filter((p) => !gnd.has(p)), lFeed), rel, "live", gnd);
        const raw = (r) => (!r.any_gnd.length || r.any_gnd.some((p) => gnd.has(p))) && r.all_gnd.every((p) => gnd.has(p)) && (r.all_live || []).every((p) => live.has(p)) && (!r.when || this.inputs[r.when[0]] === r.when[1]) && (!r.states || r.states.includes(this.state));
        actIdx = logic.map((r, i) => i).filter((i) => this.gates && logic[i].timing && i in this.gates ? this.gates[i] : raw(logic[i]));
        const act = actIdx.map((i) => logic[i]);
        lSink = [].concat(...act.map((r) => r.sink));
        lFeed = [].concat(...act.map((r) => r.feed || []));
        lRel = /* @__PURE__ */ new Map();
        for (const r of act) for (const x of r.relays) lRel.set(x, r.label);
        let changed = false;
        for (const c of this.m.relays) {
          if (why[c.id] === "override") continue;
          const [a, z] = (c.behavior.coil || []).map((p) => `${c.id}-${p}`);
          const on = lRel.has(c.id) || !!(a && z && (live.has(a) && gnd.has(z) || live.has(z) && gnd.has(a)));
          const w = lRel.has(c.id) ? `body ECU: ${lRel.get(c.id)} (assumed)` : "coil";
          if (!!rel[c.id] !== on || on && why[c.id] !== w) {
            if (!!rel[c.id] !== on) changed = true;
            rel[c.id] = on;
            why[c.id] = w;
          }
        }
        if (!changed && live.size === prevL && gnd.size === prevG && lSink.every((p) => gnd.has(p)) && lFeed.every((p) => live.has(p))) break;
      }
      const liveEdges = /* @__PURE__ */ new Set();
      G.edges.forEach((e, i) => {
        if (live.has(e.a) && live.has(e.b) && this.conducts(i)) liveEdges.add(i);
      });
      return { live, gnd, rel, why, liveEdges, autoPins, manual, logic: actIdx, iterations: it + 1 };
    }
  };
  function simulate(m, cfg) {
    if (!cfg.timeline) return new Run(m, cfg).run();
    const { state, inputs } = at(cfg, cfg.timeline.now);
    return new Run(m, { ...cfg, state, inputs, gates: timedGates(m, cfg).gates }).run();
  }
  function at(cfg, t) {
    const evs = [...cfg.timeline.events].sort((a, b) => a.t - b.t);
    let state = evs.length ? null : cfg.state || null;
    let inputs = evs.length ? {} : { ...cfg.inputs || {} };
    for (const e of evs) {
      if (e.t > t) break;
      if (e.state !== void 0) state = e.state;
      if (e.inputs) inputs = { ...inputs, ...e.inputs };
    }
    for (const k of Object.keys(inputs)) if (!inputs[k]) delete inputs[k];
    return { state, inputs };
  }
  function timedGates(m, cfg) {
    const tl = cfg.timeline, logic = m.G.ecu_logic || [];
    const timed = logic.map((r, i) => i).filter((i) => logic[i].timing);
    const gates = {};
    if (!timed.length) return { gates, next: null };
    const times = [.../* @__PURE__ */ new Set([0, ...tl.events.map((e) => e.t)])].filter((t) => t <= tl.now).sort((a, b) => a - b);
    const cache = m._raw = m._raw || /* @__PURE__ */ new Map();
    const rawAt = times.map((t) => {
      const { state, inputs } = at(cfg, t);
      const key = JSON.stringify([state, inputs, cfg.options || {}, cfg.overrides || {}, !!cfg.noEcu]);
      if (!cache.has(key)) {
        if (cache.size > 200) cache.clear();
        cache.set(key, new Set(new Run(m, { ...cfg, state, inputs, timeline: void 0, gates: void 0 }).run().logic));
      }
      return cache.get(key);
    });
    const now = tl.now;
    let next = null;
    const soon = (dt) => {
      if (dt > 1e-9 && (next === null || dt < next)) next = dt;
    };
    for (const i of timed) {
      const tm = logic[i].timing;
      let rise = null, fall = null, on = false;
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
        g = on || fall !== null && now - fall < tm.s;
        if (!on && g && fall !== null) soon(tm.s - (now - fall));
      } else g = on;
      gates[i] = g;
    }
    return { gates, next };
  }
  function protects(m, cfg, fuse, states) {
    const G = m.G, out = { fuse, states: {}, parts: {} };
    const skip = (cid) => !cid || cid === fuse || ["jb", "joint", "junction"].includes((G.components[cid] || {}).type);
    for (const st of states || ["OFF", "ACC", "ON", "RUN"]) {
      const a = simulate(m, { ...cfg, state: st });
      const b = simulate(m, { ...cfg, state: st, overrides: { ...cfg.overrides || {}, [fuse]: "blown" } });
      const lost = [];
      a.live.forEach((p) => {
        if (!b.live.has(p) && (G.nodes[p] || {}).kind === "pin") lost.push(p);
      });
      out.states[st] = lost.sort();
      for (const p of lost) {
        const cid = G.nodes[p].connector;
        if (skip(cid)) continue;
        out.parts[cid] = out.parts[cid] || [];
        if (!out.parts[cid].includes(st)) out.parts[cid].push(st);
      }
    }
    return out;
  }
  function protectsJSON(m, cfg, fuse, states) {
    return JSON.stringify(protects(m, cfg, fuse, states));
  }
  function simulateJSON(m, cfg) {
    const r = simulate(m, cfg);
    return JSON.stringify({
      logic: r.logic,
      live: [...r.live].sort(),
      gnd: [...r.gnd].sort(),
      rel: r.rel,
      why: r.why,
      manual: [...r.manual].sort(),
      autoPins: [...r.autoPins].sort()
    });
  }

  // src/query.ts
  var STATES = ["OFF", "ACC", "ON", "START", "RUN"];
  var Car = class {
    constructor(G) {
      this._supply = null;
      this._devices = null;
      this.G = G;
      this.m = model(G);
    }
    // ---------------------------------------------------------------- basics
    get car() {
      return this.G.car || {};
    }
    options(s) {
      return s && s.options || this.car;
    }
    node(id) {
      return this.G.nodes[id];
    }
    comp(id) {
      return this.G.components[id];
    }
    unitOf(pin) {
      const n = this.node(pin) || {}, c = this.comp(n.connector);
      return c ? c.name || c.id : "";
    }
    nameOf(pin) {
      const n = this.node(pin) || {};
      return n.func || n.sm && n.sm.symbol || "";
    }
    pinRef(pin) {
      const r = { pin, unit: this.unitOf(pin) };
      const nm = this.nameOf(pin);
      if (nm) r.name = nm;
      return r;
    }
    devices() {
      if (this._devices) return this._devices;
      const d = {};
      for (const c of Object.values(this.G.components))
        if ((c.type === "part" || c.type === "junction") && c.pins) (d[c.name || c.id] = d[c.name || c.id] || []).push(c.id);
      for (const k in d) d[k].sort(num);
      return this._devices = d;
    }
    isStop(id) {
      const n = this.node(id) || {};
      return n.kind === "ground" || n.kind === "shield" || n.kind === "ref" && !n.link || n.kind === "pin" && !PASS.has(n.ctype);
    }
    /* the wires from a pin to the pins they end at, through splices, J/B pins, joints and in-line connectors */
    net(start, opts, anyVariant = false) {
      const seen = /* @__PURE__ */ new Set([start]), edges = /* @__PURE__ */ new Set(), ends = [], via = [], q = [start];
      while (q.length) {
        const c = q.shift();
        for (const [nx, ei] of this.m.adj[c] || []) {
          if (!anyVariant && !edgeOK(this.m, opts, ei)) continue;
          edges.add(ei);
          if (seen.has(nx)) continue;
          seen.add(nx);
          if (this.isStop(nx)) ends.push(nx);
          else {
            q.push(nx);
            if ((this.node(nx) || {}).kind === "pin") via.push(nx);
          }
        }
      }
      return { ends, via, edges };
    }
    colours(es) {
      return uniq([...es].map((i) => this.G.edges[i].color).filter(Boolean)).sort();
    }
    pages(es) {
      return uniq([...es].map((i) => this.G.edges[i].page)).sort((a, b) => a - b);
    }
    endName(id) {
      const n = this.node(id) || {};
      if (n.kind === "pin") return this.pinRef(id);
      if (n.kind === "ground") return { ground: id };
      if (n.kind === "ref") return { reference: n.label || id, note: "continues on another system's page" };
      return { point: id, kind: n.kind };
    }
    // ---------------------------------------------------------------- find
    find(query, limit = 15) {
      const q = query.trim().toLowerCase(), toks = q.split(/\s+/).filter(Boolean);
      const match = (s) => toks.every((t) => s.toLowerCase().includes(t));
      const exact = (s) => s.toLowerCase().replace(/ /g, "") === q.replace(/ /g, "");
      const out = {};
      const devs = Object.entries(this.devices()).filter(([n]) => match(n));
      if (devs.length) out.devices = devs.slice(0, limit).map(([name, conns]) => ({ name, connectors: conns }));
      const comps = Object.values(this.G.components).filter((c) => c.type !== "meta" && c.pins && match(`${c.id} ${c.name || ""} ${c.type}`)).sort((a, b) => (exact(b.id) ? 1 : 0) - (exact(a.id) ? 1 : 0) || num(a.id, b.id));
      if (comps.length) out.parts = comps.slice(0, limit).map((c) => ({ id: c.id, name: c.name, type: c.type }));
      if (comps.length > limit) out.more_parts = comps.length - limit;
      const pins = Object.values(this.G.nodes).filter((n) => n.kind === "pin" && (n.id.toLowerCase() === q || q.includes("-") && n.id.toLowerCase().startsWith(q) || n.func && exact(n.func) || n.sm && n.sm.symbol && exact(n.sm.symbol)));
      if (pins.length) out.pins = pins.sort((a, b) => num(a.id, b.id)).slice(0, limit * 2).map((n) => this.pinRef(n.id));
      const descs = Object.values(this.G.nodes).filter((n) => n.kind === "pin" && n.sm && n.sm.desc && match(n.sm.desc) && !pins.includes(n));
      if (descs.length) out.pins_described_as = descs.slice(0, limit).map((n) => ({ ...this.pinRef(n.id), description: n.sm.desc }));
      const terms = Object.entries(this.G.terms || {}).filter(([k, v]) => exact(k) || match(v.words || ""));
      if (terms.length) out.terms = terms.slice(0, limit).map(([k, v]) => ({ term: k, means: v.words, source: "repair manual" }));
      const systems = this.systems().filter((s) => match(s.system));
      if (systems.length) out.systems = systems.slice(0, limit);
      const buses = (this.G.buses || []).filter((b) => match(`${b.name} ${b.kind} ${(b.lines || []).join(" ")}`));
      if (buses.length) out.buses = buses.map((b) => ({ name: b.name, kind: b.kind, lines: b.lines, units: b.devices }));
      if (!Object.keys(out).length) out.nothing = `nothing matches "${query}"`;
      return out;
    }
    // ---------------------------------------------------------------- systems and pages
    systems() {
      const by = {};
      for (const [p, pg] of Object.entries(this.G.pages || {}))
        for (const s of splitSystems(pg.system)) (by[s] = by[s] || []).push(+p);
      return Object.entries(by).sort(([a], [b]) => a.localeCompare(b)).map(([system, pages]) => ({ system, pages: pages.sort((a, b) => a - b) }));
    }
    system(name) {
      const all = this.systems();
      const hit = all.find((s) => s.system.toLowerCase() === name.toLowerCase()) || all.find((s) => s.system.toLowerCase().includes(name.toLowerCase()));
      if (!hit) return { error: `no system called "${name}"`, systems: all.map((s) => s.system) };
      const parts = /* @__PURE__ */ new Set();
      for (const n of Object.values(this.G.nodes))
        if (n.kind === "pin" && (n.at || []).some((a) => hit.pages.includes(a[0]))) parts.add(n.connector);
      const list = [...parts].map((id) => this.comp(id)).filter(Boolean).sort((a, b) => num(a.id, b.id));
      const kind = (t) => list.filter((c) => c.type === t).map((c) => ({ id: c.id, name: c.name }));
      return {
        system: hit.system,
        pages: hit.pages,
        source: "wiring diagram",
        devices: uniq(list.filter((c) => c.type === "part").map((c) => c.name || c.id)).sort(),
        fuses: kind("fuse"),
        relays: kind("relay"),
        grounds: list.filter((c) => c.type === "ground").map((c) => c.id)
      };
    }
    // ---------------------------------------------------------------- one pin
    pin(id, s = {}) {
      const n = this.node(id);
      if (!n || n.kind !== "pin") return { error: `no pin "${id}"`, try: this.find(id, 5) };
      const opts = this.options(s), c = this.comp(n.connector) || {};
      const { ends, via, edges } = this.net(id, opts);
      const all = this.net(id, opts, true);
      const out = { pin: id, unit: c.name || c.id, connector: n.connector };
      if (n.func) out.name = n.func;
      if (n.sm) {
        out.repair_manual = {
          symbol: n.sm.symbol,
          description: n.sm.desc,
          io: n.sm.io || void 0,
          system: n.sm.system,
          page: n.sm.page,
          test_values: (n.sm.checks || []).map((k) => ({ condition: k.cond, value: k.value, measured_against: k.ref, variant: k.variant || void 0, page: k.page }))
        };
        if (n.func && n.sm.symbol && n.func.replace(/ /g, "") !== n.sm.symbol.replace(/ /g, ""))
          out.repair_manual.note = `the wiring diagram calls it ${n.func}`;
      }
      const term = (this.G.terms || {})[out.name || ""];
      if (term) out.name_means = term.words;
      const rule = (this.G.ecu_rules || {})[id];
      if (rule) out.unit_behaviour = rule.gnd ? "grounded inside the unit (from the repair manual's test values)" : "the unit drives it: " + Object.entries(rule.drive).map(([st, v]) => `${st} ${v}`).join(", ") + " (from the repair manual's test values)";
      out.wire_colours = this.colours(edges);
      out.connects_to = ends.map((e) => this.endName(e));
      if (via.length) out.passes_through = via.map((v) => this.pinRef(v));
      const hidden = all.ends.filter((e) => !ends.includes(e));
      if (hidden.length) out.only_with_other_options = hidden.map((e) => this.endName(e));
      out.pages = this.pages(edges);
      if (c.where) out.location = uniq(c.where.map((w) => w.area)).join(", ");
      const sup = this.supply()[id];
      if (sup) out.supply = sup;
      if ((this.G.conflicts || []).some((q) => q.pin === id)) out.open_question = "drawn in two colours on different pages; not yet answered";
      return out;
    }
    // ---------------------------------------------------------------- a part, or a device by name
    part(id, s = {}) {
      const devs = this.devices();
      const devName = Object.keys(devs).find((k) => k.toLowerCase() === id.toLowerCase());
      if (!this.comp(id) && devName && devs[devName].length > 1) return this.device(devName, s);
      const c = this.comp(id) || this.comp(id.toUpperCase());
      if (!c) return { error: `no part "${id}"`, try: this.find(id, 5) };
      const opts = this.options(s);
      const out = { id: c.id, name: c.name, type: c.type, source: "wiring diagram" };
      if (c.rating) out.rating = c.rating;
      if (c.box) out.box = c.box;
      if (c.where) out.location = c.where.map((w) => [w.area, w.what, w.box].filter(Boolean).join(" \xB7 "));
      if (c.fed_from) out.fed_from = c.fed_from.map((f) => f.name);
      if (c.powers_pages) out.powers_systems = uniq(c.powers_pages.flatMap((p) => splitSystems((this.G.pages[p] || {}).system)));
      if (c.behavior) out.behaviour = this.behaviour(c);
      out.pages = c.pages;
      if (c.name && devs[c.name] && devs[c.name].length > 1) out.device = { name: c.name, connectors: devs[c.name] };
      out.pins = c.pins.map((p) => {
        const r = { pin: p };
        const nm = this.nameOf(p);
        if (nm) r.name = nm;
        const sup = this.supply()[p];
        if (sup) r.supply = sup;
        const { ends } = this.net(p, opts);
        r.to = ends.slice(0, 6).map((e) => {
          const x = this.endName(e);
          return x.pin ? `${x.pin} ${x.unit}${x.name ? " " + x.name : ""}` : x.ground || x.reference || x.point;
        });
        if (ends.length > 6) r.more = ends.length - 6;
        return r;
      });
      return out;
    }
    device(name, s = {}) {
      const conns = this.devices()[name] || [];
      const out = { device: name, connectors: conns, source: "wiring diagram" };
      const buses = (this.G.network || {}).units || {};
      if (buses[name]) out.buses = buses[name];
      const inner = Object.values(this.G.components).filter((c) => / in (.+)$/.test(c.id) && c.id.endsWith(" in " + name));
      if (inner.length) out.inside = inner.map((c) => ({ id: c.id, pages: c.pages }));
      out.parts = conns.map((id) => this.part(id, s));
      return out;
    }
    behaviour(c) {
      const b = c.behavior, full = (p) => `${c.id}-${p}`;
      if (b.kind === "relay") return {
        kind: "relay",
        coil: (b.coil || []).map(full),
        contacts: (b.switches || []).map((sw) => ({ common: full(sw.common), closed_when_energised: sw.no.map(full), closed_at_rest: sw.nc.map(full) })),
        coil_switched_by: Object.values(b.coil_drivers || {}).flat().filter((d) => ecuOutputs(this.m).some((o) => o.driver === d)),
        source: "wiring diagram"
      };
      if (b.kind === "diode" || b.kind === "resistor") return { kind: b.kind };
      const out = { kind: b.kind, source: "wiring diagram" };
      if (b.positions) out.positions = b.positions.map((p) => ({ position: p.name, connects: p.closed.map(([a, z]) => `${full(a)}\u2013${full(z)}`) }));
      if (b.tables) out.position_tables = b.tables.map((t) => t.positions.map((p) => ({ position: p.name, connects: p.closed.map(([a, z]) => `${full(a)}\u2013${full(z)}`) })));
      if (b.switches && b.switches.length) out.contacts = b.switches.map((sw) => ({
        common: full(sw.common),
        closed_at_rest: (sw.nc || []).map(full),
        closed_when_pressed: (sw.no || []).map(full),
        other: (sw.reach || []).map(full)
      }));
      return out;
    }
    // ---------------------------------------------------------------- how a device passes a signal on
    /* the other pins of a device a signal at `entry` can reach, and when (any state) */
    through(cid, entry) {
      const c = this.comp(cid), b = c && c.behavior, ep = entry.slice(entry.lastIndexOf("-") + 1), full = (p) => `${cid}-${p}`;
      const out = [];
      if (!c) return out;
      if (c.type === "fuse") return c.pins.filter((p) => p !== entry).map((p) => ({ pin: p, when: "unless blown", kind: "fuse" }));
      if (!b) {
        for (const pr of c.passes || []) if (pr.includes(entry)) pr.filter((q) => q !== entry).forEach((q) => out.push({ pin: q, when: "inside the part", kind: "passes" }));
        if (c.load) c.pins.filter((p) => p !== entry).forEach((p) => out.push({ pin: p, when: "through the load", kind: "load" }));
        return out.filter((o) => this.node(o.pin));
      }
      if (b.kind === "diode") {
        if (ep === "A") c.pins.filter((p) => p !== entry).forEach((p) => out.push({ pin: p, when: "anode to cathode", kind: "diode" }));
        return out;
      }
      if (b.kind === "resistor") return c.pins.filter((p) => p !== entry).map((p) => ({ pin: p, when: "through a resistor", kind: "resistor" }));
      for (const sw of b.switches || []) {
        const on = b.kind === "relay" ? "when energised" : "when pressed / switched", rest = b.kind === "relay" ? "at rest" : "at rest (as drawn)";
        if (sw.common === ep) {
          (sw.no || []).forEach((p) => out.push({ pin: full(p), when: on, kind: b.kind }));
          (sw.nc || []).forEach((p) => out.push({ pin: full(p), when: rest, kind: b.kind }));
          (sw.reach || []).forEach((p) => out.push({ pin: full(p), when: "switched", kind: b.kind }));
        }
        if ((sw.no || []).includes(ep)) out.push({ pin: full(sw.common), when: on, kind: b.kind });
        if ((sw.nc || []).includes(ep)) out.push({ pin: full(sw.common), when: rest, kind: b.kind });
        if ((sw.reach || []).includes(ep)) out.push({ pin: full(sw.common), when: "switched", kind: b.kind });
      }
      const pos = (list) => {
        const by = {};
        for (const p of list) for (const [a, z] of p.closed) {
          const o = a === ep ? z : z === ep ? a : null;
          if (o) (by[o] = by[o] || []).push(p.name);
        }
        for (const [p, names] of Object.entries(by)) out.push({ pin: full(p), when: "in " + names.join(" / "), kind: b.kind });
      };
      if (b.positions) pos(b.positions);
      for (const t of b.tables || []) pos(t.positions);
      return out.filter((o) => this.node(o.pin));
    }
    // ---------------------------------------------------------------- trace a circuit
    /* where a pin's wires go, continuing through switches, relays, fuses and diodes `hops` times */
    trace(id, hops = 1, s = {}) {
      if (!this.node(id)) return { error: `no pin "${id}"`, try: this.find(id, 5) };
      const opts = this.options(s), seen = /* @__PURE__ */ new Set();
      const walk = (pin, left) => {
        seen.add(pin);
        const { ends, via, edges } = this.net(pin, opts);
        const node = { ...this.pinRef(pin), wire_colours: this.colours(edges), pages: this.pages(edges) };
        if (via.length) node.passes_through = via;
        node.ends = ends.map((e) => {
          const x = this.endName(e);
          const cid = (this.node(e) || {}).connector;
          if (left > 0 && cid && !seen.has(e)) {
            const on = this.through(cid, e).filter((o) => !seen.has(o.pin));
            if (on.length) {
              seen.add(e);
              x.then = on.map((o) => ({ when: o.when, ...walk(o.pin, left - 1) }));
            }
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
    feed(id, s = {}) {
      if (!this.node(id)) return { error: `no pin "${id}"`, try: this.find(id, 5) };
      const opts = this.options(s), src = new Set(this.G.sources || []);
      const prev = /* @__PURE__ */ new Map([[id, { from: "" }]]);
      const dq = [[id, 0]], dist = /* @__PURE__ */ new Map([[id, 0]]);
      let found = "";
      while (dq.length) {
        const [cur, d] = dq.shift();
        if (d > dist.get(cur)) continue;
        if (src.has(cur)) {
          found = cur;
          break;
        }
        const relax = (nx, nd, hop) => {
          if (dist.has(nx) && dist.get(nx) <= nd) return;
          dist.set(nx, nd);
          prev.set(nx, { from: cur, hop });
          if (nd === d) dq.unshift([nx, nd]);
          else dq.push([nx, nd]);
        };
        for (const [nx, ei] of this.m.adj[cur] || []) if (edgeOK(this.m, opts, ei)) relax(nx, d);
        const n = this.node(cur) || {};
        if (n.kind === "pin" && !PASS.has(n.ctype))
          for (const o of this.through(n.connector, cur)) {
            if (o.kind === "resistor" || o.kind === "diode" || o.kind === "load") continue;
            relax(o.pin, d + 1, { part: n.connector, when: o.when, kind: o.kind });
          }
        if (n.kind === "pin" && /-K$/.test(cur)) {
          const a = cur.replace(/-K$/, "-A");
          if (this.node(a)) relax(a, d + 1, { part: n.connector, when: "anode to cathode", kind: "diode" });
        }
      }
      if (!found) return { pin: id, unit: this.unitOf(id), feed: "no path from the battery (fed by an ECU output, a sensor, or ground only)", supply: this.supply()[id] };
      const chain = [], path = [];
      for (let k = found; k && k !== id; ) {
        const p = prev.get(k);
        if ((this.node(k) || {}).kind === "pin") path.push(k);
        if (p.hop) {
          const c = this.comp(p.hop.part) || {};
          chain.push({ part: p.hop.part, name: c.name, ...c.rating ? { rating: c.rating } : {}, passes: p.hop.when, ...c.where ? { location: c.where[0].box || c.where[0].area } : {} });
        }
        k = p.from;
      }
      const live = [];
      for (const st of ["OFF", "ACC", "ON", "START"]) if (simulate(this.m, this.cfg({ ...s, state: st })).live.has(id)) live.push(st);
      return {
        pin: id,
        unit: this.unitOf(id),
        from: "battery",
        source: found,
        through: chain.filter((h) => !["junction"].includes((this.comp(h.part) || {}).type)),
        path,
        // pins from the battery up to the pin, as walked
        live_in: live,
        supply: this.supply()[id],
        note: "the shortest path from the battery; a pin can have other feeds. live_in is simulated with your switches and driver inputs as given."
      };
    }
    /* supply class of every pin from the circuit alone: battery (live with the car off), ACC, IG, START, or behind a relay */
    supply() {
      if (this._supply) return this._supply;
      const seen = {}, base = { options: this.car, noEcu: true };
      for (const st of ["OFF", "ACC", "ON", "START"]) simulate(this.m, { ...base, state: st }).live.forEach((k) => {
        (seen[k] = seen[k] || /* @__PURE__ */ new Set()).add(st);
      });
      const on = simulate(this.m, { ...base, state: "ON" });
      for (const c of this.m.relays) {
        if (on.rel[c.id]) continue;
        simulate(this.m, { ...base, state: "ON", overrides: { [c.id]: "on" } }).live.forEach((k) => {
          if (!seen[k]) seen[k] = /* @__PURE__ */ new Set(["relay:" + c.id]);
        });
      }
      const out = {};
      for (const [k, v] of Object.entries(seen)) {
        if ((this.node(k) || {}).kind !== "pin") continue;
        const r = [...v].find((x) => x.startsWith("relay:"));
        out[k] = r ? `via ${r.slice(12)} relay` : v.has("OFF") ? "battery (always live)" : v.has("ACC") && !v.has("START") ? "ACC" : v.has("ON") && v.has("START") ? "IG" : v.has("START") && !v.has("ON") ? "START" : [...v].join("/");
      }
      return this._supply = out;
    }
    // ---------------------------------------------------------------- simulate
    cfg(s) {
      const cfg = { state: s.state || null, options: this.options(s), inputs: s.inputs || {}, overrides: s.overrides || {} };
      if (s.seconds !== void 0) cfg.timeline = { now: s.seconds, events: [{ t: 0, state: s.state || null, inputs: s.inputs || {} }] };
      return cfg;
    }
    simulate(s, pins = []) {
      const bad = this.checkScenario(s);
      if (bad) return bad;
      const r = simulate(this.m, this.cfg(s)), logic = this.G.ecu_logic || [];
      const out = { scenario: { state: s.state || "none", inputs: s.inputs || {}, overrides: s.overrides || {}, ...s.seconds !== void 0 ? { seconds: s.seconds } : {} } };
      if (pins.length) out.pins = pins.map((p) => {
        if (!this.node(p)) return { pin: p, error: "no such pin" };
        const st = r.live.has(p) ? "live (battery voltage)" : r.gnd.has(p) ? "grounded" : "no power (floating, or a signal the simulation doesn't model)";
        return { ...this.pinRef(p), state: st, ...r.manual.has(p) ? { level_from: "repair manual's test values" } : {} };
      });
      out.relays_energised = Object.entries(r.rel).filter(([, v]) => v).map(([k]) => ({ relay: k, why: r.why[k] || "" }));
      out.body_ecu_rules_acting = r.logic.map((i) => ({ rule: logic[i].label, unit: logic[i].unit, source: logic[i].source === "assumed" ? "assumed" : logic[i].source }));
      out.live_fuses = Object.values(this.G.components).filter((c) => c.type === "fuse" && c.pins.some((p) => r.live.has(p))).map((c) => c.id.replace(/^FUSE:/, "")).sort(num);
      const powered = /* @__PURE__ */ new Set();
      r.live.forEach((p) => {
        const c = this.comp((this.node(p) || {}).connector);
        if (c && c.type === "part") powered.add(c.name || c.id);
      });
      out.powered_devices = [...powered].sort();
      out.note = "a DC model: live means connected to battery voltage, grounded means connected to ground. Analogue sensor voltages, bus traffic and PWM aren't modelled.";
      return out;
    }
    checkScenario(s) {
      if (s.state && !STATES.includes(s.state)) return { error: `state must be one of ${STATES.join(", ")}` };
      for (const [k, v] of Object.entries(s.inputs || {})) {
        const inp = (this.G.inputs || []).find((i) => i.id === k);
        if (!inp) return { error: `no driver input "${k}"`, inputs: this.inputs() };
        if (!inp.settings.includes(v)) return { error: `input "${k}" can be ${inp.settings.join(" / ")}` };
      }
      return null;
    }
    inputs() {
      return {
        states: STATES,
        driver_inputs: (this.G.inputs || []).map((i) => ({ id: i.id, label: i.label, settings: i.settings, default: i.default })),
        overrides: {
          "<relay id, e.g. RELAY:HORN>": "on / off",
          "<fuse id, e.g. FUSE:STOP>": "blown",
          "<switch id, e.g. A22>": "pressed / open / closed / to:<pin>",
          "drive:<ECU pin>": "high / low / auto"
        },
        vehicle_options: this.car
      };
    }
    // ---------------------------------------------------------------- if a fuse blows
    ifBlown(fuse, s = {}, everythingOn = false) {
      const id = this.comp(fuse) ? fuse : this.comp("FUSE:" + fuse) ? "FUSE:" + fuse : "";
      if (!id || this.comp(id).type !== "fuse") return { error: `no fuse "${fuse}"`, try: this.find(fuse, 5) };
      const inputs = everythingOn ? { ...this.G.inputs_all_on || {} } : s.inputs || {};
      const p = protects(this.m, { options: this.options(s), inputs, overrides: s.overrides || {} }, id);
      const c = this.comp(id);
      return {
        fuse: id,
        rating: c.rating,
        box: c.box,
        with: everythingOn ? "every switch and driver input on" : "your driver inputs",
        loses_power: Object.entries(p.parts).sort(([a], [b]) => num(a, b)).map(([cid, sts]) => ({ part: cid, name: (this.comp(cid) || {}).name, in_states: sts }))
      };
    }
    // ---------------------------------------------------------------- network and checks
    network() {
      const nw = this.G.network || {};
      return {
        buses: (this.G.buses || []).map((b) => ({ name: b.name, kind: b.kind, lines: b.lines, units: b.devices })),
        gateways: nw.gateways || {},
        source: "wiring diagram"
      };
    }
    known_issues() {
      const m = this.G.merge;
      return {
        ...m ? {
          harness_boundary: {
            about: `this car is ${m.base_publication || m.base} with the engine bay (harnesses ${m.harnesses.join(", ")}) from ${m.swap_publication || m.swap}; these are the pins where the swapped harness meets the body and doesn't line up`,
            pins: m.boundary.filter((r) => r.issue && !r.answer),
            answered_by_owner: m.boundary.filter((r) => r.answer).map((r) => ({ pin: r.pin, answer: r.answer, was: r.issue })),
            colours_only: m.boundary.filter((r) => !r.issue).map((r) => ({ pin: r.pin, colours: r.colours })),
            engine_bay_parts_the_body_car_had_that_the_swap_doesnt: m.parts.dropped_from_base
          }
        } : {},
        name_differences: (this.G.name_differences || []).map(([pin, wd, rm]) => ({ pin, wiring_diagram: wd, repair_manual: rm })),
        open_colour_questions: (this.G.conflicts || []).map((q) => ({ pin: q.pin, colours: q.colors || q.colours, pages: q.pages })),
        assumed_rules: (this.G.ecu_logic || []).filter((r) => r.source === "assumed").map((r) => ({ rule: r.label, unit: r.unit, timing: r.timing }))
      };
    }
    summary() {
      const pins = Object.values(this.G.nodes).filter((n) => n.kind === "pin").length;
      return {
        manual: this.G.source,
        publication: this.G.publication,
        built: this.G.built,
        ...this.G.merge ? { merged: {
          body_from: this.G.merge.base,
          engine_bay_from: this.G.merge.swap,
          harnesses_swapped: this.G.merge.harnesses,
          pages: `pages ${this.G.merge.page_offset} and up are the engine bay manual's (page 1052 is its page 52)`,
          boundary_pins_to_check: this.G.merge.boundary.filter((r) => r.issue && !r.answer).length
        } } : {},
        counts: { parts: Object.keys(this.G.components).length, pins, wire_segments: this.G.edges.length, pages: Object.keys(this.G.pages).length },
        your_car: this.car,
        systems: this.systems().map((s) => s.system)
      };
    }
  };
  function car(G) {
    return new Car(G);
  }

  // src/canvas.ts
  var NOT_PARTS = /* @__PURE__ */ new Set([...PASS, "meta"]);
  var push = (d, k, v) => {
    (d[k] = d[k] || []).push(v);
  };
  var IO = { input: "in", output: "out" };
  var squash = (s) => s.replace(/\s+/g, " ").trim();
  function canvasModel(G) {
    var _a;
    const N = G.nodes, E = G.edges, C = G.components;
    const pageSys = {}, sysPages = {};
    for (const [p, pg] of Object.entries(G.pages || {})) {
      pageSys[p] = splitSystems(pg && pg.system);
      for (const s of pageSys[p]) push(sysPages, s, +p);
    }
    const sysOf = (pages2) => uniq(pages2.flatMap((p) => pageSys[p] || [])).sort();
    const comps = Object.values(C).filter((c) => !NOT_PARTS.has(c.type)).sort((a, b) => num(a.id, b.id));
    const names = new Set(comps.map((c) => squash(c.name || c.id)));
    const blockIn = {};
    for (const c of comps) {
      const m = / in (.+)$/.exec(squash(c.name || c.id));
      if (m && names.has(m[1])) (blockIn[_a = squash(c.name || c.id).slice(0, -m[0].length)] || (blockIn[_a] = /* @__PURE__ */ new Set())).add(m[1]);
    }
    const deviceOf = (c) => {
      const n = squash(c.name || c.id), m = / in (.+)$/.exec(n);
      if (m && names.has(m[1])) return m[1];
      const hosts = blockIn[n];
      return hosts && hosts.size === 1 && (c.pins || []).length && c.pins.every((p) => {
        var _a2;
        return (_a2 = (N[p] || {}).pin) == null ? void 0 : _a2.startsWith("*");
      }) ? [...hosts][0] : n;
    };
    const byDevice = {};
    for (const c of comps) push(byDevice, deviceOf(c), c);
    const sources = new Set(G.sources || []), adj = {};
    for (const e of E) {
      push(adj, e.a, e.b);
      push(adj, e.b, e.a);
    }
    const pinOf = (p, c) => {
      const n = N[p], r = { id: p, pin: n.pin || "", connector: c.id, systems: sysOf(uniq((n.at || []).map((a) => a[0]))) };
      const label = n.func || n.sm && n.sm.symbol, dir = IO[(n.sm && n.sm.io || "").toLowerCase()], role = roleOf(c.behavior, r.pin);
      if (label) r.name = label;
      if (role) r.role = role;
      else if (r.pin.startsWith("*") && sources.has(p)) r.role = "+";
      else if (r.pin.startsWith("*") && (adj[p] || []).length && adj[p].every((o) => (N[o] || {}).kind === "ground")) r.role = "\u2212";
      if (n.kind === "ground") r.name = "ground";
      if (dir) r.dir = dir;
      return r;
    };
    const blockPins = [];
    const devices = Object.entries(byDevice).map(([name, cs]) => {
      const pins = [], connectors = [];
      for (const c of cs) {
        let ids = (c.pins || []).filter((p) => N[p]);
        if (!ids.length && (N[c.id] || {}).kind === "ground") ids = [c.id];
        if (squash(c.name || c.id) !== name) {
          ids.forEach((p) => blockPins.push({ id: p, device: name, connector: c.id, pin: N[p].pin || "" }));
          continue;
        }
        connectors.push(c.id);
        ids.forEach((p) => pins.push(pinOf(p, c)));
      }
      const pages2 = uniq(cs.flatMap((c) => c.pages || []));
      const count = {};
      for (const p of pages2) if ((pageSys[p] || []).length) {
        const t = pageSys[p].join(" / ");
        count[t] = (count[t] || 0) + 1;
      }
      const titles = Object.keys(count).sort((a, b) => count[b] - count[a] || a.length - b.length || a.localeCompare(b));
      const types = uniq(cs.filter((c) => connectors.includes(c.id)).map((c) => c.type));
      return { id: name, name, type: types.length === 1 ? types[0] : "part", connectors, pins, inside: [], systems: sysOf(pages2), titles };
    }).sort((a, b) => num(a.id, b.id));
    const inBlock = new Set(blockPins.map((b) => b.id));
    const systems = Object.keys(sysPages).sort().map((name) => ({
      name,
      pages: sysPages[name].sort((a, b) => a - b),
      devices: devices.filter((d) => d.systems.includes(name)).map((d) => d.id)
    }));
    const isEnd = (id) => {
      const n = N[id] || {};
      return !inBlock.has(id) && (n.kind === "ground" || n.kind === "pin" && !PASS.has(n.ctype));
    };
    const isDead = (id) => {
      const n = N[id] || {};
      return n.kind === "ref" && !n.link;
    };
    const parent = E.map((_, i) => i);
    const find = (x) => {
      while (parent[x] !== x) x = parent[x] = parent[parent[x]];
      return x;
    };
    const through = {};
    E.forEach((e, i) => {
      for (const v of [e.a, e.b]) if (!isEnd(v) && !isDead(v)) push(through, v, i);
    });
    for (const es of Object.values(through)) for (const i of es.slice(1)) parent[find(i)] = find(es[0]);
    const groups = {};
    E.forEach((_, i) => push(groups, String(find(i)), i));
    const colours = (es) => uniq(es.map((i) => E[i].color).filter(Boolean)).sort();
    const pages = (es) => uniq(es.map((i) => E[i].page)).sort((a, b) => a - b);
    const passPins = (es) => uniq(es.flatMap((i) => [E[i].a, E[i].b]).filter((v) => (N[v] || {}).kind === "pin" && PASS.has(N[v].ctype))).sort(num);
    const nets = [];
    for (const es of Object.values(groups)) {
      const vs = uniq(es.flatMap((i) => [E[i].a, E[i].b]));
      const net = { ends: vs.filter(isEnd).sort(num), via: passPins(es), edges: es, colours: colours(es), pages: pages(es) };
      const dead = vs.filter(isDead);
      if (dead.length) net.offpage = uniq(dead.flatMap((d) => N[d].dest || [N[d].label || d])).sort();
      nets.push(net);
    }
    const onNet = {};
    nets.forEach((n) => {
      const blocks = uniq(n.edges.flatMap((i) => [E[i].a, E[i].b])).filter((v) => inBlock.has(v));
      for (const p of blocks) onNet[p] = [...n.ends, ...blocks.filter((q) => q !== p)];
    });
    const alias = copiesOf(G, blockPins, onNet);
    const byDev = {};
    for (const d of devices) byDev[d.id] = d;
    const kept = {};
    for (const b of blockPins) if (!alias[b.id]) push(kept, b.connector, b);
    const copies = {};
    for (const b of blockPins) push(copies, alias[b.id] || b.id, b.id);
    for (const [cid, ts] of Object.entries(kept).sort(([a], [b]) => num(a, b))) {
      const drawings = uniq(ts.flatMap((t) => copies[t.id].map((p) => N[p].connector))).sort(num);
      byDev[ts[0].device].inside.push({
        block: squash(C[cid].name || cid).replace(/ in .+$/, ""),
        drawings,
        terminals: ts.map((t) => {
          const near = uniq(copies[t.id].flatMap((p) => onNet[p] || []));
          return {
            pin: t.pin.startsWith("*") ? "" : t.pin,
            reaches: near.filter((q) => !inBlock.has(q)).sort(num),
            joins: uniq(near.filter((q) => inBlock.has(q)).map((q) => alias[q] || q)).filter((q) => q !== t.id).sort(num)
          };
        })
      });
    }
    const lead = {};
    const endsOf = {};
    for (const n of nets) for (const e of n.ends) n.ends.forEach((o) => {
      if (o !== e) (endsOf[e] || (endsOf[e] = /* @__PURE__ */ new Set())).add(o);
    });
    const pagesOf = (p) => new Set((N[p].at || []).map((a) => a[0]));
    for (const d of devices) {
      const un = d.pins.filter((x) => x.pin.startsWith("*"));
      for (let i = 0; i < un.length; i++) for (const y of un.slice(i + 1)) {
        const x = un[i], a = lead[x.id] || x.id, pa = pagesOf(a);
        if (lead[y.id] || x.connector !== y.connector || [...pagesOf(y.id)].some((g) => pa.has(g))) continue;
        if (![...endsOf[y.id] || []].some((o) => o !== a && (endsOf[a] || /* @__PURE__ */ new Set()).has(o))) continue;
        lead[y.id] = a;
        const keptPin = d.pins.find((z) => z.id === a);
        keptPin.systems = uniq([...keptPin.systems, ...y.systems]).sort();
      }
      d.pins = d.pins.filter((x) => !lead[x.id]);
    }
    const keep = (p) => lead[p] || p;
    for (const n of nets) n.ends = uniq(n.ends.map(keep)).sort(num);
    const devOfPin = {};
    for (const d of devices) for (const p of d.pins) devOfPin[p.id] = d.id;
    const byPair = /* @__PURE__ */ new Map();
    nets.forEach((net, ni) => {
      const ends = uniq(net.edges.flatMap((i) => [E[i].a, E[i].b])).filter(isEnd).sort(num), endSet = new Set(ends);
      for (let k = 0; k < ends.length; k++) for (const o of ends.slice(k + 1)) {
        const [a, b] = [keep(ends[k]), keep(o)].sort(num);
        if (a === b) continue;
        const route = wiresBetween(E, net.edges, ends[k], o, endSet);
        if (!route.length) continue;
        const key = a + "\0" + b, l = byPair.get(key);
        if (l) {
          l.nets.push(ni);
          l.drawings.push(route);
        } else byPair.set(key, { a, b, nets: [ni], drawings: [route] });
      }
    });
    const links = [];
    for (const { a, b, nets: ns, drawings } of byPair.values()) {
      const es = uniq(drawings.flat()).sort((x, y) => x - y);
      const link = { a, b, nets: ns, colours: colours(es), pages: pages(es), via: passPins(es), edges: es };
      const per = drawings.map((d) => new Set(d.flatMap((i) => (E[i].cond || []).map((c) => JSON.stringify(c)))));
      const cond = [...per[0]].filter((c) => per.every((p) => p.has(c))).sort().map((c) => JSON.parse(c));
      if (cond.length) link.cond = cond;
      if (devOfPin[a] === devOfPin[b]) link.internal = true;
      links.push(link);
    }
    return { systems, devices, links, nets };
  }
  function copiesOf(G, terminals, next) {
    const C = G.components, isBlock = new Set(terminals.map((t) => t.id));
    const page = {}, drawing = {}, role = {};
    const byComp = {}, byName = {};
    const channels = {};
    for (const x of terminals) {
      const c = C[x.connector], name = x.device + "\0" + (c.name || c.id);
      const m = /-\*p(\d+)(\.\d+)?([A-Z])\d+$/.exec(x.id);
      page[x.id] = m ? +m[1] : (c.pages || [0])[0];
      drawing[x.id] = (c.name || c.id) + "@" + page[x.id];
      if (x.pin.startsWith("*")) {
        push(byComp, x.connector, x.id);
        if (m) {
          role[x.id] = m[3];
          push(channels, name + "\0" + x.connector + "@" + m[1] + (m[2] || ""), x.id);
        }
      } else {
        role[x.id] = x.pin;
        byName[name] = byName[name] || {};
        push(byName[name], x.connector + "@" + page[x.id], x.id);
      }
    }
    for (const [k, pins] of Object.entries(channels)) {
      if (pins.length !== 2 || role[pins[0]] === role[pins[1]]) continue;
      const [name, key] = [k.slice(0, k.lastIndexOf("\0")), k.slice(k.lastIndexOf("\0") + 1)];
      byName[name] = byName[name] || {};
      byName[name][key] = pins;
    }
    const parent = {}, holds = {};
    const find = (p) => {
      while (parent[p] && parent[p] !== p) p = parent[p];
      return p;
    };
    const classOf = (p) => {
      const r = find(p);
      return holds[r] || (holds[r] = /* @__PURE__ */ new Set([drawing[p]]));
    };
    const shareNeighbour = (p, q) => {
      const a = new Set((next[p] || []).map(find));
      return (next[q] || []).some((o) => a.has(find(o)));
    };
    const outside = (p) => new Set((next[p] || []).filter((o) => !isBlock.has(o)));
    const clash = (p, q) => {
      const a = outside(p), b = outside(q);
      return a.size > 0 && b.size > 0 && ![...a].some((o) => b.has(o));
    };
    const canJoin = (p, q) => {
      const a = classOf(p), b = classOf(q);
      return find(p) !== find(q) && ![...a].some((x) => b.has(x));
    };
    const join = (p, q) => {
      const a = find(p), b = find(q), sa = classOf(p), sb = classOf(q);
      const [keep, drop] = page[a] < page[b] || page[a] === page[b] && num(a, b) < 0 ? [a, b] : [b, a];
      parent[drop] = keep;
      parent[keep] = keep;
      holds[keep] = /* @__PURE__ */ new Set([...sa, ...sb]);
    };
    const unnumbered = () => {
      let changed = false;
      for (const pins of Object.values(byComp))
        for (let i = 0; i < pins.length; i++) for (const q of pins.slice(i + 1))
          if (page[pins[i]] !== page[q] && canJoin(pins[i], q) && !clash(pins[i], q) && shareNeighbour(pins[i], q)) {
            join(pins[i], q);
            changed = true;
          }
      return changed;
    };
    const numbered = (strict) => {
      let changed = false;
      for (const drs of Object.values(byName)) {
        const list = Object.entries(drs);
        for (let i = 0; i < list.length; i++) for (const [, pb] of list.slice(i + 1)) {
          const pa = list[i][1];
          if (page[pa[0]] === page[pb[0]]) continue;
          const pairs = pa.map((p) => [p, pb.find((q) => role[q] === role[p])]).filter(([, q]) => q);
          const open = pairs.filter(([p, q]) => find(p) !== find(q));
          if (!open.length || open.some(([p, q]) => !canJoin(p, q) || clash(p, q))) continue;
          const same = ([p, q]) => find(p) === find(q) || shareNeighbour(p, q);
          const touching = pairs.filter(([p, q]) => find(p) === find(q) || (next[p] || []).length && (next[q] || []).length);
          const shared = touching.filter(same).length;
          if (!shared || strict && shared < touching.length) continue;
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
    const alias = {};
    for (const p of Object.keys(page)) {
      const r = find(p);
      if (r !== p) alias[p] = r;
    }
    return alias;
  }
  function wiresBetween(E, es, a, b, ends) {
    const keep = new Set(es.filter((i) => [E[i].a, E[i].b].every((v) => v === a || v === b || !ends.has(v))));
    const at2 = {};
    keep.forEach((i) => {
      push(at2, E[i].a, i);
      if (E[i].b !== E[i].a) push(at2, E[i].b, i);
    });
    const live = (v) => (at2[v] || []).filter((i) => keep.has(i));
    const q = Object.keys(at2).filter((v) => v !== a && v !== b && live(v).length < 2);
    while (q.length) {
      const v = q.pop();
      for (const i of live(v)) {
        keep.delete(i);
        const o = E[i].a === v ? E[i].b : E[i].a;
        if (o !== a && o !== b && live(o).length < 2) q.push(o);
      }
    }
    const seen = /* @__PURE__ */ new Set([a]), stack = [a];
    while (stack.length) for (const i of live(stack.pop())) for (const v of [E[i].a, E[i].b]) if (!seen.has(v)) {
      seen.add(v);
      stack.push(v);
    }
    return seen.has(b) ? [...keep].filter((i) => seen.has(E[i].a)).sort((x, y) => x - y) : [];
  }
  var RANK = { fuse: 0, relay: 1, ground: 3 };
  function layoutInput(m) {
    return { devices: m.devices.map((d) => layoutDevice(d)), nets: m.nets.filter((n) => n.ends.length > 1).map((n) => n.ends) };
  }
  function layoutDevice(d, only) {
    var _a;
    const pins = only ? d.pins.filter((x) => only.has(x.id)) : d.pins;
    const out = {
      id: d.id,
      name: d.name,
      titles: d.titles,
      rank: (_a = RANK[d.type]) != null ? _a : 2,
      pins: pins.map((x) => ({ id: x.id, label: pinLabel(x, d.connectors.length > 1), ...x.dir ? { dir: x.dir } : {} }))
    };
    if (pins.length < d.pins.length) out.more = d.pins.length - pins.length;
    return out;
  }
  function roleOf(b, pin) {
    if (!b) return "";
    if ((b.coil || []).includes(pin)) return "coil";
    for (const sw of b.switches || []) {
      if (sw.common === pin) return "COM";
      if ((sw.no || []).includes(pin)) return "NO";
      if ((sw.nc || []).includes(pin)) return "NC";
    }
    return "";
  }
  function pinLabel(x, withConnector) {
    const num2 = x.pin.startsWith("*") ? "" : withConnector ? `${x.connector}-${x.pin}` : x.pin;
    return [num2, x.role, x.name].filter(Boolean).join(" ");
  }
  function canvasModelJSON(G) {
    return JSON.stringify(canvasModel(G));
  }

  // src/focus.ts
  function focusInput(m, car2, seed, view, hops = 1, options = {}) {
    const devOf = {}, netsOf = {}, byId = {};
    for (const d of m.devices) {
      byId[d.id] = d;
      for (const x of d.pins) devOf[x.id] = d.id;
    }
    const nets = liveNets(m, car2.G, options).filter((ends) => ends.length > 1);
    nets.forEach((ends, i) => ends.forEach((p) => (netsOf[p] = netsOf[p] || []).push(i)));
    const isDevice = !!byId[seed], seedPins = isDevice ? byId[seed].pins.map((x) => x.id) : devOf[seed] ? [seed] : [];
    const buses = (car2.G.buses || []).filter((b) => (b.pins || []).some((p) => seedPins.includes(p)) || b.name === seed).map((b) => b.name);
    const pins = /* @__PURE__ */ new Set(), used = /* @__PURE__ */ new Set();
    const take = (i, keep = () => true) => {
      const ends = nets[i].filter(keep);
      if (ends.length < 2 && !ends.some((p) => pins.has(p))) return;
      used.add(i);
      ends.forEach((p) => pins.add(p));
    };
    let title = "";
    if (view === "system") {
      const sys = m.systems.find((x) => x.name === seed);
      if (sys) {
        const on = new Set(m.devices.filter((d) => sys.devices.includes(d.id)).flatMap((d) => d.pins.filter((x) => x.systems.includes(seed)).map((x) => x.id)));
        on.forEach((p) => (netsOf[p] || []).forEach((i) => take(i, (q) => on.has(q))));
        title = `${seed} \xB7 ${uniq([...pins].map((p) => devOf[p])).length} devices`;
      }
    } else if (view === "bus") {
      const bus = (car2.G.buses || []).find((b) => b.name === seed) || (car2.G.buses || []).find((b) => buses.includes(b.name));
      if (bus) {
        const on = new Set([...bus.pins, ...bus.odd || []].filter((p) => devOf[p]));
        on.forEach((p) => {
          if (netsOf[p]) pins.add(p);
        });
        on.forEach((p) => (netsOf[p] || []).forEach((i) => take(i, (q) => on.has(q))));
        title = `${bus.name} \xB7 ${(bus.lines || []).join(" / ")} \xB7 ${bus.devices.length} devices`;
      }
    } else if (view === "power") {
      const chain = new Set(devOf[seed] ? [devOf[seed]] : isDevice ? [seed] : []);
      const fed = seedPins.filter((p) => car2.supply()[p]).slice(0, 8);
      for (const p of fed) {
        const f = car2.feed(p);
        if (f.source && devOf[f.source]) chain.add(devOf[f.source]);
        for (const h of f.through || []) {
          const d = m.devices.find((x) => x.connectors.includes(h.part));
          if (d) chain.add(d.id);
        }
        for (const q of f.path || []) if (devOf[q]) chain.add(devOf[q]);
      }
      const seedSet = new Set(seedPins), fedSet = new Set(fed);
      nets.forEach((ends, i) => {
        if (new Set(ends.map((p) => devOf[p]).filter((d) => chain.has(d))).size < 2) return;
        if (ends.some((p) => seedSet.has(p)) && !ends.some((p) => fedSet.has(p))) return;
        take(i, (p) => chain.has(devOf[p]) && (!seedSet.has(p) || fedSet.has(p)));
      });
      title = `Power to ${isDevice ? seed : seed + " " + (byId[devOf[seed]] || {}).name}`;
    } else {
      let frontier = seedPins;
      for (let h = 0; h <= hops && frontier.length; h++) {
        const before = new Set(pins);
        frontier.forEach((p) => {
          pins.add(p);
          (netsOf[p] || []).forEach((i) => take(i));
        });
        if (h === hops) break;
        frontier = [...pins].filter((p) => !before.has(p) && !seedPins.includes(p)).flatMap((p) => {
          const n = car2.node(p) || {};
          return car2.through(n.connector, p).map((o) => o.pin);
        }).filter((p) => devOf[p] && !pins.has(p));
      }
      title = isDevice ? `Signals of ${seed}` : `Signal from ${seed} ${(byId[devOf[seed]] || {}).name || ""}`;
    }
    if (!isDevice && devOf[seed]) pins.add(seed);
    const devices = uniq([...pins].map((p) => devOf[p]).filter(Boolean));
    return {
      input: { devices: devices.map((d) => layoutDevice(byId[d], pins)), nets: [...used].sort((a, b) => a - b).map((i) => nets[i].filter((p) => pins.has(p))).filter((n) => n.length > 1) },
      title: title.trim(),
      view,
      buses,
      feeds: seedPins.some((p) => !!car2.supply()[p])
    };
  }
  var OVERVIEW_ENDS = 4;
  function systemsOverview(m, G, options) {
    const byPages = {};
    for (const s of m.systems) if (systemApplies(G, s, options)) (byPages[s.pages.join(",")] = byPages[s.pages.join(",")] || []).push(s);
    const boxes = Object.values(byPages).map((ss) => ({
      id: ss.map((s) => s.name).join(" / "),
      systems: ss.map((s) => s.name),
      devices: uniq(ss.flatMap((s) => s.devices))
    })).sort((a, b) => a.id.localeCompare(b.id));
    const boxOf = {};
    boxes.forEach((b) => b.systems.forEach((s) => {
      boxOf[s] = b.id;
    }));
    const on = {};
    for (const d of m.devices) for (const x of d.pins) on[x.id] = new Set(x.systems.map((s) => boxOf[s]).filter(Boolean));
    const count = {};
    for (const ends of liveNets(m, G, options)) {
      if (ends.length < 2 || ends.length > OVERVIEW_ENDS || ends.some((e) => (G.nodes[e] || {}).kind === "ground")) continue;
      const pairs = /* @__PURE__ */ new Set();
      for (const p of ends) for (const q of ends) {
        if (p >= q) continue;
        const A = on[p] || /* @__PURE__ */ new Set(), B = on[q] || /* @__PURE__ */ new Set();
        for (const a of A) if (!B.has(a)) {
          for (const b of B) if (!A.has(b)) pairs.add([a, b].sort().join("\0"));
        }
      }
      pairs.forEach((k) => {
        count[k] = (count[k] || 0) + 1;
      });
    }
    return { boxes, links: Object.entries(count).map(([k, n]) => {
      const [a, b] = k.split("\0");
      return { a, b, n };
    }) };
  }
  function systemApplies(G, s, options) {
    return s.pages.some((p) => fits((G.pages[p] || {}).cond, options));
  }
  var fits = (cond, options) => (cond || []).every(([f, v]) => !(f in options) || options[f] === v);
  function liveNets(m, G, options) {
    const E = G.edges, devOf = {};
    for (const d of m.devices) for (const x of d.pins) devOf[x.id] = d.id;
    const tally = {};
    E.forEach((e) => {
      for (const d of uniq([devOf[e.a], devOf[e.b]].filter(Boolean))) {
        const t = tally[d] || (tally[d] = { all: 0, marked: 0, out: 0 });
        t.all++;
        if (e.cond && e.cond.length) {
          t.marked++;
          if (!fits(e.cond, options)) t.out++;
        }
      }
    });
    const gone = (p) => {
      const t = tally[devOf[p]];
      return !!t && t.out > 0 && t.out === t.marked && 2 * t.marked >= t.all;
    };
    return m.nets.map((n) => {
      const out = n.edges.filter((i) => !fits(E[i].cond, options));
      if (out.length === n.edges.length && out.length) return [];
      const live = new Set(n.edges.filter((i) => fits(E[i].cond, options)).flatMap((i) => [E[i].a, E[i].b]));
      const dead = new Set(out.flatMap((i) => [E[i].a, E[i].b]).filter((v) => !live.has(v)));
      return n.ends.filter((p) => !dead.has(p) && !gone(p));
    });
  }
  return __toCommonJS(index_exports);
})();
