"""One car from two manuals: a body from one year with the engine bay (harnesses, ECM, fuse and relay box) from
another, as after an engine swap.

  wired merge BASE SWAP [-o out/mycar] [--harness A,B,C,L,d]

BASE and SWAP are wiring diagram PDFs (built first, into out/<name>/, when needed) or graph.json files. The swap
takes over every part on the named harnesses (Toyota connector codes start with their harness letter: A engine
room main wire, B No. 2 engine room wire, C engine wire, L transmission wire, d the CPC solenoid's), the engine
room fuses and relays, the engine room J/B (1A..1E), the battery and the grounds on those harnesses.

Wires go with their harness: a run of wire (through splices, but not through a part's pins) comes from the swap's
drawings when it touches an engine bay part, else from the base's. The two meet at the joints between an engine
bay harness and a body harness (AD1..AD3, DA1..DA3) and at body parts the engine bay harness plugs into (the
instrument panel J/B); what doesn't line up there is listed in graph["merge"]["boundary"] (`wired boundary`).

The swap's pages are renumbered +1000 (page 52 of the 2018 manual is 1052), so the two manuals' pages, splices
and inner parts (RES:p66-1) keep apart."""
import json
import os
import re
from collections import defaultdict

OFFSET = 1000
BAY = ("A", "B", "C", "L", "d")
_CODE = re.compile(r"^([A-Za-z])\d+$")              # A33, C9, d1
_JOINT = re.compile(r"^([A-Za-z])([A-Za-z])\d+$")    # AD1, Cd1, aD1
_GND = re.compile(r"^GND:([A-Za-z])\d+$")


# ---------------------------------------------------------------- renumbering the swap's pages
_PID = re.compile(r"(^|[:*])p(\d+)(?=[:\-A-Za-z])")


def _rid(s):
    """p53:L93 -> p1053:L93, RES:p66-1 -> RES:p1066-1, RELAY:HORN-*p53B2 -> RELAY:HORN-*p1053B2; A33-1 as it is"""
    return _PID.sub(lambda m: f"{m.group(1)}p{int(m.group(2)) + OFFSET}", s) if isinstance(s, str) else s


def renumber(g):
    pg = lambda p: p + OFFSET if isinstance(p, int) else p
    nodes = {}
    for k, n in g["nodes"].items():
        n = dict(n, id=_rid(n.get("id", k)), at=[[pg(a[0]), *a[1:]] for a in n.get("at", [])])
        if "link" in n:
            n["link"] = _rid(n["link"])
        if "connector" in n:
            n["connector"] = _rid(n["connector"])
        nodes[_rid(k)] = n
    edges = []
    for e in g["edges"]:
        e = dict(e, a=_rid(e["a"]), b=_rid(e["b"]), page=pg(e["page"]))
        if e.get("shield"):
            e["shield"] = _rid(e["shield"])
        edges.append(e)
    comps = {}
    for k, c in g["components"].items():
        c = json.loads(json.dumps(c))
        c["id"] = _rid(c.get("id", k))
        c["pins"] = [_rid(p) for p in c.get("pins", [])]
        c["pages"] = [pg(p) for p in c.get("pages", [])]
        if "powers_pages" in c:
            c["powers_pages"] = [pg(p) for p in c["powers_pages"]]
        for w in c.get("where", []) or []:
            w["page"] = pg(w["page"])
        if isinstance(c.get("face"), dict) and "page" in c["face"]:
            c["face"]["page"] = pg(c["face"]["page"])
        if c.get("see_page"):
            c["see_page"] = [str(int(p) + OFFSET) if str(p).isdigit() else p for p in c["see_page"]]
        b = c.get("behavior")
        if b:
            if "page" in b:
                b["page"] = pg(b["page"])
            if "coil_drivers" in b:
                b["coil_drivers"] = {p: [_rid(d) for d in ds] for p, ds in b["coil_drivers"].items()}
        if "passes" in c:
            c["passes"] = [[_rid(p) for p in pr] for pr in c["passes"]]
        if "device" in c:
            c["device"] = [_rid(d) for d in c["device"]]
        if "map" in c:
            c["map"] = {_rid(a): _rid(b) for a, b in c["map"].items()}
        if c.get("states"):
            for st in c["states"]:
                st["drive"] = [_rid(p) for p in st.get("drive", [])]
                st["ecu"] = [_rid(p) for p in st.get("ecu", [])]
        comps[c["id"]] = c
    out = dict(g, nodes=nodes, edges=edges, components=comps,
               pages={str(int(p) + OFFSET): v for p, v in g["pages"].items()},
               shields={_rid(k): dict(v, page=pg(v.get("page")), drain=_rid(v.get("drain"))) for k, v in g.get("shields", {}).items()},
               places=[dict(p, page=pg(p["page"])) for p in g.get("places", [])])
    out["ecu_rules"] = {_rid(k): v for k, v in g.get("ecu_rules", {}).items()}
    return out


