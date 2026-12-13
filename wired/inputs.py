"""Driver inputs: pedals, doors, gear and the switches you reach from the seat, each tied to the switches drawn
in the wiring diagram, so the simulation (and the service-manual checks) can say "brake pressed" instead of
"close A22 1-2 and open 4-3".

    resolve(graph) -> [{"id": "brake", "label": "Brake pedal", "settings": [...], "default": "released",
                        "parts": [{"cid": "A22", "map": {"pressed": "pressed"}}, ...]}]
    overrides(graph, {"brake": "pressed"}, state) -> {"A22": "pressed"}   (the simulator's override keys)

A switch override value is "pressed" (normally-open contacts close, normally-closed ones open), "to:<pin>" (a
selector's wiper on that contact), "open", "closed" or a position-table position name. Anything not listed
stays as drawn.

Which way a switch is drawn is what the manual's own test values check: `wired validate` reads rows like
"With driver's door closed -> opened" through the phrases below, so a wrong mapping shows up as disagreements.
"""
from __future__ import annotations

import re

# id, label, settings (first = as drawn / default), parts: (component-name regex, {setting: override value}),
# by_state: settings that go with a power state unless you set them (the clutch is down while cranking)
CATALOG = [
    {"id": "brake", "label": "Brake pedal", "settings": ["released", "pressed"],
     "parts": [(r"^stop light switch", {"pressed": "pressed"})], "by_state": {"START": "pressed"}},
    {"id": "clutch", "label": "Clutch pedal", "settings": ["released", "pressed"],
     "parts": [(r"^clutch (start )?switch", {"pressed": "pressed"})], "by_state": {"START": "pressed"}},
    {"id": "gear", "label": "Gear", "settings": ["neutral", "in gear", "reverse"],
     "parts": [(r"^park/neutral position switch", {"in gear": "pressed|other", "reverse": "pressed|other",
                                                   "neutral": "N"}),
               (r"^back.up light switch", {"reverse": "pressed"})]},
    {"id": "door_lh", "label": "Driver's door (LH)", "settings": ["closed", "open"],
     "parts": [(r"door courtesy (light )?switch.*\bLH\b", {"open": "pressed"})]},
    {"id": "door_rh", "label": "Passenger's door (RH)", "settings": ["closed", "open"],
     "parts": [(r"door courtesy (light )?switch.*\bRH\b", {"open": "pressed"})]},
    {"id": "lights", "label": "Light switch", "settings": ["Off", "Tail", "Head", "AUTO"],
     "parts": [(r"^headlight dimmer switch", {s: s for s in ("Off", "Tail", "Head", "AUTO")})]},
    {"id": "fog", "label": "Front fog switch", "settings": ["off", "on"],
     "parts": [(r"^main body ecu", {"on": "gnd:@FFOG"})]},
    {"id": "beam", "label": "Headlight beam", "settings": ["Low", "High", "Flash"],
     "parts": [(r"^headlight dimmer switch", {s: s for s in ("Low", "High", "Flash")})]},
    {"id": "rheostat", "label": "Light control rheostat", "settings": ["off", "on"],
     "parts": [(r"^light control rheostat", {"on": "pressed"})]},
    {"id": "map_light", "label": "Map light", "settings": ["door", "on", "off"],
     "parts": [(r"^map light", {"on": "to:1", "off": "open", "door": "to:3"})]},
    {"id": "wiper", "label": "Wiper", "settings": ["Off", "Mist", "Intermittent", "Low", "High"],
     "parts": [(r"^windshield wiper switch", {s: s for s in ("Off", "Mist", "Intermittent", "Low", "High")})]},
    {"id": "washer", "label": "Washer", "settings": ["Off", "On"],
     "parts": [(r"^windshield wiper switch", {"On": "On", "Off": "Off"})]},
    {"id": "seat_heat_lh", "label": "Seat heater LH", "settings": ["Off", "Low", "High"],
     "parts": [(r"^seat heater switch LH", {s: s for s in ("Off", "Low", "High")})]},
    {"id": "seat_heat_rh", "label": "Seat heater RH", "settings": ["Off", "Low", "High"],
     "parts": [(r"^seat heater switch RH", {s: s for s in ("Off", "Low", "High")})]},
    {"id": "trunk_button", "label": "Trunk opener button", "settings": ["released", "pressed"],
     "parts": [(r"^luggage door opening switch", {"pressed": "pressed"})]},
    # switches the diagram draws as a line into another unit: the input grounds that line ("gnd:@EL" = the pin
    # named EL, "gnd:*" = the part's only pin)
    {"id": "turn", "label": "Turn signal", "settings": ["off", "left", "right"],
     "parts": [(r"^turn signal flasher", {"left": "gnd:@EL", "right": "gnd:@ER"})]},
    {"id": "hazard", "label": "Hazard switch", "settings": ["off", "on"],
     "parts": [(r"^turn signal flasher", {"on": "gnd:@EHW"})]},
    {"id": "horn", "label": "Horn button", "settings": ["released", "pressed"],
     "parts": [(r"^horn button", {"pressed": "gnd:*"})]},
    # the body ECU's RDSW input: wired to the button on the manual A/C panel; with automatic A/C the request
    # comes from the A/C panel over the network, so the input stands for the request either way
    {"id": "rear_defog", "label": "Rear defogger button", "settings": ["off", "on"],
     "parts": [(r"^main body ecu", {"on": "gnd:@RDSW"})]},
    # a request the body ECU gets over the air or from a door switch it reads internally: no switch to set,
    # the body ECU rules act on the setting itself (wired/logic.py)
    {"id": "locks", "label": "Door lock request", "settings": ["none", "lock", "unlock", "unlock driver",
                                                                "open trunk"], "parts": [], "abstract": True},
    # not a control, but follows the engine: oil pressure opens the switch once it runs
    {"id": "oil_pressure", "label": "Engine oil pressure", "settings": ["none", "normal"],
     "parts": [(r"^engine oil pressure switch", {"normal": "pressed"})], "by_state": {"RUN": "normal"}},
]


