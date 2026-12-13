"""Regression tests against hand-checked pages of the 2012 BRZ EWD.

Point WIRED_PDF at the manual (defaults to manuals/BRZ-wiring.pdf); skipped if it isn't there.
"""
import os

import pytest

pymupdf = pytest.importorskip("pymupdf")
from wired.extract import extract_page  # noqa: E402

PDF = os.environ.get("WIRED_PDF", os.path.join(os.path.dirname(__file__), "..", "manuals", "BRZ-wiring.pdf"))
pytestmark = pytest.mark.skipif(not os.path.exists(PDF), reason="BRZ manual not present")


def links(pno):
    doc = pymupdf.open(PDF)
    r = extract_page(doc[pno - 1], pno)
    return {frozenset((w["a"], w["b"])): w for w in r["wires"]}, r


def test_horn_page_302():
    w, r = links(302)
    expect = [
        ("A76-1", "1D-1", "W"), ("AD2-26", "RELAY:HORN-2", "BR-Y"), ("3D-31", "AD2-26", "BR"),
        ("3D-32", "D51-12", "L"), ("A49-2", "FUSE:HORN NO.1-2", "B-G"), ("A52-1", "FUSE:HORN NO.2-2", "W-R"),
        ("A10-9", "A49-1", "B"), ("A9-11", "p302:S0", "B"), ("GND:A7", "p302:S0", "B"),
    ]
    for a, b, col in expect:
        assert frozenset((a, b)) in w, f"missing {a} <-> {b}"
        assert w[frozenset((a, b))]["color"] == col
    # relay output bus feeds both horn fuses
    hubs = [x for x in r["terminals"] if x["kind"] == "splice" and x["extra"].get("implicit")]
    fed = {frozenset(k) for k in w}
    assert any(frozenset((h["id"], "RELAY:HORN-3")) in fed and frozenset((h["id"], "FUSE:HORN NO.1-1")) in fed
               for h in hubs)
    assert not r["warnings"]


def test_parking_light_not_shorted_176():
    w, _ = links(176)
    assert frozenset(("A10-6", "A60-4")) in w
    assert frozenset(("A60-2", "p176:S0")) in w


def test_power_source_names_53():
    _, r = links(53)
    conns = {t["connector"] for t in r["terminals"] if t["kind"] == "pin"}
    for c in ("FUSE:HORN NO.1", "RELAY:HORN", "FUSE:EPS", "RELAY:DIM"):
        assert c in conns


def test_can_junction_144():
    w, _ = links(144)
    assert frozenset(("D43-2", "D7-6")) in w and w[frozenset(("D43-2", "D7-6"))]["color"] == "BR"
    assert w[frozenset(("D43-3", "D5-14"))]["color"] == "P"     # pin letter "B" is not the wire colour
    # the P-L wire's stripe must not short D27-13 straight into the junction bus
    assert not any("D27-13" in k and len(k) == 2 and any(x.startswith("p144:N") for x in k) for k in w)


def test_striped_wire_corner_289():
    _, r = links(289)
    ends = {t["id"] for t in r["terminals"] if t["kind"] == "end"}
    assert "p289:E219,173" not in ends and "p289:E219,301" not in ends


def test_ignition_coils_get_their_own_codes_105_94():
    for pno in (105, 94):
        w, _ = links(pno)
        assert frozenset(("AC1-9", "C38-3")) in w, pno      # coil No.1, not the next coil's C28
        assert w[frozenset(("AC1-9", "C38-3"))]["color"] == "L-Y"
    w, _ = links(105)
    assert frozenset(("AC1-20", "C28-3")) in w and frozenset(("AC1-31", "C39-3")) in w


def test_vertical_relay_names_338():
    _, r = links(338)
    ids = {t["id"] for t in r["terminals"] if t["kind"] == "pin"}
    assert not any(i.startswith("?box") for i in ids)
    assert {"RELAY:FAN NO.1-2", "RELAY:FAN NO.2-3", "RELAY:FAN NO.3-3"} <= ids


def test_internal_lead_labels_ignored_158():
    w, _ = links(158)
    assert w[frozenset(("A13-1", "A22-2"))]["color"] == "L"   # not the filter's internal G-B lead


def test_letter_pin_belongs_to_its_body_173():
    w, _ = links(173)
    assert frozenset(("H1-1", "p173:R220")) in w


def test_variant_tags_starting_117():
    _, r = links(117)
    by = {(x["a"], x["b"]): x for x in r["wires"]}
    hub = next(a for a, b in by if b == "RELAY:INHIBITOR-3")
    assert by[(hub, "RELAY:INHIBITOR-3")]["tags"] == ["A/T"]
    assert by[(hub, "p117:L322")]["tags"] == ["M/T"] and by[(hub, "p117:L322")]["color"] == "Y-P"
    assert by[(hub, "RELAY:ST-2")]["tags"] == []                 # shared lead belongs to both variants


def test_overlapping_strokes_keep_label_66():
    w, _ = links(66)
    assert w[frozenset(("D25-9", "D41-16"))]["color"] == "LG"     # spine + colour both end at pins


def test_stripe_bridges_jog_and_stacked_joint_pin_54():
    w, _ = links(54)
    assert w[frozenset(("AD3-4", "D55-8"))]["color"] == "W-B"     # stripe-only jog, "4" stacked over AD3
    assert frozenset(("AD3-3", "D55-6")) in w


def test_arrow_destinations_106():
    _, r = links(106)
    dests = {tuple(t["extra"]["dest"]) for t in r["terminals"] if t["kind"] == "ref"}
    assert ("HEATER Relay",) in dests and ("FAN NO. 3 Relay",) in dests
    assert ("FAN NO. 1 Relay", "FAN NO. 2 Relay") in dests
    assert not [t for t in r["terminals"] if t["kind"] == "end"]


def test_number_stacked_over_letter_288():
    w, _ = links(288)
    assert frozenset(("D57-3", "p288:R169")) in w and frozenset(("D58-3", "p288:R356")) in w


def test_joint_pin_reach_226():
    w, _ = links(226)
    assert frozenset(("AL2-1", "L2-9")) in w


def test_shields_109():
    w, r = links(109)
    sh = {x["a"]: x["b"] for x in r["wires"] if x["kind"] == "drain"}
    assert "A34-35" in sh.values() and "A34-29" in sh.values()
    shielded = {frozenset((x["a"], x["b"])) for x in r["wires"] if x["shield"]}
    assert frozenset(("A34-27", "AC1-14")) in shielded
    assert not any("L662" in a or "L662" in b for a, b in map(tuple, shielded))   # bus wires aren't shielded


