"""The canvas model (sim/src/canvas.ts), run from Python through the same bundle the viewer loads."""
import json
import os
from collections import defaultdict

import pytest

from wired.sim import canvas_model

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BRZ = os.environ.get("WIRED_GRAPH", os.path.join(ROOT, "out", "BRZ-wiring", "graph.json"))


def pin(cid, p, ctype="part", pages=(1,)):
    return {"id": f"{cid}-{p}", "kind": "pin", "connector": cid, "pin": p, "ctype": ctype, "at": [[g, 0, 0] for g in pages]}


def test_small_graph():
    nodes = {n["id"]: n for n in [pin("B", "1"), pin("L", "1", pages=(2,)), pin("L", "2", pages=(2,)), pin("J1", "1", "joint"),
                                  pin("M", "1", pages=(2,))]}
    nodes.update({"S1": {"id": "S1", "kind": "splice"}, "O1": {"id": "O1", "kind": "offpage"},
                  "O2": {"id": "O2", "kind": "offpage"}, "R1": {"id": "R1", "kind": "ref", "dest": ["Horn"]},
                  "GND:X": {"id": "GND:X", "kind": "ground", "connector": "GND:X", "at": [[2, 0, 0]]}})
    edges = [{"a": "B-1", "b": "O1", "kind": "wire", "color": "W", "page": 1},       # B-1 -> arrow -> page 2
             {"a": "O1", "b": "O2", "kind": "wire", "color": "W", "page": 1},
             {"a": "O2", "b": "S1", "kind": "wire", "color": "W", "page": 2},
             {"a": "S1", "b": "J1-1", "kind": "wire", "color": "W-R", "page": 2},      # through a joint
             {"a": "J1-1", "b": "L-1", "kind": "wire", "color": "W-R", "page": 2},
             {"a": "S1", "b": "M-1", "kind": "wire", "color": "W", "page": 2, "cond": [["Fog", True]]},
             {"a": "S1", "b": "R1", "kind": "wire", "color": "W", "page": 2},          # an arrow to another system
             {"a": "L-2", "b": "GND:X", "kind": "wire", "color": "B", "page": 2}]
    comps = {"B": {"id": "B", "type": "part", "name": "Battery", "pins": ["B-1"], "pages": [1]},
             "L": {"id": "L", "type": "part", "name": "Lamp", "pins": ["L-1", "L-2"], "pages": [2]},
             "M": {"id": "M", "type": "part", "name": "Fog lamp", "pins": ["M-1"], "pages": [2]},
             "J1": {"id": "J1", "type": "joint", "pins": ["J1-1"], "pages": [2]},
             "GND:X": {"id": "GND:X", "type": "ground", "pins": [], "pages": [2]}}
    g = {"nodes": nodes, "edges": edges, "components": comps,
         "pages": {"1": {"system": "Power Source"}, "2": {"system": "Lamp / Fog Light"}}}
    m = canvas_model(g)
    assert [s["name"] for s in m["systems"]] == ["Fog Light", "Lamp", "Power Source"]
    devs = {d["id"]: d for d in m["devices"]}
    assert set(devs) == {"Battery", "Lamp", "Fog lamp", "GND:X"}         # the joint is a pass-through
    assert devs["GND:X"]["pins"][0]["id"] == "GND:X"
    assert devs["Lamp"]["systems"] == ["Fog Light", "Lamp"] and devs["Battery"]["titles"] == ["Power Source"]
    links = {(l["a"], l["b"]): l for l in m["links"]}
    assert set(links) == {("B-1", "L-1"), ("B-1", "M-1"), ("L-1", "M-1"), ("GND:X", "L-2")}
    bl = links[("B-1", "L-1")]
    assert bl["via"] == ["J1-1"] and bl["colours"] == ["W", "W-R"] and bl["pages"] == [1, 2] and "cond" not in bl
    assert links[("B-1", "M-1")]["cond"] == [["Fog", True]]
    assert m["nets"][links[("B-1", "L-1")]["nets"][0]]["offpage"] == ["Horn"]
    # the wire to the "Horn" arrow is in a net but carries nothing pin to pin
    assert 6 not in {i for l in m["links"] for i in l["edges"]}


@pytest.fixture(scope="module")
def brz():
    if not os.path.exists(BRZ):
        pytest.skip("no BRZ build (wired build manuals/BRZ-wiring.pdf)")
    with open(BRZ) as f:
        g = json.load(f)
    return g, canvas_model(g)


