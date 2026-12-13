# wired

Turns a multi-page vehicle **electrical wiring diagram (EWD)** PDF into one connected wiring graph,
then lets you click any pin, connector, fuse, relay or ground and see where it goes, across every page.

Built and tested against the 2012 Subaru BRZ / Toyota 86 EWD (Toyota-style vector diagrams drawn in
Illustrator). Other Toyota, Lexus, Scion and Subaru-built-by-Toyota manuals use the same conventions and
should mostly work; see *Adapting to other manuals*.

```
uv sync
uv run wired serve manuals/BRZ-wiring.pdf        # builds out/graph.json on first run, opens the inspector

# optional: the repair (service) manual's ECU terminal tables, for pin meanings, test values and ECU behaviour
uv run wired servicemanual manuals/2014-subaru-brz-service-manual.pdf -o manuals/BRZ-wiring.service.json
uv run wired serve manuals/BRZ-wiring.pdf --service manuals/BRZ-wiring.service.json --rebuild
```

## In the browser, with no server

`wired webapp site/` writes the viewer as plain static files you can put on any web host (GitHub Pages, a
folder on a server) or open with `python -m http.server -d site`. You open your wiring diagram PDF in the page
(and, optionally, the repair manual PDF or its `.service.json`), and it's read on your own machine by this same
Python package running in the browser (Pyodide, with PyMuPDF compiled to WebAssembly, in a Web Worker). Nothing
is uploaded. A progress bar shows what it's reading and roughly how long is left: about 40 s for the BRZ manual,
against 11 s with `wired build`. The result, the PDF and your answers stay in the browser, so the next visit opens
straight away; **read again** applies your colour answers, **open another** starts over.

Pyodide and the PyMuPDF wheel load from jsDelivr by default; `--vendor` downloads them once from the npm
registry (no npm needed) and copies them in, so the site needs nothing from elsewhere (about 31 MB);
`--vendor DIR` copies them from a folder instead. The browser
build of PyMuPDF is 1.26, older than the one `uv` installs; the reading gives the same graph with either.
PyMuPDF is AGPL-licensed, so a public site serving it should publish its source; the app links to https://github.com/outlandnish/wired.

`wired build` and `wired servicemanual` show a progress bar too when run in a terminal.

## Engine swaps: one car from two manuals

A car with its engine bay from another year (a 2014 body with a 2017 engine, ECM and engine bay harness) is two
manuals' worth of wiring. `wired merge` builds it:

```
wired merge manuals/BRZ-wiring.pdf manuals/BRZ-2018-wiring.pdf -o out/mycar
wired boundary out/mycar/graph.json          # where the swapped harness meets the body
wired serve manuals/BRZ-wiring.pdf -o out/mycar
wired mcp out/mycar/graph.json
```

The first manual is the body, the second the engine bay (each is built into `out/<name>/` if needed; graph.json
files work too). Toyota connector codes start with their harness's letter, and two-letter joints name the two
harnesses they join (AD1: engine room main wire A to instrument panel wire D), so the cut follows the harnesses:
`--harness A,B,C,L,d` (the default) takes the engine room main wire, No. 2 engine room wire, engine wire,
transmission wire and the CPC solenoid's from the second manual, with the engine room fuses, relays and J/B
(1A..1E), the battery and the grounds on those harnesses. Each run of wire comes from the manual of the harness it
belongs to; the two meet at the joints (AD1..AD3, DA1..DA3) and at body parts the engine bay harness plugs into
(the instrument panel J/B).

