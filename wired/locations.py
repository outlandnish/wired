"""Where things are in the car: sections F (relay / J/B locations), G (parts positions, harness joints, ground
points) and the section I index. Each hit is a point on a picture page that the viewer can mark.

   parse_locations(doc) -> {"items": [{"code"|"name", "kind", "page", "x", "y", "area"}], "index": {...}}
"""
from __future__ import annotations

import math
import re

RE_CODE = re.compile(r"^[A-Za-z]{1,2}\d{1,3}$")
RE_RATING = re.compile(r"^\d+(?:\.\d+)?A$")


def _spans(page):
    out = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                t = s["text"].strip()
                if t:
                    out.append({"t": t, "bbox": s["bbox"], "size": s["size"], "dir": l["dir"],
                                "c": ((s["bbox"][0] + s["bbox"][2]) / 2, (s["bbox"][1] + s["bbox"][3]) / 2)})
    return out


def _lines(page):
    segs = []
    for dr in page.get_drawings():
        if (dr.get("width") or 0) > 1.5:
            continue
        for it in dr["items"]:
            if it[0] == "l":
                segs.append(((it[1].x, it[1].y), (it[2].x, it[2].y), round(dr.get("width") or 0, 2)))
    return segs


def _d(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _near_box(p, bb, pad, pady=None):
    pady = pad if pady is None else pady
    return bb[0] - pad <= p[0] <= bb[2] + pad and bb[1] - pady <= p[1] <= bb[3] + pady


def _follow_leader(bb, segs, pad=6.0, min_len=10.0, pady=None):
    """Leader line from a label box to the part: the polyline starting at the box edge; its far end."""
    best, bw = None, None
    for a, b, w in segs:
        for s, e in ((a, b), (b, a)):
            if _near_box(s, bb, pad, pady) and not _near_box(e, bb, pad, pady) and _d(s, e) >= 2:
                cand = (s, e)
                if best is None or _d(*cand) > _d(*best):
                    best, bw = cand, w
    if not best:
        return None
    cur, prev, seen = best[1], best[0], 0
    while seen < 30:      # chained leaders (bent lines)
        nxt = None
        for a, b, w in segs:
            if abs(w - bw) > 0.05:
                continue          # leaders keep one stroke width; outlines and wires differ
            for s, e in ((a, b), (b, a)):
                if _d(s, cur) < 0.8 and _d(e, prev) > 0.8 and _d(s, e) > 0.5:
                    v1 = (cur[0] - prev[0], cur[1] - prev[1]); v2 = (e[0] - s[0], e[1] - s[1])
                    n1, n2 = math.hypot(*v1) or 1, math.hypot(*v2) or 1
                    if (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2) > -0.2:   # straight on or round a corner
                        nxt = e
                        break
            if nxt:
                break
        if not nxt:
            break
        prev, cur = cur, nxt
        seen += 1
    return cur if _d(cur, best[0]) >= min_len else None


def _section_pages(doc, letter_title):
    toc = doc.get_toc()
    tops = [(t, p) for lvl, t, p in toc if lvl == 2]
    for i, (t, p) in enumerate(tops):
        if t.startswith(letter_title):
            end = tops[i + 1][1] - 1 if i + 1 < len(tops) else doc.page_count
            return range(p, end + 1)
    return range(0)


def parse_locations(doc):
    items = []
    # ---- G: "Position of Parts in <area>" pages: code labels with leaders to the part
    for pn in _section_pages(doc, "G "):
        page = doc[pn - 1]
        sp = _spans(page)
        title = next((s["t"] for s in sp if s["t"].startswith("Position of Parts in ")), None)
        segs = _lines(page)
        if title:
            area = title.replace("Position of Parts in ", "")
            legend, labels = {}, []
            for s in sp:
                if not RE_CODE.match(s["t"]):
                    continue
                nm = [u for u in sp if abs(u["c"][1] - s["c"][1]) < 2 and 0 < u["bbox"][0] - s["bbox"][2] < 40
                      and not RE_CODE.match(u["t"])]
                if nm:
                    legend[s["t"]] = nm[0]["t"]
                else:
                    labels.append(s)
            for s in labels:
                tip = _follow_leader(s["bbox"], segs) or s["c"]
                items.append({"code": s["t"], "kind": "connector", "page": pn, "x": round(tip[0], 1),
                              "y": round(tip[1], 1), "area": area, "name": legend.get(s["t"], "")})
        elif any(": Location of" in s["t"] for s in sp):
            # harness joints (boxed codes) and ground points (triangles) with leaders
            for s in sp:
                if RE_CODE.match(s["t"]) and s["size"] < 12:
                    tip = _follow_leader(s["bbox"], segs, pad=7) or s["c"]
                    items.append({"code": s["t"], "kind": "joint_or_ground", "page": pn,
                                  "x": round(tip[0], 1), "y": round(tip[1], 1), "area": ""})
    # ---- F: relay / fuse slots in each box, and where boxes and ECUs sit
    prev = {"inner": False, "area": "", "boxes": []}
    for pn in _section_pages(doc, "F "):
        page = doc[pn - 1]
        sp = _spans(page)
        own_header = any(u["t"].startswith(":") or (u["t"].startswith("[") and u["t"].endswith("]")) for u in sp)
        inner = any("Inner Circuit" in u["t"] for u in sp) or (not own_header and prev["inner"])
        if inner:
            prev = {"inner": True, "area": "", "boxes": []}
            continue          # J/B inner-circuit schematics (and their continuation pages): not a picture
        segs = _lines(page)
        area = next((s["t"].strip("[]") for s in sp if s["t"].startswith("[")
                     and s["t"].endswith("]") and "Inner" not in s["t"]), "")
        boxes = [s["t"].lstrip(": ").strip() for s in sp if s["t"].startswith(":")]
        if boxes and not area:
            hdr = [u["t"] for u in sp if u["size"] >= 12 and u["bbox"][1] < 100 and not u["t"].startswith(":")
                   and "(See" not in u["t"] and not re.match(r"^[A-Z] [A-Z]", u["t"]) and len(u["t"]) > 3]
            area = hdr[0] if hdr else ""
        if not own_header:      # "View C" etc.: continues the box of the previous page
            area, boxes = prev["area"], prev["boxes"]
        prev = {"inner": False, "area": area, "boxes": boxes}
        hor = [s for s in sp if s["dir"] == (1.0, 0.0)]
        # relays: "<name>" over "Relay", with a leader to the slot
        for s in hor:
            if s["t"] != "Relay":
                continue
            above = [u for u in hor if u is not s and min(u["bbox"][2], s["bbox"][2]) - max(u["bbox"][0], s["bbox"][0]) > 3
                     and 0 < s["bbox"][1] - u["bbox"][1] < 11]
            name = (above[0]["t"] if above else "").strip()
            if not name:
                continue
            bb = (min(s["bbox"][0], above[0]["bbox"][0]), above[0]["bbox"][1],
                  max(s["bbox"][2], above[0]["bbox"][2]), s["bbox"][3])
            tip = _follow_leader(bb, segs, pad=4, pady=2) or s["c"]
            items.append({"name": name + " Relay", "kind": "relay", "page": pn, "x": round(tip[0], 1),
                          "y": round(tip[1], 1), "area": area, "box": boxes[0] if boxes else ""})
        # one-line relay names ("ST Relay")
        for s in hor:
            if s["t"].endswith(" Relay") and len(s["t"]) > 6:
                tip = _follow_leader(s["bbox"], segs, pad=4, pady=1.5) or s["c"]
                items.append({"name": s["t"], "kind": "relay", "page": pn, "x": round(tip[0], 1),
                              "y": round(tip[1], 1), "area": area, "box": boxes[0] if boxes else ""})
        # fuses: rating with the name on the next line, drawn inside the slot (upright or turned 90 degrees)
        for s in sp:
            t = s["t"].replace(" ", "")
            if not RE_RATING.match(t) or s["size"] > 8:
                continue
            same = [u for u in sp if u["dir"] == s["dir"] and not RE_RATING.match(u["t"].replace(" ", ""))
                    and not u["t"].isdigit()]
            if s["dir"] == (1.0, 0.0):
                below = [u for u in same if abs(u["c"][0] - s["c"][0]) < 14 and 0 < u["bbox"][1] - s["bbox"][1] < 10]
            else:       # text reading upwards: the next line sits to the right
                below = [u for u in same if abs(u["c"][1] - s["c"][1]) < 16 and 0 < u["bbox"][0] - s["bbox"][0] < 10]
            if below:
                items.append({"name": f"{t} {below[0]['t']}", "kind": "fuse", "page": pn,
                              "x": round((s["c"][0] + below[0]["c"][0]) / 2, 1),
                              "y": round((s["c"][1] + below[0]["c"][1]) / 2, 1),
                              "area": area, "box": boxes[0] if boxes else ""})
        # overview pictures (pp. 20-22): box and ECU names with leaders; label lines that share a leader end
        # are one name ("VSC (VDC)" / "Control Module")
        if area and not boxes:
            lines = []
            for s in hor:
                t = s["t"]
                if s["size"] < 8 or t.startswith(("[", "*")) or len(t) < 3 or re.match(r"^(F |BRZ|\d+$|RELAY LOC)", t):
                    continue
                tip = _follow_leader(s["bbox"], segs, pad=5, pady=3)
                lines.append([s, tip])
            # a line without its own leader belongs to the label line right above it
            for i, (s, tip) in enumerate(lines):
                if tip is None:
                    up = [l for l in lines if l[1] is not None and abs(l[0]["bbox"][0] - s["bbox"][0]) < 3
                          and 0 < s["bbox"][1] - l[0]["bbox"][1] < 12]
                    down = [l for l in lines if l[1] is not None and abs(l[0]["bbox"][0] - s["bbox"][0]) < 3
                            and 0 < l[0]["bbox"][1] - s["bbox"][1] < 12]
                    if up or down:
                        lines[i][1] = (up or down)[0][1]
                    else:
                        lines[i][1] = s["c"]          # no leader: the label sits on the part
            groups = {}
            for s, tip in lines:
                if tip is None:
                    continue
                groups.setdefault((round(tip[0]), round(tip[1])), []).append(s)
            for (x, y), ss in groups.items():
                ss.sort(key=lambda u: u["bbox"][1])
                # stacked lines only (same column); anything else sharing a point is its own label
                cols = {}
                for u in ss:
                    k = next((k for k in cols if abs(k - u["bbox"][0]) < 3), u["bbox"][0])
                    cols.setdefault(k, []).append(u)
                for col in cols.values():
                    name = " ".join(u["t"] for u in col)
                    items.append({"name": re.sub(r"\s*\(\*\s?\d\)", "", name).strip(), "kind": "place", "page": pn,
                                  "x": float(x), "y": float(y), "area": area})
    return items
