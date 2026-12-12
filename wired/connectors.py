"""Section K "Connector List": the face view of every connector, as pin numbers laid out on the housing.

parse_connector_list(doc) -> {code: {"page", "color", "note", "pins": {pin: [x, y]}, "size": [w, h]}}
Pin positions are relative to the face's top-left, in PDF points, so the viewer can draw the face.
"""
from __future__ import annotations

import re

RE_CODE = re.compile(r"^[A-Za-z]{1,2}\d{1,3}$")
COLORS = {"Black", "Gray", "Dark Gray", "Green", "Blue", "Brown", "White", "Red", "Yellow", "Orange", "Pink",
          "Violet", "Light Gray", "Dark Green", "Light Green", "Purple", "Natural", "Milky White", "Light Blue"}


def connector_pages(doc):
    toc = doc.get_toc()
    secs = sorted((p, t) for lvl, t, p in toc if lvl == 2)
    start = next((p for p, t in secs if "CONNECTOR LIST" in t.upper()), None)
    if start is None:
        return []
    return list(range(start, doc.page_count + 1))


def parse_connector_list(doc, pages=None):
    out = {}
    for pn in pages or connector_pages(doc):
        page = doc[pn - 1]
        labels, nums, extras = [], [], []
        for b in page.get_text("dict")["blocks"]:
            for l in b.get("lines", []):
                for s in l["spans"]:
                    t = s["text"].strip()
                    if not t:
                        continue
                    bold = bool(s["flags"] & 16) or "Bold" in s["font"]
                    x0, y0, x1, y1 = s["bbox"]
                    if bold and RE_CODE.match(t):
                        labels.append({"code": t, "bbox": (x0, y0, x1, y1)})
                    elif re.fullmatch(r"\d{1,3}(\s+\d{1,3})*", t):
                        parts = t.split()
                        w = (x1 - x0) / len(parts)
                        for k, ptxt in enumerate(parts):        # "11 12" drawn as one span
                            nums.append((ptxt, (x0 + w * (k + 0.5), (y0 + y1) / 2)))
                    elif t in COLORS or t.startswith("("):
                        extras.append((t, ((x0 + x1) / 2, (y0 + y1) / 2)))
        if not labels:
            continue
        for lab in labels:
            out.setdefault(lab["code"], {"page": pn, "color": "", "note": "", "pins": {}})
        # group numbers into faces (pins of one housing sit close together), then give each face to the
        # nearest label above it; a lone far-right cavity (A5's "38") stays with its own housing
        parent = list(range(len(nums)))

        def f(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for i, (_, (x1, y1)) in enumerate(nums):
            for j in range(i):
                x2, y2 = nums[j][1]
                if abs(x1 - x2) <= 26 and abs(y1 - y2) <= 24:
                    parent[f(i)] = f(j)
        faces = {}
        for i in range(len(nums)):
            faces.setdefault(f(i), []).append(nums[i])
        # a lone cavity or two drawn apart (A5's "13") belongs to the nearest larger face, not the nearest label
        def bbox(fc):
            xs = [p[1][0] for p in fc]; ys = [p[1][1] for p in fc]
            return (min(xs), min(ys), max(xs), max(ys))

        def gap(a, b):
            dx = max(b[0] - a[2], 0, a[0] - b[2]); dy = max(b[1] - a[3], 0, a[1] - b[3])
            return (dx * dx + dy * dy) ** 0.5
        keys = sorted(faces, key=lambda k: len(faces[k]))
        for k in keys:
            if len(faces.get(k, [])) > 2:
                continue
            others = [o for o in faces if o != k and len(faces[o]) > 2]
            if not others:
                continue
            best = min(others, key=lambda o: gap(bbox(faces[k]), bbox(faces[o])))
            if gap(bbox(faces[k]), bbox(faces[best])) < 40:
                faces[best] += faces.pop(k)
        for face in faces.values():
            xs = [p[1][0] for p in face]; ys = [p[1][1] for p in face]
            cx, top = (min(xs) + max(xs)) / 2, min(ys)
            above = [l for l in labels if l["bbox"][3] <= top + 1 and top - l["bbox"][3] < 125]
            if not above:
                continue
            row_y = max(l["bbox"][3] for l in above)
            row = [l for l in above if row_y - l["bbox"][3] < 6]
            lab = min(row, key=lambda l: abs((l["bbox"][0] + l["bbox"][2]) / 2 - cx))
            c = out[lab["code"]]
            for txt, (x, y) in face:
                c["pins"].setdefault(txt, [round(x, 1), round(y, 1)])   # joints show both halves: keep one
        for txt, (x, y) in extras:
            near = [l for l in labels if 0 <= y - l["bbox"][3] < 12 and abs((l["bbox"][0] + l["bbox"][2]) / 2 - x) < 40]
            if near:
                lab = near[0]
                key = "color" if txt in COLORS else "note"
                out[lab["code"]][key] = txt
    for code, c in out.items():
        if c["pins"]:
            xs = [p[0] for p in c["pins"].values()]; ys = [p[1] for p in c["pins"].values()]
            x0, y0 = min(xs), min(ys)
            c["pins"] = {k: [round(v[0] - x0, 1), round(v[1] - y0, 1)] for k, v in c["pins"].items()}
            c["size"] = [round(max(xs) - x0, 1), round(max(ys) - y0, 1)]
    return out


if __name__ == "__main__":
    import json, sys
    import pymupdf as fitz
    d = fitz.open(sys.argv[1])
    cl = parse_connector_list(d)
    print(len(cl), "connectors")
    for k in sys.argv[2:]:
        print(k, json.dumps(cl.get(k)))
