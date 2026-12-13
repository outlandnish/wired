/* The Python side of wired, in the browser: Pyodide + PyMuPDF (WebAssembly) running the same wired package that
   `wired build` runs, so a manual you open in the page is read on your own machine and nothing is uploaded.

   messages in:  {id, cmd: "build", pdf: Uint8Array, service?: Uint8Array (a .service.json or a repair manual PDF),
                  decisions?: object}
                 {id, cmd: "page", n, zoom}            -> a PNG of page n
   messages out: {type: "log", text} while working, then {id, ok, ...} or {id, ok: false, error} */

const params = new URL(self.location.href).searchParams;
const PYODIDE = params.get("pyodide") || "https://cdn.jsdelivr.net/pyodide/v0.27.7/full/";
const WHEEL = params.get("wheel") ||
  "https://cdn.jsdelivr.net/npm/pymupdf-node@0.0.5/pymupdf/pymupdf-1.26.0-cp312-abi3-pyodide_2024_0_wasm32.whl";
const SOURCES = params.get("sources") || "wired-py.json";

const log = text => self.postMessage({ type: "log", text: String(text) });
// progress(fraction, label) from Python; a repair manual PDF and the diagram are read one after the other, so the
// stage is part of the message: {stage: "repair manual" | "wiring diagram", frac, label}
let STAGE = "wiring diagram";
const progress = (frac, label) => self.postMessage({ type: "progress", stage: STAGE, frac: Number(frac), label: String(label) });
let ready = null;

function start() {
  if (ready) return ready;
  ready = (async () => {
    progress(0, "Starting Python in the browser");
    importScripts(PYODIDE + "pyodide.js");
    log("starting Python (Pyodide)…");
    const py = await self.loadPyodide({ indexURL: PYODIDE });
    log("loading PyMuPDF…");
    progress(0, "Loading the PDF reader");
    await py.loadPackage(WHEEL);
    const src = await (await fetch(SOURCES)).json();       // {"wired/build.py": "...", ...}
    for (const [path, text] of Object.entries(src)) {
      py.FS.mkdirTree("/app/" + path.split("/").slice(0, -1).join("/"));
      py.FS.writeFile("/app/" + path, text);
    }
    py.FS.mkdirTree("/work");
    py.runPython("import sys; sys.path.insert(0, '/app')");
    py.globals.set("js_log", log);
    py.globals.set("js_progress", progress);
    log("ready");
    return py;
  })();
  return ready;
}

/* a repair manual PDF: its terminal tables and terminology, as /work/manual.service.json */
async function readRepair(py, pdf) {
  py.FS.writeFile("/work/repair.pdf", pdf);
  log("reading the repair manual's terminal tables (this takes a while)…");
  STAGE = "repair manual";
  await py.runPythonAsync(`
from wired.servicemanual import main as sm_main
sm_main("/work/repair.pdf", "/work/manual.service.json", log=js_log, progress=js_progress)`);
  STAGE = "wiring diagram";
}

async function build(py, msg) {
  py.FS.writeFile("/work/manual.pdf", msg.pdf);
  py.FS.writeFile("/work/manual.decisions.json", JSON.stringify(msg.decisions || {}));
  let service = "None";
  if (msg.service) {
    const head = new TextDecoder().decode(msg.service.slice(0, 5));
    if (head.startsWith("%PDF")) await readRepair(py, msg.service);
    else py.FS.writeFile("/work/manual.service.json", msg.service);
    service = "'/work/manual.service.json'";
  }
  const t0 = Date.now();
  await py.runPythonAsync(`
from wired.build import build
build("/work/manual.pdf", "/work/out", log=js_log, service=${service}, progress=js_progress)`);
  log(`built in ${((Date.now() - t0) / 1000).toFixed(0)} s`);
  const graph = new TextDecoder().decode(py.FS.readFile("/work/out/graph.json"));
  const sm = msg.service ? new TextDecoder().decode(py.FS.readFile("/work/manual.service.json")) : null;
  return { graph, service: sm };
}

async function page(py, msg) {
  py.globals.set("pno", msg.n);
  py.globals.set("zoom", msg.zoom || 2);
  const png = py.runPython(`
import pymupdf
if "_doc" not in globals():
    _doc = pymupdf.open("/work/manual.pdf")
_doc[pno - 1].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).tobytes("png")`);
  const bytes = png.toJs();
  png.destroy();
  return { png: bytes };
}

self.onmessage = async ev => {
  const msg = ev.data;
  try {
    const py = await start();
    let out;
    if (msg.cmd === "build") out = await build(py, msg);
    else if (msg.cmd === "service") {
      await readRepair(py, msg.pdf);
      out = { service: new TextDecoder().decode(py.FS.readFile("/work/manual.service.json")) };
    }
    else if (msg.cmd === "page") {
      if (msg.pdf) { py.FS.writeFile("/work/manual.pdf", msg.pdf); py.runPython("globals().pop('_doc', None)"); }
      out = await page(py, msg);
    }
    else throw new Error("unknown command " + msg.cmd);
    self.postMessage({ id: msg.id, ok: true, ...out }, out.png ? [out.png.buffer] : []);
  } catch (e) {
    self.postMessage({ id: msg.id, ok: false, error: String(e && e.message || e) });
  }
};