def test_brz_every_wire_is_in_a_link(brz):
    g, m = brz
    N, E = g["nodes"], g["edges"]
    in_net = [i for n in m["nets"] for i in n["edges"]]
    assert sorted(in_net) == list(range(len(E)))                         # each edge in exactly one net
    covered = {i for l in m["links"] for i in l["edges"]}
    net_of = {i: k for k, n in enumerate(m["nets"]) for i in n["edges"]}
    # a wire in no link is on a stub: one that only reaches an arrow naming another system, a shield's drain,
    # or a loose end, never a second pin
    loose = defaultdict(set)
    for i, e in enumerate(E):
        if i not in covered:
            loose[net_of[i]].add(i)
    for k, es in loose.items():
        ends = set(m["nets"][k]["ends"])
        deg = defaultdict(int)
        for i in m["nets"][k]["edges"]:
            deg[E[i]["a"]] += 1
            deg[E[i]["b"]] += 1
        adj = defaultdict(list)
        for i in es:
            adj[E[i]["a"]].append(E[i]["b"])
            adj[E[i]["b"]].append(E[i]["a"])
        for i in es:
            if E[i]["kind"] != "wire":
                continue
            seen, q, stops = {E[i]["a"], E[i]["b"]}, [E[i]["a"], E[i]["b"]], set()
            while q:
                v = q.pop()
                for w in adj[v]:
                    if w not in seen:
                        seen.add(w)
                        q.append(w)
            touches = {v for v in seen if v in ends}
            stops = {v for v in seen if N[v]["kind"] in ("ref", "shield") or deg[v] == 1}
            assert len(touches) <= 1 and stops, (E[i], touches)
    assert sum(1 for i, e in enumerate(E) if e["kind"] == "wire" and i not in covered) < 100


def test_brz_links_join_pins_only(brz):
    g, m = brz
    N = g["nodes"]
    for l in m["links"]:
        for end in (l["a"], l["b"]):
            assert N[end]["kind"] in ("pin", "ground"), l
            assert N[end].get("ctype") not in ("jb", "joint", "junction"), l
        assert all(N[v]["kind"] == "pin" for v in l["via"])
    device_pins = {p["id"] for d in m["devices"] for p in d["pins"]}
    assert {e for l in m["links"] for e in (l["a"], l["b"])} <= device_pins
    assert len({(l["a"], l["b"]) for l in m["links"]}) == len(m["links"])


def test_brz_known_connections(brz):
    # the horn circuit, page 302 (see test_brz_pages.test_horn_page_302)
    _, m = brz
    links = {frozenset((l["a"], l["b"])): l for l in m["links"]}

    def link(a, b):
        assert frozenset((a, b)) in links, f"no link {a} <-> {b}"
        return links[frozenset((a, b))]

    assert link("A52-1", "FUSE:HORN NO.2-2")["colours"] == ["W-R"]
    assert {"AD2-26", "3D-31"} <= set(link("RELAY:HORN-2", "D51-12")["via"])
    assert {"A10-9", "A9-11"} <= set(link("A49-1", "GND:A7")["via"])
    feed = link("A76-1", "FUSE:AM2 NO.1-1")                 # the horn relay's supply: fusible link to the J/B
    assert "1D-1" in feed["via"] and feed["colours"] == ["W"]
    assert 302 in link("A49-1", "GND:A7")["pages"]


def test_brz_systems_and_homes(brz):
    g, m = brz
    titles = {s for p in g["pages"].values() for s in (p.get("system") or "").split(" / ") if s}
    assert {s["name"] for s in m["systems"]} == titles
    devs = {d["id"]: d for d in m["devices"]}
    connectors = [c for d in m["devices"] for c in d["connectors"]]
    assert len(connectors) == len(set(connectors))                        # each connector in one device
    assert not set(connectors) & {c for c, x in g["components"].items() if x["type"] in ("joint", "jb", "junction", "meta")}
    assert devs["ECM"]["connectors"] == ["A33", "A34", "A35", "A36"] and len(devs["ECM"]["systems"]) > 3
    assert "Engine Control" in devs["ECM"]["titles"][0].split(" / ")
    meter = devs["Combination Meter Assembly"]["connectors"]                # blocks drawn inside it join it
    assert "DIODE:p84-2" in meter and not any(d.startswith("Diode in Combination Meter") for d in devs)
    horn = next(s for s in m["systems"] if s["name"] == "Horn")
    assert {"HORN relay", "High Pitched Horn Assembly"} <= set(horn["devices"])


