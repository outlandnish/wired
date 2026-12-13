"""Build a whole-vehicle wiring graph from an EWD PDF.

    wired build manual.pdf out_dir/

Writes out_dir/graph.json (and edges.csv / nodes.csv for spreadsheets or other tools).
"""
from __future__ import annotations

import csv
import json
import os
import re
import sys
import time
from collections import Counter, defaultdict

import pymupdf as fitz

from .extract import extract_page, UF

RE_CODE = re.compile(r"^[A-Za-z]{1,2}\d{1,3}$")


# ------------------------------------------------------------------ legends
SECTION_KEYS = {
    "Parts Location": "part",
    "Relay Blocks": "relay_block",
    "Junction Block and Wire Harness Connector": "jb",
    "Connector Joining Wire Harness and Wire Harness": "joint",
    "Ground Points": "ground",
}


def parse_legend(page):
    """Returns {section: [{code, letter, see, desc}]} from a ': Parts Location' style page."""
    words = page.get_text("words")
    lines = defaultdict(list)
    for x0, y0, x1, y1, w, *_ in words:
        lines[round((y0 + y1) / 2 / 2)].append((x0, w))
    out = defaultdict(list)
    section = None
    for key in sorted(lines):
        toks = sorted(lines[key])
        text = " ".join(t for _, t in toks)
        hit = next((v for k, v in SECTION_KEYS.items() if text.startswith(": " + k)), None)
        if hit:
            section = hit
            continue
        if section is None or text.startswith("Code"):
            continue
        if section == "part":
            # rows hold up to three "code [letter] page[, page]" groups
            i = 0
            while i < len(toks):
                x, t = toks[i]
                if RE_CODE.match(t):
                    letter, see = "", []
                    j = i + 1
                    if j < len(toks) and re.fullmatch(r"[A-Z]", toks[j][1]):
                        letter = toks[j][1]; j += 1
                    while j < len(toks) and re.fullmatch(r"\d+,?", toks[j][1]):
                        see.append(toks[j][1].rstrip(",")); j += 1
                    out["part"].append({"code": t, "letter": letter, "see": see})
                    i = j
                else:
                    i += 1
        else:
            code = [t for x, t in toks if x < 76]
            see = [t.rstrip(",") for x, t in toks if 76 <= x < 145]
            desc = " ".join(t for x, t in toks if x >= 145)
            if code:
                out[section].append({"code": code[0], "see": see, "desc": desc})
    return out


# ------------------------------------------------------------------ systems from TOC
def systems_by_page(doc):
    toc = doc.get_toc()
    sys_starts = sorted((p, t) for lvl, t, p in toc if lvl == 3)
    sec = [(p, t) for lvl, t, p in toc if lvl == 2]
    circuits_end = min([p for p, t in sec if p > 50] or [doc.page_count + 1])
    by_start = defaultdict(list)
    for p, t in sys_starts:
        by_start[p].append(t.strip())
    starts = sorted(by_start)
    out = {}
    for i, s in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else circuits_end
        for p in range(s, end):
            out[p] = " / ".join(by_start[s])
    return out, circuits_end


# ------------------------------------------------------------------ build
def tag_condition(text: str):
    """Option text -> (feature, present).  'w/o Smart Entry & Start System' -> ('Smart Entry & Start System', False)"""
    t = re.sub(r"\s+", " ", text).strip()
    if t == "Manual A/C":
        return ("Automatic A/C", False)
    if t in ("A/T", "M/T"):
        return ("Automatic transmission (A/T)", t == "A/T")
    if t in ("LHD", "RHD"):
        return ("Left-hand drive", t == "LHD")
    for pre, val in (("w/o ", False), ("w/ ", True), ("Except ", False)):
        if t.startswith(pre):
            return (t[len(pre):].strip(), val)
    return (t, True)


def classify(conn: str, ctype_hint: str) -> str:
    if conn.startswith("FUSE:"):
        return "fuse"
    if conn.startswith("RELAY:"):
        return "relay"
    if conn.startswith("GND:"):
        return "ground"
    if re.fullmatch(r"\d{1,2}[A-Z]", conn):
        return "jb"
    if re.fullmatch(r"(?:[A-Z]{2}|[A-Z][a-z]|[a-z][A-Z])\d{1,2}", conn):
        return "joint"
    return ctype_hint or "part"


