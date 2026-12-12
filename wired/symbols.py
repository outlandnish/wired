"""Small symbols on a circuit page, each recognised once from the page geometry.

    splice octagons, junction dots, ovals (J/B pin and relay-block markers), diodes / LEDs, resistors

Everything that needs a symbol asks here, so a symbol drawn a new way is taught in one place.
"""
from __future__ import annotations

import math


def _dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


class _UF:
    def __init__(self):
        self.p = {}

    def f(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def u(self, a, b):
        self.p[self.f(a)] = self.f(b)


def geometry(page):
    from .extract import geometry as g
    return g(page)


def _find_ovals(page):
    """Small ovals drawn as quarter-arc curves (straight sides elsewhere); one path can hold many of them.
    Arcs of one path within a few points of each other are one oval."""
    out = []
    by_path = {}
    for bb, pi in geometry(page).arcs:
        if bb[2] - bb[0] <= 9 and bb[3] - bb[1] <= 9:
            by_path.setdefault(pi, []).append(bb)
    for arcs in by_path.values():
        groups = []
        for r in arcs:
            for gr in groups:
                if r[0] <= gr[2] + 5 and r[2] >= gr[0] - 5 and r[1] <= gr[3] + 3 and r[3] >= gr[1] - 3:
                    gr[:] = [min(gr[0], r[0]), min(gr[1], r[1]), max(gr[2], r[2]), max(gr[3], r[3]), gr[4] + 1]
                    break
            else:
                groups.append([*r, 1])
        for x0, y0, x1, y1, n in groups:
            if n >= 3 and 6 <= x1 - x0 <= 20 and 5 <= y1 - y0 <= 12:
                out.append((x0, y0, x1, y1))
    return out


def _find_diodes(page):
    L = [(st.a, st.b) for st in geometry(page).strokes if st.kind == "l" and st.width <= 1.5]
    dist = lambda a, b: math.hypot(a[0] - b[0], a[1] - b[1])
    ends = {}
    for i, (a, b) in enumerate(L):
        if 6 <= dist(a, b) <= 14:
            for q in (a, b):
                ends.setdefault((round(q[0]), round(q[1])), []).append(i)
    out, seen = [], set()
    for i, (a, b) in enumerate(L):
        if not 6 <= dist(a, b) <= 14:
            continue
        for j in ends.get((round(b[0]), round(b[1])), []):
            if j == i:
                continue
            c = L[j][1] if dist(L[j][0], b) < 0.6 else L[j][0]
            if dist(c, b) < 0.6 or dist(c, a) < 0.6:
                continue
            closed = any(k not in (i, j) and ((dist(L[k][0], c) < 0.6 and dist(L[k][1], a) < 0.6)
                                              or (dist(L[k][1], c) < 0.6 and dist(L[k][0], a) < 0.6))
                         for k in ends.get((round(c[0]), round(c[1])), []))
            if not closed:
                continue
            key = tuple(sorted((round(p[0]), round(p[1])) for p in (a, b, c)))
            if key in seen:
                continue
            seen.add(key)
            pts = [a, b, c]
            sides = [(dist(pts[k], pts[(k + 1) % 3]), k) for k in range(3)]
            if min(x for x, _ in sides) < 5 or max(x for x, _ in sides) > 15:
                continue
            # the base is the side whose ends are not equidistant... for an isosceles symbol: the odd side
            lens = sorted(sides)
            base_k = lens[0][1] if abs(lens[1][0] - lens[2][0]) < abs(lens[0][0] - lens[1][0]) else lens[2][1]
            b0, b1 = pts[base_k], pts[(base_k + 1) % 3]
            tip = pts[(base_k + 2) % 3]
            mid = ((b0[0] + b1[0]) / 2, (b0[1] + b1[1]) / 2)
            ax = (tip[0] - mid[0], tip[1] - mid[1]); n = math.hypot(*ax) or 1; ax = (ax[0] / n, ax[1] / n)
            xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
            box = (min(xs) - 0.6, min(ys) - 0.6, max(xs) + 0.6, max(ys) + 0.6)
            out.append({"box": box, "anode": (mid[0] - ax[0] * 1.6, mid[1] - ax[1] * 1.6),
                        "cathode": (tip[0] + ax[0] * 1.6, tip[1] + ax[1] * 1.6),
                        "c": ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)})
    return out


