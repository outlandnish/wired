"""`wired webapp OUT`: the viewer as plain static files, for any web host (GitHub Pages, a folder on a server):
no Python server behind it. You open a wiring diagram PDF in the page and it's read in your browser by this same
package, running in Pyodide with PyMuPDF compiled to WebAssembly (wired/static/worker.js). Nothing is uploaded.

By default Pyodide and the PyMuPDF wheel load from jsDelivr. With --vendor they're downloaded once from the npm
registry (into ~/.cache/wired/vendor) and copied into the site, so it needs nothing from elsewhere; --vendor DIR
copies them from DIR instead (pyodide.js, pyodide.asm.js, pyodide.asm.wasm, python_stdlib.zip, pyodide-lock.json
and a pymupdf-*-pyodide_*.whl, e.g. from `npm install pyodide@0.27.7 pymupdf-node`).

It's a progressive web app: installable, and after the first visit (and first read, for Pyodide from jsDelivr) it
works offline; the manual itself is kept in the browser (IndexedDB).

PyMuPDF is AGPL-licensed: a site that serves it should publish its source (this repository).
"""
from __future__ import annotations

import glob
import hashlib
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


MANIFEST = {
    "name": "wired", "short_name": "wired", "description": "a car wiring diagram inspector",
    "start_url": "./", "scope": "./", "display": "standalone", "background_color": "#f6f5f2", "theme_color": "#ffffff",
    "icons": [{"src": "icons/icon-192.png", "sizes": "192x192", "type": "image/png"},
              {"src": "icons/icon-512.png", "sizes": "512x512", "type": "image/png"},
              {"src": "icons/maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
              {"src": "icons/icon.svg", "sizes": "any", "type": "image/svg+xml"}],
}
HEAD = """<link rel="manifest" href="manifest.webmanifest">
<link rel="icon" href="icons/icon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="icons/apple-touch-icon.png">
<meta name="theme-color" content="#ffffff" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#1f1f1d" media="(prefers-color-scheme: dark)">"""


def write_sw(out):
    """sw.js precaches every file of the site; its version is their hash, so a rebuilt site replaces the cache"""
    files = sorted(os.path.relpath(os.path.join(d, f), out).replace(os.sep, "/")
                   for d, _, fs in os.walk(out) for f in fs if f != "sw.js")
    h = hashlib.sha256()
    for f in files:
        with open(os.path.join(out, f), "rb") as fh:
            h.update(f.encode() + fh.read())
    with open(os.path.join(STATIC, "sw.js")) as fh:
        sw = fh.read().replace("__VERSION__", h.hexdigest()[:12]).replace("__SHELL__", json.dumps(["./", *files]))
    with open(os.path.join(out, "sw.js"), "w") as fh:
        fh.write(sw)


def main(out, vendor=None, log=print):
    os.makedirs(out, exist_ok=True)
    for f in ("sim.js", "backend.js", "worker.js", "layout.worker.js", "elk.bundled.js", "canvas.js", "d3.min.js"):
        shutil.copy(os.path.join(STATIC, f), os.path.join(out, f))
    shutil.copytree(os.path.join(STATIC, "icons"), os.path.join(out, "icons"), dirs_exist_ok=True)
    root = os.path.dirname(HERE)
    for f in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        if os.path.exists(os.path.join(root, f)):
            shutil.copy(os.path.join(root, f), os.path.join(out, f))
    with open(os.path.join(out, "manifest.webmanifest"), "w") as fh:
        json.dump(MANIFEST, fh, indent=1)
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
                        f'<script>window.WIRED_CONFIG = {json.dumps(cfg)};\n'
                        'if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js");</script>\n'
                        '<script src="sim.js"></script>', 1)
    html = html.replace('<meta name="viewport" content="width=device-width, initial-scale=1">',
                        '<meta name="viewport" content="width=device-width, initial-scale=1">\n' + HEAD, 1)
    with open(os.path.join(out, "index.html"), "w") as fh:
        fh.write(html)
    write_sw(out)
    log(f"wrote the web app to {out}/ ({len(src)} Python files{', Pyodide and PyMuPDF included' if vendor else ', Pyodide and PyMuPDF from jsDelivr'})")
    log(f"try it: python -m http.server -d {out} 8000, then open http://127.0.0.1:8000")
