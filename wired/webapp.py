"""`wired webapp OUT`: the viewer as plain static files, for any web host (GitHub Pages, a folder on a server):
no Python server behind it. You open a wiring diagram PDF in the page and it's read in your browser by this same
package, running in Pyodide with PyMuPDF compiled to WebAssembly (wired/static/worker.js). Nothing is uploaded.

By default Pyodide and the PyMuPDF wheel load from jsDelivr. With --vendor they're downloaded once from the npm
registry (into ~/.cache/wired/vendor) and copied into the site, so it needs nothing from elsewhere; --vendor DIR
copies them from DIR instead (pyodide.js, pyodide.asm.js, pyodide.asm.wasm, python_stdlib.zip, pyodide-lock.json
and a pymupdf-*-pyodide_*.whl, e.g. from `npm install pyodide@0.27.7 pymupdf-node`).

PyMuPDF is AGPL-licensed: a site that serves it should publish its source (this repository).
"""
from __future__ import annotations

import glob
import json
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(HERE, "static")
PYODIDE_FILES = ("pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json")


# the versions the in-browser reading is tested with (the PyMuPDF wheel is built for this Pyodide)
NPM = [("pyodide", "0.27.7"), ("pymupdf-node", "0.0.5")]


def fetch_vendor(log=print):
    """Download Pyodide and the PyMuPDF wasm wheel from the npm registry (no npm needed) into a cache folder."""
    import tarfile
    import urllib.request
    cache = os.path.join(os.path.expanduser("~"), ".cache", "wired", "vendor")
    for name, ver in NPM:
        dst = os.path.join(cache, f"{name}-{ver}")
        if os.path.isdir(dst):
            continue
        url = f"https://registry.npmjs.org/{name}/-/{name}-{ver}.tgz"
        log(f"downloading {url}")
        tgz = dst + ".tgz"
        os.makedirs(cache, exist_ok=True)
        urllib.request.urlretrieve(url, tgz)
        with tarfile.open(tgz) as t:
            try:
                t.extractall(dst, filter="data")
            except TypeError:                       # Python < 3.12
                t.extractall(dst)
        os.remove(tgz)
    return cache


def main(out, vendor=None, log=print):
    os.makedirs(out, exist_ok=True)
    for f in ("sim.js", "backend.js", "worker.js", "layout.worker.js", "elk.bundled.js", "canvas.js", "d3.min.js"):
        shutil.copy(os.path.join(STATIC, f), os.path.join(out, f))
    # the Python package, for the worker to load into Pyodide
    src = {}
    for f in sorted(glob.glob(os.path.join(HERE, "*.py"))):
        if os.path.basename(f) in ("server.py", "debug.py", "webapp.py", "__main__.py"):
            continue
        with open(f) as fh:
            src["wired/" + os.path.basename(f)] = fh.read()
    with open(os.path.join(out, "wired-py.json"), "w") as fh:
        json.dump(src, fh)
    cfg = {}
    if vendor == "download":
        vendor = fetch_vendor(log)
    if vendor:
        dst = os.path.join(out, "pyodide")
        os.makedirs(dst, exist_ok=True)
        for f in PYODIDE_FILES:
            hit = glob.glob(os.path.join(vendor, "**", f), recursive=True)
            if not hit:
                raise SystemExit(f"--vendor: {f} not found under {vendor}. Use --vendor with no folder to download "
                                 f"Pyodide and PyMuPDF, or `npm install pyodide@0.27.7 pymupdf-node` there first.")
            shutil.copy(hit[0], os.path.join(dst, f))
        wheels = glob.glob(os.path.join(vendor, "**", "pymupdf-*pyodide*.whl"), recursive=True)
        if not wheels:
            raise SystemExit(f"--vendor: no pymupdf-*pyodide*.whl under {vendor}")
        shutil.copy(wheels[0], os.path.join(dst, os.path.basename(wheels[0])))
        cfg = {"pyodide": "pyodide/", "wheel": "pyodide/" + os.path.basename(wheels[0])}
    with open(os.path.join(STATIC, "index.html")) as fh:
        html = fh.read()
    html = html.replace('<script src="sim.js"></script>',
                        f'<script>window.WIRED_CONFIG = {json.dumps(cfg)};</script>\n<script src="sim.js"></script>', 1)
    with open(os.path.join(out, "index.html"), "w") as fh:
        fh.write(html)
    log(f"wrote the web app to {out}/ ({len(src)} Python files{', Pyodide and PyMuPDF included' if vendor else ', Pyodide and PyMuPDF from jsDelivr'})")
    log(f"try it: python -m http.server -d {out} 8000, then open http://127.0.0.1:8000")
