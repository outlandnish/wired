"""wired command line.

  wired build  manual.pdf [-o out]          extract every circuit page -> out/graph.json (+ CSVs)
  wired serve  manual.pdf [-o out] [--port] open the interactive inspector (builds first if needed)
  wired query  out/graph.json A49           print a component and where each pin goes
  wired query  out/graph.json A49-2         print the net reached from one pin
  wired debug  manual.pdf 302 [png]         render a page with the extraction overlaid
  wired audit  out/graph.json               cross-page consistency checks (pin colour conflicts, joints, ...)
  wired coverage manual.pdf [--graph G]     is everything drawn in the graph? (strokes, pins, loose ends)
  wired validate [out/graph.json]           check the model against the service manual's terminal test values
  wired servicemanual sm.pdf [-o out.json]  one service manual's ECU terminal tables + abbreviations
  wired diff old.json new.json              pins that gained / lost connections between two builds
  wired mcp [out/graph.json]                serve the car to Claude Desktop / Claude Code (MCP over stdio)
  wired merge base.pdf swap.pdf -o out/mycar  one car from two manuals: body from one, engine bay from the other
  wired boundary out/mycar/graph.json       where the swapped harness meets the body: what doesn't line up
"""
import argparse
import json
import os
import sys

from .graphquery import Graph


