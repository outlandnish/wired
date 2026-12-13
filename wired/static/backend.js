/* Where the viewer gets its data. Two ways:
   - served by `wired serve`: graph.json, page images and saved answers come from the local server;
   - as plain static files (any web host, no server): you open your own wiring diagram PDF in the page, it's read
     in your browser by the same Python code (worker.js: Pyodide + PyMuPDF in WebAssembly), and the result, the
     PDF and your answers stay in this browser (IndexedDB / localStorage). Nothing is uploaded. */
const Backend = (() => {
  let mode = null;                 // "server" | "browser"
  let pdfSent = false;
  const pageCache = new Map();
  let current = null;              // browser mode: {name, pdf: ArrayBuffer, service, graph}

  // ---- IndexedDB: one record, the manual you opened last
  const idb = () => new Promise((res, rej) => {
    const r = indexedDB.open("wired", 1);
    r.onupgradeneeded = () => r.result.createObjectStore("kv");
    r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error);
  });
  async function idbGet(k) {
    const db = await idb();
    return new Promise((res, rej) => { const t = db.transaction("kv").objectStore("kv").get(k); t.onsuccess = () => res(t.result); t.onerror = () => rej(t.error); });
  }
  async function idbPut(k, v) {
    const db = await idb();
    return new Promise((res, rej) => { const t = db.transaction("kv", "readwrite").objectStore("kv").put(v, k); t.onsuccess = () => res(); t.onerror = () => rej(t.error); });
  }

  // ---- workers: request / reply by id
  function rpc(url, onOther) {           // url: () => string, read when the worker starts
    let w = null, seq = 0;
    const waiting = new Map();
    return (msg, transfer) => {
      if (!w) {
        w = new Worker(url());
        w.onmessage = ev => {
          const m = ev.data, p = waiting.get(m.id);
          if (!p) { if (onOther) onOther(m); return; }
          waiting.delete(m.id);
          m.ok ? p.res(m) : p.rej(new Error(m.error));
        };
      }
      const id = ++seq;
      return new Promise((res, rej) => { waiting.set(id, { res, rej }); w.postMessage({ ...msg, id }, transfer || []); });
    };
  }
  const call = rpc(() => {
    const q = new URLSearchParams(Object.entries(window.WIRED_CONFIG || {}).filter(([, v]) => v));
    return "worker.js" + (q.toString() ? "?" + q : "");
  }, m => m.type === "log" ? log(m.text) : m.type === "progress" && showProgress(m));
  const layoutCall = rpc(() => "layout.worker.js");
  const focusCall = rpc(() => "layout.worker.js");     // its own worker: a focused view never waits behind the whole car

  // ---- the start screen (browser mode)
  const PROGRESS_HTML = `<div id="stProg" style="margin:8px 0">
    <div style="height:8px;background:rgba(0,0,0,.08);border-radius:4px;overflow:hidden">
      <div class="bar" style="height:100%;width:0;background:var(--accent,#d4622b);transition:width .2s"></div></div>
    <div style="display:flex;justify-content:space-between;font-size:12px;margin-top:4px">
      <span class="lbl"></span><span class="pct"></span></div></div>`;
  let logEl = null, progEl = null, progT0 = 0;
  function log(t) { if (logEl) { logEl.textContent += t + "\n"; logEl.scrollTop = logEl.scrollHeight; } }
  /* {stage, frac 0..1, label}: a bar, what it's doing, and roughly how long is left */
  function showProgress(m) {
    if (!progEl) return;
    if (!progT0 || m.frac === 0) progT0 = performance.now();
    const el = (performance.now() - progT0) / 1000;
    const left = m.frac > 0.05 && m.frac < 1 ? el / m.frac - el : null;
    progEl.querySelector(".bar").style.width = (m.frac * 100).toFixed(1) + "%";
    progEl.querySelector(".lbl").textContent = `${m.stage}: ${m.label}`;
    progEl.querySelector(".pct").textContent = `${Math.round(m.frac * 100)}%` +
      (left !== null ? ` · about ${left < 90 ? Math.ceil(left) + " s" : Math.ceil(left / 60) + " min"} left` : "");
  }
  function decisions() { try { return JSON.parse(localStorage.getItem("wired-decisions") || "{}"); } catch (e) { return {}; } }

  function startScreen(msg) {
    return new Promise(resolve => {
      const d = document.createElement("div");
      d.id = "start";
      d.style.cssText = "position:fixed;inset:0;background:var(--bg,#fff);z-index:50;display:flex;align-items:center;justify-content:center;font:14px system-ui";
      d.innerHTML = `<div style="max-width:560px;width:90%">
        <h2 style="margin:0 0 6px">wired</h2>
        <p>Open a vehicle wiring diagram PDF. It's read here in your browser (the first time takes a minute or two);
        nothing is uploaded.</p>
        ${msg ? `<p style="color:#b00">${msg}</p>` : ""}
        <p><label>Wiring diagram (PDF)<br><input type="file" id="stPdf" accept="application/pdf"></label></p>
        <p><label>Optional: the repair manual (PDF, slow) or its <code>.service.json</code><br>
          <input type="file" id="stSm" accept="application/pdf,application/json,.json"></label></p>
        <p><button id="stGo" class="nav">Read it</button></p>
        ${PROGRESS_HTML}
        <pre id="stLog" style="height:180px;overflow:auto;background:rgba(0,0,0,.05);padding:8px;font-size:11px"></pre></div>`;
      document.body.appendChild(d);
      logEl = d.querySelector("#stLog");
      progEl = d.querySelector("#stProg");
      d.querySelector("#stGo").onclick = async () => {
        const f = d.querySelector("#stPdf").files[0], s = d.querySelector("#stSm").files[0];
        if (!f) { log("pick the wiring diagram PDF first"); return; }
        d.querySelector("#stGo").disabled = true;
        try {
          const g = await buildFrom(f.name, await f.arrayBuffer(), s ? await s.arrayBuffer() : null);
          d.remove(); logEl = progEl = null; resolve(g);
        } catch (e) { log("failed: " + e.message); d.querySelector("#stGo").disabled = false; }
      };
    });
  }

  async function buildFrom(name, pdf, service) {
    log(`reading ${name}…`);
    const r = await call({ cmd: "build", pdf: new Uint8Array(pdf.slice(0)), decisions: decisions(),
                           service: service ? new Uint8Array(service.slice(0)) : null });
    pdfSent = true;
    const g = JSON.parse(r.graph);
    g.source = name;                               // the worker reads it as manual.pdf
    current = { name, pdf, service: r.service, graph: JSON.stringify(g) };
    await idbPut("manual", current);
    pageCache.clear();
    return g;
  }

  return {
    get mode() { return mode; },
    /* the graph to show */
    async init() {
      // `wired webapp` output says so (WIRED_CONFIG); otherwise ask the server we came from
      if (!window.WIRED_CONFIG) try {
        const r = await fetch("graph.json", { cache: "no-store" });
        if (r.ok && (r.headers.get("content-type") || "").includes("json")) { mode = "server"; return await r.json(); }
      } catch (e) {}
      mode = "browser";
      current = await idbGet("manual").catch(() => null);
      if (current && current.graph) return JSON.parse(current.graph);
      return startScreen();
    },
    /* a page image's URL */
    async pageSrc(p) {
      if (mode === "server") return `page/${p}.png`;
      if (pageCache.has(p)) return pageCache.get(p);
      const first = !pdfSent;
      pdfSent = true;
      const r = await call({ cmd: "page", n: p, zoom: 2, pdf: first ? new Uint8Array(current.pdf.slice(0)) : null });
      const url = URL.createObjectURL(new Blob([r.png], { type: "image/png" }));
      pageCache.set(p, url);
      return url;
    },
    /* save an answer ({kind: "colour", ...}) or your car's options ({kind: "car", options}) */
    async save(body) {
      if (mode === "server") {
        const r = await fetch("decide", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
        if (!r.ok) throw new Error(r.status);
        return (await r.json()).file;
      }
      const dec = decisions();
      if (body.kind === "car") dec.options = body.options;
      else {
        dec.colour = dec.colour || {};
        if (body.choice === null) delete dec.colour[body.pin];
        else dec.colour[body.pin] = { choice: body.choice, colours: body.colours, pages: body.pages };
      }
      localStorage.setItem("wired-decisions", JSON.stringify(dec));
      return "this browser";
    },
    /* browser mode: read the manual again (your answers apply), or open another one */
    async rebuild() {
      const d = document.createElement("div");
      d.style.cssText = "position:fixed;inset:0;background:var(--bg,#fff);z-index:50;display:flex;align-items:center;justify-content:center;font:14px system-ui";
      d.innerHTML = `<div style="max-width:560px;width:90%"><h3>Reading ${current.name} again</h3>${PROGRESS_HTML}
        <pre id="stLog" style="height:120px;overflow:auto;background:rgba(0,0,0,.05);padding:8px;font-size:11px"></pre></div>`;
      document.body.appendChild(d);
      logEl = d.querySelector("#stLog"); progEl = d.querySelector("#stProg"); progT0 = 0;
      try {
        return await buildFrom(current.name, current.pdf, current.service ? new TextEncoder().encode(current.service).buffer : null);
      } finally { d.remove(); logEl = progEl = null; }
    },
    /* canvas positions for WiredSim.layoutInput(model), mode "map", "regions" or "skeleton": {layout, cached, ms};
       peek: from the cache only ({layout: null} if not there) */
    layout(input, mode, peek = false) { return (mode === "focus" ? focusCall : layoutCall)({ type: "layout", input, mode, peek }); },
    async openAnother() { await idbPut("manual", null); location.reload(); },
  };
})();