def _table_for(b, value):
    for ti, tb in enumerate(b.get("tables") or []):
        if any(p["name"] == value for p in tb["positions"]):
            return ti
    return None


def _pin_of(graph, c, ref):
    if ref == "*":
        return c["pins"][0] if len(c["pins"]) == 1 else None
    if ref.startswith("@"):
        return next((p for p in c["pins"] if (graph["nodes"].get(p) or {}).get("func") == ref[1:]), None)
    return f"{c['id']}-{ref}" if f"{c['id']}-{ref}" in graph["nodes"] else None


def resolve(graph):
    """The catalog, tied to this diagram's switches; inputs with no matching switch are left out."""
    comps = graph["components"]
    out = []
    for inp in CATALOG:
        parts = []
        for rx, m in inp["parts"]:
            for cid, c in sorted(comps.items()):
                b = c.get("behavior") or {}
                if not re.search(rx, c.get("name") or "", re.I):
                    continue
                grounding = all(v.startswith("gnd:") for v in m.values())
                if not grounding and b.get("kind") in (None, "relay", "diode", "resistor"):
                    continue
                keyed = {}
                for setting, vals in m.items():
                    for val in vals.split("|"):          # alternatives: a plain switch or a position table
                        if val.startswith("gnd:"):
                            pin = _pin_of(graph, c, val[4:])
                            if pin:
                                keyed[setting] = [f"drive:{pin}", "low"]
                                break
                            continue
                        if b.get("tables"):
                            ti = _table_for(b, val)
                            if ti is not None:
                                keyed[setting] = [f"{cid}#{ti}", val]
                                break
                        elif val in ("pressed", "open", "closed", "rest") or val.startswith("to:"):
                            keyed[setting] = [cid, val]
                            break
                if len(keyed) >= min(2, len(m)):         # a washer table's "Off" alone isn't the wiper
                    # settings this switch doesn't name put it back as drawn (or at its table's rest position)
                    parts.append({"cid": cid, "map": keyed})
        if parts or inp.get("abstract"):
            out.append({"id": inp["id"], "label": inp["label"], "settings": inp["settings"],
                        "default": inp["settings"][0], "by_state": inp.get("by_state", {}), "parts": parts})
    return out