`wired boundary` lists every connector cavity there that doesn't line up: a wire on one side and not the other, a
signal that ends somewhere else, the swap's own body wired differently, colours. These are the places the swap
had to be adapted (or wasn't). The second manual's pages are numbered from 1000 (1052 is its page 52); the viewer
shows them from that PDF. The repair manual data for the engine bay comes from the second manual's build, so the
ECM's per-state outputs are only modelled when that has a `.service.json` too.

## Asking Claude about the car (MCP)

`wired mcp` serves the graph to Claude Desktop or Claude Code over MCP, so you can ask "why would the centre
stop lamp be dead with the brake pressed?" and get an answer worked out from this car's wiring rather than from
memory. It runs locally, only reads, and needs Node 18 or newer; the first run installs and builds the server
(`sim/src/mcp.ts`, over the query layer in `sim/src/query.ts`) into `wired/mcp_server.js`.

Claude Code:
```
claude mcp add wired -- uv run --directory ~/dev/wired python -m wired mcp
```
Claude Desktop (Settings → Developer → Edit Config; your own paths, and `uv`'s full path from `which uv`, since
the app doesn't use your shell's PATH). Node is found on its own (nvm, Volta, fnm, asdf, mise, Homebrew); set
`"env": {"WIRED_NODE": "/path/to/node"}` if it isn't:
```json
{ "mcpServers": { "wired": { "command": "uv",
    "args": ["run", "--directory", "/Users/you/dev/wired", "python", "-m", "wired", "mcp"] } } }
```
It serves `out/graph.json` unless you give another (`wired mcp path/to/graph.json`). Tools:

| Tool | Answers |
| --- | --- |
| `find` | a device, part, fuse, relay, pin, signal name (VC2, CANH), repair-manual description, abbreviation, system or bus |
| `pin` | a pin's meaning and test values (repair manual), colours, where it goes and through what, its supply |
| `part` | a part or a whole device: location, rating, feeds, how it switches, every pin |
| `trace` | a circuit as a tree, continuing through switches, relays, fuses and diodes |
| `feed` | the chain from the battery (fuses, relay contacts, switches) and the states it's live in |
| `simulate` | a scenario (state, driver inputs, overrides, seconds): pins, energised relays and why, live fuses |
| `if_fuse_blows` | what loses power, per state |
| `system`, `network`, `car_summary`, `scenario_help`, `known_issues` | the rest |

Answers say where each fact comes from (wiring diagram, repair manual, or an assumed body ECU rule) and give pin
ids and pages to check. The viewer will use the same query layer, so it and Claude give the same answers.

## What you get

**Inspector** (`wired serve`): a local web app at http://127.0.0.1:8765
- **Search** by connector code (`A49`), name (`horn`, `ecm`), fuse/relay (`HORN NO.1`), pin (`1D-1`) or ground (`GND`).
- **Click a pin on the page** to trace its circuit: the wires light up on every page they cross, and the panel
  lists every device pin the circuit reaches, the wire colors, and the in-line/J/B connectors it passes through.
- **Component view:** every pin with its destination, function and supply class, harness/ground location
  from the legend tables, and **in car**: where the part sits (see Locations below).
- **Graph view** (the default; **Page / Graph** toggle in the toolbar): an overview of the car's systems, one box each (systems drawn on the
  same pages share a box), joined where wires run between them; click a box to open that system. Laid out
  automatically (elkjs, in a Web Worker) in well under a second.
  - One box per device (the ECM's A33–A36 are one box) with its external pins only; blocks drawn inside a
    device (the meter's diodes, LEDs, CPU) are modelled, de-duplicated across pages, not drawn as pins.
    Relay and switch pins carry their role (`coil`, `COM`, `NO`, `NC`).
  - Every wire in a view is routed; wires leaving one pin share a trunk, and a net that reaches several pins of
    one device branches at a junction dot. Wires are grey until you point at something: the whole net then shows
    its real colours.
  - **Systems** (header): pick a subsystem to see only its devices, the pins drawn on its pages and the wires
    between them; **Networks** opens a bus the same way. In page view it goes to the system's first page.
  - Clicking a pin or device opens a **focused view** of just the devices and wires behind it: **Signal**
    (its nets, followed once through switches and relays), **Power** (the feed from the battery through fuses
    and relays) or **Bus** (CAN, LIN…); a choice with nothing to show is greyed out. Devices show only the pins
    involved. A floating bar at the top left shows what's in view and the Signal / Power / Bus choice (a list
    when the part is on several buses). At the bottom right: back / forward (the browser's history, so every view
    you open is a step), zoom and fit; in page view the same spot has the page arrows and zoom. Esc goes back to
    the overview.
  - With a power state set live pins are red, grounded ones blue, live wires tinted, and devices
    with no feed dimmed.
  - **show on page** in the inspector opens the source drawing at that pin, marked.
- **Vehicle options** (header): pick A/T or M/T, with or without Smart Entry, Automatic or Manual A/C, and
  so on (19 options read from the manual), and wires for other variants are hidden from traces and the graph.
  Wires carry their option tags (`(∗2)`, `(A/T)`, `(M/T)`), resolved through each page's `∗n :` legend, and
  whole pages inherit their system's variant ("Starting (w/o Smart Entry & Start System)"); systems drawn only for
  another variant (the diagram marks such pages, e.g. Manual vs Automatic A/C) are left out of the overview and
  the Systems list.
- **Parts** (header): devices (the ECM, not A33–A36), fuses, relays and grounds. A device opens to every
  connector, each with its face and a pin table (pin, function, wire colour at the pin, where it goes).
- **Power** (header icon: state, driver inputs, overrides, what's live), a virtual power-up: pick
  OFF / ACC / ON / START and battery power is propagated through
  fusible links, fuses, relay contacts and switch positions. Relays follow the power state or your override, and
  otherwise energise when their coil sees power and ground (repeated until nothing changes). It lists
  energised relays, live fuses, powered devices and which CAN nodes have power, draws live wires red on the
  page, and marks live (●) and ground (⏚) pins. Battery-live points come from the power chart.
  - **Power states drive ECU outputs, not relays.** Each push-start relay's role comes from the ECU output
    named on its coil line: `ACCD` (D41-4) → ACC1/2, `IG1D` (D41-6) → IG1 NO.1–3, `IG2D` (D48-9) → IG2,
    and the ECM's `STA` → ST, `SSHUT` → EFI MAIN1–3, `MCR` → ETCS, `IREL` → INJ.

    | state | power-control outputs | ECM defaults |
    |---|---|---|
    | ACC | ACCD | — |
    | ON | ACCD, IG1D, IG2D | SSHUT, MCR |
    | START | IG1D, IG2D (ACC cut) | SSHUT, MCR, IREL, STA |
    | Running | ACCD, IG1D, IG2D | SSHUT, MCR, IREL (STA dropped once the ECM sees engine speed) |

    Which outputs are on in each mode is the usual Toyota logic, not shown in the EWD. Where the repair manual's
    terminal tables say otherwise, the manual wins: it has the ECM pull IREL low at IG ON and let go at idle, so
    the INJ relay is on with the ignition and off while running. Everything downstream follows from the circuit: IGS pulls in off the IG2
    fuse, IG1 NO.4 off the 10A HEATER fuse behind IG1 NO.3, and the starter only cranks once the clutch start
    switch (M/T) or P/N (A/T) closes.
  - **Supply class** of every pin, tagged in pin tables: **battery** (live with the car off), **ACC**,
    **IG** (ON and START), **START**, or **via <relay>** (live only when that relay pulls in, e.g. ECM +B via
    EFI MAIN). Worked out by simulating each power mode without the ECM defaults, so it needs nothing beyond
    the wiring diagram.
  - **Diodes** (113, mostly in the meter and lamp assemblies) are one-way two-pin parts: a feed passes anode →
    cathode, ground never passes through, and a feed stops where a net is grounded (an LED or lamp is a load).
  - **Buses**: CAN (11 nodes), LIN (Certification ECU ↔ ID Code Box ↔ steering lock; Main Body ECU ↔ power
    window master switch), the immobiliser line, the airbag sensor chain, transponder lines and the TC
    diagnostic line, each listed with which members have power. A device view lists its buses.
  - **ECU outputs**: with a service manual loaded, each ECU output follows the manual's own test values per
    power state (see *Service manual* below); without one, only the power-state outputs above are driven.
    **ECU outputs → relays** lists the ECU pins that switch a relay coil (STA, STAR, SSHUT, FAN1/2, IG1D, IG2D,
    ACCD, HRLY…); any device pin can also be driven high or low by hand from its inspector.
  - **Driver inputs** and **body ECU rules**: see below.
- One header bar: search (results drop down; Enter opens the first), the **Page / Graph** toggle, **Systems**,
  **Parts**, and icons for power (state buttons, driver inputs, time since the sim started; the state shows
  beside it), questions (count badge; a question opens as a dialog), vehicle options (count badge). The inspector button,
  before the logo, opens the inspector on the left.
  Use `←`/`→` to change page and `/` to search.
- Deep links: the graph keeps its view in the address bar (`?focus=A33-1&fview=power&state=ON`), so links share
  a view and Back steps back through it; `?page=302` (or `?view=page`) opens a page, and `?comp=RELAY:HORN` /
  `?pin=A49-2` open that part or pin. Switching between Page and Graph carries the selection across.

**CLI**
```
wired build  manual.pdf -o out [--service file]   # out/graph.json, out/edges.csv, out/components.csv
wired servicemanual repair.pdf -o file  # ECU terminal tables and terminology from a repair manual
wired validate out/graph.json           # the simulation against the repair manual's test values
wired coverage manual.pdf --graph out/graph.json  # everything drawn is in the graph
wired audit  out/graph.json             # cross-page checks (colours, faces, known manual errors)
wired diff   old.json new.json          # connections lost / gained between two builds
wired protects FUSE [--all-on]          # what loses its feed if a fuse blows
wired network                           # buses, who's on them, gateways
wired webapp site/ [--vendor [DIR]]     # the viewer as static files that read the PDF in the browser
wired mcp [out/graph.json]              # answer questions from Claude Desktop / Claude Code (MCP)
wired merge body.pdf engine.pdf -o out/mycar   # one car from two manuals (an engine swap)
wired boundary out/mycar/graph.json     # what doesn't line up where the two meet
wired query  out/graph.json RELAY:HORN  # every pin of a component and where it goes
wired query  out/graph.json A49-2       # one circuit: colors, pass-throughs, destinations, pages
wired debug  manual.pdf 302             # page302_debug.png with the extraction drawn on top
```

## How it works

The BRZ manual is a **vector** PDF, so nothing is OCR'd or guessed from pixels. Every label and stroke has exact
coordinates.

1. **Per-page extraction** (`wired/extract.py`)
   - *Wires*: thick strokes (5.1 pt colored, or the 5.13 pt white spine under striped wires); 0.85 pt
     strokes are J/B busbars and component leads. Stripes, chevrons, ovals and body outlines are filtered out.
   - *Pins*: a pin number plus the code to its right. A single letter resolves through the bold label
     (`A9(A), A10(B)`), a J/B code like `1D` or a joint code like `AD2` is used as is, and a bare number belongs to
     the nearest component body.
   - *Components*: light-blue bodies and outlined boxes, named by the nearest bold code or, for fuses and relays
     inside a J/B, by their text (`7.5A HORN NO.1` → `FUSE:HORN NO.1`).
   - *Topology*: wires break at pins and join at corners, at splice octagons and at junction dots.
     A wire that only touches the side of another wire is **not** joined (crossings are not connections).
   - *Off-page ends*: wires running into the `{` marks at a page edge, plus grounds (`GND:A7`) and splices.
2. **Stitching** (`wired/build.py`)
   - Pins have vehicle-wide IDs (`A49-2`, `3D-31`, `FUSE:HORN NO.1-2`), so the same pin drawn on 10 pages
     becomes one node automatically.
   - Facing pages are joined where a wire leaves the right edge of page *n* and enters the left edge of
     page *n+1* at the same height and in the same color.
   - Legend pages supply J/B, harness-joint and ground locations.
3. **Tracing** (`graphquery.py`, mirrored in the viewer) walks wires through splices, J/B connectors,
   harness joints and junction connectors, and stops at device pins and grounds.

## Graph format (`out/graph.json`)

| key | contents |
|---|---|
| `nodes` | `id → {kind: pin/splice/ground/offpage/end, connector, pin, ctype, func, at: [[page, x, y], …]}` |
| `edges` | `{a, b, color, kind: wire/jb/internal, page, path: [[x0,y0,x1,y1], …], cond: [[feature, present], …]}` (PDF points) |
| `components` | `id → {type, name, pins, pages, location, see_page, device}` |
| `pages` | `page → {title, system, warnings, cond, variants}` |
| `features` | option features and the values seen, e.g. `"Automatic transmission (A/T)": [false, true]` |

`edges.csv` and `components.csv` hold the same data for spreadsheets or loading into networkx, Neo4j or Gephi.

## The simulation

The power simulation has one copy, in TypeScript: `sim/src/sim.ts`, built to `wired/static/sim.js`. The viewer
loads that file, and Python (`wired/sim.py`, used by `wired validate` and the tests) runs the same file in an
embedded V8 (the `mini-racer` package), so what you see and what's checked can't drift apart. The built file is
committed, so neither the viewer nor Python needs Node. After changing the TypeScript:

```
cd sim && npm install && npm run build     # rebuilds wired/static/sim.js; `npm run check` type-checks
```

A test fails if `wired/static/sim.js` is out of step with the TypeScript (when Node and `sim/node_modules` are
there). The build-time parts (which switches the driver inputs set, the body ECU rules, the ECU rules from the
repair manual) stay in Python and land in `graph.json` as data the simulation reads.

## Service manual (optional)

`wired servicemanual <repair manual.pdf> [-o file]` reads the ECU terminal tables ("ECM terminal arrangement",
"TERMINALS OF ECU") and the terminology list into a small JSON file. Pass it to `build` / `serve` with
`--service` (or keep it next to the wiring diagram as `<manual>.service.json`). One repair manual per file: a
2014 manual matches a 2013 car; the 2017 refresh changed some electronics, so build its own.

- **Pin meanings**: each ECU pin gets the manual's symbol, description and input/output, and its test values
  ("IG ON → 10 to 13 V"), shown in the inspector. Pins with no name in the diagram get the manual's symbol;
  names that differ are listed (`graph["name_differences"]`, e.g. the manual swaps the ECM's FAN1 and FAN2).
- **ECU rules** (`ecu_rules`): a pin the manual reads as grounded "Always" is grounded inside its unit; an
  output it reads high or low per power state is driven that way (sourced if nothing in the wiring feeds it,
  sunk if the wiring pulls it up; a relay-coil output picks whichever completes its coil). Supplies (+B, BATT,
  IG, IGSW, +BM) stay inputs, and an input the manual reads drives the output at the other end of its wire.

## Checking the model against the manual

`wired validate [out/graph.json] [--option "Name=yes|no"]` turns every terminal test row the simulator can
express into an expectation and simulates it: "IG ON → A33-27 10 to 13 V", "IG ON, brake pedal depressed →
11 to 14 V", "driver's door closed → opened → 11 to 14 V → less than 1 V". It reports how many agree, sorts
disagreements into ones worth a look and ones the model can't express (an ECU's own logic), and counts what it
couldn't check (pulses, sensor voltages, conditions it can't set). Rows the ECU rules themselves come from
aren't counted. With the BRZ's M/T + push-start options: 142 of 143 checkable values agree.

**Your car**: the Vehicle options panel's **save as my car** stores your options in the decisions file; the
build, the viewer and `wired validate` use them by default.

## Driver inputs and body ECU rules

`wired/inputs.py` ties what you'd do from the seat to the diagram's switches: brake, clutch, gear, doors, light
switch and beam, dash light dimmer, map light, wipers and washer, seat heaters, turn signal, hazards, horn, front
fog, rear defogger, trunk opener and a door lock request. Cranking presses the clutch and brake; running opens
the oil pressure switch. The viewer shows them under **Driver inputs**; `wired validate` reads conditions into
them.

`wired/logic.py` holds what the body ECU (and the flasher) does with those switches: TAIL / HEAD / high beam /
flash → TAIL, H-LP and DIM relays; a door open → courtesy and room lights; turn / hazard → the flasher's lamp
lines; fog, rear defogger and lock requests → their relays; the WIPER relay (whose coil the diagram never draws)
on with the ignition. **These are assumed** (usual Toyota/Subaru behaviour, marked `"source": "assumed"`):
neither the wiring diagram nor the repair manual's tables state them. Timing (blinking, lock pulses, the
defogger timer) follows a clock (below).