def behaviors(pno):
    doc = pymupdf.open(PDF)
    return extract_page(doc[pno - 1], pno)


def test_relay_internals():
    b = behaviors(302)["behaviors"]["RELAY:HORN"]
    assert b["coil"] == ["1", "2"] and b["switches"] == [{"common": "3", "no": ["5"], "nc": []}]
    b = behaviors(338)["behaviors"]["RELAY:FAN NO.2"]                      # changeover
    assert b["switches"] == [{"common": "3", "no": ["5"], "nc": ["4"]}]
    b = behaviors(53)["behaviors"]["RELAY:ST CUT"]                         # normally closed
    # (a page's raw reading may carry an internal pin for the unwired NO contact; the build drops it)
    sw = [{k: [x for x in v if not x.startswith("*c")] if isinstance(v, list) else v for k, v in s.items()}
          for s in b["switches"]]
    assert sw == [{"common": "3", "no": [], "nc": ["4"]}]


def test_ignition_switch_selector_54():
    r = behaviors(54)
    b = r["behaviors"]["D55"]
    assert b["kind"] == "selector" and b["ganged"]
    # AM1's wiper also reaches ST1, drawn as an internal contact tied to pin 1 (ST1)
    assert {(s["common"], tuple(s["reach"])) for s in b["switches"]} == {("2", ("3", "4", "*c1")), ("7", ("6", "8"))}
    funcs = {t["id"]: t["extra"].get("func") for t in r["terminals"] if t["kind"] == "pin"}
    assert funcs["D55-2"] == "AM1" and funcs["D55-6"] == "IG2" and funcs["D55-8"] == "ST2"
    assert "AM1-2" not in funcs                    # terminal name inside a body is not a harness joint


def test_connector_list_faces():
    from wired.connectors import parse_connector_list
    cl = parse_connector_list(pymupdf.open(PDF))
    assert len(cl) > 250
    assert set(cl["A5"]["pins"]) == {str(i) for i in range(1, 39)}     # far-right cavities 13/38 kept
    assert set(cl["A7"]["pins"]) == {"1", "2", "3", "4"} and cl["A7"]["color"] == "Gray"
    assert set(cl["D55"]["pins"]) == {str(i) for i in range(1, 9)}
    assert set(cl["A35"]["pins"]) == {str(i) for i in range(1, 36)}


def test_power_chart_and_fuse_table():
    from wired.powerchart import parse_power_chart, parse_fuse_table
    doc = pymupdf.open(PDF)
    feeds = {(f["parent"], f["child"]) for f in parse_power_chart(doc)}
    assert ("Battery", "80A MAIN") in feeds and ("80A MAIN", "HORN Relay (Point Side)") in feeds
    assert ("HORN Relay (Point Side)", "7.5A HORN NO.1") in feeds
    assert ("IG2 Relay (Point Side)", "7.5A IG2") in feeds
    ft = parse_fuse_table(doc)
    assert ft["HORN NO.1"]["rating"] == "7.5A" and 302 in ft["HORN NO.1"]["pages"]
    assert ft["HORN NO.1"]["box"].startswith("Engine Room R/B")


def test_switch_tables():
    b = behaviors(150)["behaviors"]["D50"]["tables"]
    dimmer = {p["name"]: p["closed"] for p in b[0]["positions"]}
    assert dimmer["High"] == [["12", "11"]] and len(dimmer["Flash"]) == 3
    light = {p["name"]: p["groups"] for p in b[1]["positions"]}
    assert light["Off"] == [] and light["Head"] == [["T", "H", "EL"]]
    eng = behaviors(55)["behaviors"]["D25"]["tables"][0]
    assert {p["name"]: p["closed"] for p in eng["positions"]} == {"Free": [], "Full": [["5", "6"]], "Traveling": [["1", "6"]]}


def test_unnumbered_relay_leads_57():
    r = behaviors(57)
    b = r["behaviors"]["RELAY:IG1 NO.1"]
    assert b["kind"] == "relay" and len(b["coil"]) == 2 and b["switches"][0]["no"]


def test_buses_and_sources(tmp_path):
    from wired.build import build
    g = build(PDF, str(tmp_path), log=lambda *a: None)
    buses = {b["name"]: set(b["devices"]) for b in g["buses"]}
    assert len(buses["CAN"]) == 11 and {"ECM", "Main Body ECU", "DLC3", "Steering Sensor"} <= buses["CAN"]
    assert "Rear Speed Sensor RH" not in buses["CAN"]        # RR+ reached only through disputed joint pin AD1-19
    lin = [d for n, d in buses.items() if n.startswith("LIN")]
    assert {"Certification ECU Assembly", "ID Code Box", "IGN1 Steering Lock Actuator Assembly"} in lin
    assert {"Main Body ECU", "Power Window Regulator Master Switch Assembly"} in lin
    assert {"ECM", "ID Code Box", "Main Body ECU", "Certification ECU Assembly"} <= buses["Immobiliser"]
    assert g["sources"] == ["Battery-*T1"]           # the battery feeds everything through the fusible links
    ps = g["components"]["_power_states"]["relays"]
    assert set(ps["ACC"]) == {"RELAY:ACC1", "RELAY:ACC2"} and "RELAY:IG2" in ps["IG2"]


def test_power_states_from_ecu_outputs(tmp_path):
    from wired.build import build
    g = build(PDF, str(tmp_path), log=lambda *a: None)
    ps = g["components"]["_power_states"]
    assert ps["outputs"] == {"ACC": ["D41-4"], "IG1": ["D41-6"], "IG2": ["D48-9"], "ST": ["A35-26"],
                             "MAIN": ["A35-13"], "ETCS": ["A35-17"], "INJ": ["A35-5"]}
    st = {s["name"]: s for s in ps["states"]}
    assert set(st["ON"]["drive"]) - set(st["ON"]["ecu"]) == {"D41-4", "D41-6", "D48-9"}
    assert "A35-26" in st["START"]["drive"] and "A35-26" not in st["RUN"]["drive"]     # STA only while cranking
    assert "D41-4" not in st["START"]["drive"]                                             # ACC cut while cranking
    # IG1 NO.4 is not ECU-driven: its coil hangs off the 10A HEATER fuse behind IG1 NO.3
    assert "RELAY:IG1 NO.4" not in sum(ps["relays"].values(), [])


