"""Section J "Power Source (Current Flow Chart)": battery -> fusible links -> fuses / relay contacts -> ...

parse_power_chart(doc) -> list of feeds {"parent": name, "child": name, "tags": ["*1"], "page": n}
Names are as printed ("7.5A HORN NO.1", "HORN Relay", "Battery"); map_name() turns them into graph ids.
"""
from __future__ import annotations

import math
import re


def chart_pages(doc):
    secs = sorted((p, t) for lvl, t, p in doc.get_toc() if lvl == 2)
    start = next((p for p, t in secs if "CURRENT FLOW" in t.upper() or "POWER SOURCE" in t.upper()), None)
    if start is None:
        return []
    end = next((p for p, t in secs if p > start), doc.page_count + 1)
    return list(range(start, end))


def _d(p, q):
    return math.hypot(p[0] - q[0], p[1] - q[1])


def _seg_dist(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = dx * dx + dy * dy
    if L == 0:
        return _d(p, a)
    t = max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L))
    return _d(p, (a[0] + t * dx, a[1] + t * dy))


def _page(page, pno):
    edge_l, edge_r = page.rect.width * 60 / 595.0, page.rect.width * 540 / 595.0   # stubs leaving the chart
    rects, lines = [], []
    for g in page.get_drawings():
        if not g.get("color") or "s" not in g["type"]:
            continue
        for it in g["items"]:
            if it[0] in ("re", "qu"):
                r = it[1] if it[0] == "re" else it[1].rect          # some boxes are drawn as quads
                if 50 <= r.width <= 250 and 10 <= r.height <= 300:   # not the page frame
                    rects.append(tuple(r))
            elif it[0] == "l":
                a, b = (it[1].x, it[1].y), (it[2].x, it[2].y)
                if _d(a, b) >= 3:
                    lines.append((a, b))
    words = page.get_text("dict")
    tlines = []
    for b in words["blocks"]:
        for l in b.get("lines", []):
            t = " ".join(s["text"].strip() for s in l["spans"] if s["text"].strip())
            if t:
                x0, y0, x1, y1 = l["bbox"]
                tlines.append((t.replace("–", "-").replace("∗", "*"), ((x0 + x1) / 2, (y0 + y1) / 2), l["bbox"]))
    # the battery is a pictogram with "Battery" under it: treat its label box as a node
    nodes = []
    for t, c, bb in tlines:
        if t == "Battery":
            nodes.append({"name": "Battery", "rect": (bb[0] - 8, bb[1] - 22, bb[2] + 8, bb[3] + 4), "items": ["Battery"]})
    # boxes: drop rect edges and the location-cell divider from the connector lines
    def on_rect_edge(a, b):
        for r in rects:
            for e1, e2 in (((r[0], r[1]), (r[2], r[1])), ((r[0], r[3]), (r[2], r[3])),
                           ((r[0], r[1]), (r[0], r[3])), ((r[2], r[1]), (r[2], r[3]))):
                if _seg_dist(a, e1, e2) < 0.6 and _seg_dist(b, e1, e2) < 0.6:
                    return True
            if r[0] - 0.5 <= a[0] <= r[2] + 0.5 and r[0] - 0.5 <= b[0] <= r[2] + 0.5 and \
                    r[1] - 0.5 <= a[1] <= r[3] + 0.5 and r[1] - 0.5 <= b[1] <= r[3] + 0.5:
                return True                                  # divider / separator inside a box
        return False
    links = [(a, b) for a, b in lines if not on_rect_edge(a, b)]
    for r in rects:
        inside = [(t, c) for t, c, bb in tlines if r[0] <= c[0] <= r[2] and r[1] <= c[1] <= r[3]]
        items, code = [], None
        for t, c in sorted(inside, key=lambda x: (round(x[1][1]), x[1][0])):
            if re.fullmatch(r"[①-⑳\d]", t):
                continue                                     # location cell (circled digit)
            if re.fullmatch(r"[A-Z]{1,2}\d{1,3}", t) and c[0] > r[0] + 0.7 * (r[2] - r[0]):
                code = t                                     # connector code in the location cell (D55)
                continue
            if t.startswith("(") and items:
                items[-1] += " " + t                         # "(Point Side)"
            elif items and not re.match(r"\d", t) and not items[-1].endswith(("Relay", ")")) \
                    and abs(c[1] - prev_y) < 9:
                items[-1] += " " + t                         # name wrapped over two lines
            else:
                items.append(t)
            prev_y = c[1]
        if items:
            nodes.append({"name": items[0], "rect": r, "items": items, "code": code})
    # connector networks
    parent = list(range(len(links)))

    def f(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, (a, b) in enumerate(links):
        for j in range(i):
            c, d = links[j]
            if min(_seg_dist(a, c, d), _seg_dist(b, c, d), _seg_dist(c, a, b), _seg_dist(d, a, b)) < 1.2:
                parent[f(i)] = f(j)
    nets = {}
    for i in range(len(links)):
        nets.setdefault(f(i), []).append(links[i])
    tags = [(t, c) for t, c, bb in tlines if re.fullmatch(r"\(\*\d+\)", t)]
    feeds, stubs = [], []
    for net in nets.values():
        pts = [p for ln in net for p in ln]
        srcs, sinks = [], []
        for n in nodes:
            r = n["rect"]
            right = any(abs(p[0] - r[2]) < 1.5 and r[1] - 1 <= p[1] <= r[3] + 1 for p in pts)
            left = any(abs(p[0] - r[0]) < 1.5 and r[1] - 1 <= p[1] <= r[3] + 1 for p in pts)
            if n["name"] == "Battery":
                right = any(_d(p, ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)) < 25 for p in pts) or right
                left = False
            if right:
                srcs.append(n)
            elif left:
                sinks.append(n)
        xs = [p[0] for p in pts]
        if max(xs) > edge_r:
            stubs.append(("out", [p[1] for p in pts if p[0] > edge_r][0], srcs, sinks))
        if min(xs) < edge_l:
            stubs.append(("in", [p[1] for p in pts if p[0] < edge_l][0], srcs, sinks))
        for s in srcs:
            for k in sinks:
                # option tag sitting on this branch, just before the child box
                kt = [t for t, c in tags if 0 < k["rect"][0] - c[0] < 70 and abs(c[1] - (k["rect"][1] + k["rect"][3]) / 2) < 9]
                for item in k["items"]:
                    feeds.append({"parent": s["name"], "child": item, "tags": [t.strip("()") for t in kt],
                                  "page": pno, "child_code": k.get("code")})
    return feeds, stubs