## Time

The simulation can play out over time. Give it a timeline (what changed when) and a moment, and the timed rules
follow it: turn signals and hazards blink (0.8 s, half on), lock / unlock / trunk requests pulse their relay
(0.3 s), the rear defogger switches itself off after 15 minutes, and the courtesy lights stay on 15 s after a
door shuts. These timings are assumed (usual values, in `wired/logic.py`). In the viewer the clock runs by
itself: every change of power state or driver input is recorded as it happens (the power menu shows the clock,
with **restart**). Without a timeline (`wired validate`, a plain `Sim`), a timed rule acts while its condition
holds, so a blinking lamp shows lit.

```python
Sim(graph, options=car, timeline={"now": 1.5, "events": [{"t": 0, "state": "ON"},
                                                         {"t": 1, "inputs": {"turn": "left"}}]}).run()
```

## Fuses and the network

- **What a fuse protects**: `wired protects "TAIL" [--all-on] [--input lights=Tail]`, or a fuse's **If it
  blows** list in the viewer: the simulation runs with the fuse out in OFF, ACC, ON and Running, and lists every
  part that loses its feed (and in which states), with the switches as set or "with everything on". The battery's
  + terminal is the only power source once it's wired through the fusible links, so this works for the links too
  (80A MAIN takes the ECM, the ID Code Box...).
