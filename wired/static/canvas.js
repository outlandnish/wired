/* The canvas: an overview of the car's systems (boxes joined where wires run between them), or a focused view of the
   devices and wires behind one system, signal, power feed or bus, laid out by layout.worker.js and drawn with d3.
   Canvas.mount(el, graph, {colour, onDevice, onPin, onFocus}, options); options(o): the car's options changed;
   focus(seed, view) / unfocus(); select(pinOrDeviceId); power(simResult | null). */
const Canvas = (() => {
  const LOD = { names: 0.45, pins: 0.85 };       // zoom scale names and pins appear at
  const MARGIN = 200, FIT_PAD = 48;
  const fitText = (s, w, px) => s.length * px <= w ? s : s.slice(0, Math.max(1, Math.floor(w / px) - 1)) + "…";
  let el, hooks, graph, model, car, svg, scene, zoom, badge;
  let overview = null, overviewKey = "", focused = null, layout = null, opts = {};
  let sim = null;                                 // a simulation result: {live, gnd} (pin id sets), or null
  let t = d3.zoomIdentity, raf = 0, selected = null, selectedDevice = null;
  let devPins = {}, deviceOf = {}, linkOf = {}, systemOf = {}, pinIds = new Set();      // deviceOf: pin or connector id -> device
  let boxes = [], links = [], devices = [], wires = [], junctions = [], pinsOf = {}, pinNets = {}, hoverNets = new Set(), hoverBox = null;

  const visible = (b, v) => b.x < v.x1 && b.x + b.w > v.x0 && b.y < v.y1 && b.y + b.h > v.y0;
  const bbox = pts => {
    const xs = pts.map(q => q[0]), ys = pts.map(q => q[1]), x = Math.min(...xs), y = Math.min(...ys);
    return { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y };
  };

  async function mount(target, g, h, options) {
    el = target; hooks = h; graph = g;
    model = WiredSim.canvasModel(g);
    car = WiredSim.car(g);
    for (const l of model.links) linkOf[l.a + "|" + l.b] = linkOf[l.b + "|" + l.a] = l;
    for (const s of model.systems) systemOf[s.name] = s;
    pinIds = new Set(model.devices.flatMap(d => d.pins.map(x => x.id)));
    for (const d of model.devices) {
      devPins[d.id] = d.pins.map(x => x.id);
      for (const id of [...d.connectors, ...d.pins.map(x => x.id), ...d.inside.flatMap(b => b.drawings)]) deviceOf[id] = d.id;
    }
    badge = d3.select(el).append("div").attr("class", "cvstatus");
    svg = d3.select(el).insert("svg", ".cvstatus").attr("class", "cv");
    scene = svg.append("g");
    for (const c of ["links", "systems", "wires", "junctions", "devices", "pins"]) scene.append("g").attr("class", c);
    zoom = d3.zoom().scaleExtent([0.02, 2.5]).on("zoom", ev => { t = ev.transform; scene.attr("transform", t); schedule(); });
    svg.call(zoom).on("dblclick.zoom", null);
    svg.on("click", ev => { if (ev.target === svg.node()) hooks.onDevice(null); });
    new ResizeObserver(schedule).observe(el);
    await setOptions(options);
  }

  /* the overview: one box per system (sized by its devices), laid out by force; redone when the options change
     which systems apply */
  async function setOptions(options) {
    opts = options || {};
    if (focused) focus(focused.seed, focused.isGroup ? undefined : focused.view);   // wires for another variant go
    const o = WiredSim.systemsOverview(model, graph, opts);
    const key = o.boxes.map(b => b.id).join("|");
    if (key === overviewKey) return;
    overviewKey = key;
    const size = b => ({ w: Math.round(230 + Math.sqrt(b.devices.length) * 20), h: Math.round(90 + Math.sqrt(b.devices.length) * 10) });
    const r = await Backend.layout({ boxes: o.boxes.map(b => ({ id: b.id, ...size(b) })), links: o.links }, "overview");
    overview = { ...o, layout: r.layout, ms: r.ms };
    if (!focused) showOverview();
  }

  function showOverview() {
    layout = overview.layout;
    clear();
    boxes = overview.boxes.map(b => ({ ...b, ...layout.boxes[b.id] }));
    const at = Object.fromEntries(boxes.map(b => [b.id, b]));
    const mid = b => [b.x + b.w / 2, b.y + b.h / 2];
    links = overview.links.map(l => ({ ...l, id: l.a + "|" + l.b, p: mid(at[l.a]), q: mid(at[l.b]) }));
    badge.text(`${boxes.length} systems · layout ${overview.ms} ms`);
    fit();
  }

  /* a focused view: only the devices and wires behind one system, bus, signal or power feed, laid out on their own.
     seed: a system or bus name, a pin, or a device or connector */
  async function focus(seed, view = focused && (focused.view === "signal" || focused.view === "power") ? focused.view : "signal") {
    if (!overview) return;
    const group = (graph.buses || []).some(b => b.name === seed) ? "bus" : systemOf[seed] ? "system" : null;
    const isGroup = !!group;
    const id = isGroup || pinIds.has(seed) ? seed : deviceOf[seed] || deviceOf[(graph.nodes[seed] || {}).connector] || seed;
    const f = WiredSim.focusInput(model, car, id, group || view, 1, opts);
    if (!f.input.devices.length) return;
    const r = await Backend.layout(f.input, "focus");
    focused = { seed: id, view: f.view, title: f.title, buses: f.buses, feeds: f.feeds, isGroup };
    pinNets = netNumbers(f.input);
    hooks.onFocus(focused);
    showFocus(r.layout);
    const alone = f.view === "power" && f.input.devices.length === 1;
    badge.text(alone ? "no feed from the battery: a signal, sensor or ground pin" : `${f.input.devices.length} devices · layout ${r.ms} ms`);
    select(isGroup ? null : id);
  }
  function unfocus() {
    if (!focused) return;
    focused = null;
    hooks.onFocus(null);
    showOverview();
  }

  function showFocus(l) {
    layout = l;
    clear();
    devices = model.devices.filter(d => layout.devices[d.id]).map(d => {
      const pins = d.pins.filter(x => layout.ports[x.id]);
      const top = pins.some(x => layout.ports[x.id].side === "N") ? layout.band : 0;      // pins along the top: name below them
      return { ...d, ...layout.devices[d.id], pins, more: d.pins.length - pins.length, top, label: fitText(d.name, layout.devices[d.id].w - 12, 4.6) };
    });
    for (const d of devices) {
      pinsOf[d.id] = d.pins.map(x => {
        const port = layout.ports[x.id], room = port.side === "N" || port.side === "S" ? layout.band - 8 : d.w / 2 - 10;
        return { ...x, ...port, label: fitText(WiredSim.pinLabel(x, d.connectors.length > 1), room, 4.3) };
      });
    }
    // a junction stands for the pins it branches to
    const pinsAt = id => layout.junctions[id] ? layout.junctions[id].pins : [id];
    wires = layout.routes.map((r, i) => {
      const as = pinsAt(r.a), bs = pinsAt(r.b), ends = [...as, ...bs];
      const link = as.flatMap(a => bs.map(b => linkOf[a + "|" + b])).find(Boolean) || { colours: [] };
      return { id: i, net: r.net, ends, d: "M" + r.points.join("L"), colour: hooks.colour(link.colours[0]), ...bbox(r.points) };
    });
    junctions = Object.entries(layout.junctions).map(([id, j]) => ({ id, ...j, w: 0, h: 0 }));
    fit();
  }

  function clear() {
    boxes = []; links = []; devices = []; wires = []; junctions = [];
    hoverNets = new Set(); hoverBox = null;
    for (const c of ["links", "systems", "wires", "junctions", "devices", "pins"]) scene.select("." + c).selectAll("*").remove();
  }

  function fit() {
    const W = el.clientWidth, H = el.clientHeight;
    const k = Math.min((W - 2 * FIT_PAD) / Math.max(layout.w, 1), (H - 2 * FIT_PAD) / Math.max(layout.h, 1), 1.5);
    svg.call(zoom.transform, d3.zoomIdentity.translate((W - layout.w * k) / 2, (H - layout.h * k) / 2).scale(k));
  }

  function schedule() { if (!raf) raf = requestAnimationFrame(() => { raf = 0; draw(); }); }

  // pin -> the net numbers of the focused layout; a device: every net of its pins (every branch, past junctions)
  function netNumbers(inp) { const by = {}; inp.nets.forEach((ends, i) => ends.forEach(p => (by[p] ||= []).push(i))); return by; }
  const netsOf = (id, isPin) => !id ? new Set() : new Set((isPin ? [id] : (devPins[id] || [])).flatMap(p => pinNets[p] || []));
  const live = ids => !!sim && ids.some(p => sim.live.has(p));
  const powered = id => live(devPins[id]) && devPins[id].some(p => sim.gnd.has(p));

  function draw() {
    if (!layout) return;
    const k = t.k, [x0, y0] = t.invert([-MARGIN, -MARGIN]), [x1, y1] = t.invert([el.clientWidth + MARGIN, el.clientHeight + MARGIN]);
    const v = { x0, y0, x1, y1 };
    svg.classed("far", k < LOD.names).classed("sim", !!sim);

    // overview: links under boxes; pointing at a box brings out its links
    scene.select(".links").selectAll("line").data(links, d => d.id)
      .join("line").attr("x1", d => d.p[0]).attr("y1", d => d.p[1]).attr("x2", d => d.q[0]).attr("y2", d => d.q[1])
      .style("stroke-width", d => `${1 + Math.log2(d.n) * 1.5}px`).classed("on", d => d.a === hoverBox || d.b === hoverBox);
    scene.select(".systems").selectAll("g").data(boxes, d => d.id)
      .join(enter => enter.append("g").attr("class", "system")
        .call(g => g.append("rect").attr("x", d => d.x).attr("y", d => d.y).attr("width", d => d.w).attr("height", d => d.h).attr("rx", 8))
        .call(g => g.append("text").attr("class", "name").attr("x", d => d.x + d.w / 2).attr("y", d => d.y + d.h / 2 - 2)
          .text(d => fitText(d.systems[0] + (d.systems.length > 1 ? ` +${d.systems.length - 1}` : ""), d.w - 20, 11.5)))
        .call(g => g.append("text").attr("class", "count").attr("x", d => d.x + d.w / 2).attr("y", d => d.y + d.h / 2 + 22).text(d => `${d.devices.length} devices`))
        .call(g => g.append("title").text(d => d.systems.join("\n")))
        .on("click", (ev, d) => { ev.stopPropagation(); focus(d.systems[0]); })
        .on("mouseenter", (ev, d) => { hoverBox = d.id; schedule(); }).on("mouseleave", () => { hoverBox = null; schedule(); }))
      .classed("near", d => !!hoverBox && links.some(l => (l.a === hoverBox && l.b === d.id) || (l.b === hoverBox && l.a === d.id)))
      .classed("powered", d => !!sim && d.devices.some(powered));

    // focused view: idle wires are one quiet grey; the nets under the pointer show their real colours
    const shownWires = wires.filter(w => visible(w, v)).map(w => [w, hoverNets.has(w.net)]);
    shownWires.sort((a, b) => a[1] - b[1]);                   // coloured on top
    scene.select(".wires").selectAll("path").data(shownWires, d => d[0].id)
      .join("path").attr("d", d => d[0].d).style("stroke", d => d[1] ? d[0].colour : null)
      .classed("on", d => d[1]).classed("live", d => live(d[0].ends))
      .order();
    scene.select(".junctions").selectAll("circle").data(junctions.filter(j => visible(j, v)), d => d.id)
      .join("circle").attr("cx", d => d.x).attr("cy", d => d.y).attr("r", 2.4)
      .classed("on", j => wires.some(w => w.ends.some(p => j.pins.includes(p)) && hoverNets.has(w.net)));

    const shown = devices.filter(d => visible(d, v));
    scene.select(".devices").selectAll("g").data(shown, d => d.id)
      .join(enter => enter.append("g").attr("class", "device")
        .call(g => g.append("rect").attr("x", d => d.x).attr("y", d => d.y).attr("width", d => d.w).attr("height", d => d.h).attr("rx", 3))
        .call(g => g.append("text").attr("class", "name").attr("x", d => d.x + 6).attr("y", d => d.y + d.top + 14).text(d => d.label))
        .call(g => g.append("text").attr("class", "conn").attr("x", d => d.x + 6).attr("y", d => d.y + d.top + 25).text(d => fitText(d.connectors.join(" "), d.w - 12, 5.4)))
        .call(g => g.filter(d => d.more > 0).append("text").attr("class", "conn").attr("x", d => d.x + 6).attr("y", d => d.y + d.h - 5).text(d => `+${d.more} more pins`))
        .on("click", (ev, d) => { ev.stopPropagation(); hooks.onDevice(d); })
        .on("mouseenter", (ev, d) => setHover(netsOf(d.id, false))).on("mouseleave", () => setHover(null)))
      .classed("on", d => d.id === selectedDevice)
      .classed("powered", d => !!sim && powered(d.id))
      .classed("dead", d => !!sim && !live(devPins[d.id]));

    const pins = k >= LOD.pins ? shown.flatMap(d => pinsOf[d.id]) : [];
    scene.select(".pins").selectAll("g").data(pins, d => d.id)
      .join(enter => enter.append("g").attr("class", "pin")
        .call(g => g.append("circle").attr("cx", d => d.x).attr("cy", d => d.y).attr("r", 2.6))
        .call(g => g.append("text").text(d => d.label).attr("text-anchor", d => d.side === "E" ? "end" : "start")
          .attr("transform", d => d.side === "N" ? `translate(${d.x + 2.5},${d.y + 5}) rotate(90)` : d.side === "S" ? `translate(${d.x + 2.5},${d.y - 5}) rotate(-90)`
            : `translate(${d.x + (d.side === "E" ? -5 : 5)},${d.y + 3})`))
        .on("click", (ev, d) => { ev.stopPropagation(); hooks.onPin(d.id); })
        .on("mouseenter", (ev, d) => setHover(netsOf(d.id, true))).on("mouseleave", (ev, d) => setHover(netsOf(deviceOf[d.id], false))))
      .classed("on", d => d.id === selected)
      .classed("live", d => !!sim && sim.live.has(d.id)).classed("gnd", d => !!sim && sim.gnd.has(d.id));
  }

  function select(id) {
    selected = id;
    selectedDevice = id && (deviceOf[id] || deviceOf[(graph.nodes[id] || {}).connector] || id);     // a block's pin: its device
    schedule();
  }
  // what's powered: a simulation result (WiredSim.simulate) or null; never moves the view
  function power(r) { sim = r ? { live: r.live, gnd: r.gnd } : null; schedule(); }
  function setHover(nets) { hoverNets = nets || new Set(); schedule(); }

  return {
    mount, select, focus, unfocus, power, options: setOptions, fit,
    zoomBy: f => svg.transition().duration(200).call(zoom.scaleBy, f),
    get focused() { return focused; },
    get ready() { return !!overview; },
    get systems() { return model ? model.systems : []; },
  };
})();
