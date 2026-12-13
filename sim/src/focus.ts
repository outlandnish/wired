/* Focused views: the few devices and wires behind one signal, one power feed or one bus, laid out on their own
   instead of the whole car. focusInput(model, car, seed, view) -> {input (for the layout worker), title, buses}.
   seed: an external pin, a device id, or a bus name (bus view) or system name (system view). */

import { CanvasModel } from "./canvas";
import { LayoutInput, layoutDevice } from "./canvas";
import { Car } from "./query";
import { Dict, uniq } from "./util";

export type FocusView = "signal" | "power" | "bus" | "system";
export interface Focus { input: LayoutInput; title: string; view: FocusView; buses: string[] }

export function focusInput(m: CanvasModel, car: Car, seed: string, view: FocusView, hops = 1): Focus {
  const devOf: Dict<string> = {}, netsOf: Dict<number[]> = {}, byId: Dict<any> = {};
  for (const d of m.devices) { byId[d.id] = d; for (const x of d.pins) devOf[x.id] = d.id; }
  const nets = m.nets.filter(n => n.ends.length > 1).map(n => n.ends);
  nets.forEach((ends, i) => ends.forEach(p => (netsOf[p] = netsOf[p] || []).push(i)));
  const isDevice = !!byId[seed], seedPins: string[] = isDevice ? byId[seed].pins.map((x: any) => x.id) : devOf[seed] ? [seed] : [];
  const buses = (car.G.buses || []).filter((b: any) => (b.pins || []).some((p: string) => seedPins.includes(p)) || b.name === seed).map((b: any) => b.name);

  const pins = new Set<string>(), used = new Set<number>();
  const take = (i: number, keep: (p: string) => boolean = () => true) => {
    const ends = nets[i].filter(keep);
    if (ends.length < 2 && !ends.some(p => pins.has(p))) return;
    used.add(i); ends.forEach(p => pins.add(p));
  };
  let title = "";

  if (view === "system") {
    // its devices, the pins drawn on its pages, and the wires between them
    const sys = m.systems.find(x => x.name === seed);
    if (sys) {
      const on = new Set(m.devices.filter(d => sys.devices.includes(d.id)).flatMap(d => d.pins.filter(x => x.systems.includes(seed)).map(x => x.id)));
      on.forEach(p => (netsOf[p] || []).forEach(i => take(i, q => on.has(q))));
      title = `${seed} · ${uniq([...pins].map(p => devOf[p])).length} devices`;
    }
  } else if (view === "bus") {
    const bus = (car.G.buses || []).find((b: any) => b.name === seed) || (car.G.buses || []).find((b: any) => buses.includes(b.name));
    if (bus) {
      const on = new Set<string>([...bus.pins, ...(bus.odd || [])].filter((p: string) => devOf[p]));
      on.forEach(p => pins.add(p));
      on.forEach(p => (netsOf[p] || []).forEach(i => take(i, q => on.has(q))));
      title = `${bus.name} · ${(bus.lines || []).join(" / ")} · ${bus.devices.length} devices`;
    }
  } else if (view === "power") {
    // the chain from the battery to each pin that has a feed: fuses, relay contacts, switches
    const chain = new Set<string>(devOf[seed] ? [devOf[seed]] : isDevice ? [seed] : []);
    const fed = seedPins.filter(p => car.supply()[p]).slice(0, 8);
    for (const p of fed) {
      const f: any = car.feed(p);
      if (f.source && devOf[f.source]) chain.add(devOf[f.source]);
      for (const h of f.through || []) { const d = m.devices.find(x => x.connectors.includes(h.part)); if (d) chain.add(d.id); }
    }
    // between chain devices; at the seed, only its fed pins (not the sensor or relay-drive wires to the same devices)
    const seedSet = new Set(seedPins), fedSet = new Set(fed);
    nets.forEach((ends, i) => {
      if (new Set(ends.map(p => devOf[p]).filter(d => chain.has(d))).size < 2) return;
      if (ends.some(p => seedSet.has(p)) && !ends.some(p => fedSet.has(p))) return;
      take(i, p => chain.has(devOf[p]) && (!seedSet.has(p) || fedSet.has(p)));
    });
    title = `Power to ${isDevice ? seed : seed + " " + (byId[devOf[seed]] || {}).name}`;
  } else {
    // the signal: the seed's nets, then through the devices at their far ends (a switch, a relay) `hops` times
    let frontier = seedPins;
    for (let h = 0; h <= hops && frontier.length; h++) {
      const before = new Set(pins);
      frontier.forEach(p => { pins.add(p); (netsOf[p] || []).forEach(i => take(i)); });
      if (h === hops) break;
      frontier = [...pins].filter(p => !before.has(p) && !seedPins.includes(p))
        .flatMap(p => { const n = car.node(p) || {}; return car.through(n.connector, p).map(o => o.pin); })
        .filter(p => devOf[p] && !pins.has(p));
    }
    title = isDevice ? `Signals of ${seed}` : `Signal from ${seed} ${(byId[devOf[seed]] || {}).name || ""}`;
  }
  if (!isDevice && devOf[seed]) pins.add(seed);

  const devices = uniq([...pins].map(p => devOf[p]).filter(Boolean));
  return {
    input: { devices: devices.map(d => layoutDevice(byId[d], pins)), nets: [...used].sort((a, b) => a - b).map(i => nets[i].filter(p => pins.has(p))).filter(n => n.length > 1) },
    title: title.trim(), view, buses,
  };
}
