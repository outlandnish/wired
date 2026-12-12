"""What's inside a relay or switch body, read from its symbol: which pins are a coil, which are contacts,
and which contacts a blade / wiper can connect. This is what makes state-dependent paths traceable
(ignition switch positions, relay-driven power states).

Returns, per connector, e.g.
  {"kind": "relay", "coil": ["1", "2"], "switches": [{"common": "3", "no": ["5"], "nc": []}]}
  {"kind": "selector", "switches": [{"common": "7", "reach": ["6", "8"]}, ...], "ganged": true}
"""
from __future__ import annotations

import re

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
    from .extract import geometry
    geo = geometry(page)
    curves, thin, blades, dashed = [], [], [], []
    _STUBS.clear()
    _STUBS[id(page)] = []
    for p, w, col, is_dashed in geo.curves:
        curves.append((p[0], p[3], list(p)))
    for st in geo.strokes:
        if st.kind != "l" or st.color is None:
            continue
        a, b, w = st.a, st.b, st.width
        if st.dashed:
            dashed.append((a, b))
        elif 0.7 <= w < 1.2:
            thin.append((a, b))
        elif 1.2 <= w < 2.5 and abs(a[0] - b[0]) > 1 and abs(a[1] - b[1]) > 1:
            blades.append((a, b))
        elif w >= 2.5 and (abs(a[0] - b[0]) < 0.5 or abs(a[1] - b[1]) < 0.5):
            _STUBS.setdefault(id(page), []).append((a, b))     # a wire's coloured stub running into a body
    return curves, thin, blades, dashed


