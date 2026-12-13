"""The canvas layout worker (wired/static/layout.worker.js), run in Node with the vendored elkjs."""
import json
import os
import shutil
import subprocess

import pytest

from wired.sim import _Engine

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATIC = os.path.join(ROOT, "wired", "static")
BRZ = os.environ.get("WIRED_GRAPH", os.path.join(ROOT, "out", "BRZ-wiring", "graph.json"))
RUN = """
const ELK = require(process.argv[1] + "/elk.bundled.js"), W = require(process.argv[1] + "/layout.worker.js");
const jobs = JSON.parse(require("fs").readFileSync(0, "utf8"));
Promise.all(jobs.map(([input, mode]) => W.elkLayout(input, mode, new ELK()))).then(ls => console.log(JSON.stringify(ls)));
"""
FOCUS = [("CAN", "bus"), ("ECM", "power"), ("Headlight", "system")]


@pytest.fixture(scope="module")
def layouts():
    if not os.path.exists(BRZ):
        pytest.skip("no BRZ build")
    if not shutil.which("node"):
        pytest.skip("node not installed")
    with open(BRZ) as f:
        g = json.load(f)
    e = _Engine.of(g)
    with e._lock:
        jobs = json.loads(e.ctx.eval("JSON.stringify((() => { const m = WiredSim.canvasModel(M.G), car = WiredSim.car(M.G);"
                                     f"const focus = {json.dumps(FOCUS)}.map(([s, v]) => [WiredSim.focusInput(m, car, s, v).input, 'focus']);"
                                     "const o = WiredSim.systemsOverview(m, M.G, M.G.car || {});"
                                     "return [...focus, [{ boxes: o.boxes.map(b => ({ id: b.id, w: 160, h: 70 })), links: o.links }, 'overview']]; })())"))
    r = subprocess.run(["node", "-e", RUN, STATIC], input=json.dumps(jobs), capture_output=True, text=True, check=True)
    return jobs, json.loads(r.stdout)


def overlaps(a, b):
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]


@pytest.mark.parametrize("which", range(len(FOCUS)), ids=[f"{v}:{s}" for s, v in FOCUS])
def test_focus_layout(layouts, which):
    jobs, ls = layouts
    inp, L = jobs[which][0], ls[which]
    devs = {d["id"]: d for d in inp["devices"]}
    assert set(L["devices"]) == set(devs)
    assert set(L["ports"]) == {x["id"] for d in inp["devices"] for x in d["pins"]}
    for did, b in L["devices"].items():                      # every port on its device's outline
        for x in devs[did]["pins"]:
            o = L["ports"][x["id"]]
            assert b["x"] - 3 <= o["x"] <= b["x"] + b["w"] + 3 and b["y"] - 3 <= o["y"] <= b["y"] + b["h"] + 3
    bs = list(L["devices"].values())
    assert not any(overlaps(a, b) for i, a in enumerate(bs) for b in bs[i + 1:])
    at = {**L["ports"], **L["junctions"]}
    for r in L["routes"]:                                     # every wire starts and ends on its ports / junctions
        ends = [at[r["a"]], at[r["b"]]]
        for q in (r["points"][0], r["points"][-1]):
            assert min(abs(e["x"] - q[0]) + abs(e["y"] - q[1]) for e in ends) <= 4, r
    owner = {x["id"]: d["id"] for d in inp["devices"] for x in d["pins"]}
    for j in L["junctions"].values():                         # a junction branches to pins of one device
        assert len(j["pins"]) > 1 and len({owner[p] for p in j["pins"]}) == 1
    pins = lambda e: L["junctions"][e]["pins"] if e in L["junctions"] else [e]
    drawn = {frozenset([*pins(r["a"]), *pins(r["b"])]) for r in L["routes"]}
    for ends in inp["nets"]:                                  # every net between two devices is routed
        if len({owner[e] for e in ends}) > 1:
            assert any(p <= set(ends) for p in drawn), ends


def test_overview_layout(layouts):
    jobs, ls = layouts
    inp, L = jobs[-1][0], ls[-1]
    assert set(L["boxes"]) == {b["id"] for b in inp["boxes"]}
    bs = list(L["boxes"].values())
    assert not any(overlaps(a, b) for i, a in enumerate(bs) for b in bs[i + 1:])