def test_regressions_dec12(tmp_path):
    from wired.build import build
    g = build(PDF, str(tmp_path), log=lambda *a: None)
    C, N = g["components"], g["nodes"]
    # two HEATER fuses (50A bus / 10A behind IG1 NO.3) kept apart
    assert C["FUSE:HEATER 50A"]["rating"] == "50A" and C["FUSE:HEATER 10A"]["rating"] == "10A"
    assert "FUSE:HEATER 10A-1" not in g["sources"]
    # a body labelled for two connectors (H27(A) / H28(B)): its B pins are H28, not junction A10(B)
    assert N["H28-1"]["func"] == "IG" and not any(a[0] == 273 for a in N["A10-12"]["at"])
    # J/B busbars continue across pages: IG1 NO.3 supply lead, junction A37 bus p109 -> p110
    assert any("RELAY:IG1 NO.3-*p58L1" in (e["a"], e["b"]) and "p58:L594" in (e["a"], e["b"]) for e in g["edges"])
    adj = {}
    for e in g["edges"]:
        adj.setdefault(e["a"], []).append(e["b"]); adj.setdefault(e["b"], []).append(e["a"])
    seen, q = {"DELIVERY-2"}, ["DELIVERY-2"]
    while q:
        for x in adj.get(q.pop(), []):
            if x not in seen:
                seen.add(x); q.append(x)
    assert {"A33-4", "A54-1"} <= seen
    # code-less boxes are named, not PART:-prefixed; Main Body ECU's J/B-side pin groups with D5/D6
    assert not [k for k in C if k.startswith("PART:")]
    assert "D5" in C["Main Body ECU (J/B)"]["device"]
    # bulbs / injectors are not relays
    assert "behavior" not in C["J1"]


def test_locations(tmp_path):
    from wired.build import build
    g = build(PDF, str(tmp_path), log=lambda *a: None)
    C = g["components"]
    w = C["A54"]["where"][0]                                 # park/neutral switch: engine compartment picture
    assert w["page"] == 39 and w["area"] == "Engine Compartment" and abs(w["x"] - 290) < 6 and abs(w["y"] - 214) < 6
    st = C["FUSE:ST"]["where"][0]
    assert st["page"] == 24 and st["box"] == "Engine Room R/B" and st["what"] == "fuse slot"
    assert C["FUSE:ECU IG1"]["where"][0]["page"] == 29                 # IP J/B fuse, rotated label
    assert C["RELAY:ACC1"]["where"][0]["box"] == "Instrument Panel J/B Assembly"   # built into the J/B
    assert C["GND:A1"]["where"][0]["page"] == 46 and C["AC1"]["where"][0]["what"] == "harness joint"
    assert all(c.get("where") for c in C.values() if c["type"] in ("relay", "joint", "junction"))


def test_dot_on_crossing_joins(tmp_path):
    # p52: ETCS's lead from J/B 1D runs straight across the busbar with a junction dot: one net with F/PMP
    from wired.build import build
    g = build(PDF, str(tmp_path), log=lambda *a: None)
    adj = {}
    for e in g["edges"]:
        adj.setdefault(e["a"], []).append(e["b"]); adj.setdefault(e["b"], []).append(e["a"])
    seen, q = {"FUSE:ETCS-1"}, ["FUSE:ETCS-1"]
    while q:
        cur = q.pop()
        n = g["nodes"].get(cur, {})
        if cur != "FUSE:ETCS-1" and n.get("kind") == "pin" and n.get("ctype") not in ("jb", "joint", "junction"):
            continue
        for x in adj.get(cur, []):
            if x not in seen:
                seen.add(x); q.append(x)
    assert {"FUSE:F/PMP-1", "FUSE:EFI(+B)-1", "A76-1"} <= seen


def test_resistors(tmp_path):
    # p109: each knock sensor has a resistor across its leads. (The cruise control switch's resistor ladder
    # only meets the switch's own contacts, which aren't modelled yet, so it is dropped rather than half-wired.)
    from wired.build import build
    g = build(PDF, str(tmp_path), log=lambda *a: None)
    C = g["components"]
    knock = [k for k in C if k.startswith("RES:p109") and "Knock Control Sensor" in C[k]["name"]]
    assert len(knock) == 2 and all(C[k]["behavior"]["kind"] == "resistor" for k in knock)
    assert len([k for k in C if k.startswith("RES:")]) >= 70
    deg = {}
    for e in g["edges"]:
        deg[e["a"]] = deg.get(e["a"], 0) + 1; deg[e["b"]] = deg.get(e["b"], 0) + 1
    assert all(deg.get(p) for k in C if k.startswith("RES:") for p in C[k]["pins"])   # none left half-wired


def test_glossary_symbols():
    # the manual's own symbol legend (pp. 18-19) as a labelled fixture: each recogniser finds its symbols there
    import sys, os
    sys.path.insert(0, os.path.dirname(__file__))
    from glossary_fixture import label_at
    from wired import symbols as S
    from wired.extract import read_geometry
    doc = pymupdf.open(PDF)
    hits = {}
    for pn in (18, 19):
        pg = doc[pn - 1]
        segs, bodies, gray, octs, dots = read_geometry(pg)
        c = lambda r: ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)
        hits[pn] = {
            "diode": {label_at(pn, d["c"]) for d in S._find_diodes(pg)},
            "resistor": {label_at(pn, r["c"]) for r in S.find_resistors(pg)},
            "oval": {label_at(pn, c(o)) for o in S._find_ovals(pg)},
            "octagon": {label_at(pn, c(o)) for o in octs},
            "dot": {label_at(pn, p) for p in dots},
        }
    assert hits[18]["diode"] == {"diode", "zener diode", "photodiode", "led"} and not hits[19]["diode"]
    assert hits[19]["resistor"] == {"resistor", "resistor tapped", "resistor variable", "thermistor"}
    assert not hits[18]["resistor"]
    assert not hits[18]["oval"] and not hits[19]["oval"]                  # bulbs / contact circles aren't ovals
    assert hits[19]["octagon"] == {"wires spliced"} and not hits[18]["octagon"]
    assert "wires spliced" in hits[19]["dot"]
    assert not {"fuse", "fusible link (medium)"} & hits[18]["dot"]     # fuse contact rings aren't junction dots


