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


# timing (assumed too: usual values, not from the manuals). With a timeline the simulation follows them; without
# one a rule acts while its condition holds (a blinking lamp shows lit, a lock request holds its relay)
BLINK = {"kind": "blink", "period": 0.8, "duty": 0.5}        # about 75 flashes a minute
LOCK_PULSE = {"kind": "pulse", "s": 0.3}                     # a lock / unlock relay pulls in briefly
DEFOG_TIMER = {"kind": "timer", "s": 900}                    # the rear defogger switches itself off
HOLD_COURTESY = {"kind": "hold", "s": 15}                    # courtesy lights stay on after the door closes


def resolve(graph):
    rules = []
    sw = _comp(graph, r"^headlight dimmer switch")
    T, H, HU, HF = (_switch_pin(graph, sw, t) for t in ("T", "H", "HU", "HF")) if sw else (None,) * 4
    tail, hlp, dim = _relay(graph, "TAIL"), _relay(graph, "H-LP"), _relay(graph, "DIM")

    def add(label, any_gnd=(), all_gnd=(), relays=(), sink=(), feed=(), all_live=(), when=None, unit="Main Body ECU",
            states=None, timing=None):
        any_gnd, all_gnd = [p for p in any_gnd if p], [p for p in all_gnd if p]
        relays, sink, feed = [r for r in relays if r], [p for p in sink if p], [p for p in feed if p]
        if (any_gnd or all_gnd or when or states) and (relays or sink or feed) and None not in all_gnd \
                and None not in all_live:
            rules.append({"label": label, "any_gnd": any_gnd, "all_gnd": all_gnd, "all_live": list(all_live),
                          "when": when, "states": states, "relays": relays, "sink": sink, "feed": feed,
                          "unit": unit, "source": "assumed", **({"timing": timing} if timing else {})})
    add("Light switch TAIL or HEAD: tail lights", any_gnd=[T, H], relays=[tail])
    add("Light switch HEAD: headlamps", any_gnd=[H], relays=[hlp])
    if H and HU:
        add("Light switch HEAD + high beam: dimmer relay", all_gnd=[H, HU], relays=[dim])
    add("Headlamp flash", any_gnd=[HF], relays=[hlp, dim])
    doors = [f"{cid}-1" for cid, c in graph["components"].items()
             if re.search(r"door courtesy (light )?switch", c.get("name") or "", re.I) and f"{cid}-1" in graph["nodes"]]
    add("A door open: courtesy and room lights (stay on 15 s after it closes)", any_gnd=sorted(doors),
        sink=[_unit_pin(graph, r"main body ecu", f) for f in ("FLCL", "FRCL", "DOMR")], timing=HOLD_COURTESY)
    # the turn signal flasher (a unit of its own): EL / ER grounded by the turn switch with IG on, or EHW by the
    # hazard switch on +B, drive the LL / LR lamp lines (blinking; shown as on)
    fl = _comp(graph, r"^turn signal flasher")
    if fl:
        fp = lambda f: next((p for p in graph["components"][fl]["pins"] if graph["nodes"][p].get("func") == f), None)
        add("Flasher: left turn (blinking)", all_gnd=[fp("EL")], all_live=[fp("IG")], feed=[fp("LL")],
            unit="Turn Signal Flasher", timing=BLINK)
        add("Flasher: right turn (blinking)", all_gnd=[fp("ER")], all_live=[fp("IG")], feed=[fp("LR")],
            unit="Turn Signal Flasher", timing=BLINK)
        add("Flasher: hazards (blinking)", all_gnd=[fp("EHW")], all_live=[fp("+B")], feed=[fp("LL"), fp("LR")],
            unit="Turn Signal Flasher", timing=BLINK)
    # front fog: the switch grounds the body ECU's FFOG input; it pulls the FR FOG relay's coil (fed from the
    # TAIL fuse, so fogs only with the tail lights on)
    add("Front fog switch: FR FOG relay", any_gnd=[_unit_pin(graph, r"main body ecu", "FFOG")],
        sink=[_coil_pin_on(graph, "FR FOG", r"main body ecu")])
    # rear defogger: the button grounds the body ECU's RDSW input; it pulls the RR DEF relay's coil to ground
    # (in the car it toggles, with a timer: here it's on while the button is set)
    add("Rear defogger button: RR DEF relay (15 min timer)", any_gnd=[_unit_pin(graph, r"main body ecu", "RDSW")],
        sink=[_coil_pin_on(graph, "RR DEF", r"main body ecu")], timing=DEFOG_TIMER)
    # door locks: the body ECU pulses the lock / unlock relays on a request (key fob, door lock switch);
    # here a request holds them on
    lock, dul, pul, bk = (_coil_pin_on(graph, r, r"main body ecu") for r in ("A DR LOCK/SET", "D DR UNLOCK",
                                                                             "P DR UNLOCK", "BK/DR"))
    add("Lock request: lock relay (pulse)", when=["locks", "lock"], sink=[lock], timing=LOCK_PULSE)
    add("Unlock request: both unlock relays (pulse)", when=["locks", "unlock"], sink=[dul, pul], timing=LOCK_PULSE)
    add("Driver unlock request: driver's unlock relay (pulse)", when=["locks", "unlock driver"], sink=[dul],
        timing=LOCK_PULSE)
    add("Trunk request: back door relay (pulse)", when=["locks", "open trunk"], sink=[bk], timing=LOCK_PULSE)
    # a relay whose coil the diagram never draws (both ends run off into braces): the wiper relay feeds the
    # WIPER and WASHER fuses; like the ACC relays it's on with the ignition and dropped while cranking
    wip = _relay(graph, "WIPER")
    if wip and not any((graph["components"][wip].get("behavior") or {}).get("coil_drivers", {}).values()):
        add("WIPER relay: on with the ignition, off while cranking (its coil isn't drawn)", relays=[wip],
            states=["ON", "RUN"], unit="J/B")
    return rules


def _coil_pin_on(graph, relay, unit_rx):
    """The pin of a unit that a relay's coil is wired to (the body ECU end of a lock relay's coil)."""
    c = graph["components"].get(f"RELAY:{relay}") or {}
    for ds in ((c.get("behavior") or {}).get("coil_drivers") or {}).values():
        for d in ds:
            u = graph["components"].get((graph["nodes"].get(d) or {}).get("connector"), {})
            if re.search(unit_rx, u.get("name") or "", re.I):
                return d
    return None


def active(rules, gnd, live=frozenset(), inputs=None, state=None):
    """The rules whose switch lines are grounded (and supplies live, request set, power state right) now."""
    inputs = inputs or {}
    return [r for r in rules if (not r["any_gnd"] or any(p in gnd for p in r["any_gnd"]))
            and all(p in gnd for p in r["all_gnd"]) and all(p in live for p in r.get("all_live") or [])
            and (not r.get("when") or inputs.get(r["when"][0]) == r["when"][1])
            and (not r.get("states") or state in r["states"])]
