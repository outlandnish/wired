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


def ensure_built():
    """Build the server bundle if needed (npm install the first time). Returns an error message or None."""
    if not _stale():
        return None
    npm = shutil.which("npm")
    if not npm:
        return "npm isn't installed; it's needed once to build the server (Node 18 or newer)"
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
    node = shutil.which("node")
    if not node:
        _say("Node isn't installed (version 18 or newer is needed)")
        return 1
    g = find_graph(graph)
    if not g:
        _say(f"no graph at {graph}; build one first: python -m wired build manuals/<manual>.pdf")
        return 1
    err = ensure_built()
    if err:
        _say(err)
        return 1
    sys.stdout.flush()
    if os.name == "nt":                       # no exec on Windows: run it and pass the exit code on
        return subprocess.call([node, BUNDLE, g])
    os.execv(node, [node, BUNDLE, g])
