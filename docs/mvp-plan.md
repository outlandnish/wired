# Canvas MVP: build plan and handoff

Design doc (information hierarchy, interaction model, MVP scope):
https://claude.ai/artifact/PaieQSFuG25ANf9M1P8mmk

## Goal

One end-to-end path on the 2014 BRZ, in both `wired serve` and the static webapp:
load the diagram from the library, see the whole car on one canvas, focus a system,
set configuration and ignition state, see what is powered, open a part's pinout,
follow a wire, and jump to the source page.

This replaces the schematic view's breadcrumb drill-down. The page view stays, as a
secondary "source" view.

## What exists today (read before starting)

- **Viewer:** vanilla JS in one file, `wired/static/index.html` (~1,440 lines), with
  `d3.min.js` vendored. Modes: page view (`#page`) and schematic (`#schem`,
  `renderSchematic()` with `nav.stack` breadcrumbs). Right panel `#insp` is the inspector.
- **Backends:** `wired/static/backend.js` gives one interface for `wired serve` and the
  in-browser build (`worker.js`, Pyodide + PyMuPDF). Storage is IndexedDB / localStorage.
  `wired/webapp.py` copies static files into the site; add any new static file there and to
  the allow-list in `wired/server.py` (line ~77).
- **Simulation and queries:** TypeScript in `sim/src/` (`sim.ts`, `query.ts`), bundled by
  `npm run build` in `sim/` to `wired/static/sim.js` (global `WiredSim`) and to the MCP server.
  Python runs the same bundle through V8 (`wired/sim.py`). New shared logic goes here.
- **Graph (`out/BRZ-wiring/graph.json`):** `components` (760: 480 parts, 67 fuses, 35 relays,
  29 joints, 15 grounds, 12 junctions, 10 J/B), `nodes` (pins, splices, offpage refs…),
  `edges` (wires with colour, page and path), `pages` (each with a `system` title),
  `features` (18 vehicle options), `inputs` (21 driver inputs), `buses`, `network`.
- **Systems:** each page's `system` is the manual's section title. Several systems can share
  one title, joined with ` / ` (43 distinct titles). A component lists its `pages`, so its
  systems are the union of its pages' systems. Parts like the ECM belong to many systems.
- **Already built, reuse rather than rebuild:** vehicle options panel (`#opts`), power state
  selector (`#stateSel`: OFF / ACC / ON / START / Running), driver inputs, overrides, the
  component pin table, search (`#q`), deep links (`?comp=`, `?pin=`, `?page=`).

## Decisions

- **Layout:** automatic, with elkjs, run in a Web Worker. Vendor it like d3 (no CDN at run
  time). Cache positions in IndexedDB keyed by graph hash + layout version, so a part never
  moves when a system is focused and a reload doesn't re-run layout.
- **Systems:** from page section titles, split on ` / `. Keep variant qualifiers in the name
  (`Starting (w/ Smart Entry & Start System)`); the selected options hide systems that don't apply.
- **Configuration and state:** the existing options, power state and driver inputs move into one
  state panel. No new simulation work.
