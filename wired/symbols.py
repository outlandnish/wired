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
            # an oval is clearly wider than tall; a round bulb or contact circle is not
            if n >= 3 and 6 <= x1 - x0 <= 20 and 5 <= y1 - y0 <= 12 and (x1 - x0) >= 1.2 * (y1 - y0):
                out.append((x0, y0, x1, y1))
    return out


def _tri_to_diode(pts):
    """a diode triangle -> anode (base side) and cathode (tip side) points just outside it"""
    dist = lambda a, b: math.hypot(a[0] - b[0], a[1] - b[1])
    sides = [(dist(pts[k], pts[(k + 1) % 3]), k) for k in range(3)]
    if min(x for x, _ in sides) < 5 or max(x for x, _ in sides) > 15:
        return None
    # the base is the odd side of the isosceles symbol
    lens = sorted(sides)
    base_k = lens[0][1] if abs(lens[1][0] - lens[2][0]) < abs(lens[0][0] - lens[1][0]) else lens[2][1]
    b0, b1 = pts[base_k], pts[(base_k + 1) % 3]
    tip = pts[(base_k + 2) % 3]
    mid = ((b0[0] + b1[0]) / 2, (b0[1] + b1[1]) / 2)
    ax = (tip[0] - mid[0], tip[1] - mid[1]); n = math.hypot(*ax) or 1; ax = (ax[0] / n, ax[1] / n)
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    box = (min(xs) - 0.6, min(ys) - 0.6, max(xs) + 0.6, max(ys) + 0.6)
    return {"box": box, "anode": (mid[0] - ax[0] * 1.6, mid[1] - ax[1] * 1.6),
            "cathode": (tip[0] + ax[0] * 1.6, tip[1] + ax[1] * 1.6),
            "c": ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), "tri": pts}


def _filled_triangles(page):
    """diodes drawn as a solid filled triangle (the glossary's style)"""
    out = []
    for sh in geometry(page).shapes:
        pts = [p for k, p in enumerate(sh.pts) if k == 0 or _dist(p, sh.pts[k - 1]) > 0.3]
        if len(pts) == 4 and _dist(pts[0], pts[-1]) < 0.6:
            pts = pts[:3]
        if sh.fill is not None and max(sh.fill) < 0.3 and len(pts) == 3 and 5 <= max(sh.size) <= 15:
            d = _tri_to_diode(pts)
            if d:
                out.append(d)
    return out


def _find_diodes(page):
    out = _filled_triangles(page)
    L = [(st.a, st.b) for st in geometry(page).strokes if st.kind == "l" and st.width <= 1.5]
    dist = lambda a, b: math.hypot(a[0] - b[0], a[1] - b[1])
    ends = {}
    for i, (a, b) in enumerate(L):
        if 6 <= dist(a, b) <= 14:
            for q in (a, b):
                ends.setdefault((round(q[0]), round(q[1])), []).append(i)
    seen = {tuple(sorted((round(p[0]), round(p[1])) for p in d["tri"])) for d in out}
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
            d = _tri_to_diode([a, b, c])
            if d:
                out.append(d)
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


