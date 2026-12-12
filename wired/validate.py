"""Check the model against the service manual's terminal tables: every test row the simulator can express
("IG ON -> A33-27 10 to 13 V", "Always -> A36-4 continuity to ground") becomes an expectation, and the
power simulation is run in that state to see whether the pin agrees.

    wired validate out/graph.json            (the graph must be built with --service)

A failure means the model and the manual disagree: a wire, a relay, a power state or an ECU decision the
simulation doesn't make. Rows needing a pedal, door or switch position, pulses and sensor voltages are counted
as not checkable yet.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

from .errata import service_note
from .inputs import read_condition
from .sim import Sim, applies

# ---------------------------------------------------------------- expected values
_NUM = r"(\d+(?:\.\d+)?)"


def value_class(v):
    """'11 to 14 V' -> 'high'; '1 V or less' -> 'low'; 'Less than 1 Ω' -> 'ground'; '10 kΩ or more' -> 'open';
    anything else (pulses, sensor voltages, coil resistances) -> None."""
    v = (v or "").replace("Ωor", "Ω or").strip().lower()
    if not v or "pulse" in v or "waveform" in v:
        return None
    if "ω" in v:
        if re.search(r"(less than|below)\s*1\s*ω|1\s*ω\s*or less", v):
            return "ground"
        if re.search(r"k\s*ω\s*or (more|higher)|mω", v):
            return "open"
        return None
    if "v" not in v:
        return None
    if len(re.findall(r"\d\s*v\b", v)) > 1:
        return None                                   # two readings without an arrow: which is which isn't said
    m = re.search(_NUM + r"\s*(?:to|-)\s*" + _NUM + r"\s*v", v)
    if m:
        lo, hi = float(m.group(1)), float(m.group(2))
        return "high" if lo >= 6 else "low" if hi <= 1.5 else None
    m = re.search(_NUM + r"\s*v\s*or (more|higher)", v)
    if m and float(m.group(1)) >= 6:
        return "high"
    m = re.search(r"(?:" + _NUM + r"\s*v\s*or less|(?:less than|below)\s*" + _NUM + r"\s*v)", v)
    if m and float(m.group(1) or m.group(2)) <= 2:
        return "low"
    return None


# ---------------------------------------------------------------- conditions -> power state
_OTHER = re.compile(r"\bswitch\b|rheostat|pedal|door|switch is (?:being )?pushed|control switch|key is|key cylinder|transmitter|shift|"
                    r"gear|accelerator|°c|lever|light|lamp|trunk|seat|belt|button|procedure|description|after|within|"
                    r"wiper|washer|horn|heater|a/c|blower|mirror|window|lock|unlock|select|turn|hazard|fog|"
                    r"temperature|speed|load|steering|parking|brake|clutch|charging|sensor", re.I)


def state_of(cond):
    """'IG ON' -> 'ON'; 'Always' -> '*'; 'Cranking' -> 'START'; 'Idling ...' -> 'RUN'; anything that also needs a
    pedal, door, switch or other condition -> None."""
    c = (cond or "").strip()
    cl = c.lower()
    if cl in ("always", "disconnection of the battery ground terminal"):
        return "*"
    base = None
    bare = {"on": "ON", "off": "OFF", "acc": "ACC", "on (ig)": "ON", "on (acc)": "ACC"}
    if cl in bare:                                    # the second half of "IG OFF -> ON"
        return bare[cl]
    if re.search(r"\bcranking\b|starter on", cl):
        base = "START"
    elif re.search(r"\bidl(e|ing)\b|engine (is )?running|warm-up", cl):
        base = "RUN"
    elif re.search(r"\bacc\b", cl):                  # "engine switch on (ACC)" is ACC, not ON
        base = "ACC"
    elif re.search(r"\b(ig|ignition( switch)?|ig sw|engine switch( is)?( on)?)\s*\(?\s*(on|ig)\b\)?|on \(ig\)", cl):
        base = "ON"
    elif re.search(r"\b(ig|ignition( switch)?|engine switch( is)?)\s*off\b", cl):
        base = "OFF"
    if not base:
        return None
    rest = re.sub(r"idling|warm-up operation of engine|idle revolutions after the engine is warmed up|"
                  r"engine switch|ignition switch|ig sw|\(ig\)|\(acc\)", "", cl)
    if _OTHER.search(rest):
        return None                                   # needs a switch position too: not checkable yet
    return base


def condition(cond, prev=None):
    """(state, {input: setting}) for one condition: 'IG ON, brake pedal depressed' -> ('ON', {'brake': 'pressed'}).
    A row naming only driver inputs ('The driver's door is open') is read with the ignition on; anything else
    it needs (a temperature, a warning light) leaves it unreadable: (None, {})."""
    found, rest = read_condition(cond, prev[1] if prev else None)
    st = state_of(rest)
    if st is None and found:
        left = re.sub(r"\b(with|and|the|is|are|when|,|\.)\b|[,.]", " ", rest.lower()).strip()
        if not left:
            st = prev[0] if prev and prev[0] else "ON"
        elif re.fullmatch(r"(ig|ignition( switch)?|engine switch( is)?)\s*(on|\(ig\)|on \(ig\))", left):
            st = "ON"
    if st is None and prev and not found:
        st = state_of(f"{prev[2]} {cond}")
        found = dict(prev[1]) if st else found
    return st, found


def expectations(cond, value):
    """[(state, class, inputs)] for one row; a transition row 'A -> B' / 'v1 -> v2' gives one per side."""
    split = lambda s: [x.strip() for x in re.split(r"\s*(?:→|->)\s*", s or "") if x.strip()]
    cs, vs = split(cond), split(value)
    if len(cs) > 1 and len(cs) == len(vs):
        out, prev = [], None
        for c, v in zip(cs, vs):
            st, found = condition(c, prev)
            if st is None:
                return [(None, None, {})]
            if prev and prev[1] and found:
                found = {**prev[1], **found}            # "door closed -> opened": the same door
            out.append((st, value_class(v), found))
            prev = (st, found, c)
        if len({(o[0], tuple(sorted(o[2].items()))) for o in out}) < len(out):
            return [(None, None, {})]                   # the sides differ by something not simulated
        return out
    if len(vs) > 1:
        return [(None, None, {})]
    st, found = condition(cond)
    return [(st, value_class(value), found)]


# ---------------------------------------------------------------- ECU behaviour from the terminal tables
_INPUTISH = re.compile(r"\bsignal\b|sensor|switch|\binput\b|\bsw\b|detect|monitor|communication|\bcan\b|lin\b", re.I)
_OUTPUTISH = re.compile(r"output|power|relay|\bvcc\b|drive|request|control|valve|pump|heater|motor", re.I)


def is_ecu(graph, cid):
    c = (graph.get("components") or {}).get(cid) or {}
    return c.get("type") == "part" and len(c.get("pins", [])) >= 4 and not c.get("behavior") and not c.get("load")


def ecu_rules(graph):
    """What each control unit does with its own pins, read from the manual's test values: {pin: {"gnd": True}}
    for a pin grounded inside the unit ("Always -> less than 1 ohm"), {pin: {"drive": {state: "high"|"low"}}}
    for an output the unit switches ("IG ON -> 10 to 13 V", "Cranking -> 0 to 1 V"). Inputs are left to
    whatever drives them; a state the manual contradicts itself on is left out."""
    out, inputs = {}, {}
    for pid, n in graph["nodes"].items():
        sm = n.get("sm")
        if not sm or not is_ecu(graph, n.get("connector")):
            continue
        # the unit's own supplies are inputs, whatever they read
        output_ok = not re.fullmatch(r"\+B\w*|BATT?\w*|IG\d?|IGSW|\+BM", n.get("func") or "")
        io = (sm.get("io") or "").lower()
        desc = sm.get("desc") or ""
        # an input/output line (immobiliser comms) idles at a level one of the two units holds it at
        output = output_ok and "output" in io or output_ok and (not io or io == "-") and not (_INPUTISH.search(desc) and not _OUTPUTISH.search(desc))
        by_state, in_state, gnd, system, switched = defaultdict(set), defaultdict(set), False, "", set()
        for chk in sm.get("checks", []):
            for st, cls, ins in expectations(chk.get("cond"), chk.get("value")):
                if ins:
                    if cls in ("high", "low"):
                        switched.add(cls)       # depends on a pedal / switch: a check, not a rule
                    continue
                if st == "*" and cls == "ground":
                    gnd = True
                elif st and cls in ("high", "low") and not output and output_ok:
                    for s in (STATES if st == "*" else (st,)):
                        in_state[s].add(cls)
                    system = system or chk.get("system") or sm.get("system", "")
                elif st and cls in ("high", "low") and output:
                    for s in (STATES if st == "*" else (st,)):
                        by_state[s].add(cls)
                    system = system or chk.get("system") or sm.get("system", "")
        rule = {}
        if gnd:
            rule["gnd"] = True
        drive = {s: next(iter(v)) for s, v in by_state.items() if len(v) == 1}
        if drive and not gnd:
            rule["drive"] = drive
            rule["system"] = system or sm.get("system", "")
        # an input read high with its switch open and low with it closed to ground: pulled up inside the unit
        if not rule and not output and output_ok and switched == {"high", "low"} and _switch_to_ground(graph, pid) == (True, False):
            rule = {"pullup": True}
        if rule:
            out[pid] = rule
        elif by_in := {s: next(iter(v)) for s, v in in_state.items() if len(v) == 1}:
            inputs[pid] = (by_in, system or sm.get("system", ""))
    # an input the manual reads high or low is driven by the output at the other end of its wire (the ECM reads
    # STSW high while cranking: the certification ECU's starter request output, whose own row needs a pedal)
    for pid, (lvls, system) in inputs.items():
        for q in _wired_to(graph, pid):
            qn = graph["nodes"].get(q, {})
            if q in out or "output" not in ((qn.get("sm") or {}).get("io") or "").lower() \
                    or not is_ecu(graph, qn.get("connector")):
                continue
            out[q] = {"drive": dict(lvls), "system": system, "from": pid}
    return out


def _switch_to_ground(graph, pid):
    """(reaches ground, reaches a feed): where a pin's wire goes through switches and relay contacts (in any
    position), not through other parts. A pull-up input only switches to ground; ILL+ is fed (TAIL)."""
    by = defaultdict(list)
    for e in graph["edges"]:
        if e["kind"] in ("wire", "jb", "internal"):
            by[e["a"]].append(e["b"])
            by[e["b"]].append(e["a"])
    N, C = graph["nodes"], graph.get("components") or {}
    sources = set(graph.get("sources") or [])
    seen, st, gnd, feed = {pid}, [pid], False, False
    while st:
        x = st.pop()
        n = N.get(x, {})
        if n.get("kind") == "ground":
            gnd = True
            continue
        c = C.get(n.get("connector"), {})
        if x in sources or c.get("type") == "fuse":
            feed = True
            continue
        nxt = list(by[x])
        b = c.get("behavior") or {}
        if x != pid and b.get("kind") in ("switch", "selector"):
            nxt += c["pins"]
        elif x != pid and b.get("kind") == "relay":
            nxt += [f"{c['id']}-{q}" for sw in b.get("switches", []) if x.rsplit("-", 1)[-1] in [sw["common"]] + sw.get("no", []) + sw.get("nc", [])
                    for q in [sw["common"]] + sw.get("no", []) + sw.get("nc", [])]
        elif x != pid and n.get("kind") == "pin" and c.get("type") == "part":
            continue
        for y in nxt:
            if y not in seen:
                seen.add(y)
                st.append(y)
    return gnd, feed


def _wired_to(graph, pid):
    """Pins at the other ends of a pin's wire: through splices and in-line connectors, not through parts."""
    by = defaultdict(list)
    for e in graph["edges"]:
        if e["kind"] in ("wire", "jb", "internal"):
            by[e["a"]].append(e["b"])
            by[e["b"]].append(e["a"])
    N, C = graph["nodes"], graph.get("components") or {}
    seen, st, ends = {pid}, [pid], []
    while st:
        x = st.pop()
        for y in by[x]:
            if y in seen:
                continue
            seen.add(y)
            n = N.get(y, {})
            c = C.get(n.get("connector"), {})
            if n.get("kind") == "pin" and c.get("type") == "part":
                ends.append(y)
            else:
                st.append(y)
    return ends