- **Network**: `wired network` lists each bus (CAN, the two LIN buses, the immobiliser line, the airbag sensor
  chain, the transponder lines, the window switches' UART link, the diagnostic line), who sits on it, and the
  gateways: units on more than one bus (the Main Body ECU is on CAN, LIN, the immobiliser line, a transponder line
  and a UART link). Only wiring is shown: what goes over each bus isn't in these manuals.
- **Wire sizes** aren't in this wiring diagram (it gives colours only), so there's no wire-size data.

## Known manual errors

`wired/errata.py` records mistakes in the manuals themselves, with the evidence: the IGS relay pin 5 wire
(W-B on p53, W-R on p63, p118 and in the 2018 manual: still asked in the viewer, with that note), connectors
D1, a1 and a2 drawn in section K with fewer cavities than are wired (the 2018 manual shows 4, 9 and 4), and the
repair manual's interior lighting table (p2955) that swaps the door switch pins. `wired audit` lists them as
known errors and `wired validate` sets those rows aside.

## Switches, relays and power states

Components whose connections depend on state are read from their symbols (`wired/behavior.py`):

- **Relays:** the coil (the helix between two leads) and the contacts (the blade hinged on one contact circle).
  A blade resting on a contact means normally closed; one near a contact means normally open. Changeovers come
  out as both, e.g. FAN NO.2 `3 → 4` NC and `3 → 5` NO, and ST CUT `3 → 4` NC. The build also records what
  drives each coil, e.g. ST relay coil ← ECM `A35-26 STA`, with its ground side through the clutch start switch
  (M/T) or the inhibitor relay (A/T).
- **Selector switches:** wipers hinged on a common terminal that sweep several contacts, and whether they're
  ganged. The ignition switch `D55` is AM1 → {ACC, IG1} and AM2 → {IG2, ST2}, ganged.
- **Key positions** (LOCK / ACC / ON / START) for a key switch come from its terminal names. They're
  marked *inferred*, so check them against the repair manual's continuity table.
- **Push-button start power states** (OFF / ACC / ON / START) drive the ECU outputs named on the ignition
  relays' coil lines (see the power state above).

- **Switch position tables.** Multi-position switches print a terminal × position table in their body, read
  directly: headlight dimmer `D50` (Flash / Low / High, and Off / Tail / Head / AUTO) and the push-start Engine
  Switch `D25` (Free / Full / Traveling).

In the inspector, a component's **Behaviour** panel shows the coil, contacts, drivers or position table, with
controls to set any relay (auto / energised / at rest), key position or switch position.
The header's power state drives them: the simulation (and the canvas's live pins) follows a relay or
switch only through the contacts closed in that state.
`wired query out/graph.json D55` prints the position table.

