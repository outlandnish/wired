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
    ecuOutputs: () => ecuOutputs,
    edgeOK: () => edgeOK,
    inputOverrides: () => inputOverrides,
    model: () => model,
    protects: () => protects,
    protectsJSON: () => protectsJSON,
    simulate: () => simulate,
    simulateJSON: () => simulateJSON,
    switchClosed: () => switchClosed,
    timedGates: () => timedGates
  });

  // src/sim.ts
  var PASS = /* @__PURE__ */ new Set(["jb", "joint", "junction"]);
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
    const num = (a, b) => a.localeCompare(b, void 0, { numeric: true });
    return out.sort((a, b) => num(a.relay, b.relay) || num(a.driver, b.driver));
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
      return (this.G.section_variants || []).every(([rx, flags, f, v]) => !(new RegExp(rx, flags).test(system || "") && f in this.options && this.options[f] !== v));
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
  return __toCommonJS(index_exports);
})();
