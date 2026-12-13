# wired

> [!WARNING]
> A vibe-coded prototype: expect bugs. Only tested with Subaru BRZ / Toyota 86 wiring diagrams. Check anything that
> matters against the manual before you cut, splice or probe a wire.

A car wiring diagram inspector. It turns a wiring diagram PDF into one connected graph: click any pin, connector,
fuse, relay or ground to see where it goes.

![Systems overview](docs/img/overview.png)

## Quick start

```
uv sync
uv run wired serve manuals/BRZ-wiring.pdf
```

Optionally add the repair manual for ECU pin meanings and test values:

```
uv run wired servicemanual manuals/service-manual.pdf -o manuals/BRZ-wiring.service.json
uv run wired serve manuals/BRZ-wiring.pdf --service manuals/BRZ-wiring.service.json --rebuild
```

## In the browser

`wired webapp site` builds a static site that reads your PDF in the browser. Nothing is uploaded.

<img src="docs/img/start.png" alt="Start screen" width="600">

## Features

- **Graph:** systems, and focused views of a part's signals, power feed or bus
- **Page:** the original drawings, with the selected circuit highlighted
- **Inspector:** pins, destinations, wire colours, location and connector face
- **Power:** simulates OFF / ACC / ON / START and driver inputs
- **Vehicle options:** hides parts and wires that aren't on your car

![Signals of the ECM](docs/img/signal-view.png)

![CAN bus](docs/img/bus-view.png)

## CLI

```
wired build    manual.pdf -o out          # build the graph
wired serve    manual.pdf                 # the viewer
wired webapp   site                       # the viewer as a static site
wired servicemanual repair.pdf -o file    # read a repair manual
wired query    out/graph.json A49-2       # trace a circuit or part
wired protects FUSE                       # what a fuse powers
wired validate out/graph.json             # check against the repair manual
wired merge    body.pdf engine.pdf -o out # one car from two manuals
wired mcp                                 # MCP server
```

## MCP server

`wired mcp` lets an AI assistant answer questions about the car from its wiring. Point your MCP client at
`uv run --directory /path/to/wired python -m wired mcp`. See [docs/mcp.md](docs/mcp.md).

## Docs

[How the diagram is read](docs/extraction.md) · [The simulation](docs/simulation.md) ·
[Engine swaps](docs/engine-swaps.md) · [MCP server](docs/mcp.md)

## Development

Most tests need the BRZ manual, so run them locally before pushing:

```
uv run --extra dev pytest
cd sim && npm run build && npm run check    # after editing sim/src
```

## License

AGPL-3.0-or-later ([LICENSE](LICENSE)); see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Wiring diagrams and
repair manuals belong to their publishers; keep them out of the repo.