# ---------------------------------------------------------------- which side a part is on
def is_bay(c, harness=BAY):
    """Does this component belong to the engine bay (the swap)? True / False, or None when its code and location
    don't say (a part drawn by name only, a relay with no location)"""
    cid, t = c["id"], c.get("type")
    areas = [w.get("area", "") for w in c.get("where") or []]
    in_bay = any(a.startswith("Engine Compartment") for a in areas)
    if t == "fuse":
        if c.get("box"):
            return bool(re.search(r"Engine Room|Fusible Link", c["box"]))
        return True if in_bay else (False if areas else None)
    if t == "relay":
        return True if in_bay else (False if areas else None)
    if t == "jb":
        return cid.startswith("1")                      # 1A..1E engine room J/B; 3A..3E instrument panel J/B
    if t == "ground":
        m = _GND.match(cid)
        return bool(m and m.group(1) in harness)
    if t == "joint":
        m = _JOINT.match(cid)
        return bool(m and m.group(1) in harness and m.group(2) in harness)
    if cid == "Battery":
        return True
    m = _CODE.match(cid)
    if m:
        return m.group(1) in harness
    return None


def boundary_joint(cid, harness=BAY):
    m = _JOINT.match(cid)
    return bool(m and (m.group(1) in harness) != (m.group(2) in harness))


def sides(g, harness=BAY, known=None, rs=None):
    """component id -> True (engine bay) / False (body). In order: another manual's answer for the same part (so
    a part is on the same side in both), the harness rules, the coded part of the same name (a part's leads drawn
    by name), the device an inner part is in, then the wiring: a part whose wires only reach the engine bay."""
    side, open_ = {}, []
    for cid, c in g["components"].items():
        if c.get("type") == "meta":
            continue
        s = known[cid] if known and cid in known else is_bay(c, harness)
        if s is None:
            open_.append(cid)
        else:
            side[cid] = s
    by_name = defaultdict(set)
    for cid, s in side.items():
        by_name[g["components"][cid].get("name") or cid].add(s)
    left = []
    for cid in open_:
        c = g["components"][cid]
        names = [c.get("name") or cid, cid]
        m = re.search(r" in (.+)$", c.get("name") or "")
        if m:
            names.insert(0, m.group(1))
        hit = next((by_name[n] for n in names if len(by_name.get(n, ())) == 1), None)
        if hit:
            side[cid] = next(iter(hit))
        else:
            left.append(cid)
    if left and rs is not None:
        by_pin = defaultdict(list)
        for es, touch in rs:
            for t in touch:
                by_pin[t].append(touch)
        for _ in range(3):                                # parts next to parts placed in the previous round
            for cid in [x for x in left if x not in side]:
                pins = set(g["components"][cid].get("pins", []))
                conns = {(g["nodes"].get(t) or {}).get("connector") for p in pins for touch in by_pin.get(p, []) for t in touch
                         if t not in pins} - {None, cid}
                placed = [side[x] for x in conns if x in side and not boundary_joint(x, harness)]
                new = known is not None and cid not in known     # a part only this manual has: wired to the bay
                if placed and (all(placed) or (new and any(placed))):
                    side[cid] = True
                elif placed and not any(placed):
                    side[cid] = False
    for cid in left:
        side.setdefault(cid, False)
    return side


