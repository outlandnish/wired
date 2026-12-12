"""The viewer's power simulation, in Python, rule for rule (wired/static/index.html: deviceLinks, spread,
simulate), so the model can be checked without a browser.

    s = Sim(graph, state="ON")             # push-start power state: OFF / ACC / ON / START / RUN
    r = s.run()                            # r.live, r.gnd: node ids; r.rel: relay id -> energised
"""
from __future__ import annotations

from collections import defaultdict

PASS = {"jb", "joint", "junction"}
KEYPOS = {"OFF": "LOCK", "ACC": "ACC", "ON": "ON", "START": "START", "RUN": "ON"}
REST = {"off", "free", "lock"}


class Result:
    def __init__(self, live, gnd, rel):
        self.live, self.gnd, self.rel = live, gnd, rel


class Sim:
    def __init__(self, graph, state=None, options=None, overrides=None):
        self.G = graph
        self.state = state
        self.opt = options or {}            # vehicle options: {"A/T": False, ...}
        self.ovr = dict(overrides or {})    # same keys as the viewer: relay id, "drive:<pin>", "<cid>#<table>", ...
        self.adj = defaultdict(list)
        for i, e in enumerate(graph["edges"]):
            self.adj[e["a"]].append((e["b"], i))
            self.adj[e["b"]].append((e["a"], i))
        self._ecu = None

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
            # a load (valve, injector, motor...): a feed shows through it, ground doesn't flow back
            return [p for p in c["pins"] if p != pin] if c.get("load") and mode == "live" else []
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
                allc = sw.get("no", []) + sw.get("nc", []) + sw.get("reach", [])
                closed = allc if st == "closed" else [] if st == "open" else sw.get("nc", [])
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

    def run(self):
        N = self.G["nodes"]
        relays = [c for c in self.G["components"].values() if (c.get("behavior") or {}).get("kind") == "relay"]
        rel, why = {}, {}
        for c in relays:
            if c["id"] in self.ovr:
                rel[c["id"]] = self.ovr[c["id"]] == "on"
                why[c["id"]] = "override"
        driven = lambda lvl: [k[6:] for k, v in self.ovr.items() if k.startswith("drive:") and v == lvl]
        base_g = [k for k, n in N.items() if n.get("kind") == "ground"] + driven("low")
        base_s = list(self.G.get("sources") or []) + driven("high")
        auto_pins = set(driven("auto")) | {d for d in self.state_drive() if f"drive:{d}" not in self.ovr}
        autos = [(d, o) for d in auto_pins for o in self.ecu_outputs() if o["driver"] == d]
        live, gnd = set(), set()
        for _ in range(16):
            srcs = base_s + [d for d, o in autos if o["other"] in gnd and o["other"] not in live]
            grounds = base_g + [d for d, o in autos if o["other"] in live]
            pl, pg = len(live), len(gnd)
            gnd = self.spread(grounds, rel, "gnd")
            live = self.spread(srcs, rel, "live", gnd)
            changed = False
            for c in relays:
                if why.get(c["id"]) == "override":
                    continue
                coil = [f"{c['id']}-{p}" for p in c["behavior"].get("coil") or []]
                on = len(coil) == 2 and ((coil[0] in live and coil[1] in gnd) or (coil[1] in live and coil[0] in gnd))
                if bool(rel.get(c["id"])) != on:
                    rel[c["id"]] = on
                    why[c["id"]] = "coil"
                    changed = True
            if not changed and len(live) == pl and len(gnd) == pg:
                break
        return Result(live, gnd, rel)
