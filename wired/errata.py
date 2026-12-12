"""Mistakes in the manuals themselves, found while checking the model: recorded once, with the evidence, so they
show as known errors instead of open problems. Keyed by the wiring diagram's publication code (printed on every
page: "BRZ (G4400BE)") and, for the service manual, by its page numbers.

Nothing here changes the model. A colour error is still a question for you in the viewer (the note says what
the evidence points to); a face error and a service-manual table error just stop counting against the reading.
"""
from __future__ import annotations

import re

ERRATA = {
    "G4400BE": [
        {"kind": "colour", "pins": ["RELAY:IGS-5"],
         "note": "p53 draws this wire W-B; p63 and p118, and the 2018 manual's p53, draw W-R. W-R is most likely "
                 "right."},
        {"kind": "face", "pins": ["D1-3", "D1-4"],
         "note": "Section K draws connector D1 with 2 cavities, but pins 3 and 4 are wired; the 2018 manual shows "
                 "it with 4."},
        {"kind": "face", "pins": [f"a1-{i}" for i in range(3, 10)],
         "note": "Section K draws connector a1 with 2 cavities, but pins up to 9 are wired; the 2018 manual shows "
                 "it with 9."},
        {"kind": "face", "pins": ["a2-3", "a2-4"],
         "note": "Section K draws connector a2 with 2 cavities, but pins 3 and 4 are wired; the 2018 manual shows "
                 "it with 4."},
    ],
    # the 2014 service manual (terminal tables), by page
    "service": [
        {"kind": "table", "sm_page": 2955, "pins": ["3A-28", "3B-13", "D5-5", "D5-6", "D5-7"],
         "note": "This interior lighting table pairs 3A-28 with the passenger's door and 3B-13 with the driver's; "
                 "the door lock and smart entry tables and the wiring diagram (3A-28 to the LH door switch H21) "
                 "say the reverse. Its courtesy-lamp readings don't fit lamps fed from the battery and grounded "
                 "by the body ECU either."},
    ],
}


def publication(doc):
    """The wiring diagram's publication code, from its page footers ("BRZ (G4400BE)")."""
    for i in range(min(len(doc), 80)):
        m = re.search(r"\(([A-Z]\d{4}[A-Z]{2})\)", doc[i].get_text())
        if m:
            return m.group(1)
    return None


def for_graph(graph):
    return ERRATA.get(graph.get("publication") or "", [])


def note_for(graph, kind, pin):
    return next((e["note"] for e in for_graph(graph) if e["kind"] == kind and pin in e["pins"]), None)


def service_note(pin, page):
    return next((e["note"] for e in ERRATA["service"] if e["sm_page"] == page and pin in e["pins"]), None)