# ---------------------------------------------------------------- runs of wire
def runs(g):
    """Split the edges into runs: joined through splices, stubs and references, cut at pins and grounds.
    Returns [(edge indexes, pins / grounds it touches)]."""
    nodes = g["nodes"]
    cut = lambda nid: (nodes.get(nid) or {}).get("kind") in ("pin", "ground")
    adj = defaultdict(list)
    for i, e in enumerate(g["edges"]):
        adj[e["a"]].append(i); adj[e["b"]].append(i)
    seen, out = set(), []
    for i0 in range(len(g["edges"])):
        if i0 in seen:
            continue
        es, touch, q = set(), set(), [i0]
        while q:
            i = q.pop()
            if i in es:
                continue
            es.add(i)
            for nid in (g["edges"][i]["a"], g["edges"][i]["b"]):
                if cut(nid):
                    touch.add(nid)
                else:
                    q.extend(j for j in adj[nid] if j not in es)
        seen |= es
        out.append((sorted(es), touch))
    return out


def _side_of_run(g, touch, side):
    """'bay' if the run touches an engine bay part, 'body' if it touches body parts only, '' if only joints / grounds"""
    s = ""
    for nid in touch:
        n = g["nodes"].get(nid) or {}
        if n.get("kind") != "pin" or boundary_joint(n.get("connector", "")):
            continue
        if side.get(n.get("connector")):
            return "bay"
        s = "body"
    return s


# ---------------------------------------------------------------- the merge
ANSWERS = {
    "as-swap": "wired like the engine bay's own car (the body side does what the other manual draws)",
    "unused": "nothing is connected here on this car",
    "as-drawn": "the body's drawings are right: nothing more is connected",
    "works": "checked on the car: it works, though the drawings don't show how (a gap in a manual or its reading)",
}


