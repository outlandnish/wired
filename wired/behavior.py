"""What's inside a relay or switch body, read from its symbol: which pins are a coil, which are contacts,
and which contacts a blade / wiper can connect. This is what makes state-dependent paths traceable
(ignition switch positions, relay-driven power states).

Returns, per connector, e.g.
  {"kind": "relay", "coil": ["1", "2"], "switches": [{"common": "3", "no": ["5"], "nc": []}]}
  {"kind": "selector", "switches": [{"common": "7", "reach": ["6", "8"]}, ...], "ganged": true}
"""
from __future__ import annotations

import math


def _d(p, q):
    return math.hypot(p[0] - q[0], p[1] - q[1])


def _inside(p, r, pad=0.0):
    return r[0] - pad <= p[0] <= r[2] + pad and r[1] - pad <= p[1] <= r[3] + pad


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


def _page_items(page):
    curves, thin, blades, dashed = [], [], [], []
    for g in page.get_drawings():
        w = g.get("width") or 0
        if not g.get("color") or "s" not in g["type"]:
            continue
        is_dashed = not str(g.get("dashes") or "[] 0").startswith("[]")
        for it in g["items"]:
            if it[0] == "c":
                curves.append(((it[1].x, it[1].y), (it[4].x, it[4].y),
                               [(q.x, q.y) for q in it[1:5]]))
            elif it[0] == "l":
                a, b = (it[1].x, it[1].y), (it[2].x, it[2].y)
                if is_dashed:
                    dashed.append((a, b))
                elif 0.7 <= w < 1.2:
                    thin.append((a, b))
                elif 1.2 <= w < 2.5 and abs(a[0] - b[0]) > 1 and abs(a[1] - b[1]) > 1:
                    blades.append((a, b))
    return curves, thin, blades, dashed