## Locations (sections F, G, I)

`wired/locations.py` reads the location pictures and puts every part on them:

- **Parts** (section G, "Position of Parts in …"): each connector code's label is followed along its leader
  line to the part (245 connectors on 7 pictures: engine compartment, instrument panel, body).
- **Relays and fuses** (section F): relay names and their leaders on each relay/fuse box drawing, and fuse
  slots by their rating + name (upright or turned 90°). Relays and fuses built into the instrument-panel
  J/B point at the J/B on the overview picture. All 35 relays and 64 of 65 fuses are placed.
- **Harness joints and ground points** (G, pp. 46–48): all 29 joints and 14 of 15 ground points, plus the
  section I index text ("Front Fender Apron LH").
- **ECUs and boxes** on the overview pictures (pp. 20–22) are matched by name.

In the inspector, **in car** lists each picture (box, area, kind, page); click one to open the page with a
marker on the part.

## Connector faces

Section K (Connector List) is parsed into each connector's cavity layout and housing colour (`wired/connectors.py`).
The inspector draws the face with wired cavities tinted and the selected pin highlighted; click a cavity to jump
to that pin. The build also checks every drawn pin against its face: 1,563 match, and 11 don't. Those 11 are
section K drawing errors (`D1` Option Connector, `a1`/`a2` Stereo Jack Adapter), recorded in `wired/errata.py`.