def _find_dots(tiny, page=None):
    """Junction dots are drawn as small spirals of sub-point strokes (or, elsewhere, a small filled disc).
    Strokes are grouped by proximity, so a dot is one cluster with its true centre; a filled spiral has
    strokes right at its centre, an open contact ring (fuse, switch symbols) does not."""
    uf = _UF()
    cells = {}
    for i, p in enumerate(tiny):
        uf.f(i)
        cx, cy = int(p[0] // 2), int(p[1] // 2)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for j in cells.get((cx + dx, cy + dy), ()):
                    if _dist(p, tiny[j]) < 1.2:
                        uf.u(i, j)
        cells.setdefault((cx, cy), []).append(i)
    groups = {}
    for i in range(len(tiny)):
        groups.setdefault(uf.f(i), []).append(tiny[i])
    dots = []
    for pts in groups.values():
        if len(pts) < 8:
            continue
        c = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
        if max(_dist(p, c) for p in pts) <= 2.5 and min(_dist(p, c) for p in pts) < 0.6:
            dots.append(c)
    if page is not None:      # a dot drawn as a small filled round shape
        for sh in geometry(page).shapes:
            w, h = sh.size
            if sh.fill is not None and max(sh.fill) < 0.3 and 1.8 <= w <= 5 and 1.8 <= h <= 5 and abs(w - h) < 1 \
                    and "c" in sh.kinds and len(sh.kinds) <= 10:
                c = ((sh.bbox[0] + sh.bbox[2]) / 2, (sh.bbox[1] + sh.bbox[3]) / 2)
                if not any(_dist(c, d) < 1.5 for d in dots):
                    dots.append(c)
    return dots


def _find_octagons(short, page=None):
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
    if page is not None:      # an octagon drawn as one closed 8-sided outline (any line width)
        for sh in geometry(page).shapes:
            w, h = sh.size
            if sh.kinds == "l" * 8 or (sh.kinds.count("l") == 8 and "c" not in sh.kinds):
                if 9 < w < 26 and abs(w - h) < 3 and not any(abs(sh.bbox[0] - o[0]) < 1 and abs(sh.bbox[1] - o[1]) < 1
                                                             for o in out):
                    out.append(sh.bbox)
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


def find_link_fuses(page):
    """Fuses drawn inside another body (the fusible link block's 140A ALT / 80A MAIN): a short thick wave on a
    lead, with small contact circles at its ends. Returned with the two points where its leads end."""
    g = geometry(page)
    cs = [c for c in g.curves if 1.2 <= c[1] < 2.2]
    uf = _UF()
    for i, a in enumerate(cs):
        uf.f(i)
        for j in range(i):
            b = cs[j]
            # the two halves of the S are drawn apart (a gap where the lead's thin line shows through)
            if min(_dist(a[0][0], b[0][0]), _dist(a[0][0], b[0][3]), _dist(a[0][3], b[0][0]), _dist(a[0][3], b[0][3])) < 8:
                uf.u(i, j)
    groups = {}
    for i in range(len(cs)):
        groups.setdefault(uf.f(i), []).append(cs[i])
    leads = [s for s in g.strokes if s.kind == "l" and s.width < 1.2]
    out = []
    for gp in groups.values():
        pts = [q for c in gp for q in (c[0][0], c[0][3])]
        xs = [q[0] for q in pts]; ys = [q[1] for q in pts]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        vertical = h > w
        along, across = (h, w) if vertical else (w, h)
        if not (len(gp) >= 4 and 10 <= along <= 30 and across <= 5):
            continue
        cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        lo, hi = (min(ys), max(ys)) if vertical else (min(xs), max(xs))
        ends = []
        for target in (lo, hi):
            best = None
            for s in leads:
                for q in (s.a, s.b):
                    ax, cr = (q[1], q[0]) if vertical else (q[0], q[1])
                    if abs(cr - (cx if vertical else cy)) < 1 and abs(ax - target) <= 6.5 \
                            and (ax <= target if target == lo else ax >= target):
                        if best is None or abs(ax - target) < best[0]:
                            best = (abs(ax - target), q)
            if best:
                ends.append(best[1])
        if len(ends) == 2:
            out.append({"c": (cx, cy), "ends": ends, "vertical": vertical,
                        "box": (min(xs), min(ys), max(xs), max(ys))})
    return out


def find_lamps(page):
    """Bulbs: a round outline 6-22 pt across with a filament inside, and two leads ending on the outline."""
    g = geometry(page)
    cs = [(c[0][0], c[0][3], c[0]) for c in g.curves]
    uf = _UF()
    for i, a in enumerate(cs):
        uf.f(i)
        for j in range(i):
            b = cs[j]
            if min(_dist(a[0], b[0]), _dist(a[0], b[1]), _dist(a[1], b[0]), _dist(a[1], b[1])) < 0.4:
                uf.u(i, j)
    groups = {}
    for i in range(len(cs)):
        groups.setdefault(uf.f(i), []).append(cs[i])
    leads = [s for s in g.strokes if s.kind == "l" and s.width < 1.5]
    out = []
    for gp in groups.values():
        pts = [q for c in gp for q in c[2]]
        xs = [q[0] for q in pts]; ys = [q[1] for q in pts]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        if not (3 <= len(gp) <= 6 and 6 <= w <= 22 and abs(w - h) < 2):
            continue
        cx, cy, rad = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, w / 2
        filament = any(all(_dist(q, (cx, cy)) < rad - 0.8 for q in c[0]) for c in g.curves)
        if not filament:
            continue
        ends = []
        for s in leads:
            for q in (s.a, s.b):
                # leads end on the outline or run through it to the filament
                if _dist(q, (cx, cy)) < rad + 1.5 and not any(_dist(q, e) < 1 for e in ends):
                    ends.append(q)
        if len(ends) == 2:
            out.append({"box": (cx - rad, cy - rad, cx + rad, cy + rad), "ends": ends, "c": (cx, cy)})
    return out


def _near_strokes(page, box, reach):
    """strokes within `reach` of a symbol's box but not inside it"""
    x0, y0, x1, y1 = box
    inside = lambda p: x0 - 0.7 <= p[0] <= x1 + 0.7 and y0 - 0.7 <= p[1] <= y1 + 0.7
    near = lambda p: x0 - reach <= p[0] <= x1 + reach and y0 - reach <= p[1] <= y1 + reach
    return [s for s in geometry(page).strokes if s.kind in ("l", "c") and (near(s.a) or near(s.b))
            and not (inside(s.a) and inside(s.b))]


def classify_diode(page, d):
    """diode / LED (arrows pointing away) / photodiode (arrows pointing in) / zener (bent cathode bar).
    An arrow's head may be a small filled triangle or a small outlined (hatched) one."""
    c = d["c"]
    near = _near_strokes(page, d["box"], 14)
    arrows = [s for s in near if s.kind == "l" and 6 <= _dist(s.a, s.b) <= 12 and min(_dist(s.a, c), _dist(s.b, c)) > 4]
    filled = [((sh.bbox[0] + sh.bbox[2]) / 2, (sh.bbox[1] + sh.bbox[3]) / 2) for sh in geometry(page).shapes
              if sh.fill is not None and max(sh.size) < 5 and len(sh.pts) <= 4]
    shorts = [s for s in near if s.kind == "l" and 2.0 <= _dist(s.a, s.b) <= 4.5]

    def is_head(p):
        return any(_dist(p, f) < 3 for f in filled) or \
            sum(1 for s in shorts if min(_dist(s.a, p), _dist(s.b, p)) < 0.6) >= 2
    out_n = in_n = 0
    for s in arrows:
        far, close = (s.a, s.b) if _dist(s.a, c) > _dist(s.b, c) else (s.b, s.a)
        if is_head(far):
            out_n += 1
        elif is_head(close):
            in_n += 1
    if out_n >= 2 or in_n >= 2:
        return "led" if out_n >= in_n else "photodiode"
    k = d["cathode"]
    tail = [s for s in _near_strokes(page, d["box"], 4) if s.kind == "l" and 1.5 <= _dist(s.a, s.b) <= 4.5
            and min(_dist(s.a, k), _dist(s.b, k)) < 6]
    return "zener" if tail else "diode"


def classify_resistor(page, r):
    """resistor / variable (a diagonal through it) / thermistor (in a rounded box) / tapped (leads part-way)"""
    x0, y0, x1, y1 = r["box"]
    near = _near_strokes(page, r["box"], 9)
    if sum(1 for s in near if s.kind == "c") >= 3:
        return "thermistor"
    for s in near:
        if s.kind == "l" and _dist(s.a, s.b) > 12 and abs(s.a[0] - s.b[0]) > 3 and abs(s.a[1] - s.b[1]) > 3:
            return "variable"
    ends = r["ends"]
    for s in near:
        for p in (s.a, s.b):
            if x0 + 2 < p[0] < x1 - 2 and y0 - 1.5 <= p[1] <= y1 + 1.5 and min(_dist(p, e) for e in ends) > 3:
                return "tapped"
    return "resistor"


def find_ground_symbols(page):
    """Ground symbols: three or more horizontal thin lines stacked ~2-4 pt apart, centred on one x, each
    shorter than the one above. Returns the attachment point (centre of the top line)."""
    hs = [s for s in geometry(page).strokes if s.kind == "l" and s.width < 1.5 and abs(s.a[1] - s.b[1]) < 0.2
          and 2 <= abs(s.a[0] - s.b[0]) <= 22]
    hs = [((min(s.a[0], s.b[0]) + max(s.a[0], s.b[0])) / 2, s.a[1], abs(s.a[0] - s.b[0])) for s in hs]
    hs.sort(key=lambda h: (round(h[0]), h[1]))
    out, used = [], set()
    for i, (x, y, L) in enumerate(hs):
        if i in used:
            continue
        stack, cy, cl = [i], y, L
        for j, (x2, y2, L2) in enumerate(hs):
            if j in stack or j in used:
                continue
            if abs(x2 - x) < 1.0 and 1.8 <= y2 - cy <= 4.2 and L2 < cl - 0.8:
                stack.append(j); cy, cl = y2, L2
        if len(stack) >= 3:
            used.update(stack)
            out.append({"top": (x, y), "c": (x, (y + cy) / 2), "box": (x - L / 2, y, x + L / 2, cy)})
    return out
