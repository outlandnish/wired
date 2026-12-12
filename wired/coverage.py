"""Coverage: does the graph account for everything drawn?

Per circuit page:
  - harness strokes (thick wire segments) that ended up in no wire
  - pin labels with no wire on that page
  - loose ends
Whole graph:
  - device pins with no wire anywhere, page-edge stubs that never joined, unresolved arrow references

    wired coverage manual.pdf [--graph out/graph.json] [-p 52,53] [-n 20]
"""
from __future__ import annotations

import json
import re
import math
from collections import Counter, defaultdict

import pymupdf as fitz

from .extract import extract_page, read_geometry


def _d(a, b):
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def _pt_seg(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def page_coverage(page, pno, power_page=False):
    segs = read_geometry(page)[0]
    r = extract_page(page, pno)
    paths = [seg for w in r["wires"] for seg in w["path"]]
    out = {"page": pno, "uncovered": [], "lonely_pins": [], "loose": [], "unused_pin_text": [], "unused_colour": []}
    bodies_ = read_geometry(page)[1]
    for s in segs:
        if s.width < 2 or math.hypot(s.b[0] - s.a[0], s.b[1] - s.a[1]) < 4:
            continue
        mid = ((s.a[0] + s.b[0]) / 2, (s.a[1] + s.b[1]) / 2)
        if any(r[0] < mid[0] < r[2] and r[1] < mid[1] < r[3] for r in bodies_):
            continue       # a device's internal leads (to a lamp element, a squib) are internals by design
        if not any(_pt_seg(mid, (p[0], p[1]), (p[2], p[3])) <= 1.5 for p in paths):
            out["uncovered"].append([round(v, 1) for v in (*s.a, *s.b)])
    wired = Counter()
    for w in r["wires"]:
        wired[w["a"]] += 1
        wired[w["b"]] += 1
    for t in r["terminals"]:
        if t["kind"] == "pin" and not wired[t["id"]] and not t["id"].startswith(("DIODE:", "RES:", "LAMP:")) \
                and not t["extra"].get("internal") and not re.search(r"-\*p\d", t["id"]):   # a block's lead to
            # something not modelled (the meter CPU's gauges): the build drops it
            if power_page and t["connector"].startswith(("FUSE:", "RELAY:")):
                continue      # Power Source pages: fuse / relay outputs end in a short lead on purpose
            out["lonely_pins"].append(t["id"])
        if t["kind"] == "end":
            out["loose"].append(t["id"])
    # text: pin numbers that became no terminal, colour labels with no wire beside them
    from .extract import read_texts, RE_PIN, is_color_label, _find_ovals
    from .geometry import Geometry
    used = [(t["pin"], t["xy"], tuple(t["extra"].get("label", ()))) for t in r["terminals"] if t["kind"] == "pin"]
    ovals = _find_ovals(page)
    bodies = read_geometry(page)[1]
    grids = [sh.bbox for sh in Geometry(page).shapes if sh.color is not None and sh.rect_like
             and sh.size[0] > 40 and sh.size[1] > 25]
    inside = lambda p, rs, pad=1: any(q[0] - pad <= p[0] <= q[2] + pad and q[1] - pad <= p[1] <= q[3] + pad for q in rs)
    texts_ = read_texts(page)
    for t in texts_:
        if t.size >= 9 or t.bold:
            continue
        # the digit of a variant tag "(*1 *2)" is not a pin number
        if any(u.text.rstrip().endswith(("*", "\u2217")) and abs(u.c[1] - t.c[1]) < 2 and -0.5 <= t.bbox[0] - u.bbox[2] < 3
               for u in texts_):
            continue
        if RE_PIN.match(t.text) and t.dir == (1, 0):
            # used: a terminal with this pin number sits right beside it (its label, or the code circle next to it)
            def gap(lab):
                dx = max(lab[0] - t.bbox[2], t.bbox[0] - lab[2], 0); dy = max(lab[1] - t.bbox[3], t.bbox[1] - lab[3], 0)
                return math.hypot(dx, dy)
            near_used = any(pin == t.text and (math.dist(xy, t.c) < 14 or (lab and gap(lab) < 6)) for pin, xy, lab in used)
            if not near_used and not inside(t.c, ovals) and not inside(t.c, grids, 0):
                out["unused_pin_text"].append((t.text, round(t.c[0]), round(t.c[1])))
        elif is_color_label(t.text) and not inside(t.c, bodies, 0):    # labels on a device's internal leads
            if not any(_pt_seg(t.c, (p[0], p[1]), (p[2], p[3])) <= 12 for p in paths):    # are expected unused
                out["unused_colour"].append((t.text, round(t.c[0]), round(t.c[1])))
    return out


def graph_gaps(graph_path):
    g = json.load(open(graph_path))
    N, E = g["nodes"], g["edges"]
    deg = Counter()
    for e in E:
        deg[e["a"]] += 1
        deg[e["b"]] += 1
    return {
        "pins_without_wire": sorted(k for k, n in N.items() if n["kind"] == "pin" and not deg[k]
                                    and not k.startswith("DIODE:")),
        # a page edge whose other half was never found
        "dangling_page_edges": sorted(k for k, n in N.items() if n["kind"] == "offpage" and deg[k] <= 1
                                      and len({a[0] for a in n.get("at", [])}) < 2),
        # both halves found, but on one page the line reaches nothing modelled (an ECU's internal block)
        "one_sided_page_edges": sorted(k for k, n in N.items() if n["kind"] == "offpage" and deg[k] <= 1
                                       and len({a[0] for a in n.get("at", [])}) >= 2),
        "unresolved_refs": sorted(k for k, n in N.items() if n["kind"] == "ref" and not n.get("reaches")),
    }


def _stub_to_nowhere(doc, g, pid):
    """A pin whose lead out of its body is a short stub ending free, on every page it's drawn on."""
    from .extract import geometry
    node = g["nodes"][pid]
    if not node.get("at"):
        return False
    comp = g["components"].get(node.get("connector"), {})
    for pno, x, y in node["at"]:
        # the body is toward the part's other pins on this page; the lead out goes the other way
        others = [(a[1], a[2]) for p in comp.get("pins", []) if p != pid for a in g["nodes"][p].get("at", []) if a[0] == pno]
        st = [s for s in geometry(doc[pno - 1]).strokes if s.kind == "l" and s.width < 1.5]
        ok = False
        for s in st:
            if min(_d(s.a, (x, y)), _d(s.b, (x, y))) >= 9:
                continue
            far = s.b if _d(s.a, (x, y)) < _d(s.b, (x, y)) else s.a
            # the lead out of the body (not the one inside it to the symbol) stops short, touching nothing
            near = s.a if far is s.b else s.b
            outward = all(_d(far, o) > _d(near, o) for o in others) if others else _d(far, (x, y)) > 15
            if outward and _d(s.a, s.b) <= 40 and \
                    not any(t is not s and min(_d(t.a, far), _d(t.b, far)) < 1.5 for t in st):
                ok = True
        if not ok:
            return False
    return True


def coverage(pdf, graph_path=None, pages=None, limit=20, log=print):
    from .build import systems_by_page
    doc = fitz.open(pdf)
    sysmap, end = systems_by_page(doc)
    pages = pages or [p for p in range(50, end) if len(doc[p - 1].get_text()) >= 60
                      and ": Parts Location" not in doc[p - 1].get_text()
                      and ": Ground Points" not in doc[p - 1].get_text()]       # the pages the build reads
    rows = [page_coverage(doc[p - 1], p, "power source" in sysmap.get(p, "").lower()) for p in pages]
    tot = {k: sum(len(r[k]) for r in rows) for k in ("uncovered", "lonely_pins", "loose", "unused_pin_text", "unused_colour")}
    log(f"## pages: {len(rows)}; harness strokes in no wire: {tot['uncovered']}; "
        f"pin labels with no wire on their page: {tot['lonely_pins']}; loose ends: {tot['loose']}")
    log(f"## text: pin numbers that became no terminal: {tot['unused_pin_text']}; "
        f"wire colour labels with no wire: {tot['unused_colour']}")
    worst = sorted(rows, key=lambda r: -(len(r["uncovered"]) + len(r["lonely_pins"]) + len(r["loose"])))
    for r in worst[:limit]:
        n = len(r["uncovered"]) + len(r["lonely_pins"]) + len(r["loose"])
        if not n:
            break
        log(f"  p{r['page']}: {len(r['uncovered'])} strokes, pins {r['lonely_pins'][:8]}"
            f"{' …' if len(r['lonely_pins']) > 8 else ''}{', loose ' + str(r['loose']) if r['loose'] else ''}")
    gaps = graph_gaps(graph_path) if graph_path else {}
    if gaps.get("pins_without_wire"):
        # a fuse output drawn as a short stub to nowhere (the D-OP spare, the headlamp washer this car doesn't
        # have) is the diagram's own: listed apart from pins the reading missed
        g = json.load(open(graph_path))
        spare = [k for k in gaps["pins_without_wire"] if _stub_to_nowhere(doc, g, k)]
        gaps["pins_without_wire"] = [k for k in gaps["pins_without_wire"] if k not in spare]
        gaps["outputs drawn to nowhere (spare / not fitted)"] = spare
    for k, v in gaps.items():
        log(f"## {k.replace('_', ' ')}: {len(v)}")
        if v:
            log("   " + ", ".join(v[:limit]) + (" …" if len(v) > limit else ""))
    return {"pages": rows, "totals": tot, "graph": gaps}