## Power distribution (section J)

- **Feed tree.** The current flow chart is parsed into parent → child feeds (Battery → 80A MAIN → HORN relay
  contacts → HORN NO.1 fuse …), joined across pages. Each fuse or relay records `fed_from`, shown in the inspector.
- **Fuse table.** Each fuse's rating, fuse box and the systems it powers.
- **Checks.** Every chart feed whose two ends are in the graph is confirmed wired (42 of 42), and every fuse →
  system pair is found on that system's pages (234 of 234). The rest start at the fusible links (140A ALT / 80A
  MAIN, which sit inside the fusible link block) or at relays no circuit page draws.
- **Unnumbered leads.** Fuses and relays drawn inside a J/B without pin numbers get leads named by side
  (`RELAY:IG1 NO.1-*p57R1`), so their contacts and coil still connect. A relay drawn that way on several pages
  has each page's coil, common and contact leads joined to the pins of the drawing its behaviour came from.
- **Fusible links** drawn inside the link block (140A ALT, 80A MAIN) are fuses of their own between the battery
  and A75-1 / A76-1.

## Cross-references and shields

- **Arrow references.** A wire that ends in an arrowhead pointing at a name ("FAN NO. 2 Relay", "Speed Sensors")
  continues on another system's page. These become `ref` nodes with the destination matched to a component;
  where the same source already reaches it on the drawn page, `reaches` holds the exact pin
  (e.g. the ECM fan output → `RELAY:FAN NO.2-2`). Otherwise the arrow's wire colour is matched against the
  target's own pin wires, and a unique match is accepted. 88 arrows resolve to a pin, and those links carry
  traces across systems.
