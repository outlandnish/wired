"""Render a page with the extracted netlist overlaid, for checking the extractor.

    wired debug manual.pdf 302 out.png
"""
import random
import sys

import pymupdf as fitz

from .extract import extract_page


def render_overlay(doc, pno, out, dpi=130):
    page = doc[pno - 1]
    res = extract_page(page, pno)
    shape = page.new_shape()
    rnd = random.Random(1)
    terms = {t["id"]: t for t in res["terminals"]}
    for w in res["wires"]:
        col = (rnd.random() * 0.8, rnd.random() * 0.8, rnd.random() * 0.8)
        for x0, y0, x1, y1 in w["path"]:
            shape.draw_line((x0, y0), (x1, y1))
        shape.finish(color=(1, 0, 1) if w["kind"] != "wire" else col, width=2.2, stroke_opacity=0.75)
    for t in res["terminals"]:
        x, y = t["xy"]
        c = {"pin": (0, 0.6, 0), "splice": (0, 0, 1), "ground": (0.5, 0.3, 0),
             "offpage": (1, 0.5, 0), "brace": (1, 0.5, 0), "end": (1, 0, 0), "ref": (0.6, 0, 0.8), "shield": (0, 0.5, 0.5)}[t["kind"]]
        shape.draw_circle((x, y), 3.2)
        shape.finish(color=c, width=1.2)
        if t["kind"] == "ref":
            shape.insert_text((x + 4, y - 4), "→ " + " / ".join(t["extra"]["dest"]), fontsize=5, color=c)
        elif t["kind"] != "pin":
            shape.insert_text((x + 4, y - 4), t["id"].split(":")[-1], fontsize=5, color=c)
        else:
            shape.insert_text((x + 4, y + 9), t["id"], fontsize=5, color=c)
    shape.commit()
    page.get_pixmap(dpi=dpi).save(out)
    return res


if __name__ == "__main__":
    d = fitz.open(sys.argv[1])
    r = render_overlay(d, int(sys.argv[2]), sys.argv[3])
    for w in r["wires"]:
        print(f"{w['kind']:8} {w['a']:>22} --[{w['color']:5}]-- {w['b']}")
    print("warnings:", r["warnings"])