def merge(base, swap, harness=BAY, log=print, answers=None):
    """answers: {pin: {"answer": "as-swap" | "unused" | "as-drawn", "note": "..."}}, your answers for boundary pins"""
    answers = answers or {}
    swap = renumber(swap)
    rb, rs = runs(base), runs(swap)
    sb = sides(base, harness, rs=rb)
    ss = sides(swap, harness, sb, rs)
    keep_b = [r for r in rb if _side_of_run(base, r[1], sb) in ("body", "")]
    keep_s = [r for r in rs if _side_of_run(swap, r[1], ss) == "bay"]
    drop_b = [r for r in rb if _side_of_run(base, r[1], sb) == "bay"]
    skip_s = [r for r in rs if _side_of_run(swap, r[1], ss) != "bay"]

    comps = {}
    for cid, c in base["components"].items():
        if c.get("type") == "meta" or not sb.get(cid):
            comps[cid] = json.loads(json.dumps(c))
    for cid, c in swap["components"].items():
        if c.get("type") != "meta" and ss.get(cid):
            comps[cid] = json.loads(json.dumps(c))
    for cid, c in swap["components"].items():                    # joints at the boundary: both sides' pins
        if boundary_joint(cid, harness) and cid in comps:
            comps[cid]["pins"] = sorted(set(comps[cid]["pins"]) | set(c["pins"]), key=_pin_key)
            comps[cid]["pages"] = sorted(set(comps[cid]["pages"]) | set(c["pages"]))

    edges = [base["edges"][i] for es, _ in keep_b for i in es] + [swap["edges"][i] for es, _ in keep_s for i in es]
    nodes = {}
    used = {nid for e in edges for nid in (e["a"], e["b"])}
    for cid, c in comps.items():
        used.update(c.get("pins", []))
    for nid in used:
        a, b = base["nodes"].get(nid), swap["nodes"].get(nid)
        conn = (a or b or {}).get("connector")
        from_swap = bool(conn and ss.get(conn)) if b else False
        n = dict(b if from_swap or not a else a)
        if a and b and n.get("kind") in ("pin", "ground") and not from_swap:
            n["at"] = (a.get("at") or []) + [x for x in (b.get("at") or []) if x not in (a.get("at") or [])]
        if n:
            nodes[nid] = n
    # body parts that the engine bay harness plugs into at pins the body's drawings don't have
    added = []
    for nid, n in nodes.items():
        c = comps.get(n.get("connector"))
        if n.get("kind") == "pin" and c is not None and nid not in c["pins"]:
            c["pins"] = sorted(c["pins"] + [nid], key=_pin_key)
            added.append(nid)
    for cid in list(comps):
        comps[cid]["pins"] = [p for p in comps[cid].get("pins", []) if p in nodes] if comps[cid].get("type") != "meta" else comps[cid].get("pins", [])

    # power states: the body's (push-start relays), with the engine bay's drive pins (ECM main relays)
    psb, pss = base["components"].get("_power_states"), swap["components"].get("_power_states")
    if psb and pss:
        sd = {s["name"]: s for s in pss.get("states", [])}
        st = json.loads(json.dumps(psb))
        for s in st.get("states", []):
            o = sd.get(s["name"], {})
            for k in ("drive", "ecu"):
                s[k] = sorted({p for p in s.get(k, []) if not _bay_pin(base, p, sb)} | {p for p in o.get(k, []) if _bay_pin(swap, p, ss)})
        comps["_power_states"] = st
    jl = {**(base["components"].get("_joined_leads") or {}).get("map", {}), **(swap["components"].get("_joined_leads") or {}).get("map", {})}
    if "_joined_leads" in comps:
        comps["_joined_leads"]["map"] = jl

    # your answers: "as-swap" joins the pin to what the swap's own body had there (a J/B cavity fed inside the box
    # that the body's drawings don't show, because its harness didn't use it)
    linked = []
    for pin, a in answers.items():
        if a.get("answer") != "as-swap" or pin not in nodes:
            continue
        for es, touch in skip_s:
            if pin not in touch:
                continue
            for t in sorted(touch - {pin}):
                if t in nodes and not any({e["a"], e["b"]} == {pin, t} for e in edges):
                    edges.append({"a": pin, "b": t, "color": "", "kind": "internal", "page": swap["edges"][es[0]]["page"],
                                  "path": [], "answer": "as-swap"})
                    linked.append([pin, t])

    pages = dict(base["pages"]); pages.update(swap["pages"])
    for k in [k for k, v in pages.items()]:
        pages[k] = dict(pages[k], manual="swap" if int(k) >= OFFSET else "base")

    g = dict(base)
    g.update({
        "source": f"{base['source']} + {swap['source']} (engine bay)",
        "publication": f"{base.get('publication', '')} + {swap.get('publication', '')}",
        "nodes": nodes, "edges": edges, "components": comps, "pages": pages,
        "shields": _shields(base, swap, edges),
        "places": base.get("places", []) + swap.get("places", []),
        "legends": base.get("legends", {}),
        "features": {f: sorted(set(base.get("features", {}).get(f, [])) | set(swap.get("features", {}).get(f, [])))
                     for f in set(base.get("features", {})) | set(swap.get("features", {}))},
        "terms": {**swap.get("terms", {}), **base.get("terms", {})},
        "ecu_rules": {**{k: v for k, v in base.get("ecu_rules", {}).items() if k in nodes and not _bay_pin(base, k, sb)},
                      **{k: v for k, v in swap.get("ecu_rules", {}).items() if k in nodes and _bay_pin(swap, k, ss)}},
        "name_differences": [d for d in base.get("name_differences", []) if d[0] in nodes and not _bay_pin(base, d[0], sb)]
                            + [d for d in swap.get("name_differences", []) if d[0] in nodes and _bay_pin(swap, d[0], ss)],
        "conflicts": [q for q in base.get("conflicts", []) if q["pin"] in nodes and not _bay_pin(base, q["pin"], sb)]
                     + [q for q in swap.get("conflicts", []) if q["pin"] in nodes and _bay_pin(swap, q["pin"], ss)],
        "sources": [s for s in swap.get("sources", []) if s in nodes] or base.get("sources", []),
    })
    from .build import find_buses, network_summary
    g["buses"] = find_buses(comps, nodes, edges)
    g["network"] = network_summary(g["buses"])
    from .inputs import resolve as resolve_inputs, ALL_ON
    from .logic import resolve as resolve_logic
    g["inputs"] = resolve_inputs(g)
    g["inputs_all_on"] = {k: v for k, v in ALL_ON.items() if any(i["id"] == k for i in g["inputs"])}
    g["ecu_logic"] = resolve_logic(g)
    g["merge"] = {
        "base": base["source"], "swap": swap["source"], "harnesses": list(harness), "page_offset": OFFSET,
        "base_publication": base.get("publication"), "swap_publication": swap.get("publication"),
        "parts": {"from_swap": sorted(c for c in comps if ss.get(c)), "dropped_from_base": sorted(c for c in base["components"] if sb.get(c) and c not in comps)},
        "boundary": boundary(base, swap, sb, ss, drop_b, keep_b, keep_s, skip_s, harness),
        "pins_added_to_body_parts": sorted(added, key=_pin_key),
        "answers": answers, "linked_by_answers": linked,
    }
    for r in g["merge"]["boundary"]:
        if r["pin"] in answers:
            r["answer"] = answers[r["pin"]]
    if linked:
        log(f"your answers joined: {', '.join(a + ' - ' + b for a, b in linked)}")
    log(f"merged: {len(comps)} components ({len(g['merge']['parts']['from_swap'])} from {swap['source']}), "
        f"{len(edges)} edges; {sum(1 for r in g['merge']['boundary'] if r.get('issue') and not r.get('answer'))} boundary "
        f"pins to check ({sum(1 for r in g['merge']['boundary'] if r.get('answer'))} answered)")
    return g


