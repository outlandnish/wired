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

  // ---- the start screen (browser mode) and the reading panel (also used to read a manual again)
  const STYLE = `
    #start { position: fixed; inset: 0; z-index: 50; display: flex; align-items: center; justify-content: center; background: var(--bg);
      color: var(--ink); font: 14px/1.45 -apple-system, BlinkMacSystemFont, "Segoe UI", Inter, sans-serif; }
    #start .card { width: min(520px, 90vw); padding: 28px; background: var(--panel); border: 1px solid var(--line); border-radius: 12px;
      box-shadow: 0 8px 30px rgba(0,0,0,.08); }
    #start .brand { font-size: 24px; font-weight: 700; letter-spacing: .02em; margin-bottom: 6px; }
    #start .brand span { color: var(--accent); }
    #start .lead { color: var(--muted); margin: 0 0 18px; }
    #start .foot { margin-top: 14px; text-align: center; font-size: 11px; }
    #start .foot a { color: var(--muted); }
    #start .err { color: #e03131; margin: 0 0 12px; }
    #start .drop { display: flex; flex-direction: column; align-items: center; gap: 4px; padding: 26px 16px; cursor: pointer;
      border: 2px dashed var(--line); border-radius: 10px; text-align: center; transition: border-color .15s, background .15s; }
    #start .drop:hover, #start .drop.over { border-color: var(--accent); background: var(--accent-soft); }
    #start .drop svg { width: 30px; height: 30px; fill: none; stroke: var(--muted); stroke-width: 1.6; margin-bottom: 4px; }
    #start .drop .hint { color: var(--muted); font-size: 12px; }
    #start .drop .file { font-family: var(--mono); font-size: 12px; color: var(--accent); }
    #start details { margin: 14px 0 0; }
    #start summary { cursor: pointer; color: var(--sel); font-size: 13px; list-style: none; padding: 0; background: none; }
    #start summary::-webkit-details-marker { display: none; }
    #start details .pick:first-of-type { margin-top: 8px; }
    #start .pick { display: inline-flex; align-items: center; height: 28px; padding: 0 10px; border: 1px solid var(--line); border-radius: 6px;
      background: var(--bg); font-size: 12px; cursor: pointer; }
    #start .pick:hover { border-color: var(--accent); }
    #start .smpdf { display: flex; flex-direction: column; align-items: flex-start; gap: 8px; margin-top: 10px; }
    #start .smpdf[hidden] { display: none; }
    #start .check { display: flex; align-items: center; gap: 6px; font-size: 12px; }
    #start .smfile { margin-left: 8px; font-family: var(--mono); font-size: 12px; color: var(--accent); }
    #start .go { margin-top: 18px; width: 100%; height: 36px; border: 0; border-radius: 8px; background: var(--accent); color: #fff;
      font: 600 14px inherit; cursor: pointer; }
    #start .go:disabled { opacity: .4; cursor: default; }
    #start .steps div { display: flex; align-items: center; gap: 10px; padding: 4px 0; }
    #start .steps .todo { color: var(--muted); }
    #start .mark { width: 14px; height: 14px; flex: none; border-radius: 50%; border: 2px solid var(--line); box-sizing: border-box; }
    #start .done .mark { border: 0; background: var(--accent); }
    #start .done .mark::after { content: "✓"; display: block; color: #fff; font-size: 10px; line-height: 14px; text-align: center; }
    #start .now .mark { border-top-color: var(--accent); animation: stspin .8s linear infinite; }
    #start .bar { height: 6px; margin: 10px 0 4px; border-radius: 3px; background: var(--line); overflow: hidden; }
    #start .bar div { height: 100%; width: 0; background: var(--accent); transition: width .2s; }
    #start .lbl { color: var(--muted); font-size: 12px; min-height: 1.4em; }
    #start pre { max-height: 160px; overflow: auto; margin: 6px 0 0; padding: 8px; border-radius: 6px; background: var(--bg); font-size: 11px; }
    @keyframes stspin { to { transform: rotate(360deg); } }`;
  const SOURCE = "https://github.com/outlandnish/wired";
  const FILE_ICON = `<svg viewBox="0 0 24 24"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6M12 17v-6M9 14l3-3 3 3"/></svg>`;
  let logEl = null, runEl = null, steps = [];
  function log(t) { if (logEl) { logEl.textContent += t + "\n"; logEl.scrollTop = logEl.scrollHeight; } }

  function screen(html) {
    if (!document.getElementById("startStyle")) {
      const st = document.createElement("style"); st.id = "startStyle"; st.textContent = STYLE; document.head.appendChild(st);
    }
    const d = document.createElement("div");
    d.id = "start";
    d.innerHTML = `<div class="card"><div class="brand">wired<span>·</span></div>${html}</div>`;
    document.body.appendChild(d);
    return d;
  }
  /* the reading steps: Python, the PDF reader, the repair manual (if one is read), the diagram */
  function startRun(box, repair, diagram = true) {
    steps = ["Starting Python in the browser", "Loading the PDF reader", ...(repair ? ["Reading the repair manual"] : []), ...(diagram ? ["Reading the wiring diagram"] : [])];
    box.innerHTML = `<div class="steps"></div><div class="bar"><div></div></div><div class="lbl"></div>
      <details><summary>Details</summary><pre></pre></details>`;
    runEl = box; logEl = box.querySelector("pre"); delete box.dataset.at;
    showProgress({ stage: "", frac: 0, label: steps[0] });
  }
  /* {stage, frac 0..1, label} from the worker */
  function showProgress(m) {
    if (!runEl) return;
    const at = steps.indexOf(m.label) >= 0 ? steps.indexOf(m.label)
      : steps.indexOf(m.stage === "repair manual" ? "Reading the repair manual" : "Reading the wiring diagram");
    if (runEl.dataset.at !== String(at)) {         // a redraw restarts the spinner
      runEl.dataset.at = at;
      runEl.querySelector(".steps").innerHTML = steps.map((t, i) => `<div class="${i < at ? "done" : i === at ? "now" : "todo"}"><span class="mark"></span>${t}</div>`).join("");
    }
    const inStep = steps.includes(m.label);
    runEl.querySelector(".bar div").style.width = inStep ? "0" : (m.frac * 100).toFixed(1) + "%";
    runEl.querySelector(".lbl").textContent = inStep ? "" : `${m.label} · ${Math.round(m.frac * 100)}%`;
  }
  const isPdf = f => /\.pdf$/i.test(f.name) || f.type === "application/pdf";
  const serviceName = pdfName => pdfName.replace(/\.pdf$/i, "") + ".service.json";
  function download(name, text) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "application/json" }));
    a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  function decisions() { try { return JSON.parse(localStorage.getItem("wired-decisions") || "{}"); } catch (e) { return {}; } }

  function startScreen(msg) {
    return new Promise(resolve => {
      const d = screen(`<p class="lead">a car wiring diagram inspector</p>
        <p class="err" hidden></p>
        <div class="form">
          <label class="drop">${FILE_ICON}<b>Drop the wiring diagram PDF here</b><span class="hint">or click to choose a file</span>
            <span class="file"></span><input type="file" id="stPdf" accept="application/pdf" hidden></label>
          <details><summary>+ Add the repair manual (optional)</summary>
            <label class="pick">Choose file…<input type="file" id="stSm" accept="application/pdf,application/json,.json" hidden></label><span class="smfile"></span>
            <div class="smpdf" hidden>
              <label class="check"><input type="checkbox" id="stSave" checked> Also download <code>.service.json</code></label>
              <button class="pick" id="stMake">Make <code>.service.json</code> only</button>
            </div></details>
          <button class="go" id="stGo" disabled>Read it</button>
        </div>
        <div class="foot"><a href="${SOURCE}" target="_blank" rel="noopener">Source (AGPL-3.0)</a></div>
        <div class="run" hidden></div>`);
      const pdf = d.querySelector("#stPdf"), drop = d.querySelector(".drop"), go = d.querySelector("#stGo");
      const err = t => { const e = d.querySelector(".err"); e.textContent = t || ""; e.hidden = !t; };
      if (msg) err(msg);
      const picked = () => { const f = pdf.files[0]; d.querySelector(".file").textContent = f ? f.name : ""; go.disabled = !f; };
      pdf.onchange = picked;
      const sm = d.querySelector("#stSm");
      let made = null;                         // a .service.json made here: {name, text}, used in place of the PDF
      const smPicked = () => {
        const f = sm.files[0];
        made = null;
        d.querySelector(".smfile").textContent = f ? f.name : "";
        d.querySelector(".smpdf").hidden = !f || !isPdf(f);
      };
      sm.onchange = smPicked;
      // read the repair manual alone, download its .service.json, and keep it as the repair manual to use
      d.querySelector("#stMake").onclick = async () => {
        const f = sm.files[0];
        err(""); d.querySelector(".form").hidden = true;
        const run = d.querySelector(".run"); run.hidden = false;
        startRun(run, true, false);
        try {
          const r = await call({ cmd: "service", pdf: new Uint8Array(await f.arrayBuffer()) });
          made = { name: serviceName(f.name), text: r.service };
          download(made.name, made.text);
          d.querySelector(".smfile").textContent = made.name + " (made and downloaded)";
          d.querySelector(".smpdf").hidden = true;
        } catch (e) { err("Couldn't read the repair manual: " + e.message); }
        d.querySelector(".form").hidden = false; run.hidden = true; runEl = null;
      };
      drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
      drop.ondragleave = () => drop.classList.remove("over");
      drop.ondrop = e => {
        e.preventDefault(); drop.classList.remove("over");
        const f = [...e.dataTransfer.files].find(x => /\.pdf$/i.test(x.name) || x.type === "application/pdf");
        if (!f) return err("That isn't a PDF.");
        const dt = new DataTransfer(); dt.items.add(f); pdf.files = dt.files; err(""); picked();
      };
      go.onclick = async () => {
        const f = pdf.files[0], rf = sm.files[0], repairPdf = !made && rf && isPdf(rf);
        if (!f) return;
        err("");
        d.querySelector(".form").hidden = true;
        const run = d.querySelector(".run"); run.hidden = false;
        startRun(run, repairPdf);
        try {
          const service = made ? new TextEncoder().encode(made.text).buffer : rf ? await rf.arrayBuffer() : null;
          const g = await buildFrom(f.name, await f.arrayBuffer(), service);
          if (repairPdf && d.querySelector("#stSave").checked) download(serviceName(rf.name), current.service);
          d.remove(); logEl = runEl = null; resolve(g);
        } catch (e) {
          err("Couldn't read it: " + e.message);
          d.querySelector(".form").hidden = false; run.hidden = true; runEl = null;
        }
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
      const d = screen(`<p class="lead">Reading ${current.name} again, with your answers applied.</p><div class="run"></div>`);
      startRun(d.querySelector(".run"), false);
      try {
        return await buildFrom(current.name, current.pdf, current.service ? new TextEncoder().encode(current.service).buffer : null);
      } finally { d.remove(); logEl = runEl = null; }
    },
    /* canvas positions (layout.worker.js), mode "focus" or "overview": {layout, ms} */
    layout(input, mode) { return layoutCall({ type: "layout", input, mode }); },
    /* browser mode: the repair manual's .service.json read with this manual, if any */
    downloadService() { if (current && current.service) download(serviceName(current.name), current.service); },
    source: SOURCE,
    get hasService() { return !!(current && current.service); },
    /* start afresh: the stored manual and everything chosen for it */
    async closeManual() {
      await idbPut("manual", null);
      for (const k of ["wired-decisions", "wired-opts", "wired-inputs", "wired-ovr"]) localStorage.removeItem(k);
      location.href = location.pathname;
    },
  };
})();