def test_symbol_variants():
    import sys, os
    sys.path.insert(0, os.path.dirname(__file__))
    from glossary_fixture import label_at
    from wired import symbols as S
    doc = pymupdf.open(PDF)
    d18, d19 = doc[17], doc[18]
    assert {label_at(18, x["c"]): S.classify_diode(d18, x) for x in S._find_diodes(d18)} == {
        "diode": "diode", "zener diode": "zener", "photodiode": "photodiode", "led": "led"}
    assert {label_at(19, x["c"]): S.classify_resistor(d19, x) for x in S.find_resistors(d19)} == {
        "resistor": "resistor", "resistor tapped": "tapped", "resistor variable": "variable", "thermistor": "thermistor"}
    # meter indicators on the circuit pages are LEDs (arrowheads drawn as small outlined triangles there)
    led = [x for x in S._find_diodes(doc[326]) if S.classify_diode(doc[326], x) == "led"]
    assert len(led) >= 5


def test_case_grounded_switches(tmp_path):
    # a ground symbol hung straight off a switch body grounds it: pin E -> GND:BODY, and the blade is read
    from wired.build import build
    g = build(PDF, str(tmp_path), log=lambda *a: None)
    C = g["components"]
    assert C["C22"]["behavior"]["switches"] == [{"common": "E", "no": [], "nc": ["1"]}]    # oil pressure: closed at rest
    assert C["D31"]["behavior"]["switches"] == [{"common": "E", "no": [], "nc": ["1"]}]    # parking brake
    assert C["G18"]["behavior"]["switches"] == [{"common": "E", "no": ["1"], "nc": []}]    # door courtesy
    assert any({e["a"], e["b"]} == {"G18-E", "GND:BODY"} for e in g["edges"])


def test_internal_switch_contacts(tmp_path):
    # p109 cruise control main switch: four push buttons on the switch's own internal wiring (contacts get
    # internal pins *c1..*c8); its resistor ladder now connects; airbag squib leads are no longer shorted
    from wired.build import build
    g = build(PDF, str(tmp_path), log=lambda *a: None)
    C = g["components"]
    assert C["z5"]["behavior"]["switches"] == [{"common": f"*c{2 * k}", "no": [f"*c{2 * k - 1}"], "nc": []} for k in (1, 2, 3, 4)]
    assert not C["z5"]["behavior"]["ganged"]
    assert len([k for k in C if k.startswith("RES:p109") and "Cruise Control" in C[k]["name"]]) == 3
    adj = {}
    for e in g["edges"]:
        adj.setdefault(e["a"], set()).add(e["b"]); adj.setdefault(e["b"], set()).add(e["a"])
    assert not ({"D30-2", "G11-2", "H30-2"} & (adj.get("D30-1", set()) | adj.get("G11-1", set()) | adj.get("H30-1", set())))


def test_page_edges():
    # the red A/T starter lead and the Y-P M/T one leave p86 side by side: each stub keeps its own colour
    w, r = links(86)
    col = {(x["a"], x["b"]): x["color"] for x in w.values()}
    stub = {b if b.startswith("p86:R") else a: c for (a, b), c in col.items() if "p86:R5" in a + b}
    assert stub["p86:R568"] == "R" and stub["p86:R543"] == "Y-P"
    assert any(c == "R" and "RELAY:ST-2" in (a, b) for (a, b), c in col.items())
    # a branch joining the side of a pin-to-pin stroke: each label goes to the end nearest it along the wire
    w, r = links(110)
    col = {frozenset((x["a"], x["b"])): x["color"] for x in w.values()}
    hub = next(iter(k for k in col if "A54-2" in k)) - {"A54-2"}
    (hub,) = hub
    assert col[frozenset((hub, "A54-2"))] == "G-B" and col[frozenset((hub, "p110:R203"))] == "W-R"
    # dashed shield drains crossing a page continue to the next one
    w, r = links(111)
    assert frozenset(("p111:L93", "p111:R93")) in w and frozenset(("p111:L110", "p111:R110")) in w
    # a B-W wire turning its corner with only its black edges still reaches its ground
    w, r = links(94)
    hub = next(a if b == "p94:R687" else b for a, b in ((x["a"], x["b"]) for x in w.values()) if "p94:R687" in (a, b))
    assert frozenset((hub, "GND:C1")) in w and frozenset((hub, "p94:R713")) in w
    # the meter's CPU / LED driver blocks cut by the page break are outlines, not wires
    w, r = links(246)
    assert not any(t["id"] in ("p246:R407", "p246:R432") for t in r["terminals"])
    w, r = links(328)
    assert not any(t["id"] in ("p328:L373", "p328:R373") for t in r["terminals"])


def test_body_cut_continuations():
    # the meter's internal supply rail reaches the wavy line where the meter body is cut: it continues
    w, r = links(328)
    ids = {t["id"] for t in r["terminals"]}
    assert {"p328:L280", "p328:R280", "p328:L296", "p328:R296"} <= ids
    # leads ending at a "{" brace outside any body are not body cuts
    w, r = links(56)
    assert not ({"p56:L152", "p56:L305", "p56:L373"} & {t["id"] for t in r["terminals"]})


def test_arrow_labels():
    # a bracket label printed over several lines is read whole, in reading order
    w, r = links(364)
    assert {tuple(t["extra"]["dest"]) for t in r["terminals"] if t["kind"] == "ref"} == {("Junction", "Connector")}
    w, r = links(329)
    dest = [t["extra"]["dest"] for t in r["terminals"] if t["kind"] == "ref" and t["xy"][1] > 570]
    assert ["Front Seat Inner", "Belt Assembly LH", "Front Seat Inner", "Belt Assembly RH"] in dest


def test_arrow_references(tmp_path):
    import json
    from wired.build import build
    build(PDF, str(tmp_path), log=lambda *a: None)
    g = json.load(open(tmp_path / "graph.json"))
    # DLC3's CANH/CANL arrows share a bracket to "Junction Connector": the one with both colours, D43
    links_ = {n["id"]: n.get("link") for n in g["nodes"].values() if n["kind"] == "ref"}
    assert links_["p141:REF244,225"].startswith("D43-") and links_["p141:REF278,225"].startswith("D43-")


