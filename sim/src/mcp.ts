/* An MCP server over the query layer, so Claude Desktop or Claude Code can answer questions about the car from the
   graph rather than from memory:   node wired/mcp_server.js out/graph.json   (or: python -m wired mcp)

   It runs locally over stdio, reads graph.json once, and only reads: nothing it does changes the graph or your
   decisions. Built with `npm run build:mcp` into wired/mcp_server.js (committed, like sim.js). */

import { readFileSync } from "fs";
import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";
import { Car, Scenario } from "./query";

const path = process.argv[2] || "out/graph.json";
let car: Car;
try { car = new Car(JSON.parse(readFileSync(path, "utf8"))); }
catch (e) { process.stderr.write(`wired mcp: can't read the graph at ${path} (${(e as Error).message}); build it with: python -m wired build <pdf>\n`); process.exit(1); }

const MERGED = (car.G as any).merge ? ` This car is merged from two manuals: the body from ${(car.G as any).merge.base}, the engine bay (harnesses ${(car.G as any).merge.harnesses.join(", ")}) from ${(car.G as any).merge.swap}; pages 1000 and up are the engine bay manual's (1052 is its page 52). known_issues lists where the two don't line up; mention it when a question crosses between them.` : "";
const INSTRUCTIONS = `Tools for one car's wiring, read from its electrical wiring diagram (${car.G.source || "the manual"}, ${car.G.publication || ""}) and repair manual, plus a DC simulation of it.

Answer from these tools, not from general knowledge of the car: the graph is this car's wiring, with the owner's vehicle options. Start with find when you have a name rather than an id. Pins are written CONNECTOR-PIN (A23-1, the ECM is A33..A36); fuses FUSE:<name>, relays RELAY:<name>.

Say where facts come from: "wiring diagram" (drawn), "repair manual" (its pin tables and test values), "assumed" (body ECU and flasher rules added where the manuals are silent; treat as likely, not certain). Give pin ids and page numbers so the owner can check the drawing.

The simulation is DC only: live (battery voltage) / grounded / no power. It doesn't model sensor voltages, bus traffic or PWM; use the repair manual's test values for those.${MERGED}`;

const server = new McpServer({ name: "wired", version: "0.1.0" }, { instructions: INSTRUCTIONS });

const scenario = {
  state: z.enum(["OFF", "ACC", "ON", "START", "RUN"]).optional().describe("power state; RUN is the engine running"),
  inputs: z.record(z.string(), z.string()).optional().describe('driver inputs by id, e.g. {"brake":"pressed","lights":"Head"}; see scenario_help'),
  overrides: z.record(z.string(), z.string()).optional().describe('by hand: {"RELAY:HORN":"on","FUSE:STOP":"blown","A22":"pressed","drive:A35-11":"low"}'),
  options: z.record(z.string(), z.boolean()).optional().describe("vehicle options; leave out to use the owner's car"),
};
const reply = (x: unknown) => ({ content: [{ type: "text" as const, text: JSON.stringify(x, null, 1) }] });
const ro = { readOnlyHint: true, openWorldHint: false };

server.registerTool("car_summary", {
  title: "Car summary", annotations: ro,
  description: "Which manual this is, counts, the owner's vehicle options, and the list of systems (wiring diagram sections).",
}, async () => reply(car.summary()));

server.registerTool("find", {
  title: "Find", annotations: ro,
  description: "Look up anything by name or id: devices (\"ECM\"), parts and connectors (\"A22\", \"stop light\"), fuses and relays, pins by id or signal name (\"VC2\", \"CANH\"), pins by repair-manual description (\"pedal position\"), abbreviations, systems and buses.",
  inputSchema: { query: z.string() },
}, async ({ query }) => reply(car.find(query)));

server.registerTool("pin", {
  title: "Pin", annotations: ro,
  description: "One pin: its unit and signal name, what the repair manual says (meaning, input/output, test values with conditions and pages), wire colours, every pin its wires end at (with their names), connectors and joints on the way, pages, and its supply (battery, ACC, IG, START, or behind a relay).",
  inputSchema: { pin: z.string().describe("CONNECTOR-PIN, e.g. A23-1 or FUSE:STOP-1"), options: scenario.options },
}, async ({ pin, options }) => reply(car.pin(pin, { options })));