def test_block_drawn_on_two_pages_is_one():
    # a diode inside meter M, fed from M-1, drawn on pages 1 and 2 with page-scoped ids; on page 1 a second diode
    # fed from M-2 shares its cathode node (two parts, not copies)
    def blk(cid, p, page):
        return {"id": f"{cid}-{p}", "kind": "pin", "connector": cid, "pin": p, "ctype": "part", "at": [[page, 0, 0]]}
    nodes = {n["id"]: n for n in [
        pin("M", "1", pages=(1, 2)), pin("M", "2", pages=(1,)),
        blk("DIODE:p1-1", "A", 1), blk("DIODE:p1-1", "K", 1), blk("DIODE:p1-2", "A", 1), blk("DIODE:p1-2", "K", 1),
        blk("DIODE:p2-1", "A", 2), blk("DIODE:p2-1", "K", 2),
        blk("Power Circuit in Meter", "*p1T1", 1), blk("Power Circuit in Meter", "*p2T1", 2)]}
    nodes["S1"] = {"id": "S1", "kind": "splice"}
    w = lambda a, b, page: {"a": a, "b": b, "kind": "wire", "color": "", "page": page}
    edges = [w("M-1", "DIODE:p1-1-A", 1), w("M-2", "DIODE:p1-2-A", 1),
             w("DIODE:p1-1-K", "S1", 1), w("DIODE:p1-2-K", "S1", 1), w("S1", "Power Circuit in Meter-*p1T1", 1),
             w("M-1", "DIODE:p2-1-A", 2), w("DIODE:p2-1-K", "Power Circuit in Meter-*p2T1", 2)]
    comps = {"M": {"id": "M", "type": "part", "name": "Meter", "pins": ["M-1", "M-2"], "pages": [1, 2]},
             "DIODE:p1-1": {"id": "DIODE:p1-1", "type": "part", "name": "Diode in Meter", "pins": ["DIODE:p1-1-A", "DIODE:p1-1-K"], "pages": [1]},
             "DIODE:p1-2": {"id": "DIODE:p1-2", "type": "part", "name": "Diode in Meter", "pins": ["DIODE:p1-2-A", "DIODE:p1-2-K"], "pages": [1]},
             "DIODE:p2-1": {"id": "DIODE:p2-1", "type": "part", "name": "Diode in Meter", "pins": ["DIODE:p2-1-A", "DIODE:p2-1-K"], "pages": [2]},
             "Power Circuit in Meter": {"id": "Power Circuit in Meter", "type": "part", "name": "Power Circuit in Meter",
                                        "pins": ["Power Circuit in Meter-*p1T1", "Power Circuit in Meter-*p2T1"], "pages": [1, 2]}}
    m = canvas_model({"nodes": nodes, "edges": edges, "components": comps,
                      "pages": {"1": {"system": "Meter"}, "2": {"system": "Meter / Lighting"}}})
    assert m["aliases"] == {"DIODE:p2-1-A": "DIODE:p1-1-A", "DIODE:p2-1-K": "DIODE:p1-1-K",
                            "Power Circuit in Meter-*p2T1": "Power Circuit in Meter-*p1T1"}
    meter = next(d for d in m["devices"] if d["id"] == "Meter")
    assert meter["connectors"] == ["M", "DIODE:p1-1", "DIODE:p1-2", "Power Circuit in Meter"]
    kept = {x["id"]: x for x in meter["pins"]}
    assert "DIODE:p2-1-A" not in kept and kept["DIODE:p1-1-A"]["systems"] == ["Lighting", "Meter"]
    assert kept["DIODE:p1-1-A"]["block"] == "Diode"
    links = {(l["a"], l["b"]) for l in m["links"]}
    assert ("DIODE:p1-1-A", "M-1") in links and not any("p2-1" in a + b for a, b in links)


def test_brz_meter_copies_merged(brz):
    g, m = brz
    meter = next(d for d in m["devices"] if d["id"] == "Combination Meter Assembly")
    assert len(meter["connectors"]) < 100                    # 141 drawings before
    kept = {x["id"] for d in m["devices"] for x in d["pins"]}
    assert set(m["aliases"].values()) <= kept and not set(m["aliases"]) & kept
    # the meter's two power diodes (from D7-1 and D7-2), drawn on a dozen pages, are two diodes
    fed = {}
    for l in m["links"]:
        for a, b in ((l["a"], l["b"]), (l["b"], l["a"])):
            if a.startswith("DIODE:") and a.endswith("-A") and b in ("D7-1", "D7-2") and a in {x["id"] for x in meter["pins"]}:
                fed.setdefault(b, set()).add(a)
    assert {k: len(v) for k, v in fed.items()} == {"D7-1": 1, "D7-2": 1}
    # never two pins of one block drawn on one page in a merged pin
    by = {}
    for p, k in m["aliases"].items():
        by.setdefault(k, [k]).append(p)
    for pins in by.values():
        drawn = [(g["components"][g["nodes"][p]["connector"]].get("name"), p.split("*p")[1][:3] if "*p" in p else
                  g["components"][g["nodes"][p]["connector"]]["pages"][0]) for p in pins]
        assert len(drawn) == len(set(drawn)), pins