def test_internal_blocks():
    # leads from a device's pins to named blocks drawn inside it (steering column: torque sensor, resolver)
    w, r = links(240)
    ts = "PART:Torque Sensor in Steering Column Assembly"
    for pin in ("z2-8", "z2-9", "z2-10", "z2-11"):
        assert any(pin in k and any(x.startswith(ts + "-") for x in k) for k in w), pin
    # three same-named blocks on one page keep separate leads (meter I/F on p329)
    w, r = links(329)
    ifs = {t["id"] for t in r["terminals"] if t["connector"] == "PART:I/F in Combination Meter Assembly"}
    def owner(pin):
        return {x for k in w for x in k if pin in k and x in ifs}
    assert owner("D7-37") and owner("D7-38") and not owner("D7-37") & owner("D7-38")


def test_element_labels():
    # an LED inside the meter takes its printed label; its series resistor (wired only to it) shares it
    w, r = links(131)
    names = {t["connector"]: t["extra"]["name"] for t in r["terminals"] if t["connector"].startswith(("DIODE:", "RES:"))}
    assert "SPORT LED in Combination Meter Assembly" in names.values()
    assert "SPORT resistor in Combination Meter Assembly" in names.values()
    # elements with no label of their own, or on a shared node, keep the generic name
    assert "Diode in Combination Meter Assembly" in names.values()


def test_stacked_variant_pins_and_double_drains():
    # "1 (A) (*5)" over "12 (B) (*4)": the wire lands on both variants' pins
    w, r = links(186)
    assert frozenset(("H27-1", "p186:S0")) in w and frozenset(("H28-12", "p186:S0")) in w
    assert frozenset(("H28-5", "HD1-34")) in w and frozenset(("H27-3", "HD1-34")) in w
    # a shield drained at both ends (p123: to AL1-22 and to the module's own pin A19-19)
    w, r = links(123)
    drains = {(x["a"], x["b"]) for x in w.values() if x["kind"] == "drain"}
    sh = {a for a, b in drains if b == "A19-19"}
    assert sh and any((s, "AL1-22") in drains for s in sh)


def test_motor_inside_device_and_battery_ground():
    # the steering column's motor: its U/V/W leads from z1 end on it
    w, r = links(240)
    m = "PART:Power Steering Motor in Steering Column Assembly"
    for pin in ("z1-1", "z1-2", "z1-3"):
        assert any(pin in k and any(x.startswith(m + "-") for x in k) for k in w), pin
    # the battery's - terminal goes to body ground
    w, r = links(52)
    assert frozenset(("GND:BODY", "PART:Battery-*B1")) in w


def test_brace_ends():
    # J/B relay contacts whose leads end in "{" braces mid-page continue elsewhere: recorded as such
    w, r = links(71)
    braces = {t["id"] for t in r["terminals"] if t["kind"] == "brace"}
    assert any("RELAY:ACC2-*p71R1" in k and k & braces for k in w)


def test_colour_conflicts_and_decisions(tmp_path):
    import json, shutil
    from wired.build import build, apply_decisions
    # A54-1's wire is B-O: two black edges around an orange stripe, on a junction connector hub
    w, r = links(110)
    assert any(x["color"] == "B-O" for x in w.values() if "A54-1" in (x["a"], x["b"]) and x["kind"] == "wire")
    # the IGS relay feed is W-B on p53 (*2) and W-R on p63: asked about, and an answer recolours the whole wire
    g = build(PDF, str(tmp_path), 53, 63, log=lambda *a: None, decisions=False)
    assert any(q["pin"] == "RELAY:IGS-5" for q in g["conflicts"])
    pdf = tmp_path / "m.pdf"
    (tmp_path / "m.decisions.json").write_text(json.dumps(
        {"colour": {"RELAY:IGS-5": {"choice": "W-R", "colours": ["W-B", "W-R"]}}}))
    apply_decisions(g, str(pdf), log=lambda *a: None)
    assert not any(q["pin"] in ("RELAY:IGS-5", "FUSE:AM2 NO.1-2") for q in g["conflicts"])
    assert not any(e["color"] == "W-B" for e in g["edges"] if "RELAY:IGS-5" in (e["a"], e["b"]))


def test_switch_tables_turned_headerless_body():
    def positions(p, conn):
        w, r = links(p)
        return {pos["name"]: sorted(map(sorted, pos["closed"])) for t in r["behaviors"][conn]["tables"]
                for pos in t["positions"]}
    # wiper switch: a table drawn turned (positions across, terminals down)
    wip = positions(288, "D58")       # +S 1, +B 2, +1 3, +2 4
    assert wip["Low"] == [["2", "3"]] and wip["High"] == [["2", "4"]] and wip["Off"] == [["1", "3"]]
    assert positions(288, "D57")["On"] == [["2", "3"]]                 # washer: EW-WF
    # seat heater: no names over the columns (each column's lead followed to its pin); a line through the
    # lamp's columns doesn't join the terminals either side (no IG-to-ground short)
    for conn in ("D32", "D33"):
        sh = positions(300, conn)     # IG 2, SW 1, E 3, RV 4
        assert sh["High"] == [["1", "2"], ["3", "4"]] and sh["Low"] == [["2", "4"]] and sh["Off"] == []
    # Park/Neutral switch: the body is the table; closed in P and N, open otherwise
    pn = positions(63, "L2")
    assert pn["P"] == pn["N"] == [["4", "5"]] and pn["other"] == []


def test_map_light_lamp_and_slide_switch():
    # the map light's bulb is not a relay coil; its slide switch pivots on the bulb's lead (a lamp part) and
    # reaches DOOR (3, at rest) and ON (GND, 1)
    w, r = links(185)
    b = r["behaviors"]["K3"]
    assert b["kind"] == "selector" and not b["coil"]
    sw = b["switches"][0]
    assert set(sw["reach"]) >= {"3", "1"} and sw["at_rest"] == ["3"]
    assert any("LAMP:p185-1-1" in k and "K3-2" in k for k in w)
    assert any("LAMP:p185-1-2" in k and "K3-" + sw["common"] in k for k in w)


