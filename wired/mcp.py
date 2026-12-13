"""`wired mcp [graph.json]`: serve the car to Claude Desktop / Claude Code over MCP (stdio).

The server is TypeScript (sim/src/mcp.ts over the query layer in sim/src/query.ts) and runs under Node. This
builds it into wired/mcp_server.js when it's missing or older than its sources, then hands the process over to
node. Everything here writes to stderr: stdout belongs to the MCP connection."""
import glob
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIM = os.path.join(ROOT, "sim")
BUNDLE = os.path.join(ROOT, "wired", "mcp_server.js")


def _say(msg):
    sys.stderr.write(f"wired mcp: {msg}\n")


def _stale():
    if not os.path.exists(BUNDLE):
        return True
    built = os.path.getmtime(BUNDLE)
    srcs = glob.glob(os.path.join(SIM, "src", "*.ts")) + [os.path.join(SIM, "package-lock.json")]
    return any(os.path.getmtime(p) > built for p in srcs if os.path.exists(p))


def _version(node):
    try:
        out = subprocess.run([node, "--version"], capture_output=True, text=True, timeout=10).stdout
        return tuple(int(x) for x in out.strip().lstrip("v").split(".")[:3])
    except (OSError, ValueError, subprocess.SubprocessError):
        return ()


def find_node():
    """Node 18 or newer: $WIRED_NODE, then PATH, then the usual install places. Apps like Claude Desktop start
    servers without your shell's PATH, so nvm / Volta / fnm / asdf / Homebrew installs are looked for directly."""
    home = os.path.expanduser("~")
    cands = [os.environ.get("WIRED_NODE"), shutil.which("node")]
    pats = [".nvm/versions/node/*/bin/node", ".volta/bin/node", ".local/share/fnm/node-versions/*/installation/bin/node",
            "Library/Application Support/fnm/node-versions/*/installation/bin/node", ".asdf/installs/nodejs/*/bin/node",
            ".local/share/mise/installs/node/*/bin/node", ".nodenv/versions/*/bin/node"]
    for pat in pats:
        cands += glob.glob(os.path.join(home, pat))
    cands += ["/opt/homebrew/bin/node", "/usr/local/bin/node", "/usr/bin/node"]
    best = None
    for c in cands:
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            v = _version(c)
            if v >= (18,) and (best is None or v > best[0]):
                best = (v, c)
    return best[1] if best else None


def ensure_built(node):
    """Build the server bundle if needed (npm install the first time). Returns an error message or None."""
    if not _stale():
        return None
    bindir = os.path.dirname(node)
    npm = os.path.join(bindir, "npm") if os.path.exists(os.path.join(bindir, "npm")) else shutil.which("npm")
    if not npm:
        return "npm isn't installed next to node; it's needed once to build the server (or: cd sim && npm install && npm run build:mcp)"
    os.environ["PATH"] = bindir + os.pathsep + os.environ.get("PATH", "")   # npm runs node by name
    if not os.path.exists(os.path.join(SIM, "node_modules", "@modelcontextprotocol")):
        _say("installing the server's dependencies (once)")
        r = subprocess.run([npm, "install", "--no-audit", "--no-fund"], cwd=SIM, stdout=sys.stderr, stderr=sys.stderr)
        if r.returncode:
            return "npm install failed in sim/"
    _say("building the server")
    r = subprocess.run([npm, "run", "--silent", "build:mcp"], cwd=SIM, stdout=sys.stderr, stderr=sys.stderr)
    return "the build failed (cd sim && npm run build:mcp)" if r.returncode else None


def find_graph(path):
    """The graph as given, else relative to the project (Claude Desktop starts servers in another folder)."""
    for p in (path, os.path.join(ROOT, path)):
        if os.path.exists(p):
            return os.path.abspath(p)
    return None


def main(graph="out/graph.json"):
    node = find_node()
    if not node:
        _say("can't find Node 18 or newer (looked on PATH, nvm, Volta, fnm, asdf, mise, Homebrew); "
             "set WIRED_NODE to its full path in the server's env")
        return 1
    g = find_graph(graph)
    if not g:
        _say(f"no graph at {graph}; build one first: python -m wired build manuals/<manual>.pdf")
        return 1
    err = ensure_built(node)
    if err:
        _say(err)
        return 1
    sys.stdout.flush()
    if os.name == "nt":                       # no exec on Windows: run it and pass the exit code on
        return subprocess.call([node, BUNDLE, g])
    os.execv(node, [node, BUNDLE, g])