def parse_power_chart(doc):
    feeds, stubs = [], {}
    for pn in chart_pages(doc):
        f, s = _page(doc[pn - 1], pn)
        feeds += f
        stubs[pn] = s
    # continuation: a branch leaving the right edge of page n carries on from the left edge of page n+1
    for pn, ss in stubs.items():
        for kind, y, srcs, _ in ss:
            if kind != "out" or not srcs:
                continue
            for kind2, y2, srcs2, sinks2 in stubs.get(pn + 1, []):
                if kind2 == "in" and abs(y - y2) < 3:
                    for s in srcs:
                        for k in sinks2:
                            for item in k["items"]:
                                feeds.append({"parent": s["name"], "child": item, "tags": [], "page": pn + 1,
                                              "child_code": k.get("code")})
    return feeds


def map_name(name, comps):
    """'7.5A HORN NO.1' -> FUSE:HORN NO.1 ; 'HORN Relay (Point Side)' -> RELAY:HORN ; 'Ignition ...' + code."""
    n = re.sub(r"\s*\(Point Side\)", "", name).strip()
    n = re.sub(r"\s+", " ", n.replace(". ", "."))
    m = re.match(r"^\d+(?:\.\d+)?A\s+(.*)$", n)
    cands = []
    if m:
        rt = n.split()[0]
        cands += ["FUSE:" + m.group(1) + " " + rt, "FUSE:" + m.group(1)]   # same name, two ratings: "HEATER 50A"
    if n.endswith("Relay"):
        cands.append("RELAY:" + n[:-5].strip())
    for c in cands:
        if c in comps:
            return c
    # "EFI (+B)" in the chart, "EFI(+B)" as built: spaces around brackets don't make another fuse
    tight = lambda s: re.sub(r"\s+(?=\()|(?<=\()\s+|\s+(?=\))", "", s)
    by_tight = {tight(cid): cid for cid in comps}
    for c in cands:
        if tight(c) in by_tight:
            return by_tight[tight(c)]
    low = n.lower()
    for cid, c in comps.items():
        if c.get("name", "").lower() == low:
            return cid
    return None