_STUBS = {}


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
        # a "coil" inside a round outline is a bulb's filament (the map light): not a relay coil
        globes = []
        for g in groups.values():
            pts = [q for c in g for q in c[2]]
            xs = [q[0] for q in pts]; ys = [q[1] for q in pts]
            w, h = max(xs) - min(xs), max(ys) - min(ys)
            if 3 <= len(g) <= 6 and 6 <= w <= 22 and abs(w - h) < 2:
                globes.append((min(xs), min(ys), max(xs), max(ys)))
        coils = [k for k in coils if not any(gx0 < sum(e[0] for e in k) / len(k) < gx1 and gy0 < sum(e[1] for e in k) / len(k) < gy1
                                             for gx0, gy0, gx1, gy1 in globes)]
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
        if not bl:
            # no blades: small circles are junction dots (a filter's choke meeting its RC branch), so leads
            # meeting at one are one conductor
            dots = []
            for g in groups.values():
                pts = [q for c in g for q in c[2]]
                xs = [q[0] for q in pts]; ys = [q[1] for q in pts]
                if max(xs) - min(xs) < 5 and max(ys) - min(ys) < 5:
                    dots.append(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(max(xs) - min(xs), max(ys) - min(ys)) / 2))
            # T-junctions: a lead ending on another lead's run (the dot drawn as a ring of tiny strokes)
            for i, (a, b) in enumerate(ls):
                for j, (a2, b2) in enumerate(ls):
                    if i != j and (_seg_dist(a, a2, b2) <= 0.6 or _seg_dist(b, a2, b2) <= 0.6):
                        ul.u(i, j)
            for (cx, cy, rad) in dots:
                at = [i for i, (a, b) in enumerate(ls) if _seg_dist((cx, cy), a, b) <= rad + 1.2]
                for i in at[1:]:
                    ul.u(at[0], i)
        chains = {}
        for i in range(len(ls)):
            chains.setdefault(ul.f(i), []).append(ls[i])

        def touches(chain, pt, tol):
            return any(min(_d(a, pt), _d(b, pt)) <= tol for a, b in chain)

        pin_of_element = {}
        # a pin sitting right on a contact circle (internal contact pins are placed at the circle) is its pin
        for ci, (cx, cy, rad) in enumerate(circles):
            on = [pn for pn, xy in pins if _d(xy, (cx, cy)) <= rad + 0.8]
            if on:
                pin_of_element[("c", ci)] = on[0]
        stubs = [st for st in _STUBS.get(id(page), []) if _inside(st[0], r, 3) and _inside(st[1], r, 3)]
        for chain in chains.values():
            pin = None
            for pn, xy in pins:
                if any(min(_d(a, xy), _d(b, xy)) <= 11 for a, b in chain):
                    pin = pn
                    break
            if pin is None and not bl:
                # a lead reaching its pin through the wire's coloured stub drawn inside the body (a solid colour
                # has no thin stripe to follow)
                for pn, xy in pins:
                    if any(min(_d(sa, xy), _d(sb, xy)) <= 11 and any(min(_d(a, q), _d(b, q)) <= 1.5 for a, b in chain
                                                                    for q in (sa, sb)) for sa, sb in stubs):
                        pin = pn
                        break
            if pin is None:
                continue
            for ci, (cx, cy, rad) in enumerate(circles):
                if touches(chain, (cx, cy), rad + 1.2):
                    pin_of_element.setdefault(("c", ci), pin)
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
        # a bank of parallel blades (push buttons side by side): each blade only reaches the contact along its
        # own line, not its neighbours' (a selector's wiper fans across contacts and keeps the wide sweep)
        dirs = [((b[0] - a[0]) / (_d(a, b) or 1), (b[1] - a[1]) / (_d(a, b) or 1)) for a, b in bl]
        # (three or more parallel blades: two parallel wipers are usually a ganged selector, like the ignition switch)
        par = [sum(1 for j in range(len(dirs)) if j != i and abs(dirs[i][0] * dirs[j][1] - dirs[i][1] * dirs[j][0]) < 0.05)
               for i in range(len(dirs))]
        bank = len(bl) >= 3 and max(par or [0]) >= 2
        # a blade with a contact at each end: the end that sweeps more contacts is the pivot, the other is the
        # contact it rests on (the map light's slide switch resting on DOOR)
        def n_cands(h):
            hx, hy = circles[h][:2]
            L = max(_d((hx, hy), t) for t in by_hinge[h])
            return sum(1 for ci, (cx, cy, rad) in enumerate(circles)
                       if ci != h and 0.55 * L <= _d((cx, cy), (hx, hy)) <= 1.7 * L)
        for h in list(by_hinge):
            for end, other in blade_lines.get(h, []):
                o = next((ci for ci, (cx, cy, rad) in enumerate(circles) if ci != h and _d(other, (cx, cy)) <= rad + 1.5), None)
                if o is not None and o in by_hinge and h in by_hinge:
                    drop = o if n_cands(h) >= n_cands(o) else h
                    by_hinge.pop(drop, None)
        cands = {}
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
                    if bank:
                        tip = max(tips, key=lambda t: _d(t, (hx, hy)))
                        v1 = (tip[0] - hx, tip[1] - hy); v2 = (cx - hx, cy - hy)
                        cosang = (v1[0] * v2[0] + v1[1] * v2[1]) / ((math.hypot(*v1) * math.hypot(*v2)) or 1)
                        if cosang < math.cos(math.radians(30)):
                            continue
                    gap = min(line_gap, min(_d((cx, cy), t) for t in tips) - rad)
                    cand.append((ci, gap))
            if cand:
                cands[hinge] = cand
        # two-way switch drawn as side-by-side blades (a stop light switch: 1-2 open, 4-3 closed, ganged): when there
        # are as many contacts as blades, each contact belongs to the blade it is nearest, not to every sweep
        allc = {ci for c in cands.values() for ci, _ in c}
        if len(cands) >= 2 and len(allc) == len(cands) and not coil_pins:
            best = {ci: min((gap, h) for h, c in cands.items() for cj, gap in c if cj == ci) for ci in allc}
            mine = {h: [(ci, g) for ci, g in c if best[ci][1] == h] for h, c in cands.items()}
            if all(len(v) == 1 for v in mine.values()):
                cands = mine
        switches = []
        for hinge, cand in cands.items():
            hx, hy = circles[hinge][:2]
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
                    # in a bank of push buttons, short strokes between hinges are resistors, not a gang link
                    if (len(between) >= 2 and not bank) or any(_inside(l[0], r) for l in dashed):
                        ganged = True
        if not switches:
            # a coil with no contact is a solenoid, motor winding or a noise filter's choke: it carries current
            # between the two pins on its ends (a feed passes through it)
            passes = []
            for ki in range(len(coils)):
                ps = sorted(pin_of_element.get(("k", ki), set()), key=_pinkey)
                if len(ps) == 2 and not any(str(x).startswith("*") for x in ps):
                    passes.append(ps)
            if passes and not bl:
                out[conn] = {"kind": "passive", "coil": [], "switches": [], "passes": passes}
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