def test_service_manual_terminals(tmp_path):
    import json
    from wired.build import apply_service_manual
    from wired.servicemanual import CELL
    # terminal cells as the manuals print them
    assert CELL.match("A33-1 (+B2) - A36-4 (E01)*1").groups()[:6] == ("A33", "1", "+B2", "A36", "4", "E01")
    assert CELL.match("A73-4 (GND) ←→chassis ground").group(7) == "chassis ground"
    assert CELL.match("3B-13 - chassis ground").group(1) == "3B"
    # attached to pins: description and test values; an unnamed pin takes the manual's symbol
    g = {"nodes": {"A33-27": {"kind": "pin", "func": "IGSW"}, "A33-9": {"kind": "pin"}}}
    (tmp_path / "m.service.json").write_text(json.dumps({"sources": ["sm"], "terms": {"ACC": {"words": "Accessory"}},
        "terminals": {"A33-27": {"symbol": "IGSW", "desc": "IG2 relay", "checks": [{"cond": "IG ON", "value": "10 to 13 V"}]},
                      "A33-9": {"symbol": "THW", "desc": "Engine coolant temperature sensor", "checks": []}}}))
    apply_service_manual(g, str(tmp_path / "m.pdf"), log=lambda *a: None)
    assert g["nodes"]["A33-27"]["sm"]["desc"] == "IG2 relay"
    assert g["nodes"]["A33-9"]["func"] == "THW" and g["terms"]["ACC"]["words"] == "Accessory"


def test_mirrored_relay_leads_stay_apart():
    # FR FOG relay is drawn without pin numbers, switch on the left on p195 and coil on the left on p367: its
    # "top-left lead" is a different pin on each page, so unnumbered relay leads are named per page (this
    # merge fed the grounded tail lamp feed onto the battery bus behind the VSC module)
    for p in (195, 367):
        w, r = links(p)
        ids = {t["id"] for t in r["terminals"] if t["connector"] == "RELAY:FR FOG"}
        assert ids and all(f"-*p{p}" in i for i in ids if "-*" in i)


def test_simulation_and_service_manual_checks(tmp_path):
    from wired.build import build
    from wired.sim import Sim
    from wired.validate import value_class, state_of, expectations
    g = build(PDF, str(tmp_path), log=lambda *a: None, decisions=False)
    car = {"Automatic transmission (A/T)": False, "Smart Entry & Start System": True}
    # push start: the certification ECU's ACC / IG1 outputs pull in their relays (ACC1 + ACC2 share a line)
    acc = Sim(g, state="ACC", options=car).run()
    on = Sim(g, state="ON", options=car).run()
    assert acc.rel.get("RELAY:ACC1") and acc.rel.get("RELAY:ACC2") and not acc.rel.get("RELAY:IG2")
    assert all(on.rel.get(r) for r in ("RELAY:IG1 NO.1", "RELAY:IG2", "RELAY:EFI MAIN1", "RELAY:ETCS"))
    # the ECM's grounds reach ground point C1 through AC1; a coil passes a feed to the ECU side
    assert "A36-4" in on.gnd and "A36-3" in on.gnd
    # VSC and steering sensor powered in ON (the mirrored FR FOG relay / LED resistor regressions)
    assert {"A5-1", "A5-28", "D56-4"} <= on.live
    # reading the manual's test rows
    assert value_class("11 to 14V") == "high" and value_class("1 V or less") == "low"
    assert value_class("1 Ωor less") == "ground" and value_class("Pulse generation") is None
    assert value_class("10 to 13V 1 V or less") is None
    assert state_of("Engine switch on (ACC)") == "ACC" and state_of("IG ON") == "ON"
    assert state_of("With IG ON, the accelerator pedal is fully open.") is None
    assert expectations("IG OFF →ON", "1 V or less →10 to 14 V") == [("OFF", "low", {}), ("ON", "high", {})]
    assert expectations("Map light ASSY OFF →ON", "Less than 1 V →11 to 14 V") == \
        [("ON", "low", {"map_light": "off"}), ("ON", "high", {"map_light": "on"})]
    assert expectations("IG ON, brake pedal depressed", "11 to 14 V") == [("ON", "high", {"brake": "pressed"})]
    assert expectations("With passenger’s door closed →opened", "11 to 14V →Less than 1V") == \
        [("ON", "high", {"door_rh": "closed"}), ("ON", "low", {"door_rh": "open"})]
    assert expectations("IG ON, Engine pressure warning light ON →OFF", "1 V or less →10 to 14 V")[0][0] is None


def test_ecu_rules_from_the_service_manual(tmp_path):
    from wired.build import build
    from wired.sim import Sim
    from wired.validate import validate
    g = build(PDF, str(tmp_path), log=lambda *a: None, decisions=False)
    rules = g.get("ecu_rules") or {}
    if not rules:
        pytest.skip("no service manual data next to the wiring diagram")
    car = {"Automatic transmission (A/T)": False, "Smart Entry & Start System": True}
    # grounded inside the ECM (not drawn): EC, shield drains
    assert rules["A33-4"].get("gnd") and rules["A34-30"].get("gnd")
    # supplies are inputs, never driven from the manual
    assert "A33-1" not in rules and "A34-6" not in rules
    on, start, run = (Sim(g, state=s, options=car).run() for s in ("ON", "START", "RUN"))
    # the ECM sinks IREL / STAR at IG ON (0-1 V with the coil pulling up), lets go while running / cranking
    assert on.rel.get("RELAY:INJ") and not run.rel.get("RELAY:INJ")
    assert on.rel.get("RELAY:ST CUT") and not start.rel.get("RELAY:ST CUT")
    # cranking with the clutch pressed pulls in the ST relay; push-start relays still follow the power state
    assert start.rel.get("RELAY:ST") and on.rel.get("RELAY:ACC1") and on.rel.get("RELAY:IG2")
    # the body ECU feeds its headlamp / dimmer relay coils; they stay off until it pulls the other end down
    assert "A73-2" in on.live and not on.rel.get("RELAY:H-LP")
    # the certification ECU's starter request: its own row needs a pedal, so it follows what the ECM reads
    assert rules["D48-7"].get("from") == "A33-17" and rules["D48-7"]["drive"]["START"] == "high"
    assert "A33-17" in start.live
    rows = validate(g, options=car, log=lambda *a: None)
    assert sum(not r["ok"] for r in rows) <= 6 and sum(r["ok"] for r in rows) >= 140


def test_redrawn_elements_listed_once(tmp_path):
    from wired.build import build
    g = build(PDF, str(tmp_path), log=lambda *a: None, decisions=False)
    C = g["components"]
    # the meter's turn resistors and LEDs are drawn on p167 and again on p326: one part each, both pages
    assert "RES:p326-2" not in C and set(C["RES:p167-2"]["pages"]) >= {167, 326}
    assert "DIODE:p326-2" not in C and set(C["DIODE:p167-2"]["pages"]) >= {167, 326}
    ends = {e["b"] if e["a"] == "D7-21" else e["a"] for e in g["edges"] if "D7-21" in (e["a"], e["b"])}
    assert "RES:p167-2-1" in ends and not any(x.startswith("RES:p326") for x in ends)
    # alike parts side by side on one page stay two parts (in parallel)
    assert "DIODE:p296-1" in C and "DIODE:p296-2" in C


