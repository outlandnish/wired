"""Cross-page consistency audit of graph.json:  wired audit out/graph.json [max-per-section]"""
import json, sys, collections


def audit(graph_path, limit=12):
  issues = find_issues(json.load(open(graph_path)))
  report(issues, limit)


def find_issues(g):
  """Every cross-page check, as {section: [items]}."""
  N, E, C = g["nodes"], g["edges"], g["components"]
  decided = g.get("decided_pins", {})
  PASS = {"jb", "joint", "junction"}
  by_pin = collections.defaultdict(list)
  for i, e in enumerate(E):
      for a in (e["a"], e["b"]):
          by_pin[a].append(i)

  def far_ends(nid, colour):
      """Device pins a wire of this colour leads to from pin nid (through splices, hubs, page edges)."""
      out, seen, st = set(), {nid}, [nid]
      while st:
          x = st.pop()
          for i in by_pin[x]:
              e = E[i]
              if e["kind"] != "wire" or e["color"] != colour:
                  continue
              y = e["b"] if e["a"] == x else e["a"]
              if y in seen:
                  continue
              seen.add(y)
              if N.get(y, {}).get("kind") == "pin":
                  out.add(y)
              else:
                  st.append(y)
      return out

  def separate_wires(nid, cols):
      """Different colours on one pin are different wires when each leads somewhere the others don't
      (the IG2 fuse output: P to A/B MAIN, GR to the IGS relay coil). The same far end in two colours is
      a real disagreement."""
      ends = [far_ends(nid, c) for c in cols]
      return all(ends) and all(not (ends[i] & ends[j]) for i in range(len(ends)) for j in range(i + 1, len(ends)))

  issues = collections.defaultdict(list)
  for nid, n in N.items():
      if n["kind"] != "pin":
          continue
      wires = [E[i] for i in by_pin[nid] if E[i]["kind"] == "wire" and E[i]["color"]]
      cols = collections.defaultdict(set)
      conds = collections.defaultdict(list)
      for e in wires:
          cols[e["color"]].add(e["page"])
          conds[e["color"]].append({f: v for f, v in e.get("cond", [])})
      def compatible(a, b):
          return all(a[f] == b[f] for f in a if f in b)
      if len(cols) > 1 and decided.get(nid) == "both":
          issues["colours you marked as both real"].append((nid, dict((k, sorted(v)) for k, v in cols.items())))
          continue
      if len(cols) > 1 and separate_wires(nid, cols):
          issues["separate wires of different colours (ok)"].append((nid, dict((k, sorted(v)) for k, v in cols.items())))
          continue
      if len(cols) > 1:
          ks = list(cols)
          # colours seen only under mutually exclusive options are legitimate variants
          # ...or drawn side by side on one page as exclusive options (other pages showing one variant only)
          bypage = collections.defaultdict(lambda: collections.defaultdict(list))
          for e in wires:
              bypage[e["page"]][e["color"]].append({f: v for f, v in e.get("cond", [])})
          def split_on_page(a, b):
              return any(pc.get(a) and pc.get(b) and all(x and y and not compatible(x, y) for x in pc[a] for y in pc[b])
                         for pc in bypage.values())
          excl = all(not any(compatible(x, y) for x in conds[ks[i]] for y in conds[ks[j]]) or split_on_page(ks[i], ks[j])
                     for i in range(len(ks)) for j in range(i + 1, len(ks)))
          if excl:
              issues["variant colours (ok)"].append((nid, dict((k, sorted(v)) for k, v in cols.items())))
              continue
      if n.get("ctype") in PASS:
          if len(cols) > 2:
              issues["joint pin with >2 wire colours"].append((nid, dict((k, sorted(v)) for k, v in cols.items())))
      elif len(cols) > 1:
          issues["device pin with conflicting wire colours"].append((nid, dict((k, sorted(v)) for k, v in cols.items())))
  for e in E:
      na, nb = N.get(e["a"], {}), N.get(e["b"], {})
      if e["kind"] == "wire" and na.get("kind") == nb.get("kind") == "pin" and na.get("connector") == nb.get("connector") \
              and na.get("ctype") not in PASS:
          issues["wire looping back to same device"].append((e["a"], e["b"], e["color"], e["page"]))
      if e["kind"] == "wire" and not e["color"]:
          issues["wire with no colour label"].append((e["a"], e["b"], e["page"]))
  for cid, comp in C.items():
      f = comp.get("face")
      if not f:
          continue
      for pid in comp.get("pins", []):
          pin = pid.rsplit("-", 1)[1]
          if pin.startswith("*") or pin == "E":
              continue                    # internal contacts, unnumbered leads and case grounds have no cavity
          if pin not in f["pins"]:
              from .errata import note_for
              known = note_for(g, "face", pid)
              issues["known manual errors (wired/errata.py)" if known else "pin not on the connector's face (section K)"].append(
                  (pid, known or f"face has {len(f['pins'])} cavities", [a[0] for a in N[pid]["at"]]))
  for nid in N:
      if nid.startswith("?"):
          issues["unresolved pin id"].append((nid, [a[0] for a in N[nid]["at"]]))
  return issues


def report(issues, limit=12):
  pages_issue = collections.Counter()
  for k, lst in issues.items():
      for it in lst:
          for x in it:
              if isinstance(x, int): pages_issue[x] += 1
              if isinstance(x, dict):
                  for v in x.values():
                      for p in v: pages_issue[p] += 1
              if isinstance(x, list):
                  for p in x: pages_issue[p] += 1
  for k, lst in issues.items():
      print(f"\n## {k}: {len(lst)}")
      for it in lst[:limit]:
          print("  ", it)
  print("\npages with most issues:", pages_issue.most_common(20))


if __name__ == "__main__":
    audit(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 12)