# ---------------------------------------------------------------- run
STATES = ("OFF", "ACC", "ON", "START", "RUN")


def validate(graph, options=None, log=print, limit=40):
    options = options or {}
    cache = {}

    def sim(st, ins):
        key = (st, tuple(sorted(ins.items())))
        if key not in cache:
            cache[key] = Sim(graph, state=st, options=options, inputs=ins).run()
        return cache[key]
    probe = Sim(graph, options=options)
    rows, skipped = [], Counter()
    for pid, n in graph["nodes"].items():
        sm = n.get("sm")
        if not sm:
            continue
        mine = [i for _, i in probe.adj[pid]]
        if mine and not any(probe.edge_ok(i) for i in mine):
            skipped["pin not in this car (other variant)"] += len(sm.get("checks", []))
            continue
        for chk in sm.get("checks", []):
            if not applies(chk.get("system") or sm.get("system"), options):
                skipped["section for another variant"] += 1
                continue
            if service_note(pid, chk.get("page")):
                skipped["a table the manual gets wrong (wired/errata.py)"] += 1
                continue
            for st, cls, ins in expectations(chk.get("cond"), chk.get("value")):
                if cls is None:
                    skipped["value not checkable (pulse, sensor voltage, resistance)"] += 1
                    continue
                if st is None:
                    skipped["condition needs a switch / pedal / door position"] += 1
                    continue
                states = STATES if st == "*" else (st,)
                for s in states:
                    r = sim(s, ins)
                    if pid in r.manual:
                        skipped["set from the manual itself (an ECU's own output or ground)"] += 1
                        continue
                    got = "live" if pid in r.live else "ground" if pid in r.gnd else "open"
                    ok = {"high": got == "live", "low": got != "live", "ground": got == "ground",
                          "open": got != "ground"}[cls]
                    if cls in ("ground", "open") and st != "*" and s != st:
                        continue
                    rows.append({"pin": pid, "func": n.get("func", ""), "desc": sm.get("desc", ""), "state": s,
                                 "expect": cls, "got": got, "ok": ok, "cond": chk.get("cond"), "value": chk.get("value"),
                                 "system": chk.get("system") or sm.get("system", ""), "page": chk.get("page"),
                                 "inputs": ins})
                    if st == "*" and cls in ("ground", "open"):
                        break                         # a resistance to ground doesn't depend on the power state
    # the manual giving both readings for the same pin, state and inputs (two variants' rows, or a misprint)
    seen = defaultdict(set)
    for r in rows:
        seen[(r["pin"], r["state"], tuple(sorted(r["inputs"].items())))].add(r["expect"])
    both = [r for r in rows if len(seen[(r["pin"], r["state"], tuple(sorted(r["inputs"].items())))]) > 1]
    if both:
        skipped["the manual gives both readings (variant rows)"] += len(both)
        rows = [r for r in rows if r not in both]
    ok = sum(r["ok"] for r in rows)
    log(f"checked {len(rows)} expectations from the service manual: {ok} agree, {len(rows) - ok} disagree")
    for k, v in skipped.most_common():
        log(f"  not checkable yet: {v} ({k})")
    by_sys = defaultdict(lambda: [0, 0])
    for r in rows:
        by_sys[r["system"]][0 if r["ok"] else 1] += 1
    for s, (a, d) in sorted(by_sys.items(), key=lambda x: -x[1][1]):
        if d:
            log(f"  {s}: {a} agree, {d} disagree")
    fails = [r for r in rows if not r["ok"]]
    for r in fails:
        r["why"] = explain(graph, r)
    cats = Counter(r["why"] for r in fails)
    for k, v in cats.most_common():
        log(f"  {v} disagree: {k}")
    fails.sort(key=lambda r: (r["why"] != MODEL, r["system"], r["pin"]))
    for r in fails[:limit]:
        log(f"  ✗ [{r['why'][:12]}] {r['pin']} {r['func']} ({r['desc'][:40]}) in {r['state']}: manual {r['expect']} "
            f"[{r['cond'][:40]} → {r['value']}], model {r['got']}  (SM p{r['page']})")
    return rows


