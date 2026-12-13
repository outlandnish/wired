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
const input = JSON.parse(require("fs").readFileSync(0, "utf8"));
Promise.all(["skeleton", "regions", "map"].map(m => W.elkLayout(input, m, new ELK()))).then(ls => console.log(JSON.stringify(ls)));
"""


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
        inp = e.ctx.eval("JSON.stringify(WiredSim.layoutInput(WiredSim.canvasModel(M.G)))")
    r = subprocess.run(["node", "-e", RUN, STATIC], input=inp, capture_output=True, text=True, check=True)
    return json.loads(inp), dict(zip(["skeleton", "regions", "map"], json.loads(r.stdout)))


def overlaps(a, b):
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]


@pytest.mark.parametrize("mode", ["skeleton", "regions", "map"])
def test_brz_layout(layouts, mode):
    inp, ls = layouts
    L = ls[mode]
    devs = {d["id"]: d for d in inp["devices"]}
    owner = {x["id"]: d["id"] for d in inp["devices"] for x in d["pins"]}
    dev_of = owner.get
    assert set(L["devices"]) == set(devs)
    assert set(L["ports"]) == {x["id"] for d in inp["devices"] for x in d["pins"]}
    for did, b in L["devices"].items():                      # every port on its device's outline
        for x in devs[did]["pins"]:
            o = L["ports"][x["id"]]
            assert b["x"] - 3 <= o["x"] <= b["x"] + b["w"] + 3 and b["y"] - 3 <= o["y"] <= b["y"] + b["h"] + 3
    cs = list(L["clusters"].values())
    assert not any(overlaps(a, b) for i, a in enumerate(cs) for b in cs[i + 1:])
    bs = list(L["devices"].values())
    assert not any(overlaps(a, b) for i, a in enumerate(bs) for b in bs[i + 1:])
    at = {**L["ports"], **L["junctions"]}
    for r in L["routes"]:                                     # every wire starts and ends on its ports / junctions
        ends = [at[r["a"]], at[r["b"]]]
        for q in (r["points"][0], r["points"][-1]):
            assert min(abs(e["x"] - q[0]) + abs(e["y"] - q[1]) for e in ends) <= 4, r
    for j in L["junctions"].values():                         # a junction branches to pins of one device
        assert len(j["pins"]) > 1 and len({dev_of(p) for p in j["pins"]}) == 1
    if mode == "skeleton":
        return
    # every net with ends on two devices is routed
    pins = lambda e: L["junctions"][e]["pins"] if e in L["junctions"] else [e]       # a junction: the pins it feeds
    drawn = {frozenset([*pins(r["a"]), *pins(r["b"])]) for r in L["routes"]}
    for ends in inp["nets"]:
        if len({owner[e] for e in ends if e in owner}) > 1:
            assert any(p <= set(ends) for p in drawn), ends
