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
    try:
        subprocess.run([esbuild, "src/index.ts", "--bundle", "--format=iife", "--global-name=WiredSim",
                        "--target=es2019", f"--outfile={out}"], cwd=SIM, check=True, capture_output=True)
    except OSError as e:                  # node_modules installed for another OS (a Mac's, read from a Linux VM)
        pytest.skip(f"esbuild in sim/node_modules doesn't run here: {e}")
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


def test_webapp_files(tmp_path):
    import json
    from wired.webapp import main
    main(str(tmp_path), log=lambda *a: None)
    names = {p.name for p in tmp_path.iterdir()}
    assert {"index.html", "sim.js", "backend.js", "worker.js", "wired-py.json"} <= names
    src = json.loads((tmp_path / "wired-py.json").read_text())
    assert "wired/build.py" in src and "wired/extract.py" in src and "wired/server.py" not in src
    html = (tmp_path / "index.html").read_text()
    assert "window.WIRED_CONFIG" in html and 'src="backend.js"' in html
    # PWA: manifest with installable icons, a service worker precaching every file
    m = json.loads((tmp_path / "manifest.webmanifest").read_text())
    assert m["display"] == "standalone" and {"192x192", "512x512"} <= {i["sizes"] for i in m["icons"]}
    assert all((tmp_path / i["src"]).exists() for i in m["icons"])
    assert 'rel="manifest"' in html and 'serviceWorker.register("sw.js")' in html
    assert (tmp_path / "LICENSE").exists() and (tmp_path / "THIRD_PARTY_NOTICES.md").exists()   # AGPL: ships its terms
    sw = (tmp_path / "sw.js").read_text()
    if shutil.which("node"):                              # a syntax error stops the service worker registering
        subprocess.run(["node", "--check", str(tmp_path / "sw.js")], check=True)
    assert "__VERSION__" not in sw and '"index.html"' in sw and '"icons/icon-512.png"' in sw and '"sw.js"' not in sw


def test_text_reads_the_same_across_pymupdf_versions():
    # PyMuPDF 1.26 (the one built for the browser) joins "11" and "GD1" into one span; it's split again
    from wired.extract import _span_pieces
    ch = lambda c, x0, x1: {"c": c, "bbox": (x0, 287.1, x1, 296.2)}
    span = {"text": "11 GD1", "size": 6.22, "bbox": (65.5, 287.1, 89.1, 296.2),
            "chars": [ch("1", 65.5, 68.8), ch("1", 68.8, 72.1), ch(" ", 72.1, 76.9), ch("G", 76.9, 81.0),
                      ch("D", 81.0, 85.0), ch("1", 85.0, 89.1)]}
    assert [t for t, _ in _span_pieces(span)] == ["11", "GD1"]
    words = {"text": "Main Body", "size": 6.22, "bbox": (0, 0, 30, 9),
             "chars": [ch(c, i * 3.0, i * 3.0 + 3.0) for i, c in enumerate("Main Body")]}
    assert [t for t, _ in _span_pieces(words)] == ["Main Body"]          # a normal word space stays


def test_mcp_server_answers(tmp_path):
    # `wired mcp` builds sim/src/mcp.ts and serves the query layer over stdio
    import json
    import sys
    if not shutil.which("node") or not os.path.exists(os.path.join(SIM, "node_modules", "@modelcontextprotocol")):
        pytest.skip("node / sim's dev dependencies not installed (cd sim && npm install)")
    from wired.mcp import ensure_built, find_node
    err = ensure_built(find_node())
    if err:                                # e.g. sim/node_modules installed for another OS
        pytest.skip(f"can't build the server here: {err}")
    g = {"source": "t.pdf", "nodes": {
            "B-1": {"id": "B-1", "kind": "pin", "connector": "B", "pin": "1", "ctype": "part", "at": [[1, 0, 0]]},
            "F-1": {"id": "F-1", "kind": "pin", "connector": "FUSE:X", "pin": "1", "ctype": "fuse", "at": [[1, 0, 0]]},
            "F-2": {"id": "F-2", "kind": "pin", "connector": "FUSE:X", "pin": "2", "ctype": "fuse", "at": [[1, 0, 0]]},
            "L-1": {"id": "L-1", "kind": "pin", "connector": "L", "pin": "1", "ctype": "part", "func": "LAMP", "at": [[1, 0, 0]]}},
         "edges": [{"a": "B-1", "b": "F-1", "kind": "wire", "color": "R", "page": 1},
                   {"a": "F-2", "b": "L-1", "kind": "wire", "color": "R", "page": 1}],
         "components": {"FUSE:X": {"id": "FUSE:X", "type": "fuse", "name": "X fuse", "pins": ["F-1", "F-2"]},
                        "B": {"id": "B", "type": "part", "name": "Battery", "pins": ["B-1"]},
                        "L": {"id": "L", "type": "part", "name": "Lamp", "pins": ["L-1"]}},
         "pages": {"1": {"title": "Lamp", "system": "Lamp"}}, "sources": ["B-1"]}
    path = tmp_path / "graph.json"
    path.write_text(json.dumps(g))
    p = subprocess.Popen([sys.executable, "-m", "wired", "mcp", str(path)], cwd=ROOT, text=True,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        def rpc(i, method, params):
            p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n")
            p.stdin.flush()
            return json.loads(p.stdout.readline())
        rpc(1, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
        p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        found = json.loads(rpc(2, "tools/call", {"name": "find", "arguments": {"query": "LAMP"}})["result"]["content"][0]["text"])
        assert found["pins"][0]["pin"] == "L-1"
        feed = json.loads(rpc(3, "tools/call", {"name": "feed", "arguments": {"pin": "L-1"}})["result"]["content"][0]["text"])
        assert [h["part"] for h in feed["through"]] == ["FUSE:X"] and feed["live_in"] == ["OFF", "ACC", "ON", "START"]
    finally:
        p.terminate()