def _clip_out(a, b, r):
    """parts of segment a-b outside rect r"""
    dx, dy = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, a[0] - r[0]), (dx, r[2] - a[0]), (-dy, a[1] - r[1]), (dy, r[3] - a[1])):
        if p == 0:
            if q < 0:
                return [(a, b)]
            continue
        t = q / p
        if p < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
    if t0 >= t1:
        return [(a, b)]
    pt = lambda t: (a[0] + dx * t, a[1] + dy * t)
    out = []
    if t0 > 0:
        out.append((a, pt(t0)))
    if t1 < 1:
        out.append((pt(t1), b))
    return out


def _find_dots(tiny):
    """Junction dots are drawn as small spirals of sub-point strokes."""
    buckets = {}
    for x, y in tiny:
        buckets.setdefault((round(x / 4), round(y / 4)), []).append((x, y))
    dots = []
    for pts in buckets.values():
        if len(pts) >= 8:
            dots.append((sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)))
    return dots


def _find_octagons(short):
    """Splice octagons are closed loops of 8 short strokes."""
    uniq = {}
    for a, b in short:
        k = tuple(sorted([(round(a[0] * 2) / 2, round(a[1] * 2) / 2), (round(b[0] * 2) / 2, round(b[1] * 2) / 2)]))
        uniq[k] = (a, b)
    short = list(uniq.values())
    uf = _UF()
    for i, (a, b) in enumerate(short):
        uf.f(i)
        for j in range(i):
            c, d = short[j]
            if min(_dist(a, c), _dist(a, d), _dist(b, c), _dist(b, d)) < 0.6:
                uf.u(i, j)
    comps = {}
    for i in range(len(short)):
        comps.setdefault(uf.f(i), []).append(i)
    out = []
    for ids in comps.values():
        if len(ids) != 8:
            continue
        xs = [p[0] for i in ids for p in short[i]]
        ys = [p[1] for i in ids for p in short[i]]
        r = (min(xs), min(ys), max(xs), max(ys))
        wd, ht = r[2] - r[0], r[3] - r[1]
        diag = sum(1 for i in ids if abs(short[i][0][0] - short[i][1][0]) > 0.3 and abs(short[i][0][1] - short[i][1][1]) > 0.3)
        if 9 < wd < 26 and abs(wd - ht) < 3 and diag == 4:
            out.append(r)
    return out


def find_resistors(page, segs=None):
    """Resistors: a zigzag of five or more short thin diagonal strokes, chained end to end. Returned with its
    two terminals (the zigzag's ends); a potentiometer's wiper is not read yet."""
    st = [s for s in geometry(page).strokes if s.kind == "l" and s.width < 1.5 and 2 < _dist(s.a, s.b) < 9
          and abs(s.a[0] - s.b[0]) > 0.8 and abs(s.a[1] - s.b[1]) > 0.8]
    uf = _UF()
    for i, a in enumerate(st):
        uf.f(i)
        for j in range(i):
            b = st[j]
            if min(_dist(p, q) for p in (a.a, a.b) for q in (b.a, b.b)) < 0.4:
                uf.u(i, j)
    chains = {}
    for i in range(len(st)):
        chains.setdefault(uf.f(i), []).append(st[i])
    out = []
    for ch in chains.values():
        if len(ch) < 5:
            continue
        ends = [p for s in ch for p in (s.a, s.b)]
        once = [p for p in ends if sum(1 for q in ends if _dist(p, q) < 0.4) == 1]   # the two free ends
        if len(once) != 2:
            continue
        xs = [p[0] for p in ends]; ys = [p[1] for p in ends]
        out.append({"box": (min(xs), min(ys), max(xs), max(ys)), "ends": once,
                    "c": ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)})
    return out