def _shields(base, swap, edges):
    """the shields the kept wires belong to, with their wires renumbered to the merged edge list"""
    out = {}
    for i, e in enumerate(edges):
        sid = e.get("shield")
        if sid:
            src = (swap if sid in swap.get("shields", {}) and int(e["page"]) >= OFFSET else base).get("shields", {}).get(sid)
            if src:
                out.setdefault(sid, dict(src, wires=[]))["wires"].append(i)
    return out


def _bay_pin(g, pid, side):
    n = g["nodes"].get(pid) or {}
    return bool(side.get(n.get("connector")))


def _pin_key(p):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", p)]


# ---------------------------------------------------------------- where the two meet
def _ends(g, touch_runs, pin):
    """the pins / grounds the given runs reach from `pin`, through splices only, named"""
    out = set()
    for es, touch in touch_runs:
        if pin in touch:
            out |= {t for t in touch if t != pin}
    return out


def _named(g, ids):
    res = []
    for t in sorted(ids, key=_pin_key):
        n = g["nodes"].get(t) or {}
        c = g["components"].get(n.get("connector")) or {}
        res.append(t + (f" {n['func']}" if n.get("func") else "") + (f" ({c.get('name')})" if c.get("name") else ""))
    return res


_LEAD = re.compile(r"-\*p\d+\w*$")


def _norm(t):
    """the same part across manuals: drawing-specific leads and page numbers in inner part names folded"""
    return re.sub(r"p\d+", "p#", _LEAD.sub("-*", t))


def _parts_only(g, ids):
    """the far ends that are real parts (not J/B pins or joints), with drawing-specific lead ids folded:
    RELAY:BK/DR-*p80B2 and -*p1079B2 are the same relay lead drawn on different pages"""
    out = set()
    for t in ids:
        n = g["nodes"].get(t) or {}
        c = g["components"].get(n.get("connector")) or {}
        if n.get("kind") == "pin" and c.get("type") not in ("jb", "joint", "junction"):
            out.add(_norm(t))
    return out


