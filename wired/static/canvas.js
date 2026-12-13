/* The whole-car canvas: WiredSim.canvasModel laid out by layout.worker.js, drawn as SVG with d3.
   Canvas.mount(el, graph, {colour, onDevice, onPin, onFocus}, mode); select(pinOrDeviceId); highlight(systemName | null);
   focus(seed, view) / unfocus(): a focused view of one signal, power feed or bus; power(simResult | null). */
const Canvas = (() => {
  const LOD = { wires: 0.1, names: 0.45, pins: 0.85 };       // zoom scale each layer appears at
  const MARGIN = 200, FIT_PAD = 48, FIT_MAX = 1.5, SUMMARY_PX = 320;     // a region narrower on screen: a summary card
  const fitText = (s, w, px) => s.length * px <= w ? s : s.slice(0, Math.max(1, Math.floor(w / px) - 1)) + "…";
  let el, hooks, graph, model, car, input, mainLayout, focused = null, layout, svg, scene, zoom, badge, labels;
  let sim = null;                                 // a simulation result: {live, gnd} (pin id sets), or null
  let t = d3.zoomIdentity, raf = 0, selected = null, selectedDevice = null, pinSelected = false, lit = null;
  let pinNets = {}, mainNets = {}, devPins = {}, devices = [], wires = [], junctions = [], bundles = [], summarised = new Set(), pinsOf = {}, deviceOf = {}, linkOf = {}, systemOf = {}, pinIds = new Set();      // deviceOf: pin or connector id -> device

  const visible = (b, v) => b.x < v.x1 && b.x + b.w > v.x0 && b.y < v.y1 && b.y + b.h > v.y0;
  const bbox = pts => {
    const xs = pts.map(q => q[0]), ys = pts.map(q => q[1]), x = Math.min(...xs), y = Math.min(...ys);
    return { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y };
  };
  async function mount(target, g, h, mode) {
    el = target; hooks = h; graph = g;
    progress(STEPS[0]);
    await new Promise(requestAnimationFrame);                 // let it show before the model blocks the page
    model = WiredSim.canvasModel(g);
    for (const l of model.links) linkOf[l.a + "|" + l.b] = linkOf[l.b + "|" + l.a] = l;
    for (const s of model.systems) systemOf[s.name] = { devices: new Set(s.devices), pages: new Set(s.pages) };
    pinIds = new Set(model.devices.flatMap(d => d.pins.map(x => x.id)));
    input = WiredSim.layoutInput(model);
    mainNets = netNumbers(input);
    pinNets = mainNets;
    for (const d of model.devices) {
      devPins[d.id] = d.pins.map(x => x.id);
      for (const id of [...d.connectors, ...d.pins.map(x => x.id), ...d.inside.flatMap(b => b.drawings)]) deviceOf[id] = d.id;
    }
    car = WiredSim.car(g);
    badge = d3.select(el).append("div").attr("class", "cvstatus");
    svg = d3.select(el).insert("svg", ".cvstatus").attr("class", "cv");
    scene = svg.append("g");
    for (const c of ["bundles", "clusters", "wires", "junctions", "devices", "pins"]) scene.append("g").attr("class", c);
    labels = d3.select(el).insert("div", ".cvstatus").attr("class", "cvlabels");
    zoom = d3.zoom().scaleExtent([0.02, 2.5]).on("zoom", ev => { t = ev.transform; scene.attr("transform", t); schedule(); });
    svg.call(zoom).on("dblclick.zoom", null);
    svg.on("click", ev => { if (ev.target === svg.node()) hooks.onDevice(null); });
    new ResizeObserver(schedule).observe(el);
    await relayout(mode);
    Backend.layout(input, mode === "map" ? "regions" : "map").catch(() => {});     // warm the other mode's cache
  }

  /* loading steps: done ones ticked, the current one spinning (ELK reports no progress within a step) */
  const STEPS = ["Reading the wiring", "Placing devices", "Routing every wire"];
  function progress(step) {
    const box = d3.select(el).selectAll(".cvprogress").data(step ? [0] : []).join("div").attr("class", "cvprogress");
    const at = STEPS.indexOf(step);
    box.selectAll("div").data(STEPS).join("div")
      .attr("class", (d, i) => i < at ? "done" : i === at ? "now" : "todo")
      .html((d, i) => `<span class="mark"></span>${d}${i === STEPS.length - 1 && i === at ? " <small>(first time only)</small>" : ""}`);
  }

  let want = null;
  // cached: show it. Otherwise show the skeleton (regions laid out alone, ~1 s) until every wire is routed.
  async function relayout(mode) {
    want = mode;
    let r = await Backend.layout(input, mode, true);
    if (want !== mode) return;                 // switched again while this one ran
    if (!r.layout) {
      progress(STEPS[1]);
      const sk = await Backend.layout(input, "skeleton");
      if (want !== mode) return;
      show(sk.layout, true);
      progress(STEPS[2]);
      r = await Backend.layout(input, mode);
      if (want !== mode) return;
    }
    progress(null);
    mainLayout = r.layout;
    focused = null;
    pinNets = mainNets;
    hooks.onFocus(null);
    show(r.layout, false);
    badge.text(r.cached ? "layout from cache" : `layout ${r.ms} ms`);
  }

  /* a focused view: only the devices and wires behind one signal, power feed or bus, laid out on their own.
     seed: a pin, a device or connector, or a bus name */
  async function focus(seed, view = focused && focused.view !== "bus" ? focused.view : "signal") {
    if (!mainLayout) return;
    const isBus = (graph.buses || []).some(b => b.name === seed);
    const id = isBus || pinIds.has(seed) ? seed : deviceOf[seed] || deviceOf[(graph.nodes[seed] || {}).connector] || seed;
    const f = WiredSim.focusInput(model, car, id, isBus ? "bus" : view);
    if (!f.input.devices.length) return;
    const r = await Backend.layout(f.input, "focus");
    focused = { seed: id, view: f.view, title: f.title, buses: f.buses, isBus };
    pinNets = netNumbers(f.input);
    hooks.onFocus(focused);
    selected = selectedDevice = null; selNets = new Set();
    show(r.layout, false);
    const alone = f.view === "power" && f.input.devices.length === 1;
    badge.text(alone ? "no feed from the battery: a signal, sensor or ground pin" : `${f.input.devices.length} devices · layout ${r.ms} ms`);
    if (!isBus) select(id);
  }
  function unfocus() {
    if (!focused) return;
    const seed = focused.seed;
    focused = null;
    pinNets = mainNets;
    hooks.onFocus(null);
    show(mainLayout, false);
    if (!(graph.buses || []).some(b => b.name === seed)) select(seed, true);
  }

  function show(l, skeleton) {
    layout = l;
    hoverNets = new Set();
    svg.classed("skeleton", skeleton);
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
      const link = as.flatMap(a => bs.map(b => linkOf[a + "|" + b])).find(Boolean) || { colours: [], pages: [] };
      return { id: i, net: r.net, ends, link, d: "M" + r.points.join("L"), colour: hooks.colour(link.colours[0]), ...bbox(r.points) };
    });
    junctions = Object.entries(layout.junctions).map(([id, j]) => ({ id, ...j, w: 0, h: 0 }));
    const clusters = Object.entries(layout.clusters);
    const count = {};
    for (const b of Object.values(layout.devices)) count[b.cluster] = (count[b.cluster] || 0) + 1;
    scene.select(".clusters").selectAll("rect").data(clusters, d => d[0]).join("rect")
      .attr("x", d => d[1].x).attr("y", d => d[1].y).attr("width", d => d[1].w).attr("height", d => d[1].h).attr("rx", 14)
      .on("click", (ev, d) => { if (summarised.has(d[0])) { ev.stopPropagation(); fit(d[1], true); } })
      .call(r => r.selectAll("title").data(d => [d]).join("title").text(d => `${d[0]} · ${count[d[0]] || 0} devices`));
    labels.selectAll("div").data(clusters, d => d[0]).join("div").attr("title", d => d[0])
      .html(d => `<b>${d[0].replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" })[c])}</b><small>${count[d[0]] || 0} devices</small>`);
    bundles = regionBundles();
    for (const c of ["wires", "junctions", "devices", "pins"]) scene.select("." + c).selectAll("*").remove();
    fit();
  }

  function fit(b = { x: 0, y: 0, w: layout.w, h: layout.h }, animate = false) {
    const W = el.clientWidth, H = el.clientHeight;
    const k = Math.min((W - 2 * FIT_PAD) / Math.max(b.w, 1), (H - 2 * FIT_PAD) / Math.max(b.h, 1), FIT_MAX);
    const to = d3.zoomIdentity.translate(W / 2 - (b.x + b.w / 2) * k, H / 2 - (b.y + b.h / 2) * k).scale(k);
    (animate ? svg.transition().duration(450) : svg).call(zoom.transform, to);
  }
  const union = bs => {
    const x = Math.min(...bs.map(b => b.x)), y = Math.min(...bs.map(b => b.y));
    return { x, y, w: Math.max(...bs.map(b => b.x + b.w)) - x, h: Math.max(...bs.map(b => b.y + b.h)) - y };
  };
  function fitTo(boxes) { if (boxes.length) fit(union(boxes), true); }

  function schedule() { if (!raf) raf = requestAnimationFrame(() => { raf = 0; draw(); }); }

  const sys = () => lit && systemOf[lit];
  const deviceLit = d => !lit || sys().devices.has(d.id);
  const pinLit = x => !lit || x.systems.includes(lit);
  const wireLit = w => !lit || w.link.pages.some(p => sys().pages.has(p));
  // a wire is on a net of the pin, or of any pin of the device (every branch, past junctions and hubs)
  // pin -> the worker's net numbers for the layout shown (a focused view numbers its own)
  function netNumbers(inp) { const by = {}; inp.nets.forEach((ends, i) => ends.forEach(p => (by[p] ||= []).push(i))); return by; }
  const netsOf = (id, isPin) => !id ? new Set() : new Set((isPin ? [id] : (devPins[id] || [])).flatMap(p => pinNets[p] || []));
  let selNets = new Set(), hoverNets = new Set();
  const wireSel = w => !focused && selNets.has(w.net);         // a focused view numbers its own nets
  // idle wires are one quiet grey; selection, hover and a highlighted subsystem show their real colours
  const coloured = w => wireSel(w) || hoverNets.has(w.net) || (!focused && !!lit && wireLit(w));

  /* wires between regions, counted by net: the overview's bundles */
  function regionBundles() {
    const regionOf = id => (layout.devices[deviceOf[id]] || {}).cluster, by = {};
    for (const ends of input.nets) {
      const rs = [...new Set(ends.map(regionOf).filter(Boolean))].sort();
      for (let i = 0; i < rs.length; i++) for (const r of rs.slice(i + 1)) by[rs[i] + "\u0000" + r] = (by[rs[i] + "\u0000" + r] || 0) + 1;
    }
    const mid = c => [layout.clusters[c].x + layout.clusters[c].w / 2, layout.clusters[c].y + layout.clusters[c].h / 2];
    return Object.entries(by).map(([k, n]) => { const [a, b] = k.split("\u0000"); return { id: k, n, a: mid(a), b: mid(b) }; });
  }

  function draw() {
    if (!layout) return;
    const k = t.k, [x0, y0] = t.invert([-MARGIN, -MARGIN]), [x1, y1] = t.invert([el.clientWidth + MARGIN, el.clientHeight + MARGIN]);
    const v = { x0, y0, x1, y1 };
    svg.classed("far", k < LOD.names).classed("focus", !!lit).classed("sim", !!sim);
    summarised = new Set(Object.entries(layout.clusters).filter(([, c]) => c.w * k < SUMMARY_PX).map(([n]) => n));
    // an open region: its name inside the top edge; a card: name and count on one line just above it. Largest regions
    // first; a label that would overlap one already placed is left out (hovering the card still names it)
    const placed = new Set(), taken = [];
    for (const [n, c] of Object.entries(layout.clusters).sort((a, b) => b[1].w * b[1].h - a[1].w * a[1].h)) {
      const card = summarised.has(n), w = Math.min(Math.max(c.w * k - 16, card ? 140 : 0), (n.length + (card ? 12 : 0)) * 7);
      if (c.w * k < (card ? 12 : 64)) continue;
      const r = { x: t.applyX(c.x), y: t.applyY(c.y) - (card ? 18 : 0), w, h: 18 };
      if (taken.some(o => r.x < o.x + o.w && o.x < r.x + r.w && r.y < o.y + o.h && o.y < r.y + r.h)) continue;
      taken.push(r); placed.add(n);
    }
    labels.selectAll("div").classed("summary", d => summarised.has(d[0]))
      .style("transform", d => summarised.has(d[0]) ? `translate(${t.applyX(d[1].x)}px, ${t.applyY(d[1].y)}px) translateY(-100%)`
        : `translate(${t.applyX(d[1].x)}px, ${t.applyY(d[1].y)}px)`)
      .style("max-width", d => `${Math.max(d[1].w * k - 16, summarised.has(d[0]) ? 140 : 0)}px`)
      .style("display", d => placed.has(d[0]) ? null : "none");
    scene.select(".clusters").selectAll("rect").classed("summary", d => summarised.has(d[0]));
    const shown = devices.filter(d => visible(d, v) && !summarised.has(d.cluster));
    scene.select(".bundles").selectAll("line").data(k < LOD.wires ? bundles : [], d => d.id)
      .join("line").attr("x1", d => d.a[0]).attr("y1", d => d.a[1]).attr("x2", d => d.b[0]).attr("y2", d => d.b[1])
      .style("stroke-width", d => `${1 + Math.log2(d.n) * 1.2}px`);

    const far = k < LOD.wires;
    const shownWires = wires.filter(w => visible(w, v) && (!far || coloured(w))).map(w => [w, coloured(w)]);
    shownWires.sort((a, b) => a[1] - b[1]);                   // coloured on top
    scene.select(".wires").selectAll("path").data(shownWires, d => d[0].id)
      .join("path").attr("d", d => d[0].d).style("stroke", d => d[1] ? d[0].colour : null)
      .classed("on", d => d[1]).classed("sel", d => wireSel(d[0])).classed("live", d => !!sim && d[0].ends.some(p => sim.live.has(p)))
      .order();
    scene.select(".junctions").selectAll("circle").data(k >= LOD.wires ? junctions.filter(j => visible(j, v)) : [], d => d.id)
      .join("circle").attr("cx", d => d.x).attr("cy", d => d.y).attr("r", 2.4)
      .classed("on", j => wires.some(w => w.ends.some(p => j.pins.includes(p)) && coloured(w)));

    scene.select(".devices").selectAll("g").data(shown, d => d.id)
      .join(enter => enter.append("g").attr("class", "device")
        .call(g => g.append("rect").attr("x", d => d.x).attr("y", d => d.y).attr("width", d => d.w).attr("height", d => d.h).attr("rx", 3))
        .call(g => g.append("text").attr("class", "name").attr("x", d => d.x + 6).attr("y", d => d.y + d.top + 14).text(d => d.label))
        .call(g => g.append("text").attr("class", "conn").attr("x", d => d.x + 6).attr("y", d => d.y + d.top + 25).text(d => fitText(d.connectors.join(" "), d.w - 12, 5.4)))
        .call(g => g.filter(d => d.more > 0).append("text").attr("class", "conn").attr("x", d => d.x + 6).attr("y", d => d.y + d.h - 5).text(d => `+${d.more} more pins`))
        .on("click", (ev, d) => { ev.stopPropagation(); hooks.onDevice(d); })
        .on("mouseenter", (ev, d) => setHover({ id: d.id, pin: false })).on("mouseleave", () => setHover(null)))
      .classed("on", d => d.id === selectedDevice).classed("lit", deviceLit)
      .classed("powered", d => !!sim && devPins[d.id].some(p => sim.live.has(p)) && devPins[d.id].some(p => sim.gnd.has(p)))
      .classed("dead", d => !!sim && !devPins[d.id].some(p => sim.live.has(p)));

    const pins = k >= LOD.pins ? shown.flatMap(d => pinsOf[d.id]) : [];
    scene.select(".pins").selectAll("g").data(pins, d => d.id)
      .join(enter => enter.append("g").attr("class", "pin")
        .call(g => g.append("circle").attr("cx", d => d.x).attr("cy", d => d.y).attr("r", 2.6))
        .call(g => g.append("text").text(d => d.label).attr("text-anchor", d => d.side === "E" ? "end" : "start")
          .attr("transform", d => d.side === "N" ? `translate(${d.x + 2.5},${d.y + 5}) rotate(90)` : d.side === "S" ? `translate(${d.x + 2.5},${d.y - 5}) rotate(-90)`
            : `translate(${d.x + (d.side === "E" ? -5 : 5)},${d.y + 3})`))
        .on("click", (ev, d) => { ev.stopPropagation(); hooks.onPin(d.id); })
        .on("mouseenter", (ev, d) => setHover({ id: d.id, pin: true })).on("mouseleave", () => setHover({ id: deviceOf[d.id], pin: false })))
      .classed("on", d => d.id === selected).classed("lit", pinLit)
      .classed("live", d => !!sim && sim.live.has(d.id)).classed("gnd", d => !!sim && sim.gnd.has(d.id));
  }

  // zoom: frame the selection and its wires (from a click; refreshes keep the view)
  function select(id, zoomTo = false) {
    selected = id;
    selectedDevice = deviceOf[id] || deviceOf[(graph.nodes[id] || {}).connector] || id;     // a block's pin: its device
    pinSelected = pinIds.has(id);
    selNets = netsOf(pinSelected ? selected : selectedDevice, pinSelected);
    schedule();
    if (zoomTo && layout && id) fitTo([...devices.filter(d => d.id === selectedDevice), ...wires.filter(wireSel)]);
  }
  // what's powered: a simulation result (WiredSim.simulate) or null; never moves the view
  function power(r) { sim = r ? { live: r.live, gnd: r.gnd } : null; schedule(); }
  function setHover(h) { hoverNets = h ? netsOf(h.id, h.pin) : new Set(); schedule(); }
  function highlight(name) {
    lit = name && systemOf[name] ? name : null;
    schedule();
    if (lit && layout) fitTo([...devices.filter(deviceLit), ...wires.filter(wireLit)]);
  }

  return {
    mount, relayout, select, highlight, focus, unfocus, power,
    get focused() { return focused; },
    get ready() { return !!mainLayout; },
    get systems() { return model ? model.systems : []; },
    get highlighted() { return lit; },
  };
})();
