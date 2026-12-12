"""Query helpers over graph.json (same tracing rules as the web viewer)."""
from collections import defaultdict, deque

# pins that a wire passes straight through (in-line harness / J/B / junction connectors)
PASS_THROUGH = {"jb", "joint", "junction"}


class Graph:
    def __init__(self, g):
        self.g = g
        self.nodes = g["nodes"]
        self.comps = g["components"]
        self.adj = defaultdict(list)
        for i, e in enumerate(g["edges"]):
            self.adj[e["a"]].append((e["b"], i))
            self.adj[e["b"]].append((e["a"], i))

    def is_stop(self, nid):
        n = self.nodes.get(nid, {})
        if n.get("kind") in ("ground", "shield") or (n.get("kind") == "ref" and not n.get("link")):
            return True
        return n.get("kind") == "pin" and n.get("ctype") not in PASS_THROUGH

    def net(self, start):
        """Everything electrically reachable from `start` along wires, stopping at device pins/grounds."""
        seen, edges, ends = {start}, set(), []
        q = deque([start])
        while q:
            cur = q.popleft()
            for nxt, ei in self.adj[cur]:
                edges.add(ei)
                if nxt in seen:
                    continue
                seen.add(nxt)
                if self.is_stop(nxt):
                    ends.append(nxt)
                else:
                    q.append(nxt)
        via = [n for n in seen if n != start and n not in ends and self.nodes.get(n, {}).get("kind") == "pin"]
        return {"ends": sorted(ends), "via": sorted(via), "edges": sorted(edges)}

    def colors(self, edge_ids):
        return sorted({self.g["edges"][i]["color"] for i in edge_ids if self.g["edges"][i]["color"]})

    def describe(self, ident):
        out = []
        if ident in self.comps:
            c = self.comps[ident]
            out.append(f"{c['id']}  {c['name']}  [{c['type']}]")
            if c.get("location"):
                out.append(f"  location: {c['location']}")
            out.append(f"  pages: {', '.join(map(str, c['pages']))}")
            b = c.get("behavior")
            if b:
                fn = lambda p: f"{p} {self.nodes.get(c['id'] + '-' + p, {}).get('func', '')}".strip()
                if b["kind"] == "relay":
                    out.append(f"  relay: coil {' - '.join(b['coil'])}")
                    for pin, ds in b.get("coil_drivers", {}).items():
                        if ds:
                            out.append(f"    coil pin {pin} <- {', '.join(ds[:4])}{' ...' if len(ds) > 4 else ''}")
                    for sw in b["switches"]:
                        if sw["no"]:
                            out.append(f"    {sw['common']} -> {', '.join(sw['no'])}  closes when energised")
                        if sw["nc"]:
                            out.append(f"    {sw['common']} -> {', '.join(sw['nc'])}  closed at rest, opens when energised")
                elif b.get("positions"):
                    out.append(f"  switch positions ({b.get('positions_source', '')}):")
                    for pos in b["positions"]:
                        cl = ", ".join(f"{fn(a)} -> {fn(z)}" for a, z in pos["closed"]) or "open"
                        out.append(f"    {pos['name']:<6} {cl}")
            for p in c["pins"]:
                n = self.net(p)
                ends = ", ".join(self._label(e) for e in n["ends"]) or "(no wire found)"
                col = "/".join(self.colors(n["edges"]))
                out.append(f"  {p:<14} [{col:<9}] -> {ends}")
            return "\n".join(out)
        if ident in self.nodes:
            n = self.net(ident)
            out.append(f"{ident}  ({self._label(ident)})")
            out.append(f"  wire colours: {', '.join(self.colors(n['edges'])) or '?'}")
            sh = sorted({self.g["edges"][i].get("shield") for i in n["edges"]} - {None})
            for sid in sh:
                info = self.g.get("shields", {}).get(sid, {})
                out.append(f"  shielded: {sid} (drain -> {info.get('drain') or 'not drawn'})")
            out.append(f"  passes through: {', '.join(n['via']) or '-'}")
            out.append("  reaches:")
            for e in n["ends"]:
                out.append(f"    {e:<18} {self._label(e)}")
            pages = sorted({self.g['edges'][i]['page'] for i in n['edges']})
            out.append(f"  drawn on pages: {', '.join(map(str, pages))}")
            return "\n".join(out)
        hits = [k for k, c in self.comps.items() if ident.lower() in (k + " " + c["name"]).lower()]
        return "No exact match. Did you mean: " + ", ".join(hits[:20]) if hits else f"Nothing called {ident!r}"

    def _label(self, nid):
        n = self.nodes.get(nid, {})
        c = self.comps.get(n.get("connector") or nid, {})
        return f"{c.get('name', '')}".strip() or nid
