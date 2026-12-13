# Asking Claude about the car (MCP)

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

Back to the [README](../README.md).
