"""The power simulation, from Python. The rules live in one place, sim/src/sim.ts (built to wired/static/sim.js):
the viewer loads that file, and this module runs the same file in an embedded V8 (mini-racer), so the model,
`wired validate` and what you see in the viewer can't drift apart.

    s = Sim(graph, state="ON", options={...}, inputs={"brake": "pressed"})
    r = s.run()                            # r.live, r.gnd: node ids; r.rel: relay id -> energised
"""
from __future__ import annotations

import atexit
import json
import os
import re
import threading
from collections import defaultdict

SIM_JS = os.path.join(os.path.dirname(__file__), "static", "sim.js")

# repair manual sections written for one variant: (words in the section title, vehicle option, value)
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


class Result:
    def __init__(self, live, gnd, rel, manual=frozenset(), why=None, auto_pins=frozenset()):
        self.live, self.gnd, self.rel = live, gnd, rel
        self.manual = manual        # pins whose level came from the ECU rules (not something to check them by)
        self.why = why or {}
        self.auto_pins = auto_pins


class _Engine:
    """One V8 context holding sim.js and one graph."""
    _lock = threading.Lock()
    _cache = []                     # [(graph, engine)], the last few graphs simulated

    def __init__(self, graph):
        from py_mini_racer import MiniRacer
        self.ctx = MiniRacer()
        with open(SIM_JS) as f:
            self.ctx.eval(f.read())
        g = graph if graph.get("section_variants") else dict(
            graph, section_variants=[[rx, "i", f, v] for rx, f, v in SECTION_VARIANTS])
        self.ctx.eval("var M = WiredSim.model(" + json.dumps(g, separators=(",", ":")) + ");")

    def run(self, cfg):
        with self._lock:
            return json.loads(self.ctx.eval("WiredSim.simulateJSON(M, " + json.dumps(cfg) + ")"))

    def call(self, fn, *args):
        with self._lock:
            return json.loads(self.ctx.eval(f"WiredSim.{fn}(M, " + ", ".join(json.dumps(a) for a in args) + ")"))

    def close(self):
        try:
            self.ctx.close()
        except Exception:
            pass

    @classmethod
    def of(cls, graph):
        for g, e in cls._cache:
            if g is graph:
                return e
        e = cls(graph)
        for _, old in cls._cache[2:]:
            old.close()
        cls._cache = [(graph, e)] + cls._cache[:2]
        return e

    @classmethod
    def close_all(cls):
        for _, e in cls._cache:
            e.close()
        cls._cache = []


atexit.register(_Engine.close_all)      # V8's threads keep the interpreter from exiting otherwise


class Sim:
    def __init__(self, graph, state=None, options=None, overrides=None, ecu=True, inputs=None, timeline=None):
        self.G = graph
        self.state = state
        self.opt = options or {}            # vehicle options: {"Automatic transmission (A/T)": False, ...}
        self.ovr = dict(overrides or {})    # set by hand: relay id, "drive:<pin>", "<cid>#<table>", ...
        self.inputs = dict(inputs or {})    # driver inputs: {"brake": "pressed"}
        self.use_ecu = ecu                  # False: power states only, no ECU decisions (internal grounds stay)
        # {"now": seconds, "events": [{"t": 0, "state": "ON"}, {"t": 2, "inputs": {"turn": "left"}}, ...]}
        self.timeline = timeline
        self._adj = None

    # ---- structure (which pins and edges belong to this car); no simulation rules here
    @property
    def adj(self):
        if self._adj is None:
            self._adj = defaultdict(list)
            for i, e in enumerate(self.G["edges"]):
                self._adj[e["a"]].append((e["b"], i))
                self._adj[e["b"]].append((e["a"], i))
        return self._adj

    def edge_ok(self, i):
        for f, v in self.G["edges"][i].get("cond") or []:
            if f in self.opt and self.opt[f] != v:
                return False
        return True

    def run(self):
        cfg = {"state": self.state, "options": self.opt, "overrides": self.ovr, "inputs": self.inputs,
               "noEcu": not self.use_ecu}
        if self.timeline:
            cfg["timeline"] = self.timeline
        r = _Engine.of(self.G).run(cfg)
        res = Result(set(r["live"]), set(r["gnd"]), r["rel"], frozenset(r["manual"]), r["why"],
                     frozenset(r["autoPins"]))
        res.logic = r["logic"]
        return res


def protects(graph, fuse, options=None, inputs=None, states=None):
    """What loses its feed when `fuse` blows: {"states": {state: [pins]}, "parts": {component: [states]}}."""
    return _Engine.of(graph).call("protectsJSON", {"options": options or {}, "inputs": inputs or {}}, fuse,
                                  states or ["OFF", "ACC", "ON", "RUN"])


def canvas_model(graph):
    """The viewer's canvas model (sim/src/canvas.ts): {"systems", "parts", "links", "nets"}."""
    e = _Engine.of(graph)
    with e._lock:
        return json.loads(e.ctx.eval("WiredSim.canvasModelJSON(M.G)"))
