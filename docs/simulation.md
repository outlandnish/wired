# The simulation

## Power in the viewer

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

Back to the [README](../README.md).
