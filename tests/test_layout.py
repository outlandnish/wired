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
Promise.all(["regions", "map"].map(m => W.elkLayout(input, m, new ELK()))).then(ls => console.log(JSON.stringify(ls)));
"""


def layouts_of(graph):
    if not shutil.which("node"):
        pytest.skip("node not installed")
    e = _Engine.of(graph)
    with e._lock:
        inp = e.ctx.eval("JSON.stringify(WiredSim.layoutInput(WiredSim.canvasModel(M.G)))")
    r = subprocess.run(["node", "-e", RUN, STATIC], input=inp, capture_output=True, text=True, check=True)
    return json.loads(inp), json.loads(r.stdout)


def overlaps(a, b):
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]


@pytest.mark.skipif(not os.path.exists(BRZ), reason="no BRZ build")
@pytest.mark.parametrize("which", [0, 1], ids=["regions", "map"])
def test_brz_layout(which):
    with open(BRZ) as f:
        g = json.load(f)
    inp, ls = layouts_of(g)
    L = ls[which]
    devs = {d["id"]: d for d in inp["devices"]}
    assert set(L["devices"]) == set(devs)
    assert set(L["ports"]) == {x["id"] for d in inp["devices"] for x in d["pins"]}
    for did, b in L["devices"].items():                      # every port on its device's outline
        for x in devs[did]["pins"]:
            o = L["ports"][x["id"]]
            assert b["x"] - 3 <= o["x"] <= b["x"] + b["w"] + 3 and b["y"] - 3 <= o["y"] <= b["y"] + b["h"] + 3
    cs = list(L["clusters"].values())
    assert not any(overlaps(a, b) for i, a in enumerate(cs) for b in cs[i + 1:])
    by = {}
    for b in L["devices"].values():
        by.setdefault(b["cluster"], []).append(b)
    for bs in by.values():
        assert not any(overlaps(a, b) for i, a in enumerate(bs) for b in bs[i + 1:])
    # every net with ends on two devices is drawn: routed inside a cluster, or a cross-cluster wire
    drawn = {frozenset((r["a"], r["b"])) for r in L["routes"]} | {frozenset((c["a"], c["b"])) for c in L["cross"]}
    dev_of = {x["id"]: d["id"] for d in inp["devices"] for x in d["pins"]}
    for ends in inp["nets"]:
        on = {dev_of[e] for e in ends if e in dev_of}
        if len(on) > 1:
            assert any(set(p) <= set(ends) for p in drawn if len(p) == 2), ends
    if which == 1:
        assert not L["cross"] and not L["clusters"]
