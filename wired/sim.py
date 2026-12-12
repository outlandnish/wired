"""The viewer's power simulation, in Python, rule for rule (wired/static/index.html: deviceLinks, spread,
simulate), so the model can be checked without a browser.

    s = Sim(graph, state="ON")             # push-start power state: OFF / ACC / ON / START / RUN
    r = s.run()                            # r.live, r.gnd: node ids; r.rel: relay id -> energised
"""
from __future__ import annotations

import re
from collections import defaultdict

from .logic import active

PASS = {"jb", "joint", "junction"}
KEYPOS = {"OFF": "LOCK", "ACC": "ACC", "ON": "ON", "START": "START", "RUN": "ON"}
REST = {"off", "free", "lock"}


# service manual sections written for one variant: (words in the section title, vehicle option, value)
SECTION_VARIANTS = [(r"without entry & start", "Smart Entry & Start System", False),
                    (r"with entry & start", "Smart Entry & Start System", True),
                    (r"manual air conditioning", "Automatic A/C", False),
                    (r"automatic air conditioning", "Automatic A/C", True),
                    (r"^automatic transmission", "Automatic transmission (A/T)", True)]


def applies(system, options):
    for rx, feat, val in SECTION_VARIANTS:
        if re.search(rx, system or "", re.I) and feat in options and options[feat] != val:
            return False
    return True


def switch_closed(sw, st):
    """Contacts a switch blade closes: as drawn (normally-closed, or a selector's resting contact), "pressed"
    (normally-open ones instead), "to:<pin>" (a selector's wiper on that contact), "open", or "closed" (all)."""
    allc = (sw.get("no") or []) + (sw.get("nc") or []) + (sw.get("reach") or [])
    if st == "closed":
        return allc
    if st == "open":
        return []
    if st == "rest":
        st = None
    if st == "pressed":
        return sw.get("no") or []
    if st and st.startswith("to:"):
        return [st[3:]] if st[3:] in allc else []
    return (sw.get("nc") or []) + (sw.get("at_rest") or [])


class Result:
    def __init__(self, live, gnd, rel, manual=frozenset()):
        self.live, self.gnd, self.rel = live, gnd, rel
        self.manual = manual        # pins whose level came from the ECU rules (not something to check them by)


