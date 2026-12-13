# wired

> [!WARNING]
> This is a vibe-coded rapid prototype: expect bugs. It has only been tested with Subaru BRZ / Toyota 86 wiring
> diagrams. Check anything that matters against the manual itself before you cut, splice or probe a wire.

A car wiring diagram inspector. It turns a vehicle electrical wiring diagram (EWD) PDF into one connected graph:
click any pin, connector, fuse, relay or ground and see where it goes, across every page.

Built on the 2012 Subaru BRZ / Toyota 86 manual. Other Toyota, Lexus, Scion and Toyota-built Subaru manuals use
the same conventions and may work, but are untested.

![The systems overview: one box per system, joined where wires run between them](docs/img/overview.png)

## Quick start

```
uv sync
uv run wired serve manuals/BRZ-wiring.pdf      # builds out/graph.json, opens http://127.0.0.1:8765
```

Optional: add the repair manual's ECU terminal tables (pin meanings, test values, ECU behaviour):

```
uv run wired servicemanual manuals/brz-service-manual.pdf -o manuals/BRZ-wiring.service.json
uv run wired serve manuals/BRZ-wiring.pdf --service manuals/BRZ-wiring.service.json --rebuild
```

## In the browser

`wired webapp site [--vendor]` writes the viewer as a static site (an installable PWA). You open your PDF in the
page and it's read in your browser by this same package, running in Pyodide; nothing is uploaded. The start
screen can also make a `.service.json` from a repair manual PDF. `--vendor` serves Pyodide and PyMuPDF from the
site instead of jsDelivr.

<img src="docs/img/start.png" alt="The start screen: drop a wiring diagram PDF, optionally add the repair manual" width="600">

## The viewer

- **Graph:** an overview of the car's systems; click one to see its devices and wires. Click a pin or device for
  a focused view: **Signal**, **Power** (the feed from the battery) or **Bus**. Wires are grey until you point
  at them. Back / forward step through views; the address bar holds the view, so links share it.
- **Page:** the original drawings, with the selected circuit lit on every page it crosses.
- **Inspector:** a part's pins, where each goes, wire colours, supply, location in the car and connector face.
- **Power:** a simulation of OFF / ACC / ON / START through fuses, relays and switches, with driver inputs
  (brake, doors, lights…). Live pins are red, grounded ones blue.
- **Vehicle options:** A/T or M/T, Smart Entry, A/C type and so on; parts and wires for other variants are hidden.
- **Questions:** where the manual contradicts itself (a wire drawn in two colours), for you to settle.

![The ECM's signals, with its pins and where each goes in the inspector](docs/img/signal-view.png)

![The CAN bus and its 11 devices](docs/img/bus-view.png)

## CLI

```
wired build    manual.pdf -o out [--service file]   # graph.json, edges.csv, components.csv
wired serve    manual.pdf                           # the viewer
wired webapp   site [--vendor]                      # the viewer as a static site
wired servicemanual repair.pdf -o file              # ECU terminal tables from a repair manual
wired query    out/graph.json A49-2                 # a circuit, or every pin of a part
wired protects FUSE                                 # what loses power if a fuse blows
wired network                                       # buses and who's on them
wired validate out/graph.json                       # the simulation against the repair manual's test values
wired audit / coverage / diff / debug               # checks on the extraction
wired merge    body.pdf engine.pdf -o out/mycar     # one car from two manuals (an engine swap)
wired mcp      [out/graph.json]                     # an MCP server for AI assistants
```

## MCP server

`wired mcp` is an MCP server over the graph, so an AI assistant can answer questions like "why is the stop lamp
dead with the brake pressed?" from this car's wiring. It runs locally over stdio and needs Node 18+. Point your
MCP client at:

```
uv run --directory /path/to/wired python -m wired mcp
```

Client config and the tools: [docs/mcp.md](docs/mcp.md).

## More

- [How the diagram is read](docs/extraction.md): extraction, the graph format, relays and switches, locations,
  connector faces, accuracy, adapting to other manuals, code layout
- [The simulation](docs/simulation.md): power states, ECU outputs, the repair manual, validation, driver inputs,
  timing, fuses and buses
- [Engine swaps](docs/engine-swaps.md): one car from two manuals
- [MCP server](docs/mcp.md): setup and tools

## Development

Most tests need the BRZ manual, so run the full suite locally before pushing:

```
uv run wired build manuals/BRZ-wiring.pdf
uv run --extra dev pytest
cd sim && npm run build && npm run check    # after editing sim/src; commit wired/static/sim.js
```

CI runs what works without a manual. Netlify deploys the webapp from `main` (`netlify.toml`).

## License

AGPL-3.0-or-later ([LICENSE](LICENSE)), as required by PyMuPDF; other components:
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Wiring diagrams and repair manuals belong to their publishers;
keep them out of the repo and any hosted site.