server.registerTool("part", {
  title: "Part or device", annotations: ro,
  description: "A connector, fuse, relay, ground or switch by id, or a whole device by name (\"ECM\", \"Main Body ECU\"): location, rating and fuse box, what feeds it and which systems it powers, how it switches (relay contacts and coil, switch contacts, key or selector positions), and every pin with its name, supply and destinations.",
  inputSchema: { id: z.string(), options: scenario.options },
}, async ({ id, options }) => reply(car.part(id, { options })));

server.registerTool("trace", {
  title: "Trace a circuit", annotations: ro,
  description: "Where a pin's wires go, as a tree, continuing through switches, relays, fuses, diodes, chokes and loads up to `hops` times, with when each one passes the signal (\"when energised\", \"in ON\", \"when pressed\").",
  inputSchema: { pin: z.string(), hops: z.number().int().min(0).max(3).default(1), options: scenario.options },
}, async ({ pin, hops, options }) => reply(car.trace(pin, hops, { options })));

server.registerTool("feed", {
  title: "Where the power comes from", annotations: ro,
  description: "The chain from the battery to a pin: fusible links, fuses, relay contacts and switches on the way (shortest path), and the power states the pin is live in under the given scenario.",
  inputSchema: { pin: z.string(), ...scenario },
}, async ({ pin, ...s }) => reply(car.feed(pin, s as Scenario)));

server.registerTool("simulate", {
  title: "Simulate", annotations: ro,
  description: "Run the DC simulation for a scenario: whether given pins are live, grounded or unpowered; which relays are energised and why; which body ECU rules act (marked assumed); live fuses; powered devices. `seconds` plays timed rules (turn signal blink 0.8 s, lock pulse 0.3 s, defogger 15 min, courtesy light hold 15 s) that long after the state and inputs were set.",
  inputSchema: { ...scenario, pins: z.array(z.string()).optional().describe("pins to report"), seconds: z.number().min(0).optional() },
}, async ({ pins, ...s }) => reply(car.simulate(s as Scenario, pins || [])));

server.registerTool("if_fuse_blows", {
  title: "If a fuse blows", annotations: ro,
  description: "What loses its feed when a fuse blows, per power state (OFF, ACC, ON, RUN), including parts behind relays it feeds. everything_on uses every switch and driver input on; otherwise the given inputs.",
  inputSchema: { fuse: z.string().describe("FUSE:STOP or STOP"), everything_on: z.boolean().default(false), inputs: scenario.inputs, options: scenario.options },
}, async ({ fuse, everything_on, inputs, options }) => reply(car.ifBlown(fuse, { inputs, options }, everything_on)));

server.registerTool("system", {
  title: "System", annotations: ro,
  description: "A wiring diagram system (\"Stop Light\", \"Engine Control\", \"Horn\"): its pages, devices, fuses, relays and grounds.",
  inputSchema: { name: z.string() },
}, async ({ name }) => reply(car.system(name)));

server.registerTool("network", {
  title: "Network", annotations: ro,
  description: "The communication buses (CAN, LIN, UART, diagnostic, immobiliser...), the units on each, and the units on more than one (gateways).",
}, async () => reply(car.network()));

server.registerTool("scenario_help", {
  title: "Scenario settings", annotations: ro,
  description: "The power states, driver inputs with their settings, override forms, and the owner's vehicle options: what simulate, feed and if_fuse_blows accept.",
}, async () => reply(car.inputs()));

server.registerTool("known_issues", {
  title: "Known issues", annotations: ro,
  description: "Where the model is uncertain: names that differ between the wiring diagram and the repair manual, colour conflicts not yet answered, the assumed body ECU rules, and for a car merged from two manuals (an engine swap), every pin where the swapped harness meets the body and doesn't line up.",
}, async () => reply(car.known_issues()));

server.connect(new StdioServerTransport()).then(() => process.stderr.write(`wired mcp: serving ${path}\n`));
