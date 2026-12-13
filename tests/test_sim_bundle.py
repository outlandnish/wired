"""The simulation's one copy is sim/src/sim.ts; wired/static/sim.js is its build. Fails when the two are out of
step (edit the TypeScript, then `cd sim && npm run build`)."""
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIM = os.path.join(ROOT, "sim")


def test_sim_js_is_built_from_the_typescript(tmp_path):
    esbuild = os.path.join(SIM, "node_modules", ".bin", "esbuild")
    if not shutil.which("node") or not os.path.exists(esbuild):
        pytest.skip("node / sim's dev dependencies not installed (cd sim && npm install)")
    out = tmp_path / "sim.js"
    subprocess.run([esbuild, "src/index.ts", "--bundle", "--format=iife", "--global-name=WiredSim",
                    "--target=es2019", f"--outfile={out}"], cwd=SIM, check=True, capture_output=True)
    with open(os.path.join(ROOT, "wired", "static", "sim.js")) as f:
        assert f.read() == out.read_text(), "wired/static/sim.js is stale: cd sim && npm run build"


def test_python_runs_the_same_simulation():
    from wired.sim import Sim
    g = {"nodes": {"B-1": {"kind": "pin", "connector": "B", "ctype": "part"},
                   "F-1": {"kind": "pin", "connector": "FUSE:X", "ctype": "fuse"},
                   "F-2": {"kind": "pin", "connector": "FUSE:X", "ctype": "fuse"},
                   "L-1": {"kind": "pin", "connector": "L", "ctype": "part"}},
         "edges": [{"a": "B-1", "b": "F-1", "kind": "wire", "color": "R", "page": 1},
                   {"a": "F-2", "b": "L-1", "kind": "wire", "color": "R", "page": 1}],
         "components": {"FUSE:X": {"id": "FUSE:X", "type": "fuse", "pins": ["F-1", "F-2"]},
                        "B": {"id": "B", "type": "part", "pins": ["B-1"]},
                        "L": {"id": "L", "type": "part", "pins": ["L-1"]}},
         "sources": ["B-1"]}
    r = Sim(g, state="ON").run()
    assert r.live == {"B-1", "F-1", "F-2", "L-1"} and not r.gnd