def build(pdf_path: str, out_dir: str, first: int = 50, last: int | None = None, log=print, decisions: bool = True,
          service: str | None = None, progress=None):
    """progress(fraction 0..1, what it's doing): called as it goes (reading the pages is most of the time)."""
    t0 = time.time()
    step = progress or (lambda frac, label: None)
    step(0.0, "Opening the manual")
    doc = fitz.open(pdf_path)
    sysmap, circuits_end = systems_by_page(doc)
    last = last or circuits_end - 1

    pages, legends = {}, defaultdict(dict)
    from .extract import calibrate_palette
    step(0.01, "Learning the wire colours")
    calibrate_palette(doc, range(first, last + 1, 3), log)
    for pn in range(first, last + 1):
        step(0.03 + 0.72 * (pn - first) / max(1, last - first + 1), f"Reading page {pn} of {last}")
        page = doc[pn - 1]
        txt = page.get_text()
        if ": Parts Location" in txt or ": Ground Points" in txt:
            for sec, rows in parse_legend(page).items():
                for r in rows:
                    legends[sec].setdefault(r["code"] + ("(" + r.get("letter", "") + ")" if r.get("letter") else ""), r)
            continue
        if len(txt) < 60:
            continue
        pages[pn] = extract_page(page, pn)
    log(f"extracted {len(pages)} circuit pages in {time.time() - t0:.1f}s")
    split_same_name_fuses(pages, log)

    step(0.76, "Joining pages")
    # ---- contract off-page stubs: right edge of page n  <->  left edge of page n+1
    uf = UF()
    stubs = defaultdict(list)
    for pn, r in pages.items():
        for t in r["terminals"]:
            if t["kind"] == "offpage":
                stubs[(pn, t["extra"]["side"])].append(t)
    stub_color = {}
    for pn, r in pages.items():
        for w in r["wires"]:
            for end in (w["a"], w["b"]):
                if w["color"] and (":L" in end or ":R" in end):
                    stub_color[end] = w["color"]
    matched = 0
    for (pn, side), lst in stubs.items():
        if side != "R" or (pn + 1, "L") not in stubs:
            continue
        for t in lst:
            cands = [u for u in stubs[(pn + 1, "L")] if abs(u["extra"]["y"] - t["extra"]["y"]) <= 2.5
                     and (t["extra"].get("thin") or u["extra"].get("thin")
                          or _colors_agree(stub_color.get(t["id"]), stub_color.get(u["id"])))]
            if cands:
                u = min(cands, key=lambda u: abs(u["extra"]["y"] - t["extra"]["y"]))
                uf.u(t["id"], u["id"])
                matched += 1
    # the same fuse/relay is sometimes read as a plain part on one page: unify names
    typed = set()
    for r in pages.values():
        for t in r["terminals"]:
            if t["connector"].startswith(("FUSE:", "RELAY:")):
                typed.add(t["connector"])
    alias = {}
    part_pins = defaultdict(set)
    for r in pages.values():
        for t in r["terminals"]:
            if t["connector"].startswith("PART:"):
                part_pins[t["connector"]].add(t["pin"])
    for c, pins_seen in part_pins.items():
        name = c[5:]
        cands = [pre + name for pre in ("FUSE:", "RELAY:") if pre + name in typed]
        if len(cands) == 2:
            # both a fuse and a relay share the name (INJ, ETCS, HEATER...): a two-terminal part is the fuse
            numbered = {p for p in pins_seen if not p.startswith("*")}             # "*R1" = unnumbered lead
            cands = [cands[0]] if numbered <= {"1", "2"} and len(pins_seen) <= 2 else [cands[1]]
        if cands:
            alias[c] = cands[0]
    # the same fuse/relay drawn with and without a space before "(": "EFI (+B)" on a circuit page, "EFI(+B)" in the
    # fuse box. Keep the spelling with the fewest spaces so the circuit's wires land on the fuse box's fuse.
    spelled = defaultdict(list)
    for c in typed:
        spelled[re.sub(r"\s+(?=\()|(?<=\()\s+|\s+(?=\))", "", c)].append(c)
    for variants in spelled.values():
        if len(variants) > 1:
            keep = min(variants, key=lambda v: (v.count(" "), v))
            for v in variants:
                if v != keep:
                    alias[v] = keep
    # remaining boxes without a connector code get their drawn name as id ("DELIVERY", "Battery"). A box whose
    # name starts with a coded device's name is that device drawn inside a J/B: "Main Body ECU +S" (the +S is
    # pin 13's terminal name) -> "Main Body ECU (J/B)", named so it groups with D5/D6
    dev_names = {(t.get("extra") or {}).get("name", "") for r in pages.values() for t in r["terminals"]
                 if t["kind"] == "pin" and re.match(r"^[A-Za-z]{1,2}\d", t["connector"])}
    dev_names.discard("")
    part_name = {}
    for c in part_pins:
        if c in alias:
            continue
        name = c[5:]
        base = max((d for d in dev_names if name.startswith(d + " ")), key=len, default=None)
        alias[c] = f"{base} (J/B)" if base else name
        part_name[alias[c]] = base or name
    for r in pages.values():
        for t in r["terminals"]:
            if t["connector"] in alias:
                new = alias[t["connector"]]
                t["id"] = t["id"].replace(t["connector"], new, 1)
                t["connector"] = new
        for w in r["wires"]:
            for k in ("a", "b"):
                for old, new in alias.items():
                    if w[k].startswith(old + "-"):
                        w[k] = new + w[k][len(old):]
    canon = lambda i: uf.f(i) if i in uf.p else i
    log(f"joined {matched} off-page continuations")

    # ---- nodes
    nodes = {}
    for pn, r in pages.items():
        for t in r["terminals"]:
            nid = canon(t["id"])
            n = nodes.setdefault(nid, {"id": nid, "kind": t["kind"], "connector": t["connector"],
                                       "pin": t["pin"], "at": []})
            n["at"].append([pn, round(t["xy"][0], 1), round(t["xy"][1], 1)])
            if t["kind"] == "pin" and t["extra"].get("ctype"):
                n["ctype"] = t["extra"]["ctype"]
            if t["extra"].get("func"):
                n.setdefault("_funcs", Counter())[t["extra"]["func"]] += 1
            if t["kind"] == "offpage":
                n["kind"] = "offpage"
            if t["kind"] == "ref":
                n["dest"] = t["extra"]["dest"]

    # ---- option legends: page first, then anything else in the same system, then nearby pages
    sys_legend = defaultdict(dict)
    for pn, r in pages.items():
        for k, v in r.get("variants", {}).items():
            sys_legend[sysmap.get(pn, "")].setdefault(k, v)

    def resolve(tag, pn):
        if not tag.startswith("*"):
            return tag
        r = pages[pn]
        if tag in r.get("variants", {}):
            return r["variants"][tag]
        if tag in sys_legend.get(sysmap.get(pn, ""), {}):
            return sys_legend[sysmap[pn]][tag]
        for d in range(1, 8):
            for q in (pn - d, pn + d):
                if q in pages and tag in pages[q].get("variants", {}):
                    return pages[q]["variants"][tag]
        return None

    features = defaultdict(set)
    unresolved_tags = Counter()
    shields = {}

    # whole-page variants: "Starting (w/o Smart Entry & Start System)", "Air Conditioning (Manual A/C)"
    def page_conditions(pn):
        conds = {}
        for title in sysmap.get(pn, "").split(" / "):
            for opt in re.findall(r"\(([^()]*)\)", title):
                if not re.match(r"(w/o? |Except |Manual A/C|Automatic A/C|A/T$|M/T$)", opt.strip()):
                    continue
                f, v = tag_condition(opt)
                if conds.get(f, v) != v:
                    conds[f] = None          # page serves both variants: no page-level condition
                else:
                    conds[f] = v
        return [[f, v] for f, v in conds.items() if v is not None]

    page_cond = {pn: page_conditions(pn) for pn in pages}

    # ---- edges (dedupe identical page-level duplicates)
    edges, seen = [], set()
    for pn, r in pages.items():
        for w in r["wires"]:
            a, b = canon(w["a"]), canon(w["b"])
            if a == b:
                continue
            key = (pn, *sorted((a, b)), w["kind"])
            if key in seen:
                continue
            seen.add(key)
            cond = []
            for tg in w.get("tags", []):
                txt = resolve(tg, pn)
                if txt is None:
                    unresolved_tags[(pn, tg)] += 1
                    continue
                f, v = tag_condition(txt)
                cond.append([f, v])
                features[f].add(v)
            for f, v in page_cond[pn]:
                if not any(c[0] == f for c in cond):
                    cond.append([f, v])
                    features[f].add(v)
            edge = {"a": a, "b": b, "color": w["color"], "kind": w["kind"], "page": pn, "path": w["path"]}
            if w.get("shield"):
                edge["shield"] = w["shield"]
                shields.setdefault(w["shield"], {"page": pn, "drain": None, "wires": []})["wires"].append(len(edges))
            if w["kind"] == "drain":
                shields.setdefault(a, {"page": pn, "drain": None, "wires": []})["drain"] = b
            if cond:
                edge["cond"] = cond
            edges.append(edge)

    step(0.80, "Parts, fuses and the power chart")
    # ---- components
    comps = {}
    name_votes = defaultdict(Counter)
    for pn, r in pages.items():
        for code, info in r["components"].items():
            if info["name"]:
                name_votes[code][info["name"]] += 1
    for nid, n in nodes.items():
        if n["kind"] not in ("pin", "ground"):
            continue
        conn = n["connector"] or nid
        c = comps.setdefault(conn, {"id": conn, "type": classify(conn, ""), "pins": set(), "pages": set()})
        if n["kind"] == "pin":
            c["pins"].add(nid)
        c["pages"].update(a[0] for a in n["at"])
    for code, c in comps.items():
        votes = name_votes.get(code) or name_votes.get(code.split("/")[0])
        if votes:
            votes = Counter({clean_name(k): v for k, v in votes.items()})
        if c["type"] == "fuse":
            c["name"] = code[5:] + " fuse"
        elif c["type"] == "relay":
            c["name"] = code[6:] + " relay"
        elif code in part_name:
            c["name"] = part_name[code]
        else:
            c["name"] = votes.most_common(1)[0][0] if votes else ""
        if c["type"] == "part" and re.search(r"junction connector", c["name"], re.I):
            c["type"] = "junction"
        leg = legends.get(c["type"] if c["type"] in ("jb", "joint", "ground") else "_", {})
        key = code[4:] if code.startswith("GND:") else code
        if key in leg:
            c["location"] = leg[key].get("desc", "")
            c["see_page"] = leg[key].get("see", [])
        elif c["type"] in ("part", "junction"):
            hit = next((v for k, v in legends.get("part", {}).items() if k.split("(")[0] == code), None)
            if hit:
                c["see_page"] = hit["see"]
                c["letter"] = hit.get("letter", "")
        if not c["name"] and c["type"] == "jb":
            c["name"] = "J/B connector " + code
        if not c["name"] and c["type"] == "joint":
            c["name"] = "Harness joint " + code
        if not c["name"] and c["type"] == "ground":
            c["name"] = "Ground point " + key
        c["pins"] = sorted(c["pins"], key=_pin_sort)
        c["pages"] = sorted(c["pages"])

    # connector faces (section K): cavity layout + housing colour, and which drawn pins aren't on the face
    from .connectors import parse_connector_list
    faces = parse_connector_list(doc)
    n_face, off_face = 0, []
    for code, c in comps.items():
        f = faces.get(code)
        if not f or not f["pins"]:
            continue
        c["face"] = f
        n_face += 1
        for pid in c["pins"]:
            pin = pid.rsplit("-", 1)[1]
            if pin not in f["pins"]:
                off_face.append(pid)
    log(f"connector faces: {n_face} components matched to section K"
        + (f"; {len(off_face)} drawn pins not on the face: {', '.join(off_face[:8])}" if off_face else ""))

    # power distribution (section J): who feeds whom, fuse ratings / boxes / systems, and checks
    from .powerchart import parse_power_chart, parse_fuse_table, map_name
    feeds = parse_power_chart(doc)
    ftable = parse_fuse_table(doc)

    def fuse_id(name, info):
        rated = f"FUSE:{name} {str(info.get('rating', '')).replace(' ', '')}"
        return name if name.startswith("FUSE:") else ("FUSE:" + name if "FUSE:" + name in comps or rated not in comps
                                                      else rated)
    for name, info in ftable.items():
        cid = fuse_id(name, info)
        if cid in comps:
            comps[cid].update({"rating": info["rating"], "box": info["box"], "powers_pages": info["pages"]})
    adjb = defaultdict(list)
    for e in edges:
        adjb[e["a"]].append(e["b"]); adjb[e["b"]].append(e["a"])

    def reach(cid):
        """device pins wired to any pin of cid (through wires, splices, J/B and harness joints)"""
        found = set()
        for start in comps.get(cid, {}).get("pins", []):
            seen, q = {start}, [start]
            while q:
                cur = q.pop()
                for nx in adjb[cur]:
                    if nx in seen:
                        continue
                    seen.add(nx)
                    m = nodes.get(nx, {})
                    if m.get("kind") == "pin" and m.get("ctype") not in ("jb", "joint", "junction"):
                        found.add(m.get("connector"))
                    else:
                        q.append(nx)
        return found
    def reach_from(pin):
        found = set()
        seen, q = {pin}, [pin]
        while q:
            cur = q.pop()
            for nx in adjb[cur]:
                if nx in seen:
                    continue
                seen.add(nx)
                m = nodes.get(nx, {})
                if m.get("kind") == "pin" and m.get("ctype") not in ("jb", "joint", "junction"):
                    found.add(m.get("connector"))
                else:
                    q.append(nx)
        return found
    reach_cache = {}
    chk = Counter()
    unconfirmed = []
    for f in feeds:
        P = "Battery" if f["parent"] == "Battery" else map_name(f["parent"], comps)
        C = f.get("child_code") if f.get("child_code") in comps else map_name(f["child"], comps)
        if C:
            comps[C].setdefault("fed_from", [])
            label = re.sub(r"\s*\(Point Side\)", "", f["parent"])
            if label not in [x["name"] for x in comps[C]["fed_from"]]:
                comps[C]["fed_from"].append({"name": label, "id": P, "tags": f["tags"]})
        if not P or not C or P == "Battery":
            chk["not in graph (fusible link / battery / unnamed)"] += 1
            continue
        if C not in reach_cache:
            reach_cache[C] = reach(C)
        if P in reach_cache[C]:
            chk["confirmed"] += 1
        else:
            chk["not wired in graph"] += 1
            unconfirmed.append(f"{P} -> {C}")
    # fuse table: each listed system should show the fuse somewhere in its pages
    sys_pages = defaultdict(set)
    for pn, sname in sysmap.items():
        sys_pages[sname].add(pn)
    ft_ok, ft_miss = 0, []
    for name, info in ftable.items():
        cid = fuse_id(name, info)
        if cid not in comps:
            continue
        on = set(comps[cid]["pages"])
        for start in info["pages"]:
            pages_of_sys = sys_pages.get(sysmap.get(start, ""), {start})
            if on & pages_of_sys:
                ft_ok += 1
            else:
                ft_miss.append(f"{name} p{start}")
    log(f"power chart: {len(feeds)} feeds ({', '.join(f'{v} {k}' for k, v in chk.items())}); "
        f"fuse table: {len(ftable)} fuses, {ft_ok} fuse/system pairs found, {len(ft_miss)} missing")
    # battery-live points for the power simulation: the fusible link block, fuses fed straight from the
    # fusible links / battery, and the supply side of relay contacts fed from them
    sources = set()
    grounded = {x for e in edges for x, y in ((e["a"], e["b"]), (e["b"], e["a"])) if nodes.get(y, {}).get("kind") == "ground"}
    for cid, c in comps.items():
        if re.search(r"fusible link block", c.get("name", ""), re.I) or cid == "Battery":
            sources.update(p for p in c["pins"] if p not in grounded)      # not the battery's - terminal
    top = {"Battery", "140A ALT", "80A MAIN"}
    children = defaultdict(set)
    for f in feeds:
        P = map_name(f["parent"], comps)
        C = map_name(f["child"], comps)
        if P and C:
            children[P].add(C)
    for f in feeds:
        if f["parent"] not in top:
            continue
        C = f.get("child_code") if f.get("child_code") in comps else map_name(f["child"], comps)
        if not C:
            continue
        c = comps[C]
        if c["type"] == "fuse":
            if any((x.get("id") or "").startswith("RELAY:") for x in c.get("fed_from", [])):
                continue                                    # also listed behind a relay (HEATER via IG1 NO.3)
            sources.update(c["pins"])                       # a fuse conducts: either side will do
        elif c["type"] == "relay":
            b = c.get("behavior") or {}
            contact = [p for sw in b.get("switches", []) for p in [sw["common"]] + sw["no"] + sw["nc"]]
            kids = children.get(C, set())
            out_pins = set()
            for p in contact:
                if reach_from(f"{C}-{p}") & kids:
                    out_pins.add(p)
            supply = [p for p in contact if p not in out_pins] or [sw["common"] for sw in b.get("switches", [])]
            sources.update(f"{C}-{p}" for p in supply if f"{C}-{p}" in nodes)
        else:
            sources.update(p for p in c["pins"] if not p.endswith("-*"))
    # once the battery's + terminal is wired through the fusible links, it is the only source: everything else is
    # fed through the circuit (so a blown link or fuse takes its circuits down); the power chart's battery-live
    # points stay a fallback for a diagram where the battery lead isn't read
    bat_plus = [p for p in comps.get("Battery", {}).get("pins", []) if p in sources
                and any(nodes.get(x, {}).get("kind") != "ground" for e in edges if p in (e["a"], e["b"])
                        for x in (e["a"], e["b"]) if x != p)]
    if bat_plus:
        sources = set(bat_plus)
    log(f"power sources: {len(sources)} battery-live pins")
    power_check = {"unconfirmed_feeds": unconfirmed, "fuse_system_missing": ft_miss,
                   "fuses_not_in_graph": sorted(n for n, i in ftable.items() if fuse_id(n, i) not in comps)}
    sources_list = sources

    # diodes / LEDs: one-way two-pin parts (anode A -> cathode K)
    n_d = 0
    dnames = {t["connector"]: t["extra"].get("name", "") for r in pages.values() for t in r["terminals"]
              if t["connector"].startswith(("DIODE:", "RES:", "LAMP:"))}
    dsub = {t["connector"]: t["extra"].get("sub") for r in pages.values() for t in r["terminals"]
            if t["connector"].startswith(("DIODE:", "RES:", "LAMP:"))}
    n_r = 0
    for cid, c in comps.items():
        if cid.startswith(("RES:", "LAMP:")):     # resistors (and bulbs inside switches) conduct both ways
            c["behavior"] = {"kind": "resistor", "sub": dsub.get(cid) or ("lamp" if cid.startswith("LAMP:") else "resistor"),
                             "switches": []}
            c["name"] = clean_name(dnames.get(cid) or ("Lamp" if cid.startswith("LAMP:") else "Resistor"))
            n_r += 1
    log(f"resistors: {n_r}")
    for cid, c in comps.items():
        if cid.startswith("DIODE:"):
            c["name"] = clean_name(dnames.get(cid) or "Diode")
            c["behavior"] = {"kind": "diode", "sub": dsub.get(cid) or "diode", "anode": "A", "cathode": "K",
                             "switches": []}
            c["name"] = c.get("name") or "Diode"
            n_d += 1
    log(f"diodes: {n_d}")

    # group multi-connector devices (ECM = A33..A36) by shared name
    devices = defaultdict(list)
    for code, c in comps.items():
        if c["type"] in ("part", "junction") and c["name"]:
            devices[c["name"]].append(code)
    for name, codes in devices.items():
        for code in codes:
            comps[code]["device"] = sorted(codes)

    step(0.84, "Where parts are in the car")
    # ---- where things are in the car (sections F, G): points on the location pictures
    from .locations import parse_locations
    n_loc = Counter()
    places = []
    def put(cid, it, what):
        if cid in comps:
            w = {"page": it["page"], "x": it["x"], "y": it["y"], "area": it.get("area", ""), "what": what}
            if it.get("box"):
                w["box"] = it["box"]
            if w not in comps[cid].setdefault("where", []):
                comps[cid]["where"].append(w)
            n_loc[comps[cid]["type"]] += 1
            return True
        return False
    for it in parse_locations(doc):
        k = it["kind"]
        if k == "connector":
            put(it["code"], it, "connector")
        elif k == "joint_or_ground":
            code = it["code"]
            put(("GND:" + code) if re.fullmatch(r"[A-Za-z]\d{1,2}", code) else code, it,
                "ground point" if re.fullmatch(r"[A-Za-z]\d{1,2}", code) else "harness joint")
        elif k == "relay":
            put(map_name(it["name"], comps) or "", it, "relay slot")
        elif k == "fuse":
            put(map_name(it["name"], comps) or "", it, "fuse slot")
        elif k == "place":
            places.append(it)
    # overview pictures name devices (ECM, Main Body ECU) and boxes (Engine Room R/B): match by name
    dev_by_name = defaultdict(list)
    for cid, c in comps.items():
        if c["type"] in ("part", "junction") and c.get("name") and len(c["name"]) > 2:
            dev_by_name[c["name"]].append(cid)
    for it in places:
        low = it["name"].lower()
        hits = [n for n in dev_by_name if re.search(r"(^|\s)" + re.escape(n.lower()) + r"($|\s)", low)]
        for n in sorted(hits, key=len, reverse=True)[:1]:
            for cid in dev_by_name[n]:
                put(cid, it, "device")
    # fuses / relays without a slot of their own (built into the instrument-panel J/B): point at their box
    box_place = {}
    for it in places:
        for bx in ("Engine Room R/B", "Engine Room J/B", "Instrument Panel J/B", "R/B No. 2", "Fusible Link Block"):
            if bx.lower() in it["name"].lower():
                box_place.setdefault(bx, it)
    ip_relays = set()
    for pn in range(1, 50):
        if "Inner Circuit" in doc[pn - 1].get_text() or "(Cont'd)" in doc[pn - 1].get_text():
            for t in re.findall(r"([A-Z0-9/.\- ]+?)\s+Relay", doc[pn - 1].get_text()):
                rid = map_name(t.strip() + " Relay", comps)
                if rid:
                    ip_relays.add(rid)
    for cid, c in comps.items():
        if c["type"] not in ("fuse", "relay") or c.get("where"):
            continue
        bx = c.get("box") or ("Instrument Panel J/B Assembly" if cid in ip_relays else "")
        it = next((v for k, v in box_place.items() if k.lower() in bx.lower()), None)
        if it:
            put(cid, dict(it, box=bx), "in " + bx)
    log(f"locations: {dict(n_loc)}; {len(places)} named places on overview pictures")

    step(0.87, "Cross-references")
    # ---- arrow references: "-> FAN NO. 2 Relay" resolved to components, and checked against the graph
    def norm(t):
        return re.sub(r"[^a-z0-9]+", " ", t.lower().replace("\u2013", "-")).strip()
    by_name = defaultdict(set)
    for cid, c in comps.items():
        if c.get("name") and not re.search(r"^(Unlabelled block|.+ in .+)", cid):   # a device's inner block or
            by_name[norm(c["name"])].add(cid)                                   # element isn't a destination
        if cid.startswith(("RELAY:", "FUSE:")):
            by_name[norm(cid.split(":", 1)[1] + (" relay" if cid.startswith("RELAY:") else " fuse"))].add(cid)

    def lookup(name):
        n0 = norm(name)
        if n0 in by_name:
            return sorted(by_name[n0])
        base = norm(re.sub(r"\(.*?\)", "", name))
        hits = sorted({c for k, v in by_name.items() for c in v if norm(re.sub(r"\(.*?\)", "", k)) == base})
        return hits
    def fuzzy(name):
        """'Speed Sensors' -> every '... Speed Sensor ...'; 'Flasher Assembly' -> '... Flasher Assembly'."""
        base = norm(re.sub(r"\(.*?\)", "", name))
        if base.endswith("s") and not base.endswith("ss"):
            base = base[:-1]
        if len(base) < 6:
            return []
        hits = sorted({c for k, v in by_name.items() for c in v if base in k})
        return hits if 0 < len(hits) <= 8 else []

    adj0 = defaultdict(list)
    for e in edges:
        adj0[e["a"]].append(e["b"]); adj0[e["b"]].append(e["a"])
    stats_ref = Counter()
    for nid, n in nodes.items():
        if n["kind"] != "ref":
            continue
        targets = []
        names = list(n["dest"])
        if len(names) > 1 and not all(lookup(x) for x in names):
            joined = " ".join(names)                # one name printed over two lines
            if lookup(joined) or fuzzy(joined):
                names = [joined]
            else:
                # several names over several lines: split into the longest runs that name a part
                out, i = [], 0
                while i < len(names):
                    j = next((j for j in range(len(names), i, -1) if lookup(" ".join(names[i:j]))), i + 1)
                    out.append(" ".join(names[i:j])); i = j
                names = out
            n["dest"] = names
        for name in names:
            hit = lookup(name) or fuzzy(name)
            hit = [c for c in hit if "/" not in c]
            if len(hit) > 6:
                n["generic"] = hit                  # generic ("Junction Connector"): resolved below, by bracket
                hit = []
            targets += [c for c in hit if c not in targets]
        n["targets"] = targets
        tset = set(targets)
        is_target = lambda c: bool(c) and (c in tset or bool(set(c.split("/")) & tset))   # "A73/D5/D6" is D5
        # does the wire's source already reach the target on another page? (walk through non-device nodes)
        seen, q, reached = {nid}, [nid], []
        while q:
            cur = q.pop()
            for nx in adj0[cur]:
                if nx in seen:
                    continue
                seen.add(nx)
                m = nodes.get(nx, {})
                if m.get("kind") == "pin" and is_target(m.get("connector")):
                    reached.append(nx)
                if m.get("kind") in ("splice", "offpage") or (m.get("kind") == "pin" and m.get("ctype") in ("jb", "joint", "junction")):
                    q.append(nx)
                elif m.get("kind") == "pin":
                    # source device pin: look at its other wires for the target
                    for nx2 in adj0[nx]:
                        if nx2 not in seen:
                            seen.add(nx2); q.append(nx2)
        n["reaches"] = sorted(set(reached))
        if not reached and targets:
            # match the arrow's wire colour against the target's own pin wires; accept a unique match only
            cols = {e["color"] for e in edges if nid in (e["a"], e["b"]) and e["color"]}
            pin_cols = defaultdict(set)
            for e in edges:
                if e["kind"] == "wire" and e["color"]:
                    for x in (e["a"], e["b"]):
                        if is_target(nodes.get(x, {}).get("connector")):
                            pin_cols[x].add(e["color"])
            cands = sorted(p for p, cs in pin_cols.items() if cs & cols)
            if len(cands) == 1:
                n["reaches"] = cands
                n["match"] = "colour"
        if n["reaches"] and len(n["reaches"]) == 1:
            n["link"] = n["reaches"][0]
            pn0 = n["at"][0][0]
            edges.append({"a": nid, "b": n["link"], "color": "", "kind": "ref", "page": pn0, "path": []})
        stats_ref[("resolved to a pin" + (" (by colour)" if n.get("match") else "")) if n["reaches"]
                  else "named component" if targets else "named only"] += 1
    # arrows to a generic name ("Junction Connector") sharing one bracket point at one connector: the only
    # one of that name with a pin in every arrow's colour. Each arrow links when its colour's pins on that
    # connector are already a single net (a junction connector buses its pins in groups)
    def net_of(x):
        seen, q = {x}, [x]
        while q:
            for y in adj0[q.pop()]:
                if y not in seen:
                    seen.add(y); q.append(y)
        return seen
    colour_of = lambda nid: {e["color"] for e in edges if nid in (e["a"], e["b"]) and e["color"]}
    gen = [nid for nid, n in nodes.items() if n["kind"] == "ref" and n.get("generic") and not n.get("reaches")]
    groups = []
    for nid in gen:
        n = nodes[nid]; pg, x, y = n["at"][0]
        for gr in groups:
            m = nodes[gr[0]]; pg2, x2, y2 = m["at"][0]
            if pg2 == pg and m["dest"] == n["dest"] and abs(y2 - y) < 6 and abs(x2 - x) < 70:
                gr.append(nid); break
        else:
            groups.append([nid])
    pin_cols = defaultdict(set)
    for e in edges:
        if e["kind"] == "wire" and e["color"]:
            for x in (e["a"], e["b"]):
                pin_cols[x].add(e["color"])
    for gr in groups:
        if len(gr) < 2:
            continue                                    # a lone arrow: its colour alone is too weak
        cand = set(nodes[gr[0]]["generic"])
        need = [colour_of(nid) for nid in gr]
        if not all(need):
            continue
        fits = [c for c in sorted(cand) if all(any(nodes.get(p, {}).get("connector") == c and pin_cols[p] & cs
                                                   for p in pin_cols) for cs in need)]
        if len(fits) != 1:
            continue
        for nid, cs in zip(gr, need):
            pins = sorted(p for p in pin_cols if nodes.get(p, {}).get("connector") == fits[0] and pin_cols[p] & cs)
            net = net_of(pins[0])
            if all(p in net for p in pins):
                n = nodes[nid]
                n["targets"], n["reaches"], n["link"], n["match"] = [fits[0]], [pins[0]], pins[0], "bracket"
                edges.append({"a": nid, "b": pins[0], "color": "", "kind": "ref", "page": n["at"][0][0], "path": []})
                stats_ref["resolved to a pin (by bracket)"] += 1
                stats_ref["named only"] -= 1
    if stats_ref:
        log("arrow references: " + ", ".join(f"{v} {k}" for k, v in stats_ref.items()))

    step(0.90, "Relays, switches and power states")
    # ---- behaviour: relays (coil / contacts) and selector switches (positions)
    beh, passes = {}, {}
    for pn, r in pages.items():
        for conn, b in r.get("behaviors", {}).items():
            conn = alias.get(conn, conn)
            if b.get("kind") == "passive":
                passes.setdefault(conn, set()).update(tuple(x) for x in b["passes"])
                continue
            # richest reading wins, counting references to the device's real pins (an internal contact "*c" only
            # half: a lamp's filament read as a "coil" on one page must not outrank the real switch on another)
            w = lambda pins: sum(0.5 if str(x).startswith("*c") else 1 for x in pins)
            score = w(b.get("coil", [])) + sum(w(sw.get("no", [])) + w(sw.get("nc", [])) + w(sw.get("reach", []))
                                               + (1 if not str(sw.get("common", "")).startswith("*c") else 0.5)
                                               for sw in b["switches"])
            if conn not in beh or score > beh[conn][0]:
                beh[conn] = (score, dict(b, page=pn))
    # switch connection tables can come from any page; keep the richest set per component
    tables = {}
    for pn, r in pages.items():
        for conn, b in r.get("behaviors", {}).items():
            conn = alias.get(conn, conn)
            if b.get("tables") and len(b["tables"]) > len(tables.get(conn, [])):
                tables[conn] = [dict(t, page=pn) for t in b["tables"]]
    for conn, (_, b) in beh.items():
        if conn in comps:
            comps[conn]["behavior"] = b
    for conn, ps in passes.items():            # chokes / windings inside a part with no contacts
        if conn in comps and conn not in beh:
            comps[conn]["passes"] = sorted([f"{conn}-{a}", f"{conn}-{b}"] for a, b in ps)
    for conn, tbs in tables.items():
        if conn in comps:
            comps[conn].setdefault("behavior", {"kind": "switch", "coil": [], "switches": [], "ganged": False})
            comps[conn]["behavior"]["tables"] = tbs
    unify_relay_leads(comps, nodes, edges, pages, alias, log)
    log(f"behaviour: {sum(1 for c in comps.values() if c.get('behavior', {}).get('kind') == 'relay')} relays "
        f"(coil + contacts), {sum(1 for c in comps.values() if c.get('behavior', {}).get('kind') == 'selector')} "
        f"selector switches, {sum(1 for c in comps.values() if c.get('behavior', {}).get('tables'))} switches "
        f"with position tables")

    for nid, n in nodes.items():
        if n["kind"] == "pin":
            n["ctype"] = classify(n["connector"], n.get("ctype", ""))
            if n["ctype"] == "connector":
                n["ctype"] = comps.get(n["connector"], {}).get("type", "part")
            if n["ctype"] == "part" and comps.get(n["connector"], {}).get("type") == "junction":
                n["ctype"] = "junction"

    for n in nodes.values():
        f = n.pop("_funcs", None)
        if f:
            n["func"] = f.most_common(1)[0][0]

    add_states(comps, nodes, edges, log)
    buses = find_buses(comps, nodes, edges)
    log("buses: " + ", ".join(f"{b['name']} ({len(b['devices'])} devices)" for b in buses))

    page_info = {pn: {"title": r["title"], "system": sysmap.get(pn, ""), "warnings": r["warnings"],
                      "cond": page_cond[pn], "variants": r.get("variants", {})}
                 for pn, r in pages.items()}
    # a resistor that isn't wired on both sides is a symbol we couldn't connect: drop it (after every edge pass)
    # loads: a two-pin part that is a coil, valve, motor, heater... A meter on the ECU side of one reads battery
    # voltage while the ECU isn't switching it on, so the simulation passes a feed through it (not ground)
    LOAD = re.compile(r"valve|solenoid|injector|heater|motor|pump|ignition coil|horn|buzzer|actuator|"
                      r"magnet clutch|clutch|lamp|light|bulb|speaker|igniter", re.I)
    n_load = 0
    for cid, c in comps.items():
        if c.get("type") == "part" and not c.get("behavior") and len(c.get("pins", [])) == 2 \
                and LOAD.search(c.get("name") or "") and not re.search(r"sensor|switch", c.get("name") or "", re.I):
            c["load"] = True
            n_load += 1
    log(f"loads: {n_load} two-pin parts pass a feed through")
    # an internal contact pin (*c1...) no lead reached: drop it, and any switch that needs it
    deg = Counter(x for e in edges for x in (e["a"], e["b"]))
    for cid, c in comps.items():
        # likewise an internal block's lead to something not modelled (the meter CPU's leads to its gauges)
        dead = {p for p in c.get("pins", []) if ("-*c" in p or re.search(r"-\*p\d+[LRTB]\d+$", p)) and not deg[p]}
        if not dead:
            continue
        c["pins"] = [p for p in c["pins"] if p not in dead]
        for p in dead:
            nodes.pop(p, None)
        b = c.get("behavior")
        if b:
            short = {p.rsplit("-", 1)[1] for p in dead}
            kept = []
            for sw in b.get("switches", []):
                if sw.get("common") in short:
                    continue                      # the blade's own hinge isn't wired: not a usable switch
                sw = {k: ([x for x in v if x not in short] if isinstance(v, list) else v) for k, v in sw.items()}
                if sw.get("no") or sw.get("nc") or sw.get("reach"):
                    kept.append(sw)
            b["switches"] = kept
            if b.get("coil"):
                b["coil"] = [x for x in b["coil"] if x not in short]
                for x in short:
                    b.get("coil_drivers", {}).pop(x, None)
            if not kept and b.get("kind") in ("switch", "selector", "relay"):
                if b.get("tables"):        # its position table still models it (the wiper switch)
                    b["kind"] = "switch"
                else:
                    del c["behavior"]      # a relay or switch with no usable contact models nothing
    for cid in [cid for cid, c in comps.items() if re.search(r" in .", cid) and not c.get("pins")]:
        del comps[cid]                               # a block left with no wired lead
    while True:          # repeat: dropping one resistor can strand its neighbour in a ladder
        deg = Counter(x for e in edges for x in (e["a"], e["b"]))
        bad = [k for k in comps if k.startswith(("RES:", "LAMP:")) and not all(deg[p] for p in comps[k]["pins"])]
        if not bad:
            break
        for cid in bad:
            for p in comps[cid]["pins"]:
                nodes.pop(p, None)
            edges[:] = [e for e in edges if e["a"] not in comps[cid]["pins"] and e["b"] not in comps[cid]["pins"]]
            del comps[cid]
    merge_redrawn_elements(comps, nodes, edges, log)
    merge_redrawn_block_pins(comps, nodes, edges, log)
    for c in comps.values():
        if c.get("device"):
            c["device"] = [d for d in c["device"] if d in comps]
    from .errata import publication
    graph = {
        "source": os.path.basename(pdf_path),
        "publication": publication(doc),
        "built": time.strftime("%Y-%m-%d %H:%M"),
        "page_size": list(doc[first - 1].rect)[2:],
        "nodes": nodes,
        "edges": edges,
        "components": comps,
        "pages": page_info,
        "legends": {k: list(v.values()) for k, v in legends.items()},
        "features": {f: sorted(v) for f, v in sorted(features.items())},
        "shields": shields,
        "power_check": power_check,
        "sources": sorted(sources),
        "places": places,
        "buses": buses,
        "network": network_summary(buses),
    }
    from .sim import SECTION_VARIANTS
    graph["section_variants"] = [[rx, "i", f, v] for rx, f, v in SECTION_VARIANTS]
    from .inputs import resolve as resolve_inputs
    from .logic import resolve as resolve_logic
    graph["inputs"] = resolve_inputs(graph)
    from .inputs import ALL_ON
    graph["inputs_all_on"] = {k: v for k, v in ALL_ON.items() if any(i["id"] == k for i in graph["inputs"])}
    graph["ecu_logic"] = resolve_logic(graph)
    log(f"body ECU rules (assumed, not in the manual): {'; '.join(r['label'] for r in graph['ecu_logic'])}")
    log(f"driver inputs: {', '.join(i['label'] for i in graph['inputs'])}")
    os.makedirs(out_dir, exist_ok=True)
    step(0.95, "Repair manual data")
    apply_service_manual(graph, pdf_path, log, service)
    if decisions:                  # your answers; tests build without them
        apply_decisions(graph, pdf_path, log)
    else:
        apply_decisions(graph, "", log)
    step(0.98, "Writing the graph")
    with open(os.path.join(out_dir, "graph.json"), "w") as f:
        json.dump(graph, f, separators=(",", ":"))
    with open(os.path.join(out_dir, "edges.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["from", "to", "wire_color", "kind", "page"])
        for e in edges:
            w.writerow([e["a"], e["b"], e["color"], e["kind"], e["page"]])
    with open(os.path.join(out_dir, "components.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["id", "type", "name", "location", "pins", "pages"])
        for c in sorted(comps.values(), key=lambda c: c["id"]):
            w.writerow([c["id"], c["type"], c["name"], c.get("location", ""), len(c["pins"]),
                        " ".join(map(str, c["pages"]))])
    log(f"shields: {len(shields)} ({sum(1 for v in shields.values() if v['drain'])} with drain), "
        f"{sum(len(v['wires']) for v in shields.values())} shielded wire segments")
    if unresolved_tags:
        log(f"note: {len(unresolved_tags)} option tags had no legend, e.g. {list(unresolved_tags)[:4]}")
    feat_counts = Counter(c[0] for e in edges for c in e.get("cond", []))
    log("option features: " + ", ".join(f"{f} ({n} wires)" for f, n in feat_counts.most_common()))
    stats = Counter(n["kind"] for n in nodes.values())
    log(f"graph: {len(comps)} components, {stats['pin']} pins, {len(edges)} edges, "
        f"{stats['splice']} splices, {stats['offpage']} unmatched/joined edge stubs, "
        f"{stats['end']} loose ends  ({time.time() - t0:.1f}s)")
    step(1.0, "Done")
    return graph


BUS_KINDS = [   # signal (pin function) patterns -> bus kind
    ("CAN", r"^CAN[HL]\d?$|^CA\d?[HL]$"),
    ("LIN", r"^LIN\d*$"),
    ("Immobiliser", r"^(IMO|IMI|EGIO)\d*$"),
    ("Airbag sensor", r"^BUS(IN|OUT)$"),
    ("Transponder", r"^TXCT$"),
    ("Diagnostic", r"^(TC|SIL|TS)$"),
    ("UART", r"^UART\d*$"),                  # window master switch <-> passenger switch; body ECU <-> transponder ECU
]


def network_summary(buses):
    """Which units sit on more than one bus (gateways between them) and each unit's buses."""
    by_dev = defaultdict(list)
    for b in buses:
        for d in b["devices"]:
            if b["name"] not in by_dev[d]:
                by_dev[d].append(b["name"])
    return {"units": {d: v for d, v in sorted(by_dev.items())},
            "gateways": {d: v for d, v in sorted(by_dev.items()) if len(v) > 1}}


def unify_relay_leads(comps, nodes, edges, pages, alias, log=print):
    """A relay inside the junction block is drawn without pin numbers, on several pages, so each page names its
    own leads (*p57L2, *p176T2...) and only one page's reading carries the coil and contacts. Each page's
    reading says which of its leads is the common, the normally-open / closed contact and the coil ends: those
    become the same pins as on the page the behaviour came from. Coil ends are paired by what they're wired to."""
    adj = defaultdict(set)
    for e in edges:
        if e["kind"] in ("wire", "jb", "internal"):
            adj[e["a"]].add(e["b"])
            adj[e["b"]].add(e["a"])

    def anchors(pid, rid):
        seen, st, out = {pid}, [pid], set()
        while st:
            x = st.pop()
            for y in adj[x]:
                if y in seen or y.startswith(rid + "-"):
                    continue
                seen.add(y)
                n = nodes.get(y, {})
                if n.get("kind") == "pin" and (comps.get(n.get("connector"), {}).get("type") in ("part", "fuse", "relay")):
                    out.add(y)
                elif n.get("kind") == "ground":
                    out.add("GND")
                else:
                    st.append(y)
        return out
    rename = {}
    n_rel = 0
    for rid, c in comps.items():
        b = c.get("behavior") or {}
        if c.get("type") != "relay" or b.get("kind") != "relay" or not any("-*p" in p for p in c["pins"]):
            continue
        base = b.get("page")
        sw0 = b.get("switches") or []
        coil0 = b.get("coil") or []
        # what each coil end of the reading is wired to, growing as other drawings are joined to it
        seen_as = {x: [f"{rid}-{x}"] for x in coil0}
        for pn, r in sorted(pages.items()):
            if pn == base:
                continue
            bp = next((v for k, v in r.get("behaviors", {}).items() if alias.get(k, k) == rid), None)
            if not bp or bp.get("kind") != "relay" or len(bp.get("switches") or []) != len(sw0):
                continue
            m = {}
            for s0, s1 in zip(sw0, bp["switches"]):
                if len(s0.get("no", [])) != len(s1.get("no", [])) or len(s0.get("nc", [])) != len(s1.get("nc", [])):
                    m = None
                    break
                m[s1["common"]] = s0["common"]
                m.update(zip(s1.get("no", []), s0.get("no", [])))
                m.update(zip(s1.get("nc", []), s0.get("nc", [])))
            if m is None:
                continue
            c1 = bp.get("coil") or []
            if len(c1) == 2 and len(coil0) == 2:
                A = [set().union(*(anchors(y, rid) for y in seen_as[x])) for x in coil0]
                B = [anchors(f"{rid}-{x}", rid) for x in c1]
                same = len(A[0] & B[0]) + len(A[1] & B[1])
                swap = len(A[0] & B[1]) + len(A[1] & B[0])
                if same == swap == 0 and not A[0] and not A[1] and (B[0] or B[1]):
                    same = 1                  # the reading's coil goes nowhere (braces): either way round will do
                if same != swap:
                    pair = list(zip(c1, coil0) if same > swap else zip(c1, coil0[::-1]))
                    m.update(pair)
                    for x, y in pair:
                        seen_as[y].append(f"{rid}-{x}")
            for x, y in m.items():
                if x != y and f"{rid}-{x}" in nodes and f"{rid}-{y}" in nodes:
                    rename[f"{rid}-{x}"] = f"{rid}-{y}"
            n_rel += 1
    comps.setdefault("_joined_leads", {"id": "_joined_leads", "type": "meta", "pins": [], "pages": [],
                                       "name": "Relay leads joined across drawings", "map": {}})["map"].update(rename)
    if not rename:
        return
    for old, new in rename.items():
        o = nodes.pop(old)
        kn = nodes[new]
        kn["at"] = (kn.get("at") or []) + [a for a in o.get("at") or [] if a not in (kn.get("at") or [])]
        cid = old.rsplit("-", 1)[0]
        comps[cid]["pins"] = [p for p in comps[cid]["pins"] if p != old]
    seen, out = set(), []
    for e in edges:
        e["a"], e["b"] = rename.get(e["a"], e["a"]), rename.get(e["b"], e["b"])
        k = (e["a"], e["b"], e["kind"], e.get("color"), e.get("page"))
        if e["a"] == e["b"] or k in seen:
            continue
        seen.add(k)
        out.append(e)
    edges[:] = out
    log(f"junction-block relays: {len(rename)} leads on {n_rel} other drawings joined to the pins of the reading")


ELEMENT = ("RES:", "DIODE:", "LAMP:")


def merge_redrawn_elements(comps, nodes, edges, log=print):
    """A resistor, diode or bulb inside a device is drawn again on every page that shows the device (the meter's
    turn resistor on p167 and p326): when copies have the same name and every lead goes to the same places, they
    are one part, listed once with all its pages."""
    owner = {p: cid for cid, c in comps.items() if cid.startswith(ELEMENT) for p in c["pins"]}
    nb = defaultdict(set)
    for e in edges:
        nb[e["a"]].add(e["b"])
        nb[e["b"]].add(e["a"])
    elems = [cid for cid, c in comps.items() if cid.startswith(ELEMENT) and all(nb[p] for p in c["pins"])]
    # partition refinement: copies are the same part only if their neighbours are (recursively) the same too
    label = {cid: (cid.split(":")[0], comps[cid]["name"]) for cid in elems}
    while True:
        canon = lambda x: (label.get(owner[x]), x[x.rfind("-") + 1:]) if x in owner else x
        new = {cid: (label[cid], tuple(sorted((p[p.rfind("-") + 1:], tuple(sorted(map(repr, map(canon, nb[p])))))
                                              for p in comps[cid]["pins"]))) for cid in elems}
        ids = {v: i for i, v in enumerate(sorted(set(map(repr, new.values()))))}
        new = {cid: ids[repr(v)] for cid, v in new.items()}
        if len(set(new.values())) == len(set(label.values())):
            break
        label = new
    groups = defaultdict(list)
    for cid in elems:
        groups[label[cid]].append(cid)
    rename = {}
    for key, cids in groups.items():
        pg = [p for k in cids for p in comps[k].get("pages") or []]
        if len(cids) < 2 or len(pg) != len(set(pg)):
            continue            # two alike on one page are two parts (in parallel), not a redrawing
        cids.sort(key=lambda k: (min(comps[k].get("pages") or [0]), k))
        keep = comps[cids[0]]
        for cid in cids[1:]:
            c = comps.pop(cid)
            keep["pages"] = sorted(set(keep.get("pages") or []) | set(c.get("pages") or []))
            for p in c["pins"]:
                q = f"{cids[0]}-{p[p.rfind('-') + 1:]}"
                rename[p] = q
                old = nodes.pop(p, {})
                kn = nodes.get(q)
                if kn is not None:
                    kn["at"] = (kn.get("at") or []) + [a for a in old.get("at") or [] if a not in (kn.get("at") or [])]
    if not rename:
        return
    seen = set()
    out = []
    for e in edges:
        e["a"], e["b"] = rename.get(e["a"], e["a"]), rename.get(e["b"], e["b"])
        k = (e["a"], e["b"], e["kind"], e.get("color"), e.get("page"))
        if e["a"] == e["b"] or k in seen:
            continue
        seen.add(k)
        out.append(e)
    edges[:] = out
    log(f"redrawn elements: {len({v.rsplit('-', 1)[0] for v in rename})} copies merged into the part they repeat")


def merge_redrawn_block_pins(comps, nodes, edges, log=print):
    """A block inside a device (the meter's CAN Driver, CPU, LED Driver...) is one part, but each page draws its
    leads again with page-local names (*p84B1, *p131B1...). Leads that reach the same outside pins (CAN Driver
    -> D7-6 on every page) are one lead. Leads that only run to another block (CAN Driver <-> CPU) are paired
    page by page in drawing order: those internal links aren't simulated, so the pairing only tidies the
    listing."""
    rx = re.compile(r"-\*p(\d+)([A-Z])(\d+)$")
    blocks = {cid for cid, c in comps.items() if c.get("type") == "part" and not cid.startswith(ELEMENT)
              and any(rx.search(p) for p in c["pins"])}
    if not blocks:
        return
    adj = defaultdict(set)
    for e in edges:
        if e["kind"] in ("wire", "jb", "internal"):
            adj[e["a"]].add(e["b"])
            adj[e["b"]].add(e["a"])

    def anchors(p):
        seen, st, out = {p}, [p], set()
        while st:
            x = st.pop()
            for y in adj[x]:
                if y in seen:
                    continue
                seen.add(y)
                n = nodes.get(y, {})
                if n.get("kind") == "pin":
                    out.add(y)
                elif n.get("kind") == "ground":
                    out.add("GND")
                else:
                    st.append(y)
        return out
    rename = {}
    for cid in sorted(blocks):
        by_page = defaultdict(list)
        for p in comps[cid]["pins"]:
            m = rx.search(p)
            if m:
                by_page[int(m.group(1))].append(p)
        if len(by_page) < 2:
            continue
        outside = {}                       # signature of outside pins -> representative lead
        partner = defaultdict(list)        # other block -> [(page, leads in drawing order)]
        for pg in sorted(by_page):
            for p in sorted(by_page[pg], key=lambda q: (rx.search(q).group(2), int(rx.search(q).group(3)))):
                an = anchors(p)
                ext = frozenset(a for a in an if nodes.get(a, {}).get("connector") not in blocks)
                if ext:
                    same = [q for q in by_page[pg] if q != p and frozenset(
                        a for a in anchors(q) if nodes.get(a, {}).get("connector") not in blocks) == ext]
                    if same:
                        continue               # two leads of one drawing to the same place: can't tell apart
                    if ext in outside:
                        rename[p] = outside[ext]
                    else:
                        outside[ext] = p
                        fn = {nodes[a].get("func") for a in ext if nodes.get(a, {}).get("func")}
                        if len(fn) == 1 and not nodes[p].get("func"):
                            nodes[p]["func"] = fn.pop()          # the lead to D7-6 is the CANH side
                else:
                    others = {nodes.get(a, {}).get("connector") for a in an} & blocks
                    if len(others) == 1:
                        partner[others.pop()].append((pg, p))
        for other, leads in partner.items():
            pages = defaultdict(list)
            for pg, p in leads:
                pages[pg].append(p)
            counts = {len(v) for v in pages.values()}
            if len(counts) != 1:
                continue
            first = pages[min(pages)]
            for pg, v in pages.items():
                for a, b in zip(v, first):
                    if a != b:
                        rename[a] = b
    if not rename:
        return
    for old, new in rename.items():
        o = nodes.pop(old, {})
        kn = nodes[new]
        kn["at"] = (kn.get("at") or []) + [a for a in o.get("at") or [] if a not in (kn.get("at") or [])]
        cid = old.rsplit("-*p", 1)[0]
        comps[cid]["pins"] = [p for p in comps[cid]["pins"] if p != old]
    seen, out = set(), []
    for e in edges:
        e["a"], e["b"] = rename.get(e["a"], e["a"]), rename.get(e["b"], e["b"])
        k = (e["a"], e["b"], e["kind"], e.get("color"), e.get("page"))
        if e["a"] == e["b"] or k in seen:
            continue
        seen.add(k)
        out.append(e)
    edges[:] = out
    log(f"blocks drawn on several pages: {len(rename)} leads joined to the same lead on their first drawing")


def find_buses(comps, nodes, edges):
    """Group communication pins into buses: each bus is one net (through splices / J/B / joints)."""
    adj = defaultdict(list)
    for e in edges:
        if e["kind"] in ("wire", "jb", "internal", "ref"):
            adj[e["a"]].append(e["b"]); adj[e["b"]].append(e["a"])
    PASS = ("jb", "joint", "junction")

    def net(pin):
        seen, q, ends = {pin}, [pin], {pin}
        while q:
            cur = q.pop()
            for nx in adj[cur]:
                if nx in seen:
                    continue
                seen.add(nx)
                m = nodes.get(nx, {})
                if m.get("kind") == "pin" and m.get("ctype") not in PASS:
                    ends.add(nx)
                elif m.get("kind") != "ground":
                    q.append(nx)
        return ends
    out, done = [], set()
    for kind, rx in BUS_KINDS:
        for nid, n in sorted(nodes.items()):
            f = n.get("func", "")
            if n.get("kind") != "pin" or not re.match(rx, f) or nid in done:
                continue
            members = net(nid)
            done |= members
            # a pin named as something else (a speed sensor's RR+ reached through a disputed joint pin) is
            # not on the bus: keep it aside so the audit can show the suspect connection
            odd = {m for m in members if kind in ("CAN", "LIN") and nodes[m].get("func")
                   and not re.match(rx, nodes[m]["func"])}
            members -= odd
            # a device's inner block or element (resistor, diode) is not a node on the bus
            members = {m for m in members if not re.search(r"-\*p\d", m) and not m.startswith(("DIODE:", "RES:", "LAMP:"))}
            devs = sorted({comps.get(nodes[m]["connector"], {}).get("name") or nodes[m]["connector"] for m in members})
            if len(devs) < 2:
                continue
            line = f if kind != "CAN" else ("CANH" if f.startswith("CANH") or f.endswith("H") else "CANL")
            out.append({"kind": kind, "line": line, "pins": sorted(members), "devices": devs, "odd": sorted(odd)})
    # name them; CAN high/low halves of the same bus merge by shared devices
    merged = []
    for b in out:
        if b["kind"] == "Diagnostic" and "DLC3" not in b["devices"]:
            continue                       # "TC" on the meter/clock/radio is an illumination signal
        twin = next((m for m in merged if m["kind"] == b["kind"] and b["kind"] in ("CAN", "Airbag sensor")
                     and set(m["devices"]) & set(b["devices"])), None)
        if twin:
            twin["pins"] = sorted(set(twin["pins"]) | set(b["pins"]))
            twin["devices"] = sorted(set(twin["devices"]) | set(b["devices"]))
            twin["lines"] = sorted(set(twin["lines"]) | {b["line"]})
            twin["odd"] = sorted(set(twin.get("odd", [])) | set(b.get("odd", [])))
            # merging can make earlier separate segments overlap: fold them in too
            for other in [m for m in merged if m is not twin and m["kind"] == twin["kind"]
                          and set(m["devices"]) & set(twin["devices"])]:
                twin["pins"] = sorted(set(twin["pins"]) | set(other["pins"]))
                twin["devices"] = sorted(set(twin["devices"]) | set(other["devices"]))
                merged.remove(other)
        else:
            merged.append(dict(b, lines=[b["line"]]))
    counts = Counter()
    for b in merged:
        counts[b["kind"]] += 1
        n = counts[b["kind"]]
        b["name"] = b["kind"] + (f" {n}" if sum(1 for x in merged if x["kind"] == b["kind"]) > 1 else "")
        b.pop("line", None)
    return merged


ROLE_FUNCS = {"ACCD": "ACC", "IG1D": "IG1", "IG2D": "IG2",      # power-control outputs (Certification ECU)
              "STA": "ST", "SSHUT": "MAIN", "MCR": "ETCS", "IREL": "INJ"}   # ECM decisions
ECU_ROLES = {"ST", "MAIN", "ETCS", "INJ"}

IGN_POSITIONS = [   # key positions vs terminal names (typical Toyota/Subaru key switch)
    ("LOCK", {}),
    ("ACC", {"AM1": ["ACC"]}),
    ("ON", {"AM1": ["ACC", "IG1"], "AM2": ["IG2"]}),
    ("START", {"AM1": ["IG1", "ST1"], "AM2": ["ST2"]}),
]


def add_states(comps, nodes, edges, log):
    """Position tables for key switches (from terminal names) and power states for relay-driven ignition."""
    func = lambda pid: nodes.get(pid, {}).get("func", "")
    adj = defaultdict(list)
    for e in edges:
        adj[e["a"]].append(e["b"]); adj[e["b"]].append(e["a"])

    def driver(pin):
        # nearest device pins on the coil's net (through splices / in-line connectors)
        seen, q, out = {pin}, [pin], []
        while q:
            cur = q.pop()
            for nx in adj[cur]:
                if nx in seen:
                    continue
                seen.add(nx)
                m = nodes.get(nx, {})
                if m.get("kind") == "pin" and m.get("ctype") not in ("jb", "joint", "junction"):
                    out.append(nx)
                elif m.get("kind") in ("ground",):
                    out.append(nx)
                else:
                    q.append(nx)
        grounds = [x for x in out if nodes.get(x, {}).get("kind") == "ground"]
        return sorted(grounds) if grounds else sorted(out)      # coil to ground: just name the grounds

    n_pos = 0
    for cid, c in comps.items():
        b = c.get("behavior")
        if not b:
            continue
        pre = cid.split("/")[0]
        if b["kind"] == "relay":
            for pin in b.get("coil", []):
                pid = f"{cid}-{pin}"
                b.setdefault("coil_drivers", {})[pin] = driver(pid)
        if b["kind"] == "selector":
            names = {}
            for sw in b["switches"]:
                for pin in [sw["common"]] + sw.get("reach", []):
                    names[pin] = func(f"{cid}-{pin}")
            by_name = {v: k for k, v in names.items() if v}
            if {"AM1", "ACC"} <= set(by_name) or {"AM2", "IG2"} <= set(by_name):
                pos = []
                for label, conns in IGN_POSITIONS:
                    closed = []
                    for com, outs in conns.items():
                        for o in outs:
                            # ST1 is often tied to IG1's pin: fall back to IG1 if ST1 has no own pin
                            pin_o = by_name.get(o) or (by_name.get("IG1") if o == "ST1" else None)
                            if com in by_name and pin_o and [by_name[com], pin_o] not in closed:
                                closed.append([by_name[com], pin_o])
                    pos.append({"name": label, "closed": closed})
                b["positions"] = pos
                b["positions_source"] = "inferred from terminal names (AM/ACC/IG/ST); check the repair manual's switch continuity table"
                n_pos += 1
    # relay-driven power states (push-button start). Each ignition relay's role comes from the name of the ECU
    # output that drives its coil (ACCD -> ACC, IG1D -> IG1, IG2D -> IG2, STA -> ST). Relays whose coils are fed
    # from those circuits (e.g. IG1 NO.4 off the HEATER fuse, IGS off the IG2 fuse) are left to the simulation.
    outputs, driven = defaultdict(set), defaultdict(set)
    for cid, c in comps.items():
        b = c.get("behavior") or {}
        if c.get("type") != "relay" or b.get("kind") != "relay":
            continue
        for pin, ds in b.get("coil_drivers", {}).items():
            for d in ds:
                role = ROLE_FUNCS.get(func(d))
                if role and nodes.get(d, {}).get("ctype") not in ("jb", "joint", "junction", "relay", "fuse") \
                        and not comps.get(nodes[d]["connector"], {}).get("behavior"):
                    outputs[role].add(d)
                    driven[role].add(cid)
    if outputs:
        # ECM defaults (not in the EWD; usual Toyota behaviour): with IGSW live the ECM holds its main relay
        # (SSHUT -> EFI MAIN) and throttle relay (MCR -> ETCS); the injector driver relay (IREL) only while
        # cranking or running; STA only while cranking (it drops STA once it sees engine speed)
        states = [("OFF", []), ("ACC", ["ACC"]), ("ON", ["ACC", "IG1", "IG2", "MAIN", "ETCS"]),
                  ("START", ["IG1", "IG2", "ST", "MAIN", "ETCS", "INJ"]),
                  ("RUN", ["ACC", "IG1", "IG2", "MAIN", "ETCS", "INJ"])]
        ps = comps.setdefault("_power_states", {"id": "_power_states", "type": "meta", "pins": [], "pages": [],
                                                "name": "Power states"})
        ps["outputs"] = {k: sorted(v) for k, v in outputs.items()}
        ps["relays"] = {k: sorted(v) for k, v in driven.items()}
        ps["states"] = [{"name": n, "roles": rs, "drive": sorted(p for r in rs for p in outputs.get(r, ())),
                         "ecu": sorted(p for r in rs if r in ECU_ROLES for p in outputs.get(r, ()))}
                        for n, rs in states]
        ps["source"] = ("roles from the ECU output names on the coil lines (ACCD/IG1D/IG2D; ECM STA/SSHUT/MCR/IREL); "
                        "which outputs are on in each mode is the usual Toyota logic (ACC cut while cranking), not in the EWD")
        power = ps["relays"]
    else:
        power = {}
    log(f"states: {n_pos} key switch position tables, power-state relays {dict(power)}")


def split_same_name_fuses(pages, log):
    """Two fuses can share a name (50A HEATER on the engine-room bus, 10A HEATER behind IG1 NO.3): where a fuse id
    is drawn with different ratings, the rating becomes part of the id on each page that shows one."""
    seen = defaultdict(lambda: defaultdict(set))
    for pn, r in pages.items():
        for t in r["terminals"]:
            c = t.get("connector") or ""
            m = re.match(r"^(\d+(?:\.\d+)?A)\s", (t.get("extra") or {}).get("name", "") or "")
            if c.startswith("FUSE:") and m:
                seen[c][m.group(1)].add(pn)
    for c, rts in seen.items():
        if len(rts) < 2:
            continue
        for rt, pns in rts.items():
            for pn in pns:
                if sum(pn in v for v in rts.values()) > 1:
                    continue
                txt = re.sub(r'"' + re.escape(c) + r'-(\d+|\*[A-Z]*\d*)"', lambda m: f'"{c} {rt}-{m.group(1)}"',
                             json.dumps(pages[pn])).replace(f'"{c}"', f'"{c} {rt}"')
                pages[pn] = json.loads(txt)
        log(f"fuse {c} drawn with ratings {sorted(rts)}: split by rating")


def apply_service_manual(graph, pdf_path, log=print, path=None):
    """ECU terminal tables and abbreviations read from service manuals (wired servicemanual ... -o
    <manual>.service.json): each pin gets its description and test values; a pin with no name in the wiring
    diagram gets the manual's symbol; differing names are kept for comparison."""
    path = path or os.path.splitext(pdf_path)[0] + ".service.json"       # given, or next to the wiring diagram
    try:
        with open(path) as f:
            sm = json.load(f)
    except (OSError, ValueError):
        return
    named = matched = 0
    differ = []
    for pid, t in sm.get("terminals", {}).items():
        n = graph["nodes"].get(pid)
        if not n or n.get("kind") != "pin":
            continue
        matched += 1
        fix = lambda x: re.sub(r"([a-z])- ([a-z])", r"\1\2", x or "")      # "posi- tion"
        n["sm"] = {"symbol": t.get("symbol", ""), "desc": fix(t.get("desc")), "io": t.get("io", ""),
                   "system": t.get("system", ""), "source": t.get("source", ""), "page": t.get("page"),
                   "checks": [dict(c, cond=fix(c.get("cond")), value=fix(c.get("value"))) for c in t.get("checks", [])[:8]]}
        sym = t.get("symbol", "")
        if sym and not n.get("func"):
            n["func"], n["func_from"] = sym, "service manual"
            named += 1
        elif sym and n.get("func") and n["func"].replace(" ", "") != sym.replace(" ", ""):
            differ.append((pid, n["func"], sym))
    graph["terms"] = sm.get("terms", {})
    graph["service_sources"] = sm.get("sources", [])
    graph["name_differences"] = differ
    log(f"service manual: {matched} pins described, {named} named from it, {len(differ)} names differ; "
        f"{len(graph['terms'])} abbreviations")
    from .validate import ecu_rules
    graph["ecu_rules"] = rules = ecu_rules(graph)
    log(f"ECU rules from the manual: {sum('gnd' in r for r in rules.values())} pins grounded inside a unit, "
        f"{sum('drive' in r for r in rules.values())} outputs driven per power state")


def decisions_path(pdf_path):
    """Your answers to questions the manual can't settle, kept next to the manual (one file per manual)."""
    return os.path.splitext(pdf_path)[0] + ".decisions.json"


def load_decisions(pdf_path):
    try:
        with open(decisions_path(pdf_path)) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def wire_run(graph, pid, colours):
    """The edges of a wire drawn in one of `colours` leaving pin `pid`: followed through splices, hubs and page
    edges (not through devices), so a colour answer recolours the whole wire, e.g. both ends of a relay feed."""
    by = defaultdict(list)
    for e in graph["edges"]:
        if e["kind"] == "wire":
            by[e["a"]].append(e); by[e["b"]].append(e)
    out, seen, st = [], {pid}, [pid]
    while st:
        n = st.pop()
        for e in by[n]:
            if e["color"] not in colours or any(e is x for x in out):
                continue
            out.append(e)
            m = e["b"] if e["a"] == n else e["a"]
            if m not in seen and graph["nodes"].get(m, {}).get("kind") != "pin":
                seen.add(m); st.append(m)
    return out


def apply_decisions(graph, pdf_path, log=print):
    """Wire colour conflicts: a pin drawn with different colours on different pages. Your choice of colour
    recolours its wires; "both" records that both are real (two wires, or a bridge). The ones still open are
    listed in graph["conflicts"] for the viewer to ask about."""
    from .audit import find_issues
    alld = load_decisions(pdf_path)
    graph["car"] = alld.get("options", {})          # your car's options, as saved from the viewer
    dec = alld.get("colour", {})
    recoloured = 0
    for pid, d in dec.items():
        choice = d.get("choice")
        if not choice or choice == "both":
            continue
        others = set(d.get("colours", [])) - {choice}
        for e in wire_run(graph, pid, others):
            e["color_drawn"], e["color"] = e["color"], choice
            recoloured += 1
    graph["decided_pins"] = {pid: d.get("choice") for pid, d in dec.items() if d.get("choice")}
    issues = find_issues(graph)
    from .errata import note_for
    graph["conflicts"] = [
        dict({"pin": pid, "colours": cols, "joint": sec.startswith("joint")},
             **({"note": note_for(graph, "colour", pid)} if note_for(graph, "colour", pid) else {}))
        for sec in ("device pin with conflicting wire colours", "joint pin with >2 wire colours")
        for pid, cols in issues.get(sec, [])]
    if dec:
        log(f"decisions: {len(dec)} colour answers applied ({recoloured} wires recoloured); "
            f"{len(graph['conflicts'])} colour questions open")


def clean_name(n):
    """'Passenger' s Airbag Module' -> "Passenger's Airbag Module"; 'No.  1' -> 'No. 1'; 'E. F. I.' -> 'E.F.I.'"""
    n = re.sub(r"\s+", " ", n).strip()
    n = re.sub(r"(['’])\s+s\b", r"\1s", n)
    n = re.sub(r"\b([A-Z])\. (?=[A-Z]\.)", r"\1.", n)
    n = re.sub(r"\(\s*\*\s*(\d+)\s*\)", r"(*\1)", n)                 # "( * 1)" -> "(*1)"
    n = re.sub(r"(\(\*\d+\)) (?=[^()]*\(\*\d+\))", r"\1 / ", n)     # variant names: "BRAKE (*1) / Brake (*2)"
    return n


def _colors_agree(a, b):
    return not a or not b or a == b


def _pin_sort(pid):
    m = re.search(r"-(\d+)$", pid)
    return (pid.rsplit("-", 1)[0], int(m.group(1)) if m else 0)


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "out")
