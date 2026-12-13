"""wired merge: a body from one manual, the engine bay from another, joined at the harness joints."""
from wired.merge import merge, renumber


def pin(cid, p, func=None, ctype="part"):
    n = {"id": f"{cid}-{p}", "kind": "pin", "connector": cid, "pin": str(p), "ctype": ctype, "at": [[1, 0, 0]]}
    if func:
        n["func"] = func
    return n


def car(engine_part, engine_func, extra_joint_wire=False):
    """D1 (body) - AD1 (joint) - an engine bay part; the swap's harness may use a second joint pin"""
    nodes = {n["id"]: n for n in [
        pin("D1", 1, "SIG"), pin("AD1", 1, ctype="joint"), pin("AD1", 2, ctype="joint"),
        pin(engine_part, 1, engine_func), pin(engine_part, 2, "NEW"),
        {"id": "p5:S0", "kind": "splice", "at": [[5, 0, 0]]}]}
    edges = [{"a": "D1-1", "b": "AD1-1", "color": "R", "kind": "wire", "page": 5},
             {"a": "AD1-1", "b": "p5:S0", "color": "R", "kind": "wire", "page": 5},
             {"a": "p5:S0", "b": f"{engine_part}-1", "color": "R", "kind": "wire", "page": 5}]
    if extra_joint_wire:
        edges.append({"a": "AD1-2", "b": f"{engine_part}-2", "color": "G", "kind": "wire", "page": 5})
    comps = {"D1": {"id": "D1", "type": "part", "name": "Body Switch", "pins": ["D1-1"], "pages": [5]},
             "AD1": {"id": "AD1", "type": "joint", "name": "Harness joint AD1", "pins": ["AD1-1", "AD1-2"], "pages": [5]},
             engine_part: {"id": engine_part, "type": "part", "name": "Engine Sensor",
                           "pins": [f"{engine_part}-1", f"{engine_part}-2"], "pages": [5]}}
    return {"source": "x.pdf", "publication": "P", "nodes": nodes, "edges": edges, "components": comps,
            "pages": {"5": {"title": "t", "system": "Engine"}}, "sources": []}


def test_renumber_keeps_pins_and_moves_pages():
    g = renumber(car("A1", "X"))
    assert "p1005:S0" in g["nodes"] and "A1-1" in g["nodes"] and "1005" in g["pages"]
    assert all(e["page"] == 1005 for e in g["edges"])


def test_engine_bay_from_the_swap_joined_at_the_joint():
    g = merge(car("A1", "OLD"), car("A2", "NEWSIG", extra_joint_wire=True), log=lambda *a: None)
    assert "A1" not in g["components"] and "A2" in g["components"] and "D1" in g["components"]
    ends = {e["b"] for e in g["edges"] if e["a"] == "p1005:S0"} | {e["a"] for e in g["edges"] if e["b"] == "p1005:S0"}
    assert ends == {"AD1-1", "A2-1"}                                    # the 2017 harness on the engine side
    assert any(e["a"] == "D1-1" and e["b"] == "AD1-1" for e in g["edges"])  # the body's wire on the other
    by = {r["pin"]: r for r in g["merge"]["boundary"]}
    assert by["AD1-1"]["issue"] == "the signal at the engine bay end differs"
    assert by["AD1-2"]["issue"].startswith("the swapped harness has a wire here")
    assert g["merge"]["parts"]["dropped_from_base"] == ["A1"]


def test_answer_as_swap_joins_what_the_swaps_body_had():
    # the swap's own body wires joint pin AD1-2 to D1-1 (say, inside a J/B); the base's drawings show nothing there
    swap = car("A2", "NEWSIG", extra_joint_wire=True)
    swap["edges"].append({"a": "AD1-2", "b": "D1-1", "color": "W", "kind": "wire", "page": 5})
    g = merge(car("A1", "OLD"), swap, log=lambda *a: None, answers={"AD1-2": {"answer": "as-swap"}})
    assert ["AD1-2", "D1-1"] in g["merge"]["linked_by_answers"]
    assert any(e.get("answer") == "as-swap" and {e["a"], e["b"]} == {"AD1-2", "D1-1"} for e in g["edges"])
    assert next(r for r in g["merge"]["boundary"] if r["pin"] == "AD1-2")["answer"] == {"answer": "as-swap"}