def _progress_line():
    """A one-line progress bar on stderr when it's a terminal (nothing in logs or pipes)."""
    if not sys.stderr.isatty():
        return None
    import time
    t0 = time.time()

    def show(frac, label):
        bar = "#" * int(frac * 30)
        el = time.time() - t0
        eta = f", ~{el / frac - el:.0f}s left" if 0.05 < frac < 1 else ""
        sys.stderr.write(f"\r[{bar:<30}] {frac * 100:3.0f}% {label[:40]:<40}{eta:<14}")
        if frac >= 1:
            sys.stderr.write("\n")
        sys.stderr.flush()
    return show


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wired", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build"); b.add_argument("pdf"); b.add_argument("-o", "--out", default="out")
    b.add_argument("--service", help="service manual data from 'wired servicemanual' (optional)")
    b.add_argument("--first", type=int, default=50); b.add_argument("--last", type=int)
    s = sub.add_parser("serve"); s.add_argument("pdf"); s.add_argument("-o", "--out", default="out")
    s.add_argument("--service", help="service manual data from 'wired servicemanual' (optional)")
    s.add_argument("--port", type=int, default=8765); s.add_argument("--rebuild", action="store_true")
    s.add_argument("--no-browser", action="store_true")
    q = sub.add_parser("query"); q.add_argument("graph"); q.add_argument("id")
    au = sub.add_parser("audit"); au.add_argument("graph"); au.add_argument("-n", type=int, default=12)
    df = sub.add_parser("diff"); df.add_argument("old"); df.add_argument("new"); df.add_argument("-n", type=int, default=20)
    cv = sub.add_parser("coverage"); cv.add_argument("pdf"); cv.add_argument("--graph", default="out/graph.json")
    cv.add_argument("-p", "--pages", default=""); cv.add_argument("-n", type=int, default=20)
    va = sub.add_parser("validate"); va.add_argument("graph", nargs="?", default="out/graph.json"); va.add_argument("-n", type=int, default=40)
    va.add_argument("--option", action="append", default=[], help='vehicle option, e.g. "Automatic transmission (A/T)=no"')
    pr = sub.add_parser("protects", help="what loses its feed when a fuse blows")
    pr.add_argument("fuse"); pr.add_argument("graph", nargs="?", default="out/graph.json")
    pr.add_argument("--input", action="append", default=[], help='a driver input, e.g. "lights=Head" (repeatable)')
    pr.add_argument("--all-on", action="store_true", help="with everything switched on (lights, wipers, fogs, horn...)")
    wa = sub.add_parser("webapp", help="the viewer as static files: reads the PDF in the browser, no server")
    wa.add_argument("out")
    wa.add_argument("--vendor", nargs="?", const="download", help="include Pyodide and the PyMuPDF wasm wheel in the "
                    "site: downloaded (no folder given) or copied from a folder")
    nw = sub.add_parser("network", help="the buses, who is on them, and the gateways between them")
    nw.add_argument("graph", nargs="?", default="out/graph.json")
    mg = sub.add_parser("merge", help="one car from two manuals: the body from BASE, the engine bay from SWAP")
    mg.add_argument("base"); mg.add_argument("swap"); mg.add_argument("-o", "--out", default="out/merged")
    mg.add_argument("--harness", default="A,B,C,L,d", help="harness letters that come from SWAP (default: the engine bay)")
    bd = sub.add_parser("boundary", help="a merged car's harness boundary: what doesn't line up")
    bd.add_argument("graph", nargs="?", default="out/merged/graph.json"); bd.add_argument("--all", action="store_true")
    bd.add_argument("--answer", metavar="PIN=ANSWER", help="as-swap (wired like the engine bay's car), unused, "
                    "as-drawn, works (checked on the car), or clear; saved with your decisions, then merged again")
    bd.add_argument("--note", default="")
    mc = sub.add_parser("mcp", help="answer questions about the car from Claude Desktop / Claude Code (MCP, stdio)")
    mc.add_argument("graph", nargs="?", default="out/graph.json")
    sm = sub.add_parser("servicemanual"); sm.add_argument("pdf"); sm.add_argument("-o", "--out")
    d = sub.add_parser("debug"); d.add_argument("pdf"); d.add_argument("page", type=int); d.add_argument("png", nargs="?")
    a = ap.parse_args(argv)

    if a.cmd == "build":
        from .build import build
        build(a.pdf, a.out, a.first, a.last, service=a.service, progress=_progress_line())
    elif a.cmd == "serve":
        from .build import build
        from .server import serve
        gp = os.path.join(a.out, "graph.json")
        if a.rebuild or not os.path.exists(gp):
            build(a.pdf, a.out, service=a.service, progress=_progress_line())
        serve(a.pdf, gp, a.port, not a.no_browser)
    elif a.cmd == "query":
        g = Graph(json.load(open(a.graph)))
        print(g.describe(a.id))
    elif a.cmd == "audit":
        from .audit import audit
        audit(a.graph, a.n)
    elif a.cmd == "validate":
        from .validate import main as va_main
        va_main(a.graph, a.n, a.option)
    elif a.cmd == "protects":
        import json
        from .sim import protects
        with open(a.graph) as f:
            g = json.load(f)
        fid = a.fuse if a.fuse.startswith("FUSE:") else "FUSE:" + a.fuse
        if fid not in g["components"]:
            print(f"no fuse {fid!r}"); return 1
        ins = dict(g.get("inputs_all_on") or {}) if a.all_on else {}
        ins.update(dict(x.split("=", 1) for x in a.input))
        r = protects(g, fid, g.get("car") or {}, ins)
        c = g["components"][fid]
        print(f"{fid} ({c.get('rating', '?')}, {c.get('box', '')}): what loses its feed if it blows"
              + (", with everything on" if a.all_on else "") + (f", with {', '.join(a.input)}" if a.input else "") + ":")
        for cid, sts in sorted(r["parts"].items(), key=lambda x: (-len(x[1]), x[0])):
            print(f"  {(g['components'].get(cid) or {}).get('name', cid)} ({cid}): {', '.join(sts)}")
        if not r["parts"]:
            print("  nothing, with the switches as they are (try --input lights=Head, wiper=Low...)")
    elif a.cmd == "webapp":
        from .webapp import main as wa_main
        wa_main(a.out, a.vendor)
    elif a.cmd == "network":
        import json
        with open(a.graph) as f:
            g = json.load(f)
        for b in g.get("buses", []):
            print(f"{b['name']} ({', '.join(b.get('lines', []))}): {', '.join(b['devices'])}")
        gw = (g.get("network") or {}).get("gateways", {})
        if gw:
            print("gateways (units on more than one bus):")
            for d, bs in gw.items():
                print(f"  {d}: {', '.join(bs)}")
    elif a.cmd == "merge":
        from .merge import main as merge_main
        merge_main(a.base, a.swap, a.out, a.harness)
    elif a.cmd == "boundary":
        from .merge import print_boundary, answer
        if a.answer:
            pin, _, what = a.answer.rpartition("=")
            sys.exit(answer(a.graph, pin, what, a.note))
        print_boundary(a.graph, a.all)
    elif a.cmd == "mcp":
        from .mcp import main as mcp_main
        sys.exit(mcp_main(a.graph))
    elif a.cmd == "servicemanual":
        from .servicemanual import main as sm_main
        sm_main(a.pdf, a.out, progress=_progress_line())
    elif a.cmd == "diff":
        from .diff import diff
        diff(a.old, a.new, limit=a.n)
    elif a.cmd == "coverage":
        from .coverage import coverage
        pages = [int(x) for x in a.pages.split(",") if x] or None
        coverage(a.pdf, a.graph, pages, a.n)
    elif a.cmd == "debug":
        import pymupdf as fitz
        from .debug import render_overlay
        out = a.png or f"page{a.page}_debug.png"
        r = render_overlay(fitz.open(a.pdf), a.page, out)
        for w in r["wires"]:
            print(f"{w['kind']:8} {w['a']:>24} --[{w['color']:5}]-- {w['b']}")
        print("warnings:", r["warnings"], "\nwrote", out)


if __name__ == "__main__":
    sys.exit(main())
