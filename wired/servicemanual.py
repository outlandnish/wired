"""Read a Subaru/Toyota service manual for what the wiring diagram doesn't say: each ECU terminal's symbol and
meaning with its test conditions ("A33-1 (+B2): ECM power supply, IG ON, 12 to 14 V"), and the terminology
list of abbreviations ("ACIS: Acoustic Control Induction System").

    wired servicemanual "2014 Subaru BRZ Service Manual.pdf" -o manuals/BRZ-wiring.service.json
    wired build manuals/BRZ-wiring.pdf --service manuals/BRZ-wiring.service.json

The connector codes match the wiring diagram's (A33-1 is ECM connector A33, pin 1), so the build attaches each
entry to its pin. The result is small; the manual itself is only read once.
"""
from __future__ import annotations

import json
import re

import pymupdf as fitz

TERMINAL_SECTIONS = re.compile(r"^(ECM terminal arrangement|TERMINALS OF ECU)$", re.I)
CODE = r"(?:[A-Za-z]{1,2}\d{1,3}|\d[A-Z]|[A-Z]{2})"            # A33, AD1, 3B (J/B), MB
SEP = r"(?:-|\u2212|\u2013|\u2190\u2192|\u2194|<->)"         # "-", "←→"
CELL = re.compile(r"^\s*(" + CODE + r")\s*-\s*(\d{1,3})\s*(?:\(([^)]*)\))?"                   # A33-1 (+B2)
                  r"\s*(?:" + SEP + r"\s*(?:(" + CODE + r")\s*-\s*(\d{1,3})\s*(?:\(([^)]*)\))?"   # - A36-4 (E01)
                  r"|([A-Za-z][A-Za-z ]*ground)))?"                                            # - chassis ground
                  r"\s*((?:\*\s*\d+\s*,?\s*)*)\s*$", re.I)                                     # *1


def _clean(s):
    s = re.sub(r"\s+", " ", (s or "").replace("\u2013", "-").replace("\u2212", "-")).strip()
    return re.sub(r"([a-z])- ([a-z])", r"\1\2", s)          # a word broken over two lines: "posi- tion"


def _section_pages(toc, n_pages):
    """(title path, first page, last page) of every terminal table section and the terminology list."""
    out, path = [], {}
    for i, (lv, title, page) in enumerate(toc):
        path[lv] = title
        for k in list(path):
            if k > lv:
                del path[k]
        kind = "terms" if title.strip().lower() == "terminology list" else \
            "terminals" if TERMINAL_SECTIONS.match(title.strip()) else None
        if not kind:
            continue
        nxt = next((p for _, _, p in toc[i + 1:] if p > page), n_pages + 1)
        out.append((kind, " / ".join(path[k] for k in sorted(path) if k < lv and k > 0), page, max(page, nxt - 1)))
    return out


def _notes(page):
    """'*1: w/ entry & start system' style footnotes under a table."""
    notes = {}
    for m in re.finditer(r"\*\s*(\d+)\s*[:：]\s*([^\n*]+)", page.get_text()):
        notes.setdefault(f"*{m.group(1)}", _clean(m.group(2)))
    return notes


def extract(pdf_path, log=print, progress=None):
    doc = fitz.open(pdf_path)
    sections = _section_pages(doc.get_toc(), doc.page_count)
    terms, terminals, n_rows = {}, {}, 0
    total = sum(last - first + 1 for _, _, first, last in sections) or 1
    done = 0
    for kind, system, first, last in sections:
        for pno in range(first, last + 1):
            done += 1
            if progress:
                progress(done / total, f"Repair manual: table page {done} of {total}")
            page = doc[pno - 1]
            try:
                tables = page.find_tables().tables
            except Exception:
                continue
            notes = _notes(page) if kind == "terminals" else {}
            for tb in tables:
                rows = tb.extract()
                if not rows:
                    continue
                head = " ".join(_clean(c) for c in rows[0] if c).lower()
                if kind == "terms" and "abbreviation" in head:
                    for r in rows[1:]:
                        r = [_clean(c) for c in r] + ["", "", ""]
                        if r[0] and r[1]:
                            terms.setdefault(r[0], {"words": r[1], "desc": r[2] if r[2].lower() != r[1].lower() else ""})
                elif kind == "terminals" and "terminal" in head:
                    # columns by their headings: layouts differ between systems
                    hs = [_clean(c).lower() for c in rows[0]]
                    col = lambda *keys: next((i for i, h in enumerate(hs) if any(k in h for k in keys)), None)
                    c_desc, c_cond = col("description", "item"), col("condition")
                    c_val, c_io = col("standard", "specified"), col("input/output")
                    get = lambda r, i: r[i] if i is not None and i < len(r) else ""
                    cur = None
                    for r in rows[1:]:
                        r = [_clean(c) for c in r]
                        if r and r[0]:
                            m = CELL.match(r[0])
                            if not m:
                                cur = None
                                continue
                            pin = f"{m.group(1).upper()}-{m.group(2)}"
                            ref = (f"{m.group(4).upper()}-{m.group(5)}" + (f" ({m.group(6)})" if m.group(6) else "")) \
                                if m.group(4) else (m.group(7) or "")
                            tags = re.findall(r"\*\s*\d+", m.group(8) or "")
                            e = terminals.setdefault(pin, {"symbol": _clean(m.group(3)), "desc": get(r, c_desc),
                                                           "io": get(r, c_io), "checks": [], "system": system, "page": pno})
                            if not e["desc"] and get(r, c_desc):
                                e["desc"] = get(r, c_desc)
                            if not e["symbol"] and m.group(3):
                                e["symbol"] = _clean(m.group(3))
                            if m.group(4) and m.group(6):     # the reference pin's own symbol
                                terminals.setdefault(f"{m.group(4).upper()}-{m.group(5)}", {"symbol": _clean(m.group(6)),
                                                     "desc": "", "io": "", "checks": [], "system": system, "page": pno})
                            cur = {"pin": pin, "ref": ref,
                                   "when": "; ".join(notes.get(t.replace(" ", ""), t.replace(" ", "")) for t in tags)}
                        if cur and (get(r, c_cond) or get(r, c_val)):
                            terminals[cur["pin"]]["checks"].append(
                                {"cond": get(r, c_cond), "value": get(r, c_val), "ref": cur["ref"], "variant": cur["when"],
                                 "system": system, "page": pno})
                            n_rows += 1
    # a terminal listed under several systems keeps one description, and every system's checks
    log(f"{pdf_path}: {len(terms)} abbreviations, {len(terminals)} terminals ({n_rows} test rows) "
        f"from {sum(1 for s in sections if s[0] == 'terminals')} terminal tables")
    return {"source": pdf_path.rsplit("/", 1)[-1], "terms": terms, "terminals": terminals}


def main(pdf, out_path=None, log=print, progress=None):
    """One manual per run: a mid-generation refresh changes the electronics (the 2017 BRZ), so terminals from
    different years aren't mixed. Pick the manual that matches the car / wiring diagram."""
    import os
    data = extract(pdf, log, progress)
    out_path = out_path or os.path.splitext(pdf)[0] + ".service.json"
    with open(out_path, "w") as f:
        json.dump(data, f, indent=0, ensure_ascii=False)
    log(f"wrote {out_path}: {len(data['terminals'])} terminals, {len(data['terms'])} abbreviations")
    return out_path