- **Renderer:** start with SVG through d3 plus level-of-detail culling (parts as outlines when
  zoomed out, pins only when zoomed in, only what's in view). Switch to canvas rendering only if
  M2's performance check fails.
- **Devices, not connectors (revised after M2):** one box per device. A device's connectors
  (ECM: A33–A36) and blocks drawn inside it ("Diode in Combination Meter Assembly") merge into
  one box, with pins grouped by connector. All pin-to-pin connections are drawn, including
  between subsystems.
- **Two layouts, compared before choosing (revised after M2):** "Subsystem regions" (each page
  title's devices together, devices drawn under 3+ titles in a central shared band) and
  "Connection map" (one layout of the whole car). Toggle in the toolbar.
- **Highlight, never move the camera (revised after M2):** selecting a subsystem highlights its
  devices, pins and wires and dims the rest. Zoom stays with the user.

## Status (2026-12-13)

M0–M7 done, with these changes from the plan as written:
- Devices, not connectors; external pins only, internal blocks modelled in `inside` and de-duplicated across pages.
- The whole-car canvas is an overview of systems (boxes joined where wires run between them, laid out in
  well under a second). Device-level drawing happens only in focused views (system, signal, power, bus), so
  there's no whole-car device layout or layout cache.
- Selection: clicking opens a focused view (signal, power, bus) of just the devices and wires involved; idle
  wires are grey, hover colours a net.
- M4's "power flow for the focused system" is the focused Power view.

## Milestones

Each milestone is one commit with tests passing (`uv run pytest`; `npm run check` in `sim/`).

### M0. Canvas model (sim/src/canvas.ts)
Derive from graph.json:
- `systems`: name, pages, member component ids.
- `parts`: id, name, type, pins, systems, home system (the one with most of its pages).
- `links`: pin to pin, collapsing splices, offpage refs, braces and shields; each link keeps
  its colours, pages and the joints / J/B pins it passes through (`via`).
Export it from `WiredSim`. Test from Python through the V8 bundle, like `test_sim_bundle.py`:
every wire edge is covered by some link, no link touches a splice or ref node, and known
connections hold (pick a few pins from `test_brz_pages.py`).

### M1. Layout worker
`wired/static/layout.worker.js`: elkjs layered layout of parts (pins as ports, sides from
pin direction where known), clustered by home system. Return positions; cache in IndexedDB.
Measure layout time on the BRZ and record it in the commit message.

### M2. Canvas view
New mode beside page view, replacing schematic: pan, zoom, level of detail. Done when the
whole BRZ renders and pans and zooms smoothly on a laptop. If not, move drawing to canvas here.

### M3. System list and focus
Left panel lists systems (hide ones the selected options exclude). Picking one highlights it
and dims everything outside it: devices, pins and wires. The camera doesn't move. A device in
many systems lights only its pins that belong to that system. Esc or the chip clears it.
(Done with the post-M2 rework.)

### M4. State panel and power
One panel: configuration summary (from `#opts`) at the top, power state, driver inputs.
Powered pins and parts light up, unpowered dim, using the existing simulation. A toggle draws
the power flow (feed chain from the battery) for the focused system only. State changes never
move the camera.

### M5. Part sidebar and wire following
Click a part or pin: the inspector shows the full pinout (reuse the component pin table),
powered state per pin, and service-manual values where present. Clicking a connection pans to
the other end and selects it.

### M6. Source view, history, search
- "Show on page" from a part or pin opens the page view zoomed to it and highlighted.
- Focus, selection and state live in the URL (`?focus=…&sel=…&state=…`), pushed to browser
  history, so Back returns to the previous view. Old deep links keep working.
- Search jumps to and selects a result on the canvas.

### M7. Cleanup
Remove the breadcrumb schematic (or leave it behind a flag if anything still depends on it),
update README "What you get", and check the static webapp end to end with `--vendor`.

## Done when

- [ ] The BRZ diagram loads from the library; a reload opens it without parsing or layout again.
- [ ] The whole-car canvas renders and stays responsive while zooming and panning.
- [ ] Focusing any system zooms to it, and no part changes position.
- [ ] Changing options, power state or inputs updates what is powered, matching `WiredSim`.
- [ ] Every part's pinout matches the existing component view.
- [ ] "Show on page" lands on the right spot for a sample of parts and pins.
- [ ] Browser Back undoes focus and selection changes.

## Out of scope

Chat in the viewer, fault simulation UI, network lens, key-off draw, physical location,
symptom entry, preprocessed bundles, library export / import.

## Open questions

- Clustering: parts in many systems (ECM, Main Body ECU, J/Bs) get one home cluster. If the
  canvas reads badly, try placing shared hubs in a central band between clusters.
- Should joints and J/B pass-throughs be drawn on the canvas, or only listed in `via`?
