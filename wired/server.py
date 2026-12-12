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

    @classmethod
    def doc(cls):
        if cls._doc is None:
            cls._doc = fitz.open(cls.pdf_path)
        return cls._doc

    @staticmethod
    @functools.lru_cache(maxsize=96)
    def render(pdf_path, pno, zoom):
        with Handler._lock:
            page = Handler.doc()[pno - 1]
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
            if not 1 <= pno <= self.doc().page_count:
                return self.send_error(404)
            return self._send(self.render(self.pdf_path, pno, 2.0), "image/png")
        if path == "/graph.json":
            with open(self.graph_path, "rb") as f:
                return self._send(f.read(), "application/json", cache=False)
        if path == "/d3.min.js":
            with open(os.path.join(STATIC, "d3.min.js"), "rb") as f:
                return self._send(f.read(), "text/javascript")
        if path in ("/", "/index.html"):
            with open(os.path.join(STATIC, "index.html"), "rb") as f:
                return self._send(f.read(), "text/html; charset=utf-8", cache=False)
        self.send_error(404)


def serve(pdf_path: str, graph_path: str, port: int = 8765, open_browser: bool = True):
    Handler.pdf_path = os.path.abspath(pdf_path)
    Handler.graph_path = os.path.abspath(graph_path)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"Wiring inspector running at {url}  (Ctrl+C to stop)")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