def overrides(inputs, chosen, state=None):
    """{override key: value} for the chosen settings (plus what the power state implies)."""
    ovr = {}
    for inp in inputs:
        s = chosen.get(inp["id"]) or inp["by_state"].get(state or "") or inp["default"]
        for p in inp["parts"]:            # a setting a switch doesn't name leaves it as drawn / at rest
            kv = p["map"].get(s)
            if kv:
                ovr[kv[0]] = kv[1]
    return ovr


# ---------------------------------------------------------------- reading the manual's conditions
_DOOR = r"(?:door|door glass)"
PHRASES = [
    (r"brake pedal(?: is| \*1)? (?:depressed|pressed)|depress(?:ing)? the brake pedal", "brake", "pressed"),
    (r"brake pedal(?: is)? released|remove your foot from the brake pedal|brake pedal is not depressed", "brake", "released"),
    (r"clutch pedal(?: is| \*2)? (?:depressed|pressed)|depress(?:ing)? the clutch pedal", "clutch", "pressed"),
    (r"clutch pedal(?: is)? released|remove your foot from the clutch pedal", "clutch", "released"),
    (r"(?:shift lever|shift position)(?: is)? (?:at |in )?(?:the )?(?:p or n|n)(?: position)?", "gear", "neutral"),
    (r"(?:shift lever|shift position)(?: is)? (?:except at|other than|not (?:at|in)) (?:the )?p or n(?: position)?|"
     r"other than p or n", "gear", "in gear"),
    (r"driver[’']?s?(?: side)? " + _DOOR + r"(?: is)? open(?:ed)?", "door_lh", "open"),
    (r"driver[’']?s?(?: side)? " + _DOOR + r"(?: is)? closed", "door_lh", "closed"),
    (r"passenger[’']?s?(?: side)? " + _DOOR + r"(?: is)? open(?:ed)?", "door_rh", "open"),
    (r"passenger[’']?s?(?: side)? " + _DOOR + r"(?: is)? closed", "door_rh", "closed"),
    (r"night illumination on|light control switch (?:at |in )?tail", "lights", "Tail"),
    (r"night illumination off|light control switch off", "lights", "Off"),
    (r"light control rheostat on|rheostat on", "rheostat", "on"),
    (r"light control rheostat off|rheostat off", "rheostat", "off"),
    (r"map light(?: assy)? on", "map_light", "on"),
    (r"map light(?: assy)? off", "map_light", "off"),
]
# words that make a later side of "A -> B" mean the same input as the side before it
_BARE = {"opened": "open", "open": "open", "closed": "closed", "on": None, "off": None,
         "depressed": "pressed", "released": "released"}


def read_condition(text, prev=None):
    """'IG ON, brake pedal depressed' -> ({'brake': 'pressed'}, leftover text). `prev` (the previous side of a
    transition) lets a bare 'opened' mean the same door."""
    t = (text or "").lower()
    found = {}
    for rx, inp, s in PHRASES:
        if re.search(rx, t, re.I):
            found.setdefault(inp, s)
            t = re.sub(rx, " ", t, flags=re.I)
    if not found and prev:
        w = t.strip(" ,.").split()
        if len(w) == 1 and w[0] in _BARE and len(prev) == 1:
            inp = next(iter(prev))
            val = _BARE[w[0]]
            if val is None:
                opts = next((c["settings"] for c in CATALOG if c["id"] == inp), [])
                val = next((o for o in opts if o.lower() == w[0]), None)
            if val:
                found[inp] = val
                t = ""
    return found, t


# "everything on": a driver doing everything at once, for asking what a fuse protects
ALL_ON = {"lights": "Head", "beam": "High", "fog": "on", "wiper": "Low", "washer": "On", "rear_defog": "on",
          "horn": "pressed", "brake": "pressed", "gear": "reverse", "hazard": "on", "map_light": "on",
          "seat_heat_lh": "High", "seat_heat_rh": "High", "door_lh": "open", "door_rh": "open"}
