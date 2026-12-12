"""Compare two builds pin by pin: which device pins gained or lost connections.

    wired diff old/graph.json new/graph.json

Connections are followed through wires, splices, J/B pins, harness joints and junction connectors and stop at
device pins (so a relay coil or a fuse doesn't merge unrelated circuits). Diodes count as conductors here.
A refactor is safe when nothing is lost.
"""
from __future__ import annotations

import json
from collections import defaultdict

PASS = ("jb", "joint", "junction")


def nets(path):
    g = json.load(open(path))
    N, E = g["nodes"], g["edges"]
    adj = defaultdict(set)
    for e in E:
        if e["kind"] != "drain":
            adj[e["a"]].add(e["b"]); adj[e["b"]].add(e["a"])
    for k in g["components"]:
        if k.startswith("DIODE:"):
            adj[k + "-A"].add(k + "-K"); adj[k + "-K"].add(k + "-A")
    dev = lambda k: N.get(k, {}).get("kind") in ("pin", "ground") and N[k].get("ctype") not in PASS \
        and not k.startswith("DIODE:")
    out = {}
    for start in N:
        if not dev(start):
            continue
        seen, q, ends = {start}, [start], set()
        while q:
            cur = q.pop()
            for nx in adj[cur]:
                if nx in seen:
                    continue
                seen.add(nx)
                if dev(nx):
                    ends.add(nx)
                else:
                    q.append(nx)
        out[start] = ends
    return out


def diff(old, new, log=print, limit=20):
    a, b = nets(old), nets(new)
    lost = {p: sorted(a[p] - b[p]) for p in a if p in b and a[p] - b[p]}
    gained = {p: sorted(b[p] - a[p]) for p in b if p in a and b[p] - a[p]}
    gone = sorted(set(a) - set(b)); added = sorted(set(b) - set(a))
    log(f"pins: {len(a)} -> {len(b)} ({len(added)} new, {len(gone)} gone)")
    log(f"lost connections: {len(lost)} pins")
    for p in sorted(lost)[:limit]:
        log(f"  - {p}: {', '.join(lost[p][:6])}{' ...' if len(lost[p]) > 6 else ''}")
    log(f"gained connections: {len(gained)} pins")
    for p in sorted(gained)[:limit]:
        log(f"  + {p}: {', '.join(gained[p][:6])}{' ...' if len(gained[p]) > 6 else ''}")
    if gone:
        log(f"gone: {', '.join(gone[:limit])}")
    return {"lost": lost, "gained": gained, "gone": gone, "added": added}
