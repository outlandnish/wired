/* The whole-car canvas: WiredSim.canvasModel laid out by layout.worker.js, drawn as SVG with d3.
   Canvas.mount(el, graph, {colour, onPart, onPin}); Canvas.select(id) highlights a part or pin. */
const Canvas = (() => {
  const LOD = { wires: 0.1, names: 0.45, pins: 0.85 };       // zoom scale each layer appears at
  const fitText = (s, w, px) => s.length * px <= w ? s : s.slice(0, Math.max(1, Math.floor(w / px) - 1)) + "…";
  const pinLabel = x => x.pin.startsWith("*") ? x.name || "" : [x.pin, x.name].filter(Boolean).join(" ");   // "*p327T6": unnumbered
  const MARGIN = 200;
  let svg, scene, zoom, layout, model, hooks, el, badge, labels;
  let t = d3.zoomIdentity, raf = 0, selected = null, selectedPart = null;
  let parts = [], routes = [], pinsOf = {}, partOfPin = {};

  const visible = (b, v) => b.x < v.x1 && b.x + b.w > v.x0 && b.y < v.y1 && b.y + b.h > v.y0;

  async function mount(target, graph, h) {
    el = target; hooks = h;
    badge = d3.select(el).append("div").attr("class", "cvstatus").text("laying out…");
    model = WiredSim.canvasModel(graph);
    const r = await Backend.layout(WiredSim.layoutInput(model));
    layout = r.layout;
    badge.text(r.cached ? "layout from cache" : `layout ${r.ms} ms`);

    const colourOf = {};
    for (const l of model.links) colourOf[l.a + "|" + l.b] = colourOf[l.b + "|" + l.a] = l.colours[0] || "";
    parts = model.parts.map(p => {
      const b = layout.parts[p.id];
      return { ...p, ...b, label: fitText(p.name, b.w - 12, 4.6) };
    });
    for (const p of parts) {
      pinsOf[p.id] = p.pins.map(x => ({ ...x, ...layout.ports[x.id], label: pinLabel(x) }));
      for (const x of p.pins) partOfPin[x.id] = p.id;
    }
    routes = layout.routes.map((r, i) => {
      const xs = r.points.map(q => q[0]), ys = r.points.map(q => q[1]);
      const x = Math.min(...xs), y = Math.min(...ys);
      return { id: i, d: "M" + r.points.join("L"), colour: hooks.colour(colourOf[r.a + "|" + r.b]), x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y };
    });

    svg = d3.select(el).insert("svg", ".cvstatus").attr("class", "cv");
    scene = svg.append("g");
    const clusters = Object.entries(layout.clusters);
    scene.append("g").attr("class", "clusters").selectAll("rect").data(clusters).join("rect")
      .attr("x", d => d[1].x).attr("y", d => d[1].y).attr("width", d => d[1].w).attr("height", d => d[1].h).attr("rx", 14);
    // HTML, so a long title is cut to its box at any zoom
    labels = d3.select(el).insert("div", ".cvstatus").attr("class", "cvlabels").selectAll("div").data(clusters).join("div")
      .text(d => d[0]).attr("title", d => d[0]);
    for (const c of ["routes", "parts", "pins"]) scene.append("g").attr("class", c);

    zoom = d3.zoom().scaleExtent([0.02, 2.5]).on("zoom", ev => {
      t = ev.transform;
      scene.attr("transform", t);
      schedule();
    });
    svg.call(zoom).on("dblclick.zoom", null);
    svg.on("click", ev => { if (ev.target === svg.node()) hooks.onPart(null); });
    new ResizeObserver(schedule).observe(el);
    fit();
  }

  function fit() {
    const w = el.clientWidth, h = el.clientHeight, k = Math.min(w / layout.w, h / layout.h) * 0.95;
    svg.call(zoom.transform, d3.zoomIdentity.translate((w - layout.w * k) / 2, (h - layout.h * k) / 2).scale(k));
  }

  function schedule() { if (!raf) raf = requestAnimationFrame(() => { raf = 0; draw(); }); }

  function draw() {
    const k = t.k, [x0, y0] = t.invert([-MARGIN, -MARGIN]), [x1, y1] = t.invert([el.clientWidth + MARGIN, el.clientHeight + MARGIN]);
    const v = { x0, y0, x1, y1 };
    svg.classed("far", k < LOD.names);
    labels.style("transform", d => `translate(${t.applyX(d[1].x)}px, ${t.applyY(d[1].y)}px)`)
      .style("max-width", d => `${d[1].w * k - 16}px`).style("display", d => d[1].w * k < 64 ? "none" : null);
    const shownParts = parts.filter(p => visible(p, v));

    scene.select(".routes").selectAll("path").data(k >= LOD.wires ? routes.filter(r => visible(r, v)) : [], d => d.id)
      .join("path").attr("d", d => d.d).style("stroke", d => d.colour);

    scene.select(".parts").selectAll("g").data(shownParts, d => d.id)
      .join(enter => enter.append("g").attr("class", "part")
        .call(g => g.append("rect").attr("x", d => d.x).attr("y", d => d.y).attr("width", d => d.w).attr("height", d => d.h).attr("rx", 3))
        .call(g => g.append("text").attr("class", "pid").attr("x", d => d.x + 6).attr("y", d => d.y + 11).text(d => d.id))
        .call(g => g.append("text").attr("class", "pname").attr("x", d => d.x + 6).attr("y", d => d.y + 22).text(d => d.label))
        .on("click", (ev, d) => { ev.stopPropagation(); hooks.onPart(d.id); }))
      .classed("on", d => d.id === selectedPart);

    const pins = k >= LOD.pins ? shownParts.flatMap(p => pinsOf[p.id]) : [];
    scene.select(".pins").selectAll("g").data(pins, d => d.id)
      .join(enter => enter.append("g").attr("class", "pin")
        .call(g => g.append("circle").attr("cx", d => d.x).attr("cy", d => d.y).attr("r", 2.6))
        .call(g => g.append("text").attr("x", d => d.x + (d.side === "E" ? -5 : 5)).attr("y", d => d.y + 3)
          .attr("text-anchor", d => d.side === "E" ? "end" : "start").text(d => d.label))
        .on("click", (ev, d) => { ev.stopPropagation(); hooks.onPin(d.id); }))
      .classed("on", d => d.id === selected);
  }

  function select(id) {
    selected = id;
    selectedPart = partOfPin[id] || id;
    if (svg) draw();
  }

  return { mount, select };
})();