def test_driver_inputs(tmp_path):
    from wired.build import build
    from wired.sim import Sim
    g = build(PDF, str(tmp_path), log=lambda *a: None, decisions=False)
    car = {"Automatic transmission (A/T)": False, "Smart Entry & Start System": True}
    ids = {i["id"] for i in g["inputs"]}
    assert {"brake", "clutch", "gear", "door_lh", "door_rh", "lights", "map_light"} <= ids
    # the stop light switch: two side-by-side blades, 1-2 open and 4-3 closed as drawn (ganged)
    sw = g["components"]["A22"]["behavior"]["switches"]
    assert {"common": "1", "no": ["2"], "nc": []} in sw and {"common": "4", "no": [], "nc": ["3"]} in sw
    # the noise filter's chokes carry the stop lamp feed: STOP fuse -> A13 4-1 -> switch 2-1 -> A13 2-3
    assert sorted(map(sorted, g["components"]["A13"]["passes"])) == [["A13-1", "A13-4"], ["A13-2", "A13-3"]]
    off = Sim(g, state="OFF", options=car).run()
    brake = Sim(g, state="OFF", options=car, inputs={"brake": "pressed"}).run()
    assert "H10-1" not in off.live and "H10-1" in brake.live          # centre stop lamp
    # ECM STP is fed through the closed 4-3 contact with the pedal up and loses it pressed
    on = Sim(g, state="ON", options=car).run()
    assert "A33-7" in on.live and "A33-7" not in Sim(g, state="ON", options=car, inputs={"brake": "pressed"}).run().live
    # reverse lights the back-up lamp; a door opening grounds its courtesy line
    rev = Sim(g, state="ON", options=car, inputs={"gear": "reverse"}).run()
    assert any(p in rev.live for p in g["components"]["H2"]["pins"])
    door = Sim(g, state="OFF", options=car, inputs={"door_lh": "open"}).run()
    assert "H21-1" in door.gnd
    # cranking presses the clutch (push start M/T); oil pressure opens its switch once running
    assert Sim(g, state="START", options=car).run().rel.get("RELAY:ST")
    assert "C22-1" not in Sim(g, state="RUN", options=car).run().gnd


def test_body_ecu_rules(tmp_path):
    from wired.build import build
    from wired.sim import Sim
    g = build(PDF, str(tmp_path), log=lambda *a: None, decisions=False)
    car = {"Automatic transmission (A/T)": False, "Smart Entry & Start System": True}
    assert all(r["source"] == "assumed" for r in g["ecu_logic"])
    run = lambda **ins: Sim(g, state="OFF", options=car, inputs=ins).run()
    off, tail, head, high, flash = run(), run(lights="Tail"), run(lights="Head"), run(lights="Head", beam="High"), \
        run(beam="Flash")
    on = lambda r: sorted(k for k, v in r.rel.items() if v and k in ("RELAY:TAIL", "RELAY:H-LP", "RELAY:DIM"))
    assert on(off) == [] and on(tail) == ["RELAY:TAIL"] and on(head) == ["RELAY:H-LP", "RELAY:TAIL"]
    assert on(high) == ["RELAY:DIM", "RELAY:H-LP", "RELAY:TAIL"] and on(flash) == ["RELAY:DIM", "RELAY:H-LP"]
    # tail lights feed the A/C panel's illumination (ILL+), as the manual's "night illumination ON" row says
    assert "D19-11" in tail.live and "D19-11" not in off.live
    # a door open: the body ECU sinks the courtesy lights, which then have a feed and a ground
    door = run(door_lh="open")
    assert "E2-1" in door.gnd and "E2-2" in door.live and "E2-1" not in off.gnd
    # simulating power modes only (no ECU decisions) leaves them out
    assert not Sim(g, state="OFF", options=car, inputs={"lights": "Head"}, ecu=False).run().rel.get("RELAY:H-LP")


def test_wiring_gaps_closed(tmp_path):
    from wired.build import build
    from wired.sim import Sim
    g = build(PDF, str(tmp_path), log=lambda *a: None, decisions=False)
    C, E = g["components"], g["edges"]
    nb = lambda p: {e["b"] if e["a"] == p else e["a"] for e in E if p in (e["a"], e["b"])}
    # the fusible links inside the link block: battery + -> 140A ALT -> A75-1, -> 80A MAIN -> A76-1
    assert C["FUSE:ALT"]["type"] == "fuse" and C["FUSE:MAIN"]["type"] == "fuse"
    assert "A75-1" in nb("FUSE:ALT-1") and "A76-1" in nb("FUSE:MAIN-1")
    assert {"FUSE:ALT-2", "FUSE:MAIN-2"} & nb("Battery-*T1") or any(
        "Battery-*T1" in nb(x) for x in nb("FUSE:ALT-2"))
    assert g["sources"] and "Battery-*B1" not in g["sources"]            # not the - terminal
    # a junction-block relay drawn on several pages: one set of pins (the TAIL relay's coil reaches the body
    # ECU through its p176 drawing; the IG1 relays' p71 drawing feeds the same contacts)
    joined = C["_joined_leads"]["map"]
    assert joined["RELAY:TAIL-*p176T2"] == "RELAY:TAIL-*p57L2" and "RELAY:TAIL-*p176T2" not in g["nodes"]
    assert joined["RELAY:IG1 NO.1-*p71R1"] == "RELAY:IG1 NO.1-*p57R1"
    car = {"Automatic transmission (A/T)": False, "Smart Entry & Start System": True}
    on = Sim(g, state="ON", options=car).run()
    assert all(on.rel.get(r) for r in ("RELAY:IG1 NO.1", "RELAY:IG2", "RELAY:EFI MAIN1"))