def boundary(base, swap, sb, ss, drop_b, keep_b, keep_s, skip_s, harness):
    """Every pin where the engine bay harness meets the body: the joints' pins, and body parts' pins an engine bay
    wire ends at. For each: what the base car had on the engine bay side, what the swap's harness has, and what the
    swap's own body expected on the far side, where these differ."""
    pins = set()
    for runs_, g, side in ((drop_b, base, sb), (keep_s, swap, ss)):
        for es, touch in runs_:
            for t in touch:
                n = g["nodes"].get(t) or {}
                # connector cavities only: drawing leads (-*L1) aren't somewhere a harness plugs in
                if n.get("kind") == "pin" and not side.get(n.get("connector")) and not str(n.get("pin", "")).startswith("*"):
                    pins.add(t)
    colour = lambda g, runs_, pin: sorted({g["edges"][i].get("color") for es, touch in runs_ if pin in touch for i in es} - {"", None})
    out = []
    for p in sorted(pins, key=_pin_key):
        was = _ends(base, drop_b, p)                 # 2014's engine bay side
        now = _ends(swap, keep_s, p)                 # 2017's engine bay side
        body = _ends(base, keep_b, p)                # 2014's body side (kept)
        exp = _ends(swap, skip_s, p)                 # what the 2017 car had on the body side
        # names on the far side: what the signal is called at its engine bay end
        name = lambda g, ids: sorted({(g["nodes"].get(t) or {}).get("func") for t in ids
                                      if (g["components"].get((g["nodes"].get(t) or {}).get("connector")) or {}).get("type")
                                      not in ("jb", "joint", "junction")} - {None, ""})
        r = {"pin": p, "unit": ((base["components"].get((base["nodes"].get(p) or swap["nodes"].get(p) or {}).get("connector")) or {}).get("name")
                                 or (swap["components"].get((swap["nodes"].get(p) or {}).get("connector")) or {}).get("name"))}
        r["base_engine_side"] = _named(base, was)
        r["swap_engine_side"] = _named(swap, now)
        r["body_side"] = _named(base, body)
        moved = _parts_only(swap, exp) != _parts_only(base, body)
        if moved:
            r["swap_expected_body_side"] = _named(swap, exp)
        cb, cs = colour(base, drop_b, p), colour(swap, keep_s, p)
        if cb != cs:
            r["colours"] = {"base": cb, "swap": cs}
        if not now and (was or body):
            r["issue"] = "the swapped harness has no wire here" + (" but the body side does" if body else "")
        elif now and not body and not was and p not in base["nodes"]:
            r["issue"] = "the swapped harness has a wire here that the body doesn't have a pin for"
        elif now and not body and _is_joint(p, harness):
            r["issue"] = "the swapped harness has a wire here; nothing on the body side"
        elif set(name(base, was)) != set(name(swap, now)) and (was or now):
            r["issue"] = "the signal at the engine bay end differs"
        elif _parts_only(base, was) != _parts_only(swap, now) and was and now:
            r["issue"] = "the engine bay end goes to different parts"
        elif moved and exp:
            r["issue"] = "the swap's own body went somewhere else from here"
        if "issue" in r or "colours" in r:
            out.append(r)
    return out


def _is_joint(pin, harness):
    return boundary_joint(pin.rsplit("-", 1)[0], harness)


# ---------------------------------------------------------------- command line
def _graph_for(path, out_root="out", log=print):
    if path.endswith(".json"):
        with open(path) as f:
            return json.load(f)
    stem = os.path.splitext(os.path.basename(path))[0]
    out = os.path.join(out_root, stem)
    gp = os.path.join(out, "graph.json")
    if not os.path.exists(gp) or os.path.getmtime(gp) < os.path.getmtime(path):
        from .build import build
        log(f"building {path} -> {out}/")
        build(path, out, log=lambda *a: None)
    with open(gp) as f:
        return json.load(f)


