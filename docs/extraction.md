# How the diagram is read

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

## Known manual errors

`wired/errata.py` records mistakes in the manuals themselves, with the evidence: the IGS relay pin 5 wire
(W-B on p53, W-R on p63, p118 and in the 2018 manual: still asked in the viewer, with that note), connectors
D1, a1 and a2 drawn in section K with fewer cavities than are wired (the 2018 manual shows 4, 9 and 4), and the
repair manual's interior lighting table (p2955) that swaps the door switch pins. `wired audit` lists them as
known errors and `wired validate` sets those rows aside.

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

Back to the [README](../README.md).
