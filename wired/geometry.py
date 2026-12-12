"""One reading of a page's vector drawing, shared by everything that interprets it.

PDF paths mix primitives: lines, rectangles ("re"), quads ("qu"), Bezier curves ("c"), and polygons built from
several lines. Different manuals (and different pages of one manual) draw the same symbol different ways: a
component body may be a rectangle, a quad or a notched polygon; a shield box a set of lines or a quad; an oval
four arcs. Everything downstream should see them the same way, so this module turns every path into:

- strokes: straight pieces (curves flattened), each with the width / colour / dash style of its path and the
  primitive it came from
- shapes: each closed sub-path with its real outline, bounding box, fill and stroke style

    geo = Geometry(page)
    geo.strokes, geo.shapes, geo.arcs
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field


@dataclass
class Stroke:
    a: tuple
    b: tuple
    width: float
    color: tuple | None
    dashed: bool
    kind: str          # "l" line, "re" rectangle side, "qu" quad side, "c" piece of a curve
    path: int          # index of the drawing it came from


@dataclass
class Shape:
    pts: list          # outline, in drawing order
    bbox: tuple
    fill: tuple | None
    color: tuple | None
    width: float
    dashed: bool
    kinds: str         # primitives that drew it, e.g. "re", "llllll", "cccc"
    path: int

    @property
    def rect_like(self):
        """an axis-aligned rectangle (4 corners on the bbox)"""
        if len(self.pts) not in (4, 5):
            return False
        x0, y0, x1, y1 = self.bbox
        return all((abs(p[0] - x0) < 0.6 or abs(p[0] - x1) < 0.6) and (abs(p[1] - y0) < 0.6 or abs(p[1] - y1) < 0.6)
                   for p in self.pts)

    @property
    def size(self):
        return self.bbox[2] - self.bbox[0], self.bbox[3] - self.bbox[1]


def _pt(p):
    return (p.x, p.y)


def _bezier(p0, p1, p2, p3, n=4):
    out = []
    for k in range(n + 1):
        t = k / n
        u = 1 - t
        out.append((u ** 3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t ** 3 * p3[0],
                    u ** 3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t ** 3 * p3[1]))
    return out


class Geometry:
    def __init__(self, page):
        self.drawings = page.get_drawings()
        self.strokes: list[Stroke] = []
        self.shapes: list[Shape] = []
        self.arcs: list[tuple] = []         # (bbox of one curve, path index): ovals are drawn as 4 quarter arcs
        self.curves: list[tuple] = []       # (control points p0..p3, width, colour, dashed): coils, contact circles
        for pi, g in enumerate(self.drawings):
            col, fill, w = g.get("color"), g.get("fill"), g.get("width") or 0
            dashed = not str(g.get("dashes") or "[] 0").startswith("[]")
            stroked = col is not None and "s" in (g.get("type") or "")
            sub, kinds = [], ""

            def flush(closed=False):
                nonlocal sub, kinds
                if len(sub) >= 3 and (closed or fill is not None or math.dist(sub[0], sub[-1]) < 0.6):
                    xs = [p[0] for p in sub]; ys = [p[1] for p in sub]
                    self.shapes.append(Shape(sub[:], (min(xs), min(ys), max(xs), max(ys)), fill,
                                             col if stroked else None, w, dashed, kinds, pi))
                sub, kinds = [], ""

            for it in g["items"]:
                op = it[0]
                if op in ("re", "qu"):
                    flush()
                    if op == "re":
                        r = it[1]
                        pts = [(r.x0, r.y0), (r.x1, r.y0), (r.x1, r.y1), (r.x0, r.y1)]
                    else:
                        q = it[1]
                        pts = [_pt(q.ul), _pt(q.ur), _pt(q.lr), _pt(q.ll)]
                    if stroked:
                        for k in range(4):
                            self.strokes.append(Stroke(pts[k], pts[(k + 1) % 4], w, col, dashed, op, pi))
                    sub, kinds = pts, op
                    flush(closed=True)
                    continue
                if op == "l":
                    a, b = _pt(it[1]), _pt(it[2])
                    if stroked:
                        self.strokes.append(Stroke(a, b, w, col, dashed, "l", pi))
                    if sub and math.dist(sub[-1], a) > 0.6:
                        flush()
                    if not sub:
                        sub = [a]
                    sub.append(b)
                    kinds += "l"
                elif op == "c":
                    p = [_pt(x) for x in it[1:5]]
                    xs = [q[0] for q in p]; ys = [q[1] for q in p]
                    self.arcs.append(((min(xs), min(ys), max(xs), max(ys)), pi))
                    if stroked:
                        self.curves.append((p, w, col, dashed))
                    pts = _bezier(*p)
                    if stroked:
                        for a, b in zip(pts, pts[1:]):
                            self.strokes.append(Stroke(a, b, w, col, dashed, "c", pi))
                    if sub and math.dist(sub[-1], pts[0]) > 0.6:
                        flush()
                    if not sub:
                        sub = [pts[0]]
                    sub += pts[1:]
                    kinds += "c"
            flush(closed=bool(g.get("closePath")))

    def filled(self, rgb, tol=0.03):
        return [s for s in self.shapes if s.fill is not None and all(abs(a - b) <= tol for a, b in zip(s.fill, rgb))]
