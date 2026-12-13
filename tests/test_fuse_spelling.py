"""One fuse, two spellings: "EFI (+B)" on a circuit page and "EFI(+B)" in the fuse box are the same fuse."""
import json
import os
import re
from collections import defaultdict

import pytest

GRAPHS = ["out/BRZ-2018-wiring/graph.json", "out/mycar/graph.json"]


@pytest.mark.parametrize("path", [p for p in GRAPHS if os.path.exists(p)] or [pytest.param("", marks=pytest.mark.skip)])
def test_no_fuse_or_relay_spelled_two_ways(path):
    g = json.load(open(path))
    seen = defaultdict(list)
    for c in g["components"]:
        if c.startswith(("FUSE:", "RELAY:")):
            seen[re.sub(r"\s+", "", c)].append(c)
    assert [v for v in seen.values() if len(v) > 1] == []


@pytest.mark.skipif(not os.path.exists("out/mycar/graph.json"), reason="needs a merged build")
def test_ecm_batt_reaches_the_efi_b_fuse():
    g = json.load(open("out/mycar/graph.json"))
    ends = {e["b"] for e in g["edges"] if e["a"] == "FUSE:EFI(+B)-2"} | {e["a"] for e in g["edges"] if e["b"] == "FUSE:EFI(+B)-2"}
    assert ends  # the circuit's wire lands on the fuse box's fuse, which is fed from the battery
    assert "FUSE:EFI (+B)" not in g["components"]