def test_more_body_functions(tmp_path):
    from wired.build import build
    from wired.sim import Sim
    g = build(PDF, str(tmp_path), log=lambda *a: None, decisions=False)
    car = {"Automatic transmission (A/T)": False, "Smart Entry & Start System": True}
    run = lambda st, **ins: Sim(g, state=st, options=car, inputs=ins).run()
    # turn signals need IG; hazards work on +B
    assert "D61-3" in run("ON", turn="left").live and "D61-3" not in run("OFF", turn="left").live
    hz = run("OFF", hazard="on")
    assert "D61-2" in hz.live and "D61-3" in hz.live
    # the horn button grounds the horn relay's coil through the roll connector (wiring only)
    assert run("OFF", horn="pressed").rel.get("RELAY:HORN") and not run("OFF").rel.get("RELAY:HORN")
    # rear defogger: RR DEF on (IG-fed coil), which also pulls in the mirror heater relay
    df = run("ON", rear_defog="on")
    assert df.rel.get("RELAY:RR DEF") and df.rel.get("RELAY:MIR HTR")
    # locks: one relay per request
    on = lambda r: {k for k, v in r.rel.items() if v and k in ("RELAY:A DR LOCK/SET", "RELAY:D DR UNLOCK",
                                                                "RELAY:P DR UNLOCK", "RELAY:BK/DR")}
    assert on(run("OFF", locks="lock")) == {"RELAY:A DR LOCK/SET"}
    assert on(run("OFF", locks="unlock")) == {"RELAY:D DR UNLOCK", "RELAY:P DR UNLOCK"}
    assert on(run("OFF", locks="open trunk")) == {"RELAY:BK/DR"} and on(run("OFF")) == set()
    # wipers: the WIPER relay (coil not drawn) feeds them with the ignition on, not while cranking
    assert "A55-5" in run("ON", wiper="Low").live and "A55-3" in run("ON", wiper="High").live
    assert "A55-5" not in run("START", wiper="Low").live and "A1-1" in run("ON", washer="On").live
    # front fogs: the FR FOG coil (joined across its drawings) is fed from TAIL: fog needs the tail lights
    assert not run("ON", fog="on").rel.get("RELAY:FR FOG") and run("ON", fog="on", lights="Tail").rel.get("RELAY:FR FOG")


def test_known_manual_errors(tmp_path):
    from wired.build import build
    from wired.audit import find_issues
    from wired.validate import validate
    g = build(PDF, str(tmp_path), log=lambda *a: None, decisions=False)
    assert g["publication"] == "G4400BE"
    iss = find_issues(g)
    assert not iss.get("pin not on the connector's face (section K)")
    assert {x[0] for x in iss["known manual errors (wired/errata.py)"]} >= {"D1-3", "a1-9", "a2-4"}
    ig = next(q for q in g["conflicts"] if q["pin"] == "RELAY:IGS-5")
    assert "W-R" in ig["note"]                                  # still asked; the note says what to pick
    car = {"Automatic transmission (A/T)": False, "Smart Entry & Start System": True}
    rows = validate(g, options=car, log=lambda *a: None)
    assert not any(r["pin"] == "3A-28" and r["page"] == 2955 for r in rows)


def test_timing_network_and_fuses(tmp_path):
    from wired.build import build
    from wired.sim import Sim, protects
    g = build(PDF, str(tmp_path), log=lambda *a: None, decisions=False)
    car = {"Automatic transmission (A/T)": False, "Smart Entry & Start System": True, "Automatic A/C": True}
    tl = lambda now, *ev: {"now": now, "events": [dict(t=t, **e) for t, e in ev]}
    run = lambda now, *ev: Sim(g, options=car, timeline=tl(now, *ev)).run()
    on = (0, {"state": "ON"})
    # the flasher blinks (0.8 s, half on) from when the turn switch goes on
    left = (1.0, {"inputs": {"turn": "left"}})
    assert [("D61-3" in run(t, on, left).live) for t in (1.1, 1.5, 1.9, 2.3)] == [True, False, True, False]
    # a lock request pulses its relay; the defogger times out after 15 min; courtesy lights hold 15 s
    unl = (3.0, {"inputs": {"locks": "unlock"}})
    assert run(3.1, on, unl).rel.get("RELAY:D DR UNLOCK") and not run(3.6, on, unl).rel.get("RELAY:D DR UNLOCK")
    df = (5.0, {"inputs": {"rear_defog": "on"}})
    assert run(600, on, df).rel.get("RELAY:RR DEF") and not run(906, on, df).rel.get("RELAY:RR DEF")
    op, sh = (2.0, {"inputs": {"door_lh": "open"}}), (8.0, {"inputs": {"door_lh": "closed"}})
    assert "E2-1" in run(20, (0, {"state": "OFF"}), op, sh).gnd and "E2-1" not in run(24, (0, {"state": "OFF"}), op, sh).gnd
    # without a timeline, timed rules act while their condition holds (a turn lamp shows lit)
    assert "D61-3" in Sim(g, state="ON", options=car, inputs={"turn": "left"}).run().live
    # the battery + terminal feeds everything, so a fusible link takes its circuits with it
    assert g["sources"] == ["Battery-*T1"]
    p = protects(g, "FUSE:HORN NO.1", car, g["inputs_all_on"])
    assert set(p["parts"]) == {"A49"} and not protects(g, "FUSE:HORN NO.1", car, {})["parts"]
    assert {"A35", "A33"} <= set(protects(g, "FUSE:MAIN", car, g["inputs_all_on"])["parts"])
    # the network: gateways are units on more than one bus
    gw = g["network"]["gateways"]
    assert "CAN" in gw["Main Body ECU"] and "LIN 2" in gw["Main Body ECU"]
    assert any(b["kind"] == "UART" and "Power Window Regulator Master Switch Assembly" in b["devices"] for b in g["buses"])


def test_redrawn_block_leads_listed_once(tmp_path):
    from wired.build import build
    g = build(PDF, str(tmp_path), log=lambda *a: None, decisions=False)
    c = g["components"]["CAN Driver in Combination Meter Assembly"]
    # drawn on 13 pages, four leads: CANH / CANL to D7-6 / D7-7, two to the CPU
    assert len(c["pins"]) == 4 and len(c["pages"]) >= 13
    funcs = sorted(g["nodes"][p].get("func") or "" for p in c["pins"])
    assert funcs == ["", "", "CANH", "CANL"]
    canh = next(p for p in c["pins"] if g["nodes"][p].get("func") == "CANH")
    assert len(g["nodes"][canh]["at"]) >= 13
    assert any("D7-6" in (e["a"], e["b"]) for e in g["edges"] if canh in (e["a"], e["b"]))
