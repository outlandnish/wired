"""Local inspector: serves the viewer, graph.json and page images rendered from the PDF.

    wired serve manual.pdf --graph out/graph.json --port 8765
"""
from __future__ import annotations

import functools
import http.server
import json
import os
import re
import threading
import webbrowser
from urllib.parse import urlparse

import pymupdf as fitz

STATIC = os.path.join(os.path.dirname(__file__), "static")


class Handler(http.server.SimpleHTTPRequestHandler):
    pdf_path = ""
    graph_path = ""
    _lock = threading.Lock()
    _doc = None

    def log_message(self, *a):
        pass

    swap_pdf = None            # a merged car (wired merge): the engine bay's manual, its pages numbered +1000
    _swap_doc = None

    @classmethod
    def doc(cls):
        if cls._doc is None:
            cls._doc = fitz.open(cls.pdf_path)
        return cls._doc

    @classmethod
    def page_of(cls, pno):
        """(document, page index) for a page number of the graph"""
        if pno >= 1000 and cls.swap_pdf:
            if cls._swap_doc is None:
                cls._swap_doc = fitz.open(cls.swap_pdf)
            return cls._swap_doc, pno - 1000 - 1
        return cls.doc(), pno - 1

    @staticmethod
    @functools.lru_cache(maxsize=96)
    def render(pdf_path, pno, zoom):
        with Handler._lock:
            d, i = Handler.page_of(pno)
            page = d[i]
            return page.get_pixmap(matrix=fitz.Matrix(zoom, zoom)).tobytes("png")

    def _send(self, body: bytes, ctype: str, cache=True):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if cache:
            self.send_header("Cache-Control", "max-age=3600")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        m = re.fullmatch(r"/page/(\d+)\.png", path)
        if m:
            pno = int(m.group(1))
            d, i = self.page_of(pno)
            if not 0 <= i < d.page_count:
                return self.send_error(404)
            return self._send(self.render(self.pdf_path, pno, 2.0), "image/png")
        if path == "/graph.json":
            with open(self.graph_path, "rb") as f:
                return self._send(f.read(), "application/json", cache=False)
        if path in ("/d3.min.js", "/sim.js", "/backend.js", "/worker.js", "/layout.worker.js", "/elk.bundled.js", "/canvas.js"):
            with open(os.path.join(STATIC, path[1:]), "rb") as f:
                return self._send(f.read(), "text/javascript", cache=path not in ("/sim.js", "/layout.worker.js", "/canvas.js"))
        if path in ("/", "/index.html"):
            with open(os.path.join(STATIC, "index.html"), "rb") as f:
                return self._send(f.read(), "text/html; charset=utf-8", cache=False)
        if path == "/decisions.json":
            from .build import load_decisions
            return self._send(json.dumps(load_decisions(self.pdf_path)).encode(), "application/json", cache=False)
        self.send_error(404)

    def do_POST(self):
        """Save an answer to a question the manual can't settle (which wire colour is right)."""
        if urlparse(self.path).path != "/decide":
            return self.send_error(404)
        if self.headers.get("Origin") not in (None, f"http://{self.headers.get('Host')}"):
            return self.send_error(403)                 # only the viewer itself may write
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0)) or 0))
            kind = body["kind"]
            if kind == "car":                           # your car's options: {"Cruise Control": true, ...}
                car = {str(k)[:80]: bool(v) for k, v in dict(body["options"]).items()}
                if len(car) > 64 or not all(re.fullmatch(r"[\w:./() +&'/\-]{1,80}", k) for k in car):
                    raise ValueError
            else:
                pin, choice = str(body["pin"]), body.get("choice")
                if kind != "colour" or not re.fullmatch(r"[\w:./*() +&'\-]{1,120}", pin):
                    raise ValueError
                cols = [str(c) for c in body.get("colours", [])][:8]
                if choice is not None and choice != "both" and choice not in cols:
                    raise ValueError
        except (ValueError, KeyError, TypeError):
            return self.send_error(400)
        from .build import decisions_path, load_decisions
        with self._lock:
            dec = load_decisions(self.pdf_path)
            if kind == "car":
                dec["options"] = car
            else:
                col = dec.setdefault("colour", {})
                if choice is None:
                    col.pop(pin, None)                      # undo
                else:
                    col[pin] = {"choice": choice, "colours": cols, "pages": body.get("pages", {}),
                                "at": __import__("time").strftime("%Y-%m-%d %H:%M")}
            tmp = decisions_path(self.pdf_path) + ".tmp"
            with open(tmp, "w") as f:
                json.dump(dec, f, indent=1, sort_keys=True)
            os.replace(tmp, decisions_path(self.pdf_path))
        self._send(json.dumps({"ok": True, "file": os.path.basename(decisions_path(self.pdf_path))}).encode(),
                   "application/json", cache=False)


def serve(pdf_path: str, graph_path: str, port: int = 8765, open_browser: bool = True):
    Handler.pdf_path = os.path.abspath(pdf_path)
    Handler.graph_path = os.path.abspath(graph_path)
    try:
        with open(graph_path) as f:
            swap = ((json.load(f).get("merge") or {}).get("manuals") or {}).get("1000")
        Handler.swap_pdf = os.path.abspath(swap) if swap and os.path.exists(swap) else None
    except (OSError, ValueError):
        pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"Wiring inspector running at {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