MODEL = "model or wiring (look at these first)"
ECU_OUT = "an ECU's own output or input bias, not simulated"
ECU_GND = "an ECU's internal ground (not drawn in the wiring diagram)"
CHART = "the manual and the power chart disagree on what the ECU switches"


def explain(graph, r):
    """Why the model may disagree: an ECU deciding what to drive isn't simulated; anything else points at the
    wiring or the model and is worth a look."""
    n = graph["nodes"].get(r["pin"], {})
    c = graph["components"].get(n.get("connector"), {})
    sm = n.get("sm") or {}
    ps = graph["components"].get("_power_states") or {}
    if any(r["pin"] in st.get("drive", []) for st in ps.get("states", [])):
        return CHART
    # the manual has terminal tables for control units only: a pin listed there on a part with no switch
    # behaviour is an ECU's
    on_ecu = c.get("type") == "part" and len(c.get("pins", [])) >= 4 and not c.get("behavior")
    if r["expect"] == "ground" and re.search(r"(^|[^A-Z])(E\d*|E0\d|EC|E2G?|[A-Z]*GND\d*|SGD|SLE\d*|EKNK|VM)$",
                                                         n.get("func", "")):
        return ECU_GND
    if on_ecu and r["expect"] in ("high", "low"):
        return ECU_OUT
    return MODEL


def main(graph_path, limit=40, options=()):
    """options: ["Automatic transmission (A/T)=no", "Smart Entry & Start System=yes"] - your car, as in the
    viewer's Vehicle options; parts of other variants are left out of the simulation"""
    with open(graph_path) as f:
        g = json.load(f)
    if not any(n.get("sm") for n in g["nodes"].values()):
        print("no service manual data in this graph: build with --service <file> first")
        return []
    opt = dict(g.get("car") or {})          # your car, as saved from the viewer; --option overrides it
    for o in options or ():
        k, _, v = o.rpartition("=")
        if k not in (g.get("features") or {}):
            print(f"unknown option {k!r}; known: {', '.join(sorted(g.get('features') or {}))}")
            return []
        opt[k] = v.strip().lower() in ("yes", "y", "true", "1", "on")
    if opt:
        print("car: " + ", ".join(f"{k}={'yes' if v else 'no'}" for k, v in sorted(opt.items())))
    return validate(g, options=opt, limit=limit)
