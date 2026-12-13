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
    blocks = {c for d in m["devices"] for b in d["inside"] for c in b["drawings"]}       # wiring inside a device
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
            stops = {v for v in seen if N[v]["kind"] in ("ref", "shield") or deg[v] == 1 or N[v].get("connector") in blocks}
            assert len(touches) <= 1 and stops, (E[i], touches)
    inside = {i for i, e in enumerate(E) if {N[e["a"]].get("connector"), N[e["b"]].get("connector")} & blocks}
    assert sum(1 for i, e in enumerate(E) if e["kind"] == "wire" and i not in covered and i not in inside) < 100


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
    meter = [c for b in devs["Combination Meter Assembly"]["inside"] for c in b["drawings"]]   # blocks drawn inside it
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
    meter = next(d for d in m["devices"] if d["id"] == "Meter")
    assert [x["id"] for x in meter["pins"]] == ["M-1", "M-2"] and meter["connectors"] == ["M"]     # what you can probe
    inside = {(b["block"], tuple(b["drawings"])): b for b in meter["inside"]}
    assert set(inside) == {("Diode", ("DIODE:p1-1", "DIODE:p2-1")), ("Diode", ("DIODE:p1-2",)),
                           ("Power Circuit", ("Power Circuit in Meter",))}
    d1 = {t["pin"]: t for t in inside[("Diode", ("DIODE:p1-1", "DIODE:p2-1"))]["terminals"]}
    assert d1["A"]["reaches"] == ["M-1"] and "Power Circuit in Meter-*p1T1" in d1["K"]["joins"]
    assert not m["links"]                                     # nothing outside the meter


def test_brz_meter_inside(brz):
    g, m = brz
    devs = {d["id"]: d for d in m["devices"]}
    meter = devs["Combination Meter Assembly"]
    assert meter["connectors"] == ["D7"] and all(x["connector"] == "D7" for x in meter["pins"])
    assert "LED Driver" not in devs and "CPU" not in devs     # page 328 names them without "in Combination Meter"
    # the two power diodes, fed from D7-1 and D7-2 and drawn on 15 pages, are two blocks
    power = [b for b in meter["inside"] if b["block"] == "Diode" and
             any(t["pin"] == "A" and set(t["reaches"]) & {"D7-1", "D7-2"} for t in b["terminals"])]
    assert len(power) == 2 and all(len(b["drawings"]) == 15 for b in power)
    drawn = [c for d in m["devices"] for b in d["inside"] for c in b["drawings"]]
    assert len(drawn) == len(set(drawn))
    # every block wired outside its device also reaches one of the device's own pins
    own = {x["id"]: d["id"] for d in m["devices"] for x in d["pins"]}
    host = {c: d["id"] for d in m["devices"] for b in d["inside"] for c in b["drawings"]}
    for n in m["nets"]:
        touched = {host[g["nodes"][v]["connector"]] for i in n["edges"] for v in (g["edges"][i]["a"], g["edges"][i]["b"])
                   if g["nodes"][v].get("connector") in host}
        for d in touched:
            assert not [e for e in n["ends"] if own.get(e) != d] or any(own.get(e) == d for e in n["ends"]), (d, n["ends"])


def test_brz_pin_labels(brz):
    import json
    from wired.sim import _Engine
    g, m = brz
    roles = {d["id"]: [x.get("role", "") for x in d["pins"]] for d in m["devices"]}
    assert roles["HORN relay"] == ["coil", "coil", "COM", "NO"]
    assert sorted(roles["A DR LOCK/SET relay"]) == ["COM", "NC", "NO", "coil", "coil"]
    assert roles["Battery"] == ["+", "−"]                      # its negative, drawn on four pages, is one lead
    # no label shows the extractor's id for a lead the manual doesn't number (*p78T1)
    e = _Engine.of(g)
    with e._lock:
        shown = json.loads(e.ctx.eval("JSON.stringify(WiredSim.canvasModel(M.G).devices.flatMap(d => "
                                      "d.pins.map(x => WiredSim.pinLabel(x, d.connectors.length > 1))))"))
    assert not [s for s in shown if "*" in s]


def test_brz_focused_views(brz):
    import json
    from wired.sim import _Engine
    g, _ = brz
    e = _Engine.of(g)

    def focus(seed, view):
        with e._lock:
            return json.loads(e.ctx.eval(f"(() => {{ const m = WiredSim.canvasModel(M.G), car = WiredSim.car(M.G);"
                                         f"return JSON.stringify(WiredSim.focusInput(m, car, {json.dumps(seed)}, {json.dumps(view)})); }})()"))

    names = lambda f: {d["name"] for d in f["input"]["devices"]}
    # power: battery -> MAIN fuse -> EFI(CTRL) fuse -> EFI MAIN1 relay -> the ECM's +B2
    p = focus("A33-1", "power")
    assert names(p) == {"Battery", "MAIN fuse", "Fusible Link Block Assembly", "EFI(CTRL) fuse", "EFI MAIN1 relay", "ECM"}
    ecm = next(d for d in p["input"]["devices"] if d["name"] == "ECM")
    assert len(ecm["pins"]) < 10 and ecm["more"] > 90               # only the pins involved
    # bus: CAN's devices and its CANH / CANL pins only
    b = focus("CAN", "bus")
    can = next(x for x in g["buses"] if x["name"] == "CAN")
    assert set(can["devices"]) <= names(b)
    assert {p["id"] for d in b["input"]["devices"] for p in d["pins"]} <= set(can["pins"]) | set(can.get("odd", []))
    # signal: the ECM's IMO line to the certification ECU and the ID code box
    s = focus("A35-25", "signal")
    assert {"ECM", "Certification ECU Assembly", "ID Code Box"} <= names(s) and "Immobiliser" in s["buses"]
    for f in (p, b, s):                                       # every net is drawn between pins that are shown
        shown = {x["id"] for d in f["input"]["devices"] for x in d["pins"]}
        assert all(set(n) <= shown and len(n) > 1 for n in f["input"]["nets"])