def analyze(page, bodies, pins_by_body):
    """bodies: {connector: rect}; pins_by_body: {connector: [(pin, (x, y))]} (pin anchors on this page)."""
    curves, thin, blades, dashed = _page_items(page)
    out = {}
    for conn, r in bodies.items():
        pins = pins_by_body.get(conn, [])
        if len(pins) < 2:
            continue
        cs = [c for c in curves if all(_inside(q, r, 3) for q in c[2])]
        ls = [l for l in thin if _inside(l[0], r, 3) and _inside(l[1], r, 3)]
        bl = [b for b in blades if _inside(b[0], r, 3) and _inside(b[1], r, 3)]
        if not cs and not bl:
            continue
        # curve groups: small closed circles = contact points; long helix = coil
        uf = _UF()
        for i, (a, b, _) in enumerate(cs):
            uf.f(i)
            for j in range(i):
                a2, b2, _ = cs[j]
                if min(_d(a, a2), _d(a, b2), _d(b, a2), _d(b, b2)) < 0.4:
                    uf.u(i, j)
        groups = {}
        for i in range(len(cs)):
            groups.setdefault(uf.f(i), []).append(cs[i])
        circles, coils = [], []
        for g in groups.values():
            pts = [q for c in g for q in c[2]]
            xs = [q[0] for q in pts]; ys = [q[1] for q in pts]
            w, h = max(xs) - min(xs), max(ys) - min(ys)
            if len(g) <= 5 and w < 5 and h < 5:
                circles.append(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(w, h) / 2))
            elif len(g) >= 5 and min(w, h) <= 9 and max(w, h) >= 8:
                ends = [c[0] for c in g] + [c[1] for c in g]
                # helix ends: endpoints that appear once
                once = [p for p in ends if sum(1 for q in ends if _d(p, q) < 0.4) == 1]
                coils.append(once or [ends[0], ends[-1]])
        if not coils and not bl:
            continue
        # leads: thin lines inside the body, chained; which pin and which element each chain touches
        ul = _UF()
        for i, (a, b) in enumerate(ls):
            ul.f(i)
            for j in range(i):
                a2, b2 = ls[j]
                if min(_d(a, a2), _d(a, b2), _d(b, a2), _d(b, b2)) < 1.0:
                    ul.u(i, j)
        chains = {}
        for i in range(len(ls)):
            chains.setdefault(ul.f(i), []).append(ls[i])

        def touches(chain, pt, tol):
            return any(min(_d(a, pt), _d(b, pt)) <= tol for a, b in chain)

        pin_of_element = {}
        for chain in chains.values():
            pin = None
            for pn, xy in pins:
                if any(min(_d(a, xy), _d(b, xy)) <= 11 for a, b in chain):
                    pin = pn
                    break
            if pin is None:
                continue
            for ci, (cx, cy, rad) in enumerate(circles):
                if touches(chain, (cx, cy), rad + 1.2):
                    pin_of_element[("c", ci)] = pin
            for ki, ends in enumerate(coils):
                for e in ends:
                    if touches(chain, e, 1.5):
                        pin_of_element.setdefault(("k", ki), set()).add(pin)
        # a contact circle can sit right on the pin's lead end without a separate chain
        for ci, (cx, cy, rad) in enumerate(circles):
            if ("c", ci) not in pin_of_element:
                near = min(pins, key=lambda p: _d(p[1], (cx, cy)))
                if _d(near[1], (cx, cy)) <= 12:
                    pin_of_element[("c", ci)] = near[0]

        coil_pins = sorted({p for k, v in pin_of_element.items() if k[0] == "k" for p in v}, key=_pinkey)
        # blades grouped by hinge: a wiper is drawn as a wedge of two lines from one hinge
        by_hinge, blade_lines = {}, {}
        for a, b in bl:
            for ci, (cx, cy, rad) in enumerate(circles):
                for end, other in ((a, b), (b, a)):
                    if _d(end, (cx, cy)) <= rad + 1.5:
                        by_hinge.setdefault(ci, []).append(other)
                        blade_lines.setdefault(ci, []).append((end, other))
        switches = []
        for hinge, tips in by_hinge.items():
            if ("c", hinge) not in pin_of_element:
                continue
            hx, hy = circles[hinge][:2]
            L = max(_d((hx, hy), t) for t in tips)
            cand = []
            for ci, (cx, cy, rad) in enumerate(circles):
                if ci == hinge or ("c", ci) not in pin_of_element or ci in by_hinge:
                    continue
                dh = _d((cx, cy), (hx, hy))
                # resting on the blade anywhere along it = closed; near its tip's sweep = can close
                line_gap = min(_seg_dist((cx, cy), a, b) for a, b in blade_lines[hinge]) - rad
                if line_gap <= 0.8 or 0.55 * L <= dh <= 1.7 * L:
                    gap = min(line_gap, min(_d((cx, cy), t) for t in tips) - rad)
                    cand.append((ci, gap))
            if not cand:
                continue
            common = pin_of_element[("c", hinge)]
            if coil_pins:
                # relay: touching contact = normally closed, nearest open one = normally open
                cand.sort(key=lambda x: x[1])
                nc = [pin_of_element[("c", ci)] for ci, gap in cand if gap <= 0.8]
                no = [pin_of_element[("c", ci)] for ci, gap in cand if gap > 0.8][:1]
                switches.append({"common": common, "no": no, "nc": nc})
            elif len(cand) == 1:
                ci, gap = cand[0]
                switches.append({"common": common, "no": [] if gap <= 0.8 else [pin_of_element[("c", ci)]],
                                 "nc": [pin_of_element[("c", ci)]] if gap <= 0.8 else []})
            else:
                ordered = sorted(cand, key=lambda x: math.atan2(circles[x[0]][1] - hy, circles[x[0]][0] - hx))
                rest = [pin_of_element[("c", ci)] for ci, gap in cand if gap <= 0.8]
                switches.append({"common": common, "reach": [pin_of_element[("c", ci)] for ci, _ in ordered],
                                 "at_rest": rest})
        # gang link between wipers: a column of short strokes (or a dashed line) joining them
        ganged = False
        if len(switches) > 1:
            hs = [circles[h][:2] for h in by_hinge]
            shorts = [(a, b) for a, b in ls if _d(a, b) < 8]
            for (x1, y1) in hs:
                for (x2, y2) in hs:
                    if (x1, y1) == (x2, y2):
                        continue
                    between = [l for l in shorts + dashed if min(y1, y2) < (l[0][1] + l[1][1]) / 2 < max(y1, y2)
                               and abs(l[0][0] - l[1][0]) < 0.5]
                    if len(between) >= 2 or any(_inside(l[0], r) for l in dashed):
                        ganged = True
        if not switches and not coil_pins:
            continue
        kind = "relay" if coil_pins else ("selector" if any("reach" in s for s in switches) else "switch")
        out[conn] = {"kind": kind, "coil": coil_pins, "switches": switches, "ganged": ganged}
    return out


def _seg_dist(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = dx * dx + dy * dy
    if L == 0:
        return _d(p, a)
    t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L))
    return _d(p, (a[0] + t * dx, a[1] + t * dy))


def _pinkey(p):
    return (len(p), p)