def analyze_tables(page, bodies, pin_funcs, pin_xy=None):
    """Connection tables drawn inside switch bodies (headlight dimmer, light control, engine switch...):
    header row = terminal names, first column = positions, small circles joined by a line = connected.

    bodies: {connector: rect}; pin_funcs: {connector: {func_name: pin}}
    -> {connector: [{"terminals": [...], "positions": [{"name": "Low", "closed": [[pinA, pinB], ...],
                                                         "groups": [["EL", "HU"], ...]}]}]}
    """
    curves, thin, blades, dashed = _page_items(page)
    words = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            t = " ".join(s["text"].strip() for s in l["spans"] if s["text"].strip())
            if t:
                x0, y0, x1, y1 = l["bbox"]
                words.append((t.replace("–", "-"), ((x0 + x1) / 2, (y0 + y1) / 2), l["bbox"],
                              tuple(round(v) for v in l["dir"])))
    from .extract import geometry
    # switch position tables: any stroked rectangle (drawn as "re", a quad or four lines)
    grids = [sh.bbox for sh in geometry(page).shapes
             if sh.color is not None and sh.rect_like and sh.size[0] > 40 and sh.size[1] > 25]
    out = {}
    for conn, r in bodies.items():
        funcs = pin_funcs.get(conn, {})
        tables = [gr for gr in grids if r[0] - 1 <= gr[0] and gr[2] <= r[2] + 1 and r[1] - 1 <= gr[1] and gr[3] <= r[3] + 1
                  and (gr[2] - gr[0]) < (r[2] - r[0]) - 2]
        if not tables:
            # a small switch whose whole body is its table (the A/T Park/Neutral switch: P / N rows)
            tables = [gr for gr in grids if all(abs(gr[i] - r[i]) <= 1.5 for i in range(4))][:1]
        result = []
        for tb in tables:
            # contact dots: small closed curve groups inside the table
            cs = [c for c in curves if all(_inside(q, tb, 0.5) for q in c[2])]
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
            dots = []
            for gp in groups.values():
                pts = [q for c in gp for q in c[2]]
                xs = [q[0] for q in pts]; ys = [q[1] for q in pts]
                if max(xs) - min(xs) < 5 and max(ys) - min(ys) < 5:
                    dots.append(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2))
            if len(dots) < 2:
                continue
            rot = [(t, c, bb) for t, c, bb, dr in words if _inside(c, tb, 0.5) and dr in ((0, -1), (0, 1))]
            if rot and len(rot) >= 2 and min(bb[3] for t, c, bb in rot) < min(d[1] for d in dots):
                # positions as columns (rotated names on top), terminals as rows (the wiper switch)
                rt = _rotated_table(tb, dots, rot, [(t, c) for t, c, bb, dr in words if _inside(c, tb, 0.5)],
                                    thin + blades, funcs)
                if rt:
                    result.append(dict(rt, rect=[round(v, 1) for v in tb]))
                continue
            inside = [(t, c) for t, c, bb, dr in words if _inside(c, tb, 0.5)]
            top_y = min(c[1] for t, c in inside) if inside else tb[1]
            header = [(t, c) for t, c in inside if c[1] - top_y < 6 and c[0] > tb[0] + 15]
            if not header:
                # no terminal names over the columns (seat heater switch): each column of contacts is the pin
                # whose lead leaves the table straight above or below it
                xs = []
                for d in sorted(dots):
                    if not xs or d[0] - xs[-1][-1] > 3:
                        xs.append([d[0]])
                    else:
                        xs[-1].append(d[0])
                header = []
                pins_here = pin_xy.get(conn, []) if pin_xy else []
                for k, grp in enumerate(xs, 1):
                    x = sum(grp) / len(grp)
                    pn = _follow_to_pin(x, tb, thin, pins_here)
                    if pn is None:
                        near = min(pins_here, key=lambda pq: abs(pq[1][0] - x), default=None)
                        pn = near[0] if near and abs(near[1][0] - x) <= 6 else None
                    nm = next((f for f, q in funcs.items() if q == pn), None) if pn else None
                    header.append((nm or pn or f"c{k}", (x, top_y)))
                    if pn and not nm:
                        funcs = dict(funcs, **{pn: pn})
                if not any(n for n, _ in header if not re.fullmatch(r"c\d+", n)):
                    continue
            col_x = sorted((c[0], t) for t, c in header)
            first_col_right = min(x for x, _ in col_x) - 15
            # map each column to a pin: same terminal name, else the pin straight above/below the column
            col_pin = {}
            for x, name in col_x:
                loose = [f for f in funcs if f != name and len(name) >= 2 and
                         (name in f or (f.startswith(name[:2]) and f.endswith(name[-1])))]
                if name in funcs:
                    col_pin[name] = funcs[name]
                elif len(loose) == 1:                          # "SS1" -> "SSW1", "GND" -> "AGND"
                    col_pin[name] = funcs[loose[0]]
                elif pin_xy and conn in pin_xy:
                    near = min(pin_xy[conn], key=lambda pq: abs(pq[1][0] - x))
                    if abs(near[1][0] - x) <= 4:
                        col_pin[name] = near[0]
            # rows come from the position labels in the first column (a row may have no connections)
            row_labels = sorted(((c[1], t) for t, c in inside if c[0] < first_col_right and (c[1] - top_y >= 6 or
                                 not any(abs(c[1] - h[1][1]) < 1 and h[0] == t for h in header))),
                                key=lambda r0: r0[0])
            # position labels sit in one column; captions ("Dimmer / Switch") sit apart from it
            lab_x = {t: c[0] for t, c in inside}
            with_dots = [lab_x[t] for ry, t in row_labels if any(abs(d[1] - ry) < 5 for d in dots)]
            if with_dots:
                mid = sorted(with_dots)[len(with_dots) // 2]
                row_labels = [(ry, t) for ry, t in row_labels if abs(lab_x[t] - mid) < 12]
            positions = []
            for ry, label in row_labels:
                ds = sorted(d for d in dots if abs(d[1] - ry) < 5)
                ug = _UF()
                for i in range(len(ds)):
                    ug.f(i)
                for a, b in thin + blades:
                    if abs(a[1] - b[1]) < 0.5 and ds:
                        lo, hi = sorted((a[0], b[0]))
                        # only the dots on this line: a row can hold two lines a few points apart (seat heater High)
                        on = [i for i, d in enumerate(ds) if lo - 2.5 <= d[0] <= hi + 2.5 and abs(d[1] - a[1]) < 1.5]
                        # a column with no pin (it leads to a lamp drawn under the table): a line through it
                        # passes through that load, it doesn't join the terminals either side
                        if any(re.fullmatch(r"c\d+", min(col_x, key=lambda cx: abs(cx[0] - ds[i][0]))[1]) for i in on):
                            continue
                        for i in on[1:]:
                            ug.u(on[0], i)
                comp = {}
                for i, d in enumerate(ds):
                    col = min(col_x, key=lambda cx: abs(cx[0] - d[0]))[1]
                    comp.setdefault(ug.f(i), []).append(col)
                names = [t for _, t in col_x]
                grps = [sorted(set(v), key=names.index) for v in comp.values() if len(set(v)) > 1]
                closed = []
                for gp in grps:
                    pins = [col_pin[n] for n in gp if n in col_pin]
                    for i in range(len(pins)):
                        for j in range(i + 1, len(pins)):
                            closed.append([pins[i], pins[j]])
                positions.append({"name": label, "groups": grps, "closed": closed})
            if positions and all(p["closed"] for p in positions) and \
                    len({json_key(p["closed"]) for p in positions}) == 1:
                # every listed position closes the same contacts (Park/Neutral: P, N): the others leave it open
                positions.append({"name": "other", "groups": [], "closed": []})
            if positions and any(p["groups"] for p in positions):
                result.append({"terminals": [t for _, t in col_x], "pins": col_pin, "positions": positions,
                               "rect": [round(v, 1) for v in tb]})
        if result:
            out[conn] = result
    return out


def json_key(pairs):
    return tuple(sorted(tuple(sorted(p)) for p in pairs))


def _follow_to_pin(x, tb, lines, pins):
    """The pin a table column's lead reaches: start where a line leaves the table's top or bottom edge at x,
    follow joined line pieces (corners included) until one ends at a pin."""
    starts = [q for a, b in lines for q in (a, b) if abs(q[0] - x) < 1.5 and (abs(q[1] - tb[3]) < 1.5 or abs(q[1] - tb[1]) < 1.5)]
    if not starts:
        return None
    seen, st = set(), list(starts)
    while st:
        p = st.pop()
        key = (round(p[0], 1), round(p[1], 1))
        if key in seen:
            continue
        seen.add(key)
        for pin, xy in pins:
            if _d(p, xy) < 9:             # the pin's point is its label, a few points past where the lead ends
                return pin
        for a, b in lines:
            for u, v in ((a, b), (b, a)):
                if _d(u, p) < 1.0 and not _inside(v, tb, -1):
                    st.append(v)
    return None


def _rotated_table(tb, dots, rot, flat, lines, funcs):
    """A position table drawn turned: position names on top (rotated), terminal names down the left, contacts
    joined by vertical lines within a position's column."""
    first_dot_y = min(d[1] for d in dots)
    cols = sorted((c[0], t) for t, c, bb in rot if bb[3] < first_dot_y)
    rows = sorted((c[1], t) for t, c in flat if c[0] < cols[0][0] - 5 and c[1] > first_dot_y - 6)
    if len(cols) < 2 or len(rows) < 2:
        return None
    names = [t for _, t in rows]
    row_pin = {}
    for _, name in rows:
        if name in funcs:
            row_pin[name] = funcs[name]
    positions = []
    for cx, label in cols:
        ds = sorted((d for d in dots if abs(d[0] - cx) < 5), key=lambda d: d[1])
        ug = _UF()
        for i in range(len(ds)):
            ug.f(i)
        for a, b in lines:
            if ds and abs(a[0] - b[0]) < 0.5 and abs(a[0] - ds[0][0]) < 1.5:
                lo, hi = sorted((a[1], b[1]))
                on = [i for i, d in enumerate(ds) if lo - 2.5 <= d[1] <= hi + 2.5]
                for i in on[1:]:
                    ug.u(on[0], i)
        comp = {}
        for i, d in enumerate(ds):
            comp.setdefault(ug.f(i), []).append(min(rows, key=lambda r: abs(r[0] - d[1]))[1])
        grps = [sorted(set(v), key=names.index) for v in comp.values() if len(set(v)) > 1]
        closed = []
        for gp in grps:
            pins = [row_pin[n] for n in gp if n in row_pin]
            for i in range(len(pins)):
                for j in range(i + 1, len(pins)):
                    closed.append([pins[i], pins[j]])
        positions.append({"name": label, "groups": grps, "closed": closed})
    if not any(p["groups"] for p in positions):
        return None
    return {"terminals": names, "pins": row_pin, "positions": positions}


def internal_contacts(page, rect, pin_pts):
    """Switch contact circles inside a body that no internal lead chain connects to one of the body's pins
    (contacts on the device's own internal wiring, like the cruise control switch's buttons). Returned as
    (x, y, radius); the extractor gives each an internal pin so leads, resistors and blades can attach."""
    curves, thin, blades, dashed = _page_items(page)
    cs = [c for c in curves if all(_inside(q, rect, 3) for q in c[2])]
    ls = [l for l in thin if _inside(l[0], rect, 3) and _inside(l[1], rect, 3)]
    bl = [b for b in blades if _inside(b[0], rect, 3) and _inside(b[1], rect, 3)]
    if not cs or not bl:
        return []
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
    circles = []
    for g in groups.values():
        pts = [q for c in g for q in c[2]]
        xs = [q[0] for q in pts]; ys = [q[1] for q in pts]
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        if len(g) <= 5 and w < 5 and h < 5:
            circles.append(((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(w, h) / 2))
    # switch contacts: blade hinges, and circles within a blade's sweep
    contact = set()
    for a, b in bl:
        L = _d(a, b)
        for ci, (cx, cy, rad) in enumerate(circles):
            if min(_d(a, (cx, cy)), _d(b, (cx, cy))) <= rad + 1.5:
                contact.add(ci)
                hx, hy = (a if _d(a, (cx, cy)) < _d(b, (cx, cy)) else b)
                for cj, (x2, y2, r2) in enumerate(circles):
                    if cj != ci and 0.55 * L <= _d((x2, y2), (hx, hy)) <= 1.7 * L:
                        contact.add(cj)
    # lead chains (thin lines inside the body): which circles a chain links to a pin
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
    to_pin = set()
    for ch in chains.values():
        if not any(min(_d(a, xy), _d(b, xy)) <= 11 for a, b in ch for xy in pin_pts):
            continue
        for ci, (cx, cy, rad) in enumerate(circles):
            if any(min(_d(a, (cx, cy)), _d(b, (cx, cy))) <= rad + 1.2 for a, b in ch):
                to_pin.add(ci)
    for ci, (cx, cy, rad) in enumerate(circles):      # a circle right on a pin's lead end
        if any(_d((cx, cy), xy) <= 12 for xy in pin_pts):
            to_pin.add(ci)
    return [circles[ci] for ci in sorted(contact - to_pin)]