class Sim:
    def __init__(self, graph, state=None, options=None, overrides=None, ecu=True, inputs=None):
        from .inputs import overrides as input_overrides, resolve
        self.G = graph
        self.state = state
        self.opt = options or {}            # vehicle options: {"A/T": False, ...}
        # driver inputs ({"brake": "pressed"}) become switch overrides; anything set by hand wins
        cat = graph.get("inputs") if graph.get("inputs") is not None else resolve(graph)
        self.inputs = dict(inputs or {})
        self.ovr = {**input_overrides(cat, inputs or {}, state), **dict(overrides or {})}
        self.adj = defaultdict(list)
        for i, e in enumerate(graph["edges"]):
            self.adj[e["a"]].append((e["b"], i))
            self.adj[e["b"]].append((e["a"], i))
        self._ecu = None
        self.use_ecu = ecu                  # False: power states only, no ECU decisions (internal grounds stay)
        self.pullups = []                   # unit inputs pulled up inside: high unless something grounds them
        self.ruled = {}                     # coil-driving outputs the manual sets in this state: pin -> high / low

    # ---------------------------------------------------------------- edges and devices
    def edge_ok(self, i):
        for f, v in self.G["edges"][i].get("cond") or []:
            if f in self.opt and self.opt[f] != v:
                return False
        return True

    def conducts(self, i):
        e = self.G["edges"][i]
        if not self.edge_ok(i) or e["kind"] == "drain":
            return False
        if e["kind"] == "internal":
            a, z = self.G["nodes"].get(e["a"], {}), self.G["nodes"].get(e["b"], {})
            return a.get("ctype") in PASS or z.get("ctype") in PASS
        return True

    def device_links(self, cid, pin, rel, mode):
        c = self.G["components"].get(cid)
        if not c:
            return []
        ep = pin[pin.rfind("-") + 1:]
        full = lambda p: f"{cid}-{p}"
        if c.get("type") == "fuse":
            return [p for p in c["pins"] if p != pin]
        b = c.get("behavior")
        if not b:
            # a load (valve, injector, motor...): a feed shows through it, ground doesn't flow back; so does a
            # choke or winding drawn inside a part (the stop lamp feed through the noise filter)
            if mode != "live":
                return []
            if c.get("load"):
                return [p for p in c["pins"] if p != pin]
            return [q for pr in c.get("passes") or [] if pin in pr for q in pr if q != pin]
        if b.get("kind") == "diode":
            return [full("K")] if mode == "live" and ep == "A" else []
        if b.get("kind") == "resistor":
            return [] if mode == "gnd" else [p for p in c["pins"] if p != pin]
        out = []

        def pairs(closed):
            for a, z in closed:
                if a == ep:
                    out.append(full(z))
                if z == ep:
                    out.append(full(a))
        if b.get("kind") == "relay":
            coil = b.get("coil") or []
            if mode == "live" and ep in coil:          # the coil passes a feed to the ECU side (pull-up)
                out.extend(full(p) for p in coil if p != ep)
            for sw in b.get("switches", []):
                cont = sw.get("no", []) if rel.get(cid) else sw.get("nc", [])
                if sw.get("common") == ep:
                    out.extend(full(p) for p in cont)
                if ep in cont:
                    out.append(full(sw["common"]))
        elif b.get("positions"):
            want = self.ovr.get(cid) or (KEYPOS.get(self.state) if self.state else "LOCK")
            pos = next((p for p in b["positions"] if p["name"] == want), None)
            if pos:
                pairs(pos["closed"])
        elif not b.get("tables"):
            for k, sw in enumerate(b.get("switches", [])):
                st = self.ovr.get(f"{cid}@{k}") or self.ovr.get(cid)
                closed = switch_closed(sw, st)
                if sw.get("common") == ep:
                    out.extend(full(p) for p in closed)
                if ep in closed:
                    out.append(full(sw["common"]))
        for ti, tb in enumerate(b.get("tables") or []):
            want = self.ovr.get(f"{cid}#{ti}") or next((p["name"] for p in tb["positions"]
                                                         if p["name"].lower() in REST), None)
            pos = next((p for p in tb["positions"] if p["name"] == want), None)
            if pos:
                pairs(pos["closed"])
        return [p for p in out if p in self.G["nodes"]]

    def spread(self, seeds, rel, mode, blocked=None):
        N = self.G["nodes"]
        seen = {s for s in seeds if s in N}
        q = list(seen)
        while q:
            cur = q.pop()
            n = N.get(cur, {})
            for nx, i in self.adj[cur]:
                if nx not in seen and self.conducts(i) and not (blocked and nx in blocked):
                    seen.add(nx)
                    q.append(nx)
            if n.get("kind") == "pin" and n.get("ctype") not in PASS:
                for nx in self.device_links(n.get("connector"), cur, rel, mode):
                    if nx not in seen and not (blocked and nx in blocked):
                        seen.add(nx)
                        q.append(nx)
        return seen

    # ---------------------------------------------------------------- ECU outputs and power states
    def ecu_outputs(self):
        if self._ecu is not None:
            return self._ecu
        out = []
        for c in self.G["components"].values():
            b = c.get("behavior") or {}
            if c.get("type") != "relay" or b.get("kind") != "relay" or len(b.get("coil") or []) != 2:
                continue
            for p, ds in (b.get("coil_drivers") or {}).items():
                # other relays' coils on the same line (ACC1 / ACC2 driven together) don't make it a shared supply
                if len([d for d in ds if not d.startswith("RELAY:")]) > 4:
                    continue
                for d in ds:
                    dn = self.G["nodes"].get(d, {})
                    dc = self.G["components"].get(dn.get("connector"), {})
                    if dn.get("kind") != "pin" or dc.get("type") not in ("part", "junction") or not dn.get("func") \
                            or dc.get("behavior"):
                        continue
                    other = next(x for x in b["coil"] if x != p)
                    out.append({"relay": c["id"], "coil": f"{c['id']}-{p}", "other": f"{c['id']}-{other}", "driver": d})
        self._ecu = out
        return out

    def state_drive(self):
        ps = self.G["components"].get("_power_states") or {}
        st = next((x for x in ps.get("states", []) if x["name"] == self.state), None) if self.state else None
        return st.get("drive", []) if st else []

    def ecu_rules(self):
        """(sources, grounds, sinks) from the service manual's ECU rules for this state: outputs driven high,
        pins grounded inside a unit, and outputs read low - a low reading on a pin that something pulls up
        means the unit is sinking it (a low-side driver); with nothing pulling it up it means "not driving"."""
        src, gnd, sink, ruled = [], [], [], {}
        self.pullups = []
        coil = {o["driver"] for o in self.ecu_outputs()}
        for pid, r in (self.G.get("ecu_rules") or {}).items():
            if self.ovr.get(f"drive:{pid}") or pid not in self.G["nodes"]:
                continue
            mine = [i for _, i in self.adj[pid]]
            if mine and not any(self.edge_ok(i) for i in mine):
                continue                                        # this pin isn't in this car
            if r.get("pullup"):
                self.pullups.append(pid)
            elif r.get("gnd"):
                gnd.append(pid)
            elif self.use_ecu and self.state and applies(r.get("system"), self.opt):
                lvl = (r.get("drive") or {}).get(self.state)
                if lvl and pid in coil:
                    # switches a relay coil: whether "high" means sourcing it or just the coil's pull-up depends
                    # on which side the coil's other end is on, so it goes with the power chart's coil drivers
                    ruled[pid] = lvl
                elif lvl:
                    (src if lvl == "high" else sink).append(pid)
        self.ruled = ruled
        return src, gnd, sink

    def run(self):
        """Solve with the units' internal grounds first; then an output the manual reads high that nothing in
        the wiring feeds is the unit sourcing it, and one read low that the wiring pulls up is the unit sinking
        it. Outputs the wiring already explains are left to the wiring, so the manual still checks them."""
        src, egnd, sink = self.ecu_rules()
        first = self._solve([], egnd, set(egnd) | set(self.ruled))
        feed = [p for p in src if p not in first.live]
        pulled = [p for p in sink if p in first.live]
        if not feed and not pulled:
            return first
        return self._solve(feed, egnd + pulled, set(egnd) | set(feed) | set(pulled) | set(self.ruled))

    def _solve(self, ecu_src, ecu_gnd, manual):
        N = self.G["nodes"]
        relays = [c for c in self.G["components"].values() if (c.get("behavior") or {}).get("kind") == "relay"]
        rel, why = {}, {}
        for c in relays:
            if c["id"] in self.ovr:
                rel[c["id"]] = self.ovr[c["id"]] == "on"
                why[c["id"]] = "override"
        driven = lambda lvl: [k[6:] for k, v in self.ovr.items() if k.startswith("drive:") and v == lvl]
        base_g = [k for k, n in N.items() if n.get("kind") == "ground"] + driven("low") + ecu_gnd
        base_s = list(self.G.get("sources") or []) + driven("high") + ecu_src
        # an output switching a relay coil sources it when the coil's far end is grounded and sinks it when that's
        # live; the manual's reading (where it has one) says which of the two the unit does now, otherwise the
        # power chart's outputs do whichever fits
        allow = {d: "both" for d in driven("auto")}
        allow.update({d: "both" for d in self.state_drive() if f"drive:{d}" not in self.ovr and d not in self.ruled})
        allow.update({d: "src" if lvl == "high" else "gnd" for d, lvl in self.ruled.items()})
        autos = [(d, o, allow[d]) for d in allow for o in self.ecu_outputs() if o["driver"] == d]
        live, gnd = set(), set()
        logic = (self.G.get("ecu_logic") or []) if self.use_ecu else []
        l_sink, l_rel, l_feed = [], set(), []
        for _ in range(16):
            srcs = base_s + [d for d, o, a in autos if a != "gnd" and o["other"] in gnd and o["other"] not in live]
            grounds = base_g + [d for d, o, a in autos if a != "src" and o["other"] in live] + l_sink
            pl, pg = len(live), len(gnd)
            gnd = self.spread(grounds, rel, "gnd")
            live = self.spread(srcs + [p for p in self.pullups if p not in gnd] + l_feed, rel, "live", gnd)
            # the body ECU's reaction to the switches it reads (wired/logic.py): relays it turns on, lamps it sinks
            act = active(logic, gnd, live, self.inputs, self.state)
            l_feed = [p for r in act for p in r.get("feed") or []]
            l_sink = [p for r in act for p in r["sink"]]
            l_rel = {x for r in act for x in r["relays"]}
            changed = False
            for c in relays:
                if why.get(c["id"]) == "override":
                    continue
                coil = [f"{c['id']}-{p}" for p in c["behavior"].get("coil") or []]
                on = c["id"] in l_rel or \
                    len(coil) == 2 and ((coil[0] in live and coil[1] in gnd) or (coil[1] in live and coil[0] in gnd))
                if bool(rel.get(c["id"])) != on:
                    rel[c["id"]] = on
                    why[c["id"]] = "coil"
                    changed = True
            if not changed and len(live) == pl and len(gnd) == pg and set(l_sink) <= gnd and set(l_feed) <= live:
                break
        return Result(live, gnd, rel, frozenset(manual))
