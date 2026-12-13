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
const t = Date.now();
new ELK().layout(W.elkGraph(input)).then(g => console.log(JSON.stringify({ ms: Date.now() - t, layout: W.flatten(g) })));
"""


def layout_of(graph):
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
def test_brz_layout():
    with open(BRZ) as f:
        g = json.load(f)
    inp, r = layout_of(g)
    L = r["layout"]
    assert set(L["parts"]) == {p["id"] for p in inp["parts"]}
    assert set(L["ports"]) == {x["id"] for p in inp["parts"] for x in p["pins"]}
    for pid, p in L["parts"].items():                      # every port on its part's outline
        for x in next(q for q in inp["parts"] if q["id"] == pid)["pins"]:
            o = L["ports"][x["id"]]
            assert p["x"] - 3 <= o["x"] <= p["x"] + p["w"] + 3 and p["y"] - 3 <= o["y"] <= p["y"] + p["h"] + 3
    cs = list(L["clusters"].values())
    assert not any(overlaps(a, b) for i, a in enumerate(cs) for b in cs[i + 1:])
    by = {}
    for p in L["parts"].values():
        by.setdefault(p["cluster"], []).append(p)
    for ps in by.values():
        assert not any(overlaps(a, b) for i, a in enumerate(ps) for b in ps[i + 1:])
    print(f"BRZ layout: {r['ms']} ms")
