"""What the body ECU does with the switches it reads: the light switch's TAIL / HEAD / high / flash lines and the
door courtesy switches. None of this is drawn in the wiring diagram and the service manual's body ECU tables don't
cover it, so these are the usual Toyota/Subaru body ECU rules, written against the diagram's own parts:

    when the light switch grounds its T line            -> TAIL relay on
    ... its H line                                       -> headlamp relay on
    ... H and HU (high beam), or HF (flash)              -> dimmer relay on (flash also turns the headlamp relay on)
    when a door courtesy switch grounds its line         -> the body ECU sinks the courtesy and room lamps

resolve(graph) ties them to this diagram's pins and relays; rules whose parts aren't found are left out.
Each rule carries "source": "assumed", so the viewer and `wired validate` can say these aren't from the manual.
"""
from __future__ import annotations

import re


def _comp(graph, rx):
    return next((cid for cid, c in sorted(graph["components"].items()) if re.search(rx, c.get("name") or "", re.I)), None)


def _relay(graph, name):
    rid = f"RELAY:{name}"
    return rid if rid in graph["components"] else None


def _switch_pin(graph, cid, terminal):
    """A light switch terminal (T, H, HU, HF) -> its pin, from the switch's position table."""
    b = (graph["components"].get(cid) or {}).get("behavior") or {}
    for tb in b.get("tables") or []:
        p = (tb.get("pins") or {}).get(terminal)
        if p:
            return f"{cid}-{p}"
    return None


def _unit_pin(graph, unit_rx, func):
    for cid, c in sorted(graph["components"].items()):
        if re.search(unit_rx, c.get("name") or "", re.I):
            for p in c["pins"]:
                if (graph["nodes"].get(p) or {}).get("func") == func:
                    return p
    return None


def resolve(graph):
    rules = []
    sw = _comp(graph, r"^headlight dimmer switch")
    T, H, HU, HF = (_switch_pin(graph, sw, t) for t in ("T", "H", "HU", "HF")) if sw else (None,) * 4
    tail, hlp, dim = _relay(graph, "TAIL"), _relay(graph, "H-LP"), _relay(graph, "DIM")

    def add(label, any_gnd=(), all_gnd=(), relays=(), sink=()):
        any_gnd, all_gnd = [p for p in any_gnd if p], [p for p in all_gnd if p]
        relays, sink = [r for r in relays if r], [p for p in sink if p]
        if (any_gnd or all_gnd) and (relays or sink) and None not in all_gnd:
            rules.append({"label": label, "any_gnd": any_gnd, "all_gnd": all_gnd, "relays": relays, "sink": sink,
                          "unit": "Main Body ECU", "source": "assumed"})
    add("Light switch TAIL or HEAD: tail lights", any_gnd=[T, H], relays=[tail])
    add("Light switch HEAD: headlamps", any_gnd=[H], relays=[hlp])
    if H and HU:
        add("Light switch HEAD + high beam: dimmer relay", all_gnd=[H, HU], relays=[dim])
    add("Headlamp flash", any_gnd=[HF], relays=[hlp, dim])
    doors = [f"{cid}-1" for cid, c in graph["components"].items()
             if re.search(r"door courtesy (light )?switch", c.get("name") or "", re.I) and f"{cid}-1" in graph["nodes"]]
    add("A door open: courtesy and room lights", any_gnd=sorted(doors),
        sink=[_unit_pin(graph, r"main body ecu", f) for f in ("FLCL", "FRCL", "DOMR")])
    return rules


def active(rules, gnd):
    """The rules whose switch lines are grounded now."""
    return [r for r in rules if (not r["any_gnd"] or any(p in gnd for p in r["any_gnd"]))
            and all(p in gnd for p in r["all_gnd"])]