if __name__ == "__main__":
    import sys
    import pymupdf as fitz
    for f in parse_power_chart(fitz.open(sys.argv[1]))[:int(sys.argv[2]) if len(sys.argv) > 2 else 40]:
        print(f)


def parse_fuse_table(doc):
    """Pages after the flow chart: per fuse box, which systems (by first page) each fuse powers.
    -> {fuse_name: {"rating": "7.5A", "box": "Engine Room R/B ...", "pages": [90, 98, ...]}}
    Rows are split on the table's full-width separator lines; system names come from the TOC later."""
    out = {}
    last_box = ""
    for pn in chart_pages(doc):
        page = doc[pn - 1]
        txt = page.get_text()
        if "System" not in txt or "Fuse" not in txt:
            continue
        seps = sorted({round(it[1].y, 1) for g in page.get_drawings() for it in g["items"]
                       if it[0] == "l" and abs(it[1].y - it[2].y) < 0.3 and min(it[1].x, it[2].x) < 50
                       and abs(it[1].x - it[2].x) > 30})          # row rules under the rating column
        heads = []   # (y, box title)
        cells = []   # (y, x, text)
        for b in page.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                t = " ".join(sp["text"].strip() for sp in l["spans"] if sp["text"].strip()).replace("\u2013", "-")
                if not t:
                    continue
                x0, y0, x1, y1 = l["bbox"]
                if any(sp["flags"] & 16 or "Bold" in sp["font"] for sp in l["spans"]) and "(See Page" in t:
                    heads.append((y0, re.sub(r"\s*\(See Page.*", "", t).strip()))
                else:
                    cells.append(((y0 + y1) / 2, x0, t))
        for k in range(len(seps) - 1):
            top, bot = seps[k], seps[k + 1]
            inside = [c for c in cells if top < c[0] < bot]
            names = [t for y, x, t in inside if 70 <= x < 150 and not re.fullmatch(r"[\d\s]+", t)]
            if not names or names[0] in ("Fuse",):
                continue
            rating = next((t for y, x, t in inside if x < 70 and re.fullmatch(r"\d+(\.\d+)?A", t)), "")
            pages = [int(t) for y, x, t in inside if x >= 470 and re.fullmatch(r"\d{1,3}", t)]
            box = max((h for h in heads if h[0] < top), default=(0, last_box))[1]   # table runs on
            name = " ".join(names)
            if name in out and rating and out[name]["rating"] and out[name]["rating"] != rating:
                # a second fuse of the same name with another rating (50A / 10A HEATER): key both by rating
                first = out.pop(name)
                out[f'{name} {first["rating"]}'] = first
            if any(k.startswith(name + " ") and k[len(name) + 1:].endswith("A") for k in out) and rating:
                name = f"{name} {rating}"
            e = out.setdefault(name, {"rating": rating, "box": box, "pages": []})
            e["pages"] += [p for p in pages if p not in e["pages"]]
            e["rating"] = e["rating"] or rating
        if heads:
            last_box = max(heads)[1]
    return out