def main(base, swap, out="out/merged", harness=",".join(BAY), log=print):
    hs = tuple(h.strip() for h in harness.split(",") if h.strip())
    from .build import load_decisions
    answers = load_decisions(base).get("swap_answers", {}) if base.endswith(".pdf") else {}
    g = merge(_graph_for(base, log=log), _graph_for(swap, log=log), hs, log, answers)
    # as given (relative to the project, like the server's own PDF argument), so the folder can move
    g["merge"]["manuals"] = {"0": base if base.endswith(".pdf") else None,
                             str(OFFSET): swap if swap.endswith(".pdf") else None}
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "graph.json"), "w") as f:
        json.dump(g, f, separators=(",", ":"))
    log(f"wrote {out}/graph.json")
    return g


def answer(graph_path, pin, what, note="", log=print):
    """Record your answer for a boundary pin (in the body manual's decisions file) and merge again."""
    with open(graph_path) as f:
        m = json.load(f).get("merge") or {}
    base, swap = (m.get("manuals") or {}).get("0"), (m.get("manuals") or {}).get(str(OFFSET))
    if not base or not swap:
        log("this car was merged from graph files; merge from the PDFs to keep answers")
        return 1
    if what not in ANSWERS and what != "clear":
        log(f"answer one of: {', '.join(ANSWERS)}, clear")
        return 1
    from .build import decisions_path, load_decisions
    d = load_decisions(base)
    sa = d.setdefault("swap_answers", {})
    if what == "clear":
        sa.pop(pin, None)
    else:
        sa[pin] = {"answer": what, **({"note": note} if note else {})}
    tmp = decisions_path(base) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, indent=1, sort_keys=True)
    os.replace(tmp, decisions_path(base))
    log(f"{pin}: {what}{' (' + note + ')' if note else ''} -> {os.path.basename(decisions_path(base))}")
    main(base, swap, os.path.dirname(graph_path) or ".", ",".join(m.get("harnesses", BAY)), log)
    return 0


def print_boundary(graph_path, everything=False):
    with open(graph_path) as f:
        g = json.load(f)
    m = g.get("merge")
    if not m:
        print(f"{graph_path} isn't a merged car (wired merge)")
        return
    print(f"{m['base']} body + {m['swap']} engine bay (harnesses {', '.join(m['harnesses'])}); pages {m['page_offset']}+ are the swap's")
    rows = [r for r in m["boundary"] if everything or r.get("issue")]
    by = defaultdict(list)
    for r in rows:
        by["answered" if r.get("answer") else r.get("issue", "colours differ")].append(r)
    short = lambda xs: ", ".join(xs[:3]) + (f" +{len(xs) - 3}" if len(xs) > 3 else "") if xs else "nothing"
    for issue, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        print(f"\n{issue} ({len(rs)})")
        for r in rs:
            print(f"  {r['pin']:<10} {r.get('unit') or ''}")
            print(f"      {m['base_publication'] or 'base'} engine side: {short(r['base_engine_side'])}")
            print(f"      {m['swap_publication'] or 'swap'} engine side: {short(r['swap_engine_side'])}")
            print(f"      body side: {short(r['body_side'])}")
            if r.get("swap_expected_body_side") is not None:
                print(f"      the swap's own body had: {short(r['swap_expected_body_side'])}")
            if r.get("answer"):
                a = r["answer"]
                print(f"      your answer: {a['answer']}{' (' + a['note'] + ')' if a.get('note') else ''}"
                      f"{' - was: ' + r['issue'] if r.get('issue') else ''}")
            if r.get("colours"):
                print(f"      colours: {' / '.join(r['colours']['base']) or '-'} -> {' / '.join(r['colours']['swap']) or '-'}")
    print("\nanswer a pin with: wired boundary GRAPH --answer PIN=as-swap|unused|as-drawn|works [--note TEXT]")
    gone = m["parts"]["dropped_from_base"]
    if gone:
        print(f"\nengine bay parts the base car had that the swap doesn't ({len(gone)}): {', '.join(gone[:30])}")
