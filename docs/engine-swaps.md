# Engine swaps: one car from two manuals

A car with its engine bay from another year (a 2014 body with a 2017 engine, ECM and engine bay harness) is two
manuals' worth of wiring. `wired merge` builds it:

```
wired merge manuals/BRZ-wiring.pdf manuals/BRZ-2018-wiring.pdf -o out/mycar
wired boundary out/mycar/graph.json          # where the swapped harness meets the body
wired serve manuals/BRZ-wiring.pdf -o out/mycar
wired mcp out/mycar/graph.json
```

The first manual is the body, the second the engine bay (each is built into `out/<name>/` if needed; graph.json
files work too). Toyota connector codes start with their harness's letter, and two-letter joints name the two
harnesses they join (AD1: engine room main wire A to instrument panel wire D), so the cut follows the harnesses:
`--harness A,B,C,L,d` (the default) takes the engine room main wire, No. 2 engine room wire, engine wire,
transmission wire and the CPC solenoid's from the second manual, with the engine room fuses, relays and J/B
(1A..1E), the battery and the grounds on those harnesses. Each run of wire comes from the manual of the harness it
belongs to; the two meet at the joints (AD1..AD3, DA1..DA3) and at body parts the engine bay harness plugs into
(the instrument panel J/B).

`wired boundary` lists every connector cavity there that doesn't line up: a wire on one side and not the other, a
signal that ends somewhere else, the swap's own body wired differently, colours. These are the places the swap
had to be adapted (or wasn't). The second manual's pages are numbered from 1000 (1052 is its page 52); the viewer
shows them from that PDF. The repair manual data for the engine bay comes from the second manual's build, so the
ECM's per-state outputs are only modelled when that has a `.service.json` too.

Back to the [README](../README.md).