def test_brz_system_view(brz):
    import json
    from wired.sim import _Engine
    g, m = brz
    e = _Engine.of(g)
    with e._lock:
        f = json.loads(e.ctx.eval("(() => { const m = WiredSim.canvasModel(M.G), car = WiredSim.car(M.G);"
                                  "return JSON.stringify(WiredSim.focusInput(m, car, 'Horn', 'system')); })()"))
    horn = next(s for s in m["systems"] if s["name"] == "Horn")
    assert {d["id"] for d in f["input"]["devices"]} <= set(horn["devices"])
    assert {"HORN relay", "High Pitched Horn Assembly"} <= {d["id"] for d in f["input"]["devices"]}
    pins = {p["id"]: p for d in m["devices"] for p in d["pins"]}
    shown = [p["id"] for d in f["input"]["devices"] for p in d["pins"]]
    assert all("Horn" in pins[p]["systems"] for p in shown)          # only pins drawn on the horn's pages
    assert f["input"]["nets"] and all(len(n) > 1 and set(n) <= set(shown) for n in f["input"]["nets"])


def test_brz_overview(brz):
    import json
    from wired.sim import _Engine
    g, m = brz
    e = _Engine.of(g)
    with e._lock:
        o = json.loads(e.ctx.eval("JSON.stringify(WiredSim.systemsOverview(WiredSim.canvasModel(M.G), M.G, {}))"))
    in_box = [s for b in o["boxes"] for s in b["systems"]]
    assert sorted(in_box) == sorted(s["name"] for s in m["systems"])            # every system in one box
    engine = next(b for b in o["boxes"] if "Engine Control" in b["systems"])
    assert {"Cruise Control", "Shift Lock"} <= set(engine["systems"])          # drawn on the same pages: one box
    ids = {b["id"] for b in o["boxes"]}
    assert all(l["a"] in ids and l["b"] in ids and l["n"] > 0 for l in o["links"])
    power = next(b["id"] for b in o["boxes"] if b["systems"] == ["Power Source"])
    assert any(power in (l["a"], l["b"]) for l in o["links"])


def test_brz_systems_follow_options(brz):
    # the wiring diagram marks variant pages (Manual / Automatic A/C, w/ / w/o Smart Entry); a system shows when one
    # of its pages fits the car
    import json
    from wired.sim import _Engine
    g, _ = brz
    e = _Engine.of(g)

    def shown(options):
        with e._lock:
            return set(json.loads(e.ctx.eval("JSON.stringify(WiredSim.canvasModel(M.G).systems.filter(s => WiredSim.systemApplies(M.G, s, "
                                             + json.dumps(options) + ")).map(s => s.name))")))
    auto = shown({"Automatic A/C": True, "Smart Entry & Start System": True})
    manual = shown({"Automatic A/C": False, "Smart Entry & Start System": False})
    assert "Air Conditioning (Automatic A/C)" in auto and "Air Conditioning (Manual A/C)" not in auto
    assert "Air Conditioning (Manual A/C)" in manual and "Air Conditioning (Automatic A/C)" not in manual
    assert "Starting (w/ Smart Entry & Start System)" in auto and "Starting (w/o Smart Entry & Start System)" not in auto
    assert "Starting (w/o Smart Entry & Start System)" in manual and "Smart Entry & Start System" not in manual
    assert {"Horn", "Headlight"} <= auto & manual & shown({})


def test_brz_variant_wires_follow_options(brz):
    # the TCM's wires are drawn for A/T only: an M/T car's views and overview leave it out
    import json
    from wired.sim import _Engine
    g, _ = brz
    e = _Engine.of(g)

    def devices(seed, view, options):
        with e._lock:
            return {d["id"] for d in json.loads(e.ctx.eval(
                "JSON.stringify(WiredSim.focusInput(WiredSim.canvasModel(M.G), WiredSim.car(M.G), " + json.dumps(seed) + ", "
                + json.dumps(view) + ", 1, " + json.dumps(options) + ").input.devices)"))}
    tcm = lambda ds: any("Transmission Control" in d for d in ds)
    for seed, view in [("CAN", "bus"), ("Engine Control", "system")]:
        assert tcm(devices(seed, view, {"Automatic transmission (A/T)": True})), seed
        assert not tcm(devices(seed, view, {"Automatic transmission (A/T)": False})), seed


def test_brz_power_view_is_connected(brz):
    # the feed passes the fusible link block's A76-1 between the MAIN fuse and the fuse busbar: the view keeps it,
    # so the battery isn't drawn as an island
    import json
    from wired.sim import _Engine
    g, _ = brz
    e = _Engine.of(g)
    for seed in ["ECM", "A33-2", "RELAY:HORN-1", "Combination Meter Assembly", "Main Body ECU"]:
        with e._lock:
            f = json.loads(e.ctx.eval("JSON.stringify(WiredSim.focusInput(WiredSim.canvasModel(M.G), WiredSim.car(M.G), "
                                      + json.dumps(seed) + ", 'power', 1, M.G.car || {}).input)"))
        owner = {x["id"]: d["id"] for d in f["devices"] for x in d["pins"]}
        group = {d["id"]: d["id"] for d in f["devices"]}

        def find(x):
            while group[x] != x:
                x = group[x]
            return x
        for n in f["nets"]:
            for p in n[1:]:
                group[find(owner[p])] = find(owner[n[0]])
        assert len({find(d) for d in group}) == 1, seed