- **Shielded cables.** Each dashed "(Shielded)" box becomes a `shield` node. Wires that cross the box are marked
  `shield`, and the dashed drain run is a `drain` edge to its pin or ground (41 shields, 39 with a drain).

## Accuracy and known gaps

These numbers are for the BRZ manual, 260 circuit pages, which build in about 5 s:
~1,950 unique pins, 390 components, ~4,400 wire segments, 668 page-edge continuations joined.

Pages checked against the drawings: 53, 54, 66, 75, 94, 99–101, 105, 106, 109, 115, 117, 144, 158, 173, 176, 186,
226, 288, 289, 302, 336, 338 (see `tests/`).

- **Loose ends: none.** Wire corners drawn only as stripes, diagonal jogs, or plain white wires drawn as two
  outline strokes are all followed.
- **Page-edge stubs:** 756 are joined to the facing page, including thin J/B busbars and junction-connector
  buses that run to the page border (IG1 NO.3's supply, the A37 bus from p109 to p110).
- **Disputed pin AD1-19:** page 154 (CAN, A/T) and page 221 (ABS/VSC) both put a wire on harness joint AD1-19,
  in different colours and to different places. Buses only count devices whose own pin is a named bus line, so
  the rear speed sensor reached through it isn't listed on CAN; the connection itself stays in the graph.
- **Option tags** are read from labels next to wires. A few variant drawings aren't labeled on every page
  (for example the ECU-B fuse's TPWS variant, or `D5-22`, labeled `ACC(∗2) KSW(∗3)`); these are recognised as
  variants or separate wires. The one colour conflict `wired audit` still lists is the IGS relay's manual error.
- **Grounds are one big net.** The ground junction connectors really do tie many ground wires together,
  so tracing a ground pin reaches most of the car. That's correct, but noisy.
- **Inside devices:** relays (coil vs contacts), switches with blades, position tables, diodes, resistors,
  bulbs and chokes (the stop lamp noise filter) are modelled. Two-pin loads (valves, heaters, motors, lamps)
  pass a feed through to whatever switches their other side. A part drawn again on another page (the meter's
  turn resistors on p167 and p326) is one part.
- **Spare outputs:** two fuse outputs (D-OP, H-LP WASHER) are drawn as stubs to nowhere; `wired coverage` lists
  them apart from gaps.

`wired coverage manual.pdf` checks that everything drawn is in the graph: harness strokes that ended up in no
wire, pin labels with no wire on their page, loose ends, then graph-wide pins with no wire, page-edge stubs that
never joined and unresolved arrows. It lists the worst pages first; start there.

`wired audit out/graph.json` cross-checks every page: the same pin should carry the same wire color on every page
it's drawn on (unless the pages are mutually exclusive variants), harness joints should have two sides, and so on.
When something looks wrong, run `wired debug manual.pdf <page>` and compare the overlay with the page.
Green rings are pins, blue are splices, orange are page-edge continuations, red are loose ends, and magenta
lines are J/B or internal traces.

## Adapting to other manuals

The constants at the top of `wired/extract.py` are where to start: `BLUE_FILL` and `GRAY_FILL` (body and J/B
colors), stroke widths, the `COLOR_CODES` table, and the code regexes (`RE_JB`, `RE_JOINT`). Run
`wired debug` on a simple single-page system first (horn, back-up lights), then a power-source page, then a
multi-page ECU system.

Scanned (raster) manuals would need a vision step that produces the same per-page JSON that
`extract_page()` returns; everything downstream would work unchanged.

## Layout

```
wired/
  extract.py     per-page vector → netlist
  build.py       stitch pages, parse legends, write graph.json + CSVs
  graphquery.py  circuit tracing + `wired query`
  server.py      local HTTP server (renders PDF pages on demand, saves your answers)
  webapp.py      `wired webapp`: the static site
  mcp.py         `wired mcp`: builds and starts the MCP server (Node)
  merge.py       `wired merge` / `wired boundary`: one car from two manuals
  static/        the viewer (index.html), sim.js, backend.js (server or in-browser), worker.js (Pyodide)
  behavior.py    relay / switch / position-table reading
  servicemanual.py  repair manual terminal tables -> <manual>.service.json
  sim.py         runs the simulation (sim/src/sim.ts, via wired/static/sim.js) from Python
  validate.py    ECU rules from the repair manual; checks against its test values
  inputs.py      driver inputs -> switch settings
  logic.py       body ECU / flasher rules (assumed)
  errata.py      known mistakes in the manuals
  audit.py, coverage.py, diff.py   checks
  debug.py       overlay renderer
sim/             the power simulation (sim.ts), the query layer (query.ts) and the MCP server (mcp.ts) in
                 TypeScript (npm run build -> wired/static/sim.js and wired/mcp_server.js)
tests/           regression tests on hand-checked BRZ pages
manuals/         your PDFs (git-ignored)
```

## Development

Most tests need the BRZ manual, so run the full suite locally before pushing:

```
wired build manuals/BRZ-wiring.pdf
uv run --extra dev pytest
cd sim && npm run build && npm run check      # after editing sim/src: commit wired/static/sim.js too
```

CI (`.github/workflows/ci.yml`) runs only what works without a manual: the type check, a check that the committed
`sim.js` matches `sim/src`, and the tests that don't need a BRZ build. Netlify (`netlify.toml`) deploys the webapp
from `main`.

## License

AGPL-3.0-or-later (see [LICENSE](LICENSE)), as required by PyMuPDF. Bundled and vendored components keep their own
licences: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Wiring diagrams and repair manuals belong to their
publishers and are not part of this project; keep them out of the repository and any hosted site.
