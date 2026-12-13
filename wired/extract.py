"""Per-page extraction for Toyota/Subaru-style vector electrical wiring diagrams (EWD).

A system-circuit page is turned into a small netlist:
  terminals  - pins (connector code + pin no.), splices, grounds, off-page stubs
  wires      - runs of conductor between terminals, with wire colour label
Everything keeps its page coordinates so the viewer can highlight the source.
"""
from __future__ import annotations

import math
from collections import Counter
import os
import re
from collections import defaultdict
from dataclasses import dataclass, field, asdict

import pymupdf as fitz

# ---------------------------------------------------------------- constants
BLUE_FILL = (0.78, 0.92, 0.99)        # component bodies
GRAY_FILL = (0.82, 0.83, 0.83)        # junction blocks / J/B connectors
WIRE_MIN_WIDTH = 0.8                  # 0.85 = internal leads / J/B busbars, 5.1 = harness wires
SNAP = 2.0                            # endpoint coincidence tolerance (pt)


class Margins:
    """Page-edge bands as fractions of the page width (measured on this manual's 595 pt A4 pages; another
    page size gets the same bands scaled). Set per page by extract_page."""
    BANDS = {"wire": (48.0, 548.0),   # a harness wire ending outside these continues on the facing page
             "lead": (47.0, 545.0),   # a thin lead / busbar likewise (it must run right to the border)
             "near": (60.0, 535.0)}   # "near the edge": a body's cut line, an open-ended internal block

    def __init__(self, width=595.0):
        for k, (l, r) in self.BANDS.items():
            setattr(self, k + "_l", width * l / 595.0)
            setattr(self, k + "_r", width * r / 595.0)


M = Margins()

COLOR_CODES = {"B", "W", "R", "G", "L", "Y", "BR", "LG", "GR", "O", "P", "SB", "V",
               "BE", "LA", "PU", "DG", "DL", "T"}
RE_PIN = re.compile(r"^\d{1,3}$")
RE_LETTER = re.compile(r"^[A-Z]$")
RE_JB = re.compile(r"^\d{1,2}[A-Z]$")          # J/B connectors: 1D, 3A, 2B ...
RE_JOINT = re.compile(r"^(?:[A-Z]{2}|[A-Z][a-z]|[a-z][A-Z])\d{1,2}$")    # harness-to-harness: AD2, AC1, Ge1, aD1
RE_CODE = re.compile(r"([A-Za-z]{1,2}\d{1,3})(?:\(([A-Z])\))?")


def norm_dash(s: str) -> str:
    return s.replace("–", "-").replace("—", "-").strip()


def is_color_label(s: str) -> bool:
    parts = norm_dash(s).split("-")
    return 1 <= len(parts) <= 2 and all(p in COLOR_CODES for p in parts)


@dataclass
class Text:
    text: str
    bbox: tuple
    bold: bool
    size: float
    dir: tuple

    @property
    def c(self):
        x0, y0, x1, y1 = self.bbox
        return ((x0 + x1) / 2, (y0 + y1) / 2)


@dataclass
class Seg:
    a: tuple
    b: tuple
    color: tuple
    width: float


@dataclass
class Terminal:
    id: str            # global id e.g. "A49-2", "1D-1", "GND:A7"; page-local for splices
    kind: str          # pin | splice | ground | offpage | end
    xy: tuple
    connector: str = ""
    pin: str = ""
    extra: dict = field(default_factory=dict)


@dataclass
class Wire:
    a: str
    b: str
    color: str
    kind: str          # wire | internal
    path: list         # list of segments [[x0,y0,x1,y1],...] for highlighting
    tags: list = field(default_factory=list)   # option tags: "*2", "A/T", "M/T" ...
    shield: str = ""                            # id of the shield this wire runs inside


# ---------------------------------------------------------------- helpers
# base stroke colour of each wire colour code, as the manual draws it (stripes are thinner strokes on top)
STROKE_RGB = {"B": (0.14, 0.12, 0.13), "BE": (0.74, 0.66, 0.58), "BR": (0.66, 0.33, 0.2), "G": (0.0, 0.65, 0.32),
              "GR": (0.58, 0.59, 0.6), "L": (0.0, 0.68, 0.94), "LG": (0.51, 0.79, 0.61), "O": (0.97, 0.58, 0.11),
              "P": (0.95, 0.53, 0.72), "R": (0.93, 0.11, 0.14), "SB": (0.55, 0.85, 0.97), "V": (0.44, 0.17, 0.57),
              "Y": (1.0, 0.87, 0.0), "W": (1.0, 1.0, 1.0)}


def calibrate_palette(doc, pages, log=None):
    """Measure each colour code's stroke colour from the manual itself: for plain one-colour labels ("R",
    "LG"), the colour of the wire stroke the label sits beside. Codes seen too rarely keep the defaults."""
    from collections import Counter as _C
    seen = defaultdict(_C)
    for pno in pages:
        page = doc[pno - 1]
        strokes = [st for st in geometry(page).strokes if st.kind == "l" and st.color is not None and st.width >= 2]
        for l in read_wire_labels(page):
            c = l["color"]
            if not c or "-" in c:
                continue
            near = [(_pt_seg_dist(l["c"], st.a, st.b), st) for st in strokes
                    if c == "W" or st.color != (1.0, 1.0, 1.0)]          # white casings sit under every wire
            near = [x for x in near if x[0] < 9.0]
            if near:
                st = min(near, key=lambda x: x[0])[1]
                seen[c][tuple(round(v, 2) for v in st.color)] += 1
    changed = []
    for c, cnt in seen.items():
        rgb, n = cnt.most_common(1)[0]
        if n >= 5 and n >= 0.6 * sum(cnt.values()):
            if c not in STROKE_RGB or STROKE_RGB[c] != rgb:
                changed.append(c)
            STROKE_RGB[c] = rgb
    if log and changed:
        log(f"stroke colours measured for: {', '.join(sorted(changed))}")
    return dict(STROKE_RGB)


def stroke_code(rgb):
    """Colour code of a stroke colour, or None when it's none of the wire colours."""
    code, d = min(((k, sum((a - b) ** 2 for a, b in zip(v, rgb))) for k, v in STROKE_RGB.items()), key=lambda x: x[1])
    return code if d < 0.02 else None


def _dist(p, q):
    return math.hypot(p[0] - q[0], p[1] - q[1])


def _close(c, ref, tol=0.04):
    return c is not None and all(abs(a - b) < tol for a, b in zip(c, ref))


def _pt_seg_dist(p, a, b):
    ax, ay = a; bx, by = b; px, py = p
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    if L == 0:
        return _dist(p, a)
    t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L))
    return _dist(p, (ax + t * dx, ay + t * dy))


def _rect_dist(p, r):
    x0, y0, x1, y1 = r
    dx = max(x0 - p[0], 0, p[0] - x1)
    dy = max(y0 - p[1], 0, p[1] - y1)
    return math.hypot(dx, dy)


def _bbox_gap(r1, r2):
    dx = max(r2[0] - r1[2], 0, r1[0] - r2[2])
    dy = max(r2[1] - r1[3], 0, r1[1] - r2[3])
    return math.hypot(dx, dy)


class UF:
    def __init__(self):
        self.p = {}

    def f(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def u(self, a, b):
        self.p[self.f(a)] = self.f(b)


# ---------------------------------------------------------------- page reading
small_boxes: list = []      # little outlined boxes on wires (harness-joint codes live in these)

RE_WIRE_LABEL = re.compile(r"^(?P<col>[A-Z]{1,2}(?:-[A-Z]{1,2})?)?\s*(?:\((?P<tag>[^()]*)\))?$")


def parse_tags(inner: str) -> list[str]:
    """'∗2 A/T' -> ['*2', 'A/T'];  'A/T' -> ['A/T'];  '∗1' -> ['*1']"""
    inner = inner.replace("\u2217", "*").replace("\u2013", "-")
    out = [f"*{n}" for n in re.findall(r"\*\s*(\d+)", inner)]
    out += re.findall(r"\b(?:A/T|M/T|LHD|RHD)\b", inner)
    return out


def read_wire_labels(page):
    """Whole-line wire labels: 'W-R(A/T)', 'LG-R(*1)', 'Y-P', standalone '(*2 A/T)'."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            spans = [s for s in l["spans"] if s["text"].strip()]
            if not spans or any(s["size"] > 9 or s["flags"] & 16 for s in spans):
                continue
            txt = norm_dash("".join(s["text"] for s in spans)).replace("\u2217", "*").strip()
            m = RE_WIRE_LABEL.match(txt)
            if not m or not (m.group("col") or m.group("tag")):
                continue
            col = m.group("col") or ""
            if col and not is_color_label(col):
                continue
            tags = parse_tags(m.group("tag") or "")
            if m.group("tag") is not None and not tags:
                continue          # '(BAT)', '(Shielded)' ... not an option tag
            x0, y0, x1, y1 = l["bbox"]
            out.append({"color": col, "tags": tags, "c": ((x0 + x1) / 2, (y0 + y1) / 2), "bbox": (x0, y0, x1, y1)})
    return out


def read_name_lines(page):
    """Whole text lines (spans joined) with direction, for destination labels next to arrowheads."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            spans = [s for s in l["spans"] if s["text"].strip()]
            if not spans or any(s["size"] > 9 or s["flags"] & 16 for s in spans):
                continue
            txt = norm_dash(" ".join(s["text"].strip() for s in spans)).replace("\u2217", "*")
            if len(txt) < 3 or RE_PIN.match(txt) or is_color_label(txt.split("(")[0].strip()) \
                    or RE_JB.match(txt) or RE_JOINT.match(txt) or txt.startswith("*") \
                    or re.fullmatch(r"\(\s*[*\d\sA-Z/]*\)", txt):          # "(M/T)", "(*2 A/T)" are tags
                continue
            x0, y0, x1, y1 = l["bbox"]
            out.append({"text": txt, "bbox": (x0, y0, x1, y1), "c": ((x0 + x1) / 2, (y0 + y1) / 2),
                        "dir": tuple(round(v) for v in l["dir"])})
    return out


def read_variant_legend(page):
    """'∗ 2 : w/ Smart Entry & Start System' -> {'*2': 'w/ Smart Entry & Start System'}"""
    txt = page.get_text().replace("\u2217", "*")
    return {f"*{n}": d.strip() for n, d in re.findall(r"\*\s*(\d+)\s*:\s*([^\n]+)", txt)}


def _span_pieces(s, horizontal=True):
    """A span split where its text has a wide gap: PyMuPDF up to 1.26 (the one built for the browser) joins "11"
    and "GD1" into one span "11 GD1"; later versions keep them apart. A normal word space stays inside."""
    chars = s.get("chars")
    if not chars or not horizontal:
        if chars:
            t = "".join(c["c"] for c in chars)
            return [(t, tuple(s["bbox"]))]
        return [(s["text"], tuple(s["bbox"]))]
    pieces, cur = [], []
    for ch in chars:
        if ch["c"].isspace():
            x0, x1 = ch["bbox"][0], ch["bbox"][2]
            if x1 - x0 > 0.5 * s["size"]:
                pieces.append(cur); cur = []
                continue
        elif cur and not cur[-1]["c"].isspace() and ch["bbox"][0] - cur[-1]["bbox"][2] > 0.5 * s["size"]:
            pieces.append(cur); cur = []
        cur.append(ch)
    pieces.append(cur)
    pieces = [pc for pc in pieces if "".join(c["c"] for c in pc).strip()]
    if len(pieces) == 1:
        return [("".join(c["c"] for c in pieces[0]), tuple(s["bbox"]))]
    out = []
    for pc in pieces:
        t = "".join(c["c"] for c in pc)
        if not t.strip():
            continue
        xs = [c["bbox"] for c in pc if not c["c"].isspace()]
        out.append((t, (min(b[0] for b in xs), min(b[1] for b in xs), max(b[2] for b in xs), max(b[3] for b in xs))))
    return out


def read_texts(page) -> list[Text]:
    out = []
    for b in page.get_text("rawdict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                bold = bool(s["flags"] & 16) or "Bold" in s["font"]
                for t, bb in _span_pieces(s, abs(l["dir"][1]) < 0.01 and l["dir"][0] > 0):
                    t = t.strip()
                    if t:
                        out.append(Text(t, bb, bold, s["size"], tuple(round(v) for v in l["dir"])))
    return out


from .symbols import (_find_ovals, _find_diodes, _clip_out, _find_dots, _find_octagons,  # noqa: E402
                      find_resistors, classify_diode, classify_resistor, find_ground_symbols)
_geo_cache = {}


def geometry(page):
    """the page's drawing, read once (see geometry.py)"""
    from .geometry import Geometry
    key = (id(page.parent), page.number)
    if key not in _geo_cache:
        if len(_geo_cache) > 4:
            _geo_cache.clear()
        _geo_cache[key] = Geometry(page)
    return _geo_cache[key]


def read_geometry(page):
    segs, short, tiny, hair = [], [], [], []
    global small_boxes
    body_poly.clear()
    geo = geometry(page)
    # bodies: every blue-filled closed shape, whatever drew it (rectangle, quad, notched polygon)
    blue = []
    for sh in geo.shapes:
        if sh.fill is not None and _close(sh.fill, BLUE_FILL) and min(sh.size) > 3:
            blue.append(sh.bbox)
            if not sh.rect_like:
                body_poly[sh.bbox] = sh.pts          # notched / L-shaped body: real outline for "inside" tests
    gray = [sh.bbox for sh in geo.shapes if sh.fill is not None and _close(sh.fill, GRAY_FILL)]
    rect_shapes = [sh for sh in geo.shapes if sh.color is not None and sh.rect_like]
    small_boxes = [sh.bbox for sh in rect_shapes if 8 <= sh.size[0] <= 30 and 5 <= sh.size[1] <= 12]
    # outlined (unfilled) bodies, e.g. J/B fuse boxes
    outlined = [sh.bbox for sh in rect_shapes if sh.width >= WIRE_MIN_WIDTH and not sh.dashed
                and 12 <= sh.size[0] <= 420 and 12 <= sh.size[1] <= 600
                and not any(abs(sh.bbox[0] - b[0]) < 1 and abs(sh.bbox[1] - b[1]) < 1 and abs(sh.bbox[2] - b[2]) < 1
                            for b in blue)]
    # the page's harness wire width (5.1 pt here): the outline-pair rules below are scaled to it
    thick_w = sorted(st.width for st in geo.strokes if st.kind == "l" and st.color is not None and st.width >= 2)
    hw = thick_w[len(thick_w) // 2] if thick_w else 5.128
    for st in geo.strokes:
        if st.kind != "l" or st.color is None:
            continue
        a, b, w, col = st.a, st.b, st.width, st.color
        if 0.2 <= w < 0.5 and max(col) < 0.35 and not st.dashed:
            hair.append((a, b, 0))
        elif 0.25 * hw <= w < 0.31 * hw and max(col) < 0.35 and not st.dashed:
            hair.append((a, b, 1))            # a black wire's two edge strokes around its white stripe
        if w < WIRE_MIN_WIDTH:
            continue
        L = _dist(a, b)
        if 3 < L < 10 and w < 2:
            short.append((a, b))
        if L < 1.2 and w < 2:
            tiny.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2))
        axis = abs(a[0] - b[0]) < 0.3 or abs(a[1] - b[1]) < 0.3
        if 1.0 < w < 1.3:                # stripe drawn along a wire: part of the wire (it bridges jogs
            if L >= 3:                   # and diagonal kinks where the base stroke is absent)
                segs.append(Seg(a, b, tuple(round(c, 2) for c in col), 2.0))
            continue
        if w >= 2:                       # harness wire strokes
            if L >= 1.0:
                segs.append(Seg(a, b, tuple(round(c, 2) for c in col), w))
        elif max(col) > 0.35:
            continue                     # thin coloured stroke = stripe/edge of a harness wire
        elif (axis and L >= 5) or (not axis and L >= 10 and w < 1.0):
            segs.append(Seg(a, b, tuple(round(c, 2) for c in col), w))
    # plain white wires sometimes turn a corner with only their two thin outline strokes drawn:
    # a pair of parallel hairlines ~5pt apart is a wire; use its centreline
    # (a B-W wire likewise turns its corner with only its two black edges, ~3pt apart)
    hl = [h for h in hair if _dist(h[0], h[1]) >= 3]
    for i, (a1, b1, k1) in enumerate(hl):
        L1 = _dist(a1, b1)
        ux, uy = (b1[0] - a1[0]) / L1, (b1[1] - a1[1]) / L1
        for a2, b2, k2 in hl[i + 1:]:
            if k1 != k2:
                continue
            L2 = _dist(a2, b2)
            vx, vy = (b2[0] - a2[0]) / L2, (b2[1] - a2[1]) / L2
            if abs(ux * vy - uy * vx) > 0.03:
                continue                                    # not parallel
            if ux * vx + uy * vy < 0:
                a2, b2 = b2, a2                             # same orientation
            perp = abs((a2[0] - a1[0]) * uy - (a2[1] - a1[1]) * ux)
            if not ((0.68 * hw <= perp <= 1.27 * hw) if k1 == 0 else (0.49 * hw <= perp <= 0.78 * hw)):
                continue
            t = lambda q: (q[0] - a1[0]) * ux + (q[1] - a1[1]) * uy
            lo, hi = max(0, min(t(a2), t(b2))), min(L1, max(t(a2), t(b2)))
            if hi - lo < 2:
                continue
            pa = ((a1[0] + a2[0]) / 2, (a1[1] + a2[1]) / 2)
            pb = ((b1[0] + b2[0]) / 2, (b1[1] + b2[1]) / 2)
            segs.append(Seg(pa, pb, (1.0, 1.0, 1.0) if k1 == 0 else (0.14, 0.12, 0.13), 2.0))
    octagons = _find_octagons(short, page)
    segs = [s for s in segs if not any(_seg_in_rect(s, o) for o in octagons)]
    outlined = [r for r in outlined if not any(abs(r[0] - b[0]) < 1.5 and abs(r[1] - b[1]) < 1.5
                                               and abs(r[2] - b[2]) < 1.5 for b in blue)]
    # a block of an ECU's internal diagram (CPU, I/F) cut by the page break is drawn as three lines, a box
    # open toward the cut: two parallel lines of the same extent, closed at one end. It is an outline, not wiring
    hs = [s for s in segs if s.width < 2 and abs(s.a[1] - s.b[1]) < 0.3 and _dist(s.a, s.b) > 30]
    vs = [s for s in segs if s.width < 2 and abs(s.a[0] - s.b[0]) < 0.3]
    cut_lines = set()
    page_texts = read_texts(page)
    for i, h1 in enumerate(hs):
        x0, x1 = sorted((h1.a[0], h1.b[0])); y1 = h1.a[1]
        for h2 in hs[i + 1:]:
            u0, u1 = sorted((h2.a[0], h2.b[0])); y2 = h2.a[1]
            if not (6 < abs(y2 - y1) < 80 and abs(u0 - x0) < 3 and abs(u1 - x1) < 3):
                continue
            ya, yb = sorted((y1, y2))
            # strictly inside a device body: a body's own outline drawn over its fill lies on the fill's edge
            if not any(b[1] < ya - 3 and b[3] > yb + 3 and b[0] < x0 + 1 and b[2] > x1 - 1 for b in blue):
                continue
            close = lambda x: next((v for v in vs if abs(v.a[0] - x) < 1.5 and min(v.a[1], v.b[1]) <= ya + 1.5
                                    and max(v.a[1], v.b[1]) >= yb - 1.5), None)
            cl, cr = close(x0), close(x1)
            if cl is not None and cr is not None:
                continue                                  # a closed box
            if cl is None and cr is None:
                # open at both ends: a block spanning the whole page, recognised by its name inside it
                if not (x0 < M.near_l and x1 > M.near_r and any(x0 < t.c[0] < x1 and ya < t.c[1] < yb and len(t.text) >= 3
                                                     and not is_color_label(t.text) for t in page_texts)):
                    continue
            elif not (x0 < M.near_l if cl is None else x1 > M.near_r):
                continue                                  # the open end must face the page break
            cut_lines |= {id(h1), id(h2)} | {id(c) for c in (cl, cr) if c is not None}
            outlined.append((x0, ya, x1, yb))
    segs = [s for s in segs if id(s) not in cut_lines]
    bodies = blue + outlined
    segs = [s for s in segs if not (s.width < 2 and any(_on_box_edge(s, r) for r in bodies))]
    # thick strokes entirely inside a component body are symbol art (bulbs, motors), not harness
    def _mid_inside(s, r, m=2.0):
        x, y = (s.a[0] + s.b[0]) / 2, (s.a[1] + s.b[1]) / 2
        if not (r[0] + m < x < r[2] - m and r[1] + m < y < r[3] - m):
            return False
        return _in_poly((x, y), body_poly[r]) if r in body_poly else True
    # ...unless a wire colour is printed beside it: then it is wiring inside an assembly (the cruise control
    # switch's leads from its pins to its contacts, lamp units, the meter)
    colour_at = [t.c for t in read_texts(page) if t.size < 9 and not t.bold and is_color_label(t.text)]
    labelled = lambda s: any(_pt_seg_dist(c, s.a, s.b) <= 9 for c in colour_at)
    segs = [s for s in segs if not (s.width >= 2 and any(_mid_inside(s, r) for r in bodies) and not labelled(s))]
    # a peak of two thin diagonals inside a body (^, an airbag squib's element) is a load's artwork, not a
    # conductor; a single diagonal jog in an internal conductor (roll connector) stays
    diag_in = [i for i, s in enumerate(segs) if s.width < 2 and _axis(s) == "d" and any(_mid_inside(s, r) for r in bodies)]
    peak = set()
    for i in diag_in:
        for j in diag_in:
            if i < j:
                si, sj = segs[i], segs[j]
                shared = [p for p in (si.a, si.b) for q in (sj.a, sj.b) if _dist(p, q) < 0.6]
                slope = lambda s: (s.b[1] - s.a[1]) / ((s.b[0] - s.a[0]) or 1e-9)
                if shared and slope(si) * slope(sj) < 0:
                    peak.update((i, j))
    segs = [s for k, s in enumerate(segs) if k not in peak]
    # diodes / LEDs: a small closed triangle (hatched) with the cathode bar at its tip. Leads run straight
    # through them; cut the leads at the symbol so the diode becomes a one-way two-pin part.
    global diodes
    diodes = []
    for d in ([] if os.environ.get("WIRED_NO_DIODES") else _find_diodes(page)):   # env: compare builds without
        # only a diode drawn in line with a lead: after cutting, lead ends must sit at both its anode and its
        # cathode, or the cut would leave a loose end (LED symbols with leads bent round them stay uncut)
        ends = []
        for s in segs:
            for a, b in _clip_out(s.a, s.b, d["box"]):
                if (a, b) != (s.a, s.b):
                    ends += [a, b]
        near = lambda q: any(math.hypot(e[0] - q[0], e[1] - q[1]) <= 3.0 for e in ends)
        if near(d["anode"]) and near(d["cathode"]):
            diodes.append(d)
    if diodes:
        cut = []
        for s in segs:
            pieces = [(s.a, s.b)]
            for d in diodes:
                nxt = []
                for a, b in pieces:
                    nxt += _clip_out(a, b, d["box"])
                pieces = nxt
            cut += [Seg(a, b, s.color, s.width) for a, b in pieces if math.hypot(b[0] - a[0], b[1] - a[1]) >= 0.5]
        segs = cut
    return segs, bodies, gray, octagons, _find_dots(tiny, page)


diodes = []
body_poly = {}


def _in_poly(p, poly):
    x, y, inside = p[0], p[1], False
    for i in range(len(poly)):
        (x1, y1), (x2, y2) = poly[i], poly[i - 1]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


DBG_PT = tuple(map(float, os.environ["WIRED_DBG_PT"].split(","))) if os.environ.get("WIRED_DBG_PT") else None


def _segs_cross(p1, p2, q1, q2):
    """Proper crossing of two segments (not just touching at ends)."""
    def orient(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    d1, d2 = orient(q1, q2, p1), orient(q1, q2, p2)
    d3, d4 = orient(p1, p2, q1), orient(p1, p2, q2)
    return d1 * d2 < 0 and d3 * d4 < 0


def _axis(s):
    if abs(s.a[1] - s.b[1]) < 0.3:
        return "h"
    if abs(s.a[0] - s.b[0]) < 0.3:
        return "v"
    return "d"


# How strokes connect. Every join in the conductor graph is one of these, and is recorded with its rule name
# (WIRED_DBG_PT=x,y prints them). "thick" = harness wire stroke (>= 2 pt), "thin" = J/B busbar / lead.
#
#   rule          contact                                       joins when
#   end-end       an end within 2 pt of another stroke's end    always (unless at a pin label: pins split wires)
#   side-same     an end on the side of a stroke, same axis     always (collinear pieces of one line)
#   side-thin     a thin end on the side of a thin stroke       always (busbar T)
#   side-jog      a thick diagonal end on a straight wire       always (a jog merges; crossings are never diagonal)
#   side-dot      a thick end on the side of a thick wire       only at a junction dot
#   (no join)     thick end on a thin stroke, or vice versa     never (a lead lying under a harness wire)
#   cross-dot     two unbroken lines crossing                   only at a junction dot (same thickness class)
#   overlap       collinear thick strokes overlapping > 2 pt    always (spine + colour + stripe of one wire)
#   corner        perpendicular thick ends within 6 pt          always (striped wires are mitred short)
#   marker        ends at a pass-through marker / oval          always (J/B oval, relay-block number)
JOIN_RULES = ("end-end", "side-same", "side-thin", "side-jog", "side-dot", "cross-dot", "overlap", "corner", "marker")


def _contact_rule(s, s2, p, dots):
    """an end p of stroke s touching stroke s2: the rule that joins them, or None"""
    if min(_dist(p, s2.a), _dist(p, s2.b)) <= SNAP:
        return "end-end"
    if (s.width >= 2) != (s2.width >= 2):
        return None
    if s.width >= 2 and _axis(s) == "d" and _axis(s2) != "d":
        return "side-jog"
    if _axis(s) == _axis(s2) != "d":
        return "side-same"
    if s.width < 2 and s2.width < 2:
        return "side-thin"
    return "side-dot" if any(_dist(p, d) <= 3.5 for d in dots) else None


def _on_box_edge(s, r, tol=1.2):
    """Thin segment lying along one side of a component body (its outline, not a lead)."""
    (ax, ay), (bx, by) = s.a, s.b
    if abs(ay - by) < 0.3:   # horizontal
        if not (r[0] - tol <= min(ax, bx) and max(ax, bx) <= r[2] + tol):
            return False
        return abs(ay - r[1]) <= tol or abs(ay - r[3]) <= tol
    if abs(ax - bx) < 0.3:
        if not (r[1] - tol <= min(ay, by) and max(ay, by) <= r[3] + tol):
            return False
        return abs(ax - r[0]) <= tol or abs(ax - r[2]) <= tol
    return False


def _seg_in_rect(s, r, pad=0.8):
    return all(r[0] - pad <= p[0] <= r[2] + pad and r[1] - pad <= p[1] <= r[3] + pad for p in (s.a, s.b))


def parse_bold_codes(t: str):
    """'D51(A), z5(D), z8(E)' -> [('D51','A'),('z5','D'),('z8','E')]"""
    return [(m.group(1), m.group(2) or "") for m in RE_CODE.finditer(t)]


def page_title(texts):
    big = [t for t in texts if t.size > 12 and t.bold and t.bbox[1] < 70]
    big.sort(key=lambda t: (t.bbox[1], t.bbox[0]))
    return " ".join(t.text for t in big).strip()


# ---------------------------------------------------------------- main extraction
def extract_page(page, pno: int) -> dict:
    global M
    M = Margins(page.rect.width)
    texts = read_texts(page)
    segs, blue, gray, octagons, dots = read_geometry(page)
    dashed_strokes = [(st.a, st.b) for st in geometry(page).strokes if st.dashed and st.kind == "l"]
    cut_curves = [(st.a, st.b) for st in geometry(page).strokes          # the wavy cut, flattened
                  if st.kind == "c" and (min(st.a[0], st.b[0]) < M.near_l or max(st.a[0], st.b[0]) > M.near_r)]

    def _at_cut(q):
        """On the wavy line where a device body is cut by the page break (not a "{" continuation brace:
        that end lies outside any body)."""
        return (q[0] < M.near_l or q[0] > M.near_r) and _inside_any(q, blue, pad=3.0) \
            and any(_pt_seg_dist(q, a, b) < 2.5 for a, b in cut_curves)

    brace_strokes = [(st.a, st.b) for st in geometry(page).strokes
                     if st.kind == "c" and st.color is not None and max(st.color) < 0.35 and _dist(st.a, st.b) < 12]

    def _is_dashed(sg):
        return any(_pt_seg_dist(sg.a, a, b) < 0.5 and _pt_seg_dist(sg.b, a, b) < 0.5 for a, b in dashed_strokes)
    title = page_title(texts)
    small = [t for t in texts if t.size < 9]

    # --- connector labels (bold) and component names next to them
    labels = []  # {codes:[(code,letter)], bbox, name}
    used_name = set()
    for t in small:
        if not t.bold:
            continue
        codes = parse_bold_codes(t.text)
        if not codes:
            continue
        # name lines: non-bold, same orientation, hugging the label
        name_parts = []
        for j, u in enumerate(small):
            if u.bold or u.dir != t.dir or j in used_name:
                continue
            if RE_PIN.match(u.text) or is_color_label(u.text) or RE_LETTER.match(u.text):
                continue
            if _bbox_gap(t.bbox, u.bbox) < 2.5 or (
                    t.dir == (1, 0) and abs(u.bbox[0] - t.bbox[0]) < 2 and 0 <= u.bbox[1] - t.bbox[1] < 22) or (
                    t.dir != (1, 0) and abs(u.bbox[3] - t.bbox[3]) < 2 and 0 <= u.bbox[0] - t.bbox[0] < 22):
                name_parts.append((u, j))
        # a name line split into spans (at an apostrophe, a font change): follow it along the baseline
        grew = True
        while grew:
            grew = False
            for j, u in enumerate(small):
                if u.bold or u.dir != t.dir or j in used_name or any(j == k for _, k in name_parts):
                    continue
                for v, _ in name_parts:
                    if t.dir == (1, 0):
                        cont = abs(u.bbox[1] - v.bbox[1]) < 1.5 and -0.5 <= u.bbox[0] - v.bbox[2] < 5
                    else:
                        cont = abs(u.bbox[0] - v.bbox[0]) < 1.5 and -0.5 <= v.bbox[1] - u.bbox[3] < 5
                    if cont:
                        name_parts.append((u, j)); grew = True
                        break
        name_parts.sort(key=lambda x: (x[0].bbox[1], x[0].bbox[0]) if t.dir == (1, 0) else (x[0].bbox[0], -x[0].bbox[3]))
        for _, j in name_parts:
            used_name.add(j)
        blk = [t.bbox] + [u.bbox for u, _ in name_parts]
        block = (min(b[0] for b in blk), min(b[1] for b in blk), max(b[2] for b in blk), max(b[3] for b in blk))
        labels.append({"codes": codes, "bbox": t.bbox, "block": block,
                       "name": " ".join(u.text for u, _ in name_parts)})

    letter_map = {}
    for lab in labels:
        for code, letter in lab["codes"]:
            if letter:
                letter_map.setdefault(letter, []).append((code, lab))

    # --- named boxes without a code (fuses / relays inside a J/B or R/B)
    # one label per body, closest pairs first, measured from the whole label block (code + name lines)
    pairs = sorted((_bbox_gap(r, lab["block"]), bi, li) for bi, r in enumerate(blue)
                   for li, lab in enumerate(labels) if _bbox_gap(r, lab["block"]) < 26.0)
    box_lab, used_lab = {}, set()
    for d, bi, li in pairs:
        if bi in box_lab or li in used_lab:
            continue
        box_lab[bi] = labels[li]
        used_lab.add(li)
    # a body drawn for two connectors (e.g. "H27(A)" and "H28(B)" stacked beside one box): the left-over label's
    # letters also belong to that body
    box_codes = {bi: list(lab["codes"]) for bi, lab in box_lab.items()}
    for li, lab in enumerate(labels):
        if li in used_lab:
            continue
        near = [(d, bi) for d, bi, lj in pairs if lj == li]
        if near:
            bi = min(near)[1]
            have = {l for _, l in box_codes.get(bi, [])}
            if all(l and l not in have for _, l in lab["codes"]):
                box_codes.setdefault(bi, []).extend(lab["codes"])

    def box_label(r):
        return box_lab.get(blue.index(r))

    # every free (non-code, non-pin, non-colour) label goes to its nearest box
    # a block of a device's internal diagram: a box inside another body with nothing drawn in it but its name
    # (CPU, I/F, Torque Sensor). Switch-position frames and lamp sections enclose contacts and bulbs: not blocks
    _strokes = [st for st in geometry(page).strokes if st.color is not None]

    def empty_block(r):
        if not any(q != r and q[0] <= r[0] + 3 and q[1] <= r[1] + 0.5 and q[2] >= r[2] - 3 and q[3] >= r[3] - 0.5
                   and (q[2] - q[0]) * (q[3] - q[1]) > (r[2] - r[0]) * (r[3] - r[1]) for q in blue):
            return False
        for st in _strokes:
            mx, my = (st.a[0] + st.b[0]) / 2, (st.a[1] + st.b[1]) / 2
            if r[0] + 2 < mx < r[2] - 2 and r[1] + 2 < my < r[3] - 2:
                return False
        return True
    blocks = {bi for bi, r in enumerate(blue) if empty_block(r)}

    name_owner = {}
    for j, t in enumerate(small):
        if t.bold or j in used_name:         # rotated names count too ("FAN NO. 1 Relay")
            continue
        boxed_code = RE_JOINT.match(t.text) and _inside_any(t.c, small_boxes, pad=0.5)
        if RE_PIN.match(t.text) or RE_LETTER.match(t.text) or is_color_label(t.text) \
                or RE_JB.match(t.text) or boxed_code or t.text.startswith("(") \
                or "\u2217" in t.text or re.fullmatch(r"[\d\s]*(A/T|M/T)?\)", t.text.strip()):
            continue          # option-tag fragments "(", "*", "2 A/T)" are not part of a name
        best, bd = None, (9.0, 0)
        for bi, r in enumerate(blue):
            inside = r[0] <= t.c[0] <= r[2] and r[1] <= t.c[1] <= r[3]
            hov = min(t.bbox[2], r[2]) - max(t.bbox[0], r[0])
            vov = min(t.bbox[3], r[3]) - max(t.bbox[1], r[1])
            gap = 0 if inside else _bbox_gap(r, t.bbox)
            if not inside and hov <= 0 and vov <= 0:
                continue
            # text inside nested bodies names the innermost (a "Torque Sensor" block inside the steering column)
            key = (gap, (r[2] - r[0]) * (r[3] - r[1]) if inside and bi in blocks else 1e12)
            if key < bd:
                best, bd = bi, key
        if best is not None:
            name_owner.setdefault(best, []).append(t)

    def box_name(r):
        bi = blue.index(r)
        parts = sorted(name_owner.get(bi, []), key=lambda t: (round(t.bbox[1]), t.bbox[0]))
        name = norm_dash(" ".join(p.text for p in parts)).replace(". ", ".")
        if parts and not re.match(r"^\d+(?:\.\d+)?A\s", name):
            # fuse rating on its own line just above the name ("50A" over "HEATER")
            p0 = parts[0]
            for u in small:
                if re.fullmatch(r"\d+(?:\.\s?\d+)?\s?A", u.text.strip()) and abs(u.bbox[0] - p0.bbox[0]) < 3 \
                        and 0 < p0.bbox[1] - u.bbox[1] < 10:
                    return re.sub(r"\s", "", u.text) + " " + name
        return name

    def classify_named(name):
        n = name
        m = re.match(r"^(\d+(?:\.\d+)?A)\s+(.*)$", n)
        if m:
            return f"FUSE:{m.group(2).strip()}", n
        if n.endswith("Relay"):
            return f"RELAY:{n[:-5].strip()}", n
        return (f"PART:{n}" if n else ""), n

    boxes = []
    for r in blue:
        lab = box_label(r)
        if lab and any(not l for _, l in lab["codes"]):
            code = next(c for c, l in lab["codes"] if not l)
            boxes.append({"rect": r, "connector": code, "name": lab["name"]})
        elif lab:   # pins wired straight into a J/B: no letter, use the whole label as the key
            boxes.append({"rect": r, "connector": "/".join(c for c, _ in lab["codes"]), "name": lab["name"],
                          "multi": True})
        else:
            cid, nm = classify_named(box_name(r))
            boxes.append({"rect": r, "connector": cid or None, "name": nm})
    # a named block drawn inside a device (the steering column's Torque Sensor, a meter's CPU) is a part of
    # that device: named after it, so same-named blocks of different devices stay apart
    unl = 0
    for b in boxes:
        conn = b["connector"] or ""
        r = b["rect"]
        if blue.index(r) not in blocks:
            continue
        if not conn:                                  # a block with no name: one of its own on this page
            unl += 1
            b["name"] = f"Unlabelled block p{pno}-{unl}"
        elif not conn.startswith("PART:"):
            continue
        area = lambda q: (q[2] - q[0]) * (q[3] - q[1])
        parents = [q for q in boxes if q is not b and q["rect"][0] <= r[0] + 3 and q["rect"][1] <= r[1] + 0.5
                   and q["rect"][2] >= r[2] - 3 and q["rect"][3] >= r[3] - 0.5 and area(q["rect"]) > area(r)]
        if parents:
            par = min(parents, key=lambda q: (q["rect"][2] - q["rect"][0]) * (q["rect"][3] - q["rect"][1]))
            pname = par.get("name") or (par["connector"] or "").replace("PART:", "")
            if pname:
                b["name"] = f"{b['name']} in {pname}"
                b["connector"] = f"PART:{b['name']}"
                b["block"] = True
    seen_blk = Counter()
    for b in sorted((b for b in boxes if b.get("block")), key=lambda b: (b["rect"][1], b["rect"][0])):
        seen_blk[b["connector"]] += 1
        b["nth"] = f".{seen_blk[b['connector']]}"
    for b in boxes:
        if b.get("block") and seen_blk[b["connector"]] == 1:
            b["nth"] = ""                             # the only one of its name here
    # two fuses of one name but different ratings on one page (50A HEATER, 10A HEATER): keep them apart
    by_fuse = {}
    for b in boxes:
        if (b["connector"] or "").startswith("FUSE:"):
            by_fuse.setdefault(b["connector"], set()).add(b["name"].split()[0])
    for b in boxes:
        if len(by_fuse.get(b["connector"], ())) > 1:
            b["connector"] = f'{b["connector"]} {b["name"].split()[0]}'

    # --- pin labels: number + optional code to its right on same line
    pins = []
    consumed = set()
    horiz = [(i, t) for i, t in enumerate(small) if t.dir == (1, 0) and not t.bold]
    # in-line connectors on horizontal wires stack the pin number above (or below) the code: "3" over "AD3"
    stacked, stacked_letter = {}, {}
    for j, u in horiz:
        if RE_LETTER.match(u.text):
            # side pins: number stacked over the connector-letter circle ("3" above "(A)")
            for i, t in horiz:
                if i != j and RE_PIN.match(t.text) and abs(t.c[0] - u.c[0]) <= 4 and 4 <= abs(u.c[1] - t.c[1]) <= 11:
                    stacked_letter.setdefault(i, (j, u))
                    break
            continue
        if not (RE_JOINT.match(u.text) or RE_JB.match(u.text)):
            continue
        for i, t in horiz:
            if i == j or not RE_PIN.match(t.text) or abs(t.c[0] - u.c[0]) > 4:
                continue
            dy = u.c[1] - t.c[1]
            if 4 <= abs(dy) <= 11:
                stacked[i] = (j, u)
                break
    for i, t in horiz:
        if not RE_PIN.match(t.text):
            continue
        if i in stacked:
            pins.append((i, t, stacked[i]))
            consumed.add(stacked[i][0])
            continue
        code_t = None
        for j, u in horiz:
            if j == i or abs(u.c[1] - t.c[1]) > 1.5:
                continue
            gap = u.bbox[0] - t.bbox[2]
            if RE_JOINT.match(u.text) and _inside_any(u.c, [b["rect"] for b in boxes], pad=-0.5):
                continue      # "AM1", "IG2", "ST1" inside a component body are terminal names, not joints
            if -0.5 <= gap <= 6 and (RE_LETTER.match(u.text) or RE_JB.match(u.text) or RE_JOINT.match(u.text)):
                code_t = (j, u)
                break
        if code_t is None and i in stacked_letter and stacked_letter[i][0] not in consumed:
            code_t = stacked_letter[i]
        pins.append((i, t, code_t))
        if code_t:
            consumed.add(code_t[0])

    terminals: list[Terminal] = []
    passthru = []      # code-only markers (relay-block ovals etc): wires join through them
    pass_rects = []    # ovals the wire runs through: leads ending at their outline join
    ovals = _find_ovals(page)
    warnings = []

    def resolve_letter(letter, near):
        cands = letter_map.get(letter, [])
        if not cands:
            return None
        # a pin sitting on a component body belongs to that body's label
        body = min(range(len(blue)), key=lambda bi: _rect_dist(near, blue[bi]), default=None)
        if body is not None and _rect_dist(near, blue[body]) <= 22 and body in box_codes:
            for code, l2 in box_codes[body]:
                if l2 == letter:
                    return code
        return min(cands, key=lambda c: _rect_dist(near, c[1]["block"]))[0]

    for i, t, code_t in pins:
        if code_t:
            u = code_t[1]
            anchor = u.c
            if RE_LETTER.match(u.text):
                conn = resolve_letter(u.text, anchor)
                if not conn:
                    warnings.append(f"letter {u.text} unresolved at {tuple(round(v) for v in anchor)}")
                    conn = f"?{u.text}@p{pno}"
                kind = "connector"
            elif RE_JB.match(u.text):
                conn, kind = u.text, "jb"
            else:
                conn, kind = u.text, "joint"
            terminals.append(Terminal(f"{conn}-{t.text}", "pin", anchor, conn, t.text,
                                      {"ctype": kind, "radius": 7.5, "label": u.bbox}))
            continue
        anchor = t.c
        oval = next((o for o in ovals if o[0] <= anchor[0] <= o[2] and o[1] <= anchor[1] <= o[3]), None)
        if oval:
            pass_rects.append(oval)       # relay-block number in an oval (① = Engine Room R/B): wire passes on
            continue
        box = min(boxes, key=lambda b: _rect_dist(anchor, b["rect"]), default=None)
        if box is not None and _rect_dist(anchor, box["rect"]) <= 10:
            conn = box["connector"]
            if not conn:
                conn = f"?box@p{pno}:{int(box['rect'][0])},{int(box['rect'][1])}"
                warnings.append(f"bare pin {t.text} on unlabeled box {tuple(round(v) for v in box['rect'])}")
            terminals.append(Terminal(f"{conn}-{t.text}", "pin", anchor, conn, t.text,
                                      {"ctype": "part", "radius": 9.5, "name": box.get("name", ""),
                                       "label": t.bbox, "box": box["rect"]}))
        else:
            passthru.append(anchor)
    # a bare number in an oval (relay-block marker ①, or a pin number the label pass didn't take) that no
    # terminal uses: the wire passes through it
    used_lbl = {tuple(round(v, 1) for v in t.extra.get("label", ())) for t in terminals}
    for u in small:
        if RE_PIN.match(u.text) and tuple(round(v, 1) for v in u.bbox) not in used_lbl:
            for o in ovals:
                if o[0] - 1 <= u.c[0] <= o[2] + 1 and o[1] - 1 <= u.c[1] <= o[3] + 1:
                    pass_rects.append(o)
                    break
    # J/B codes standing alone in an oval (no pin number) are pass-throughs too
    for j, u in enumerate(small):
        if j not in consumed and not u.bold and u.dir == (1, 0) and RE_JB.match(u.text):
            passthru.append(u.c)

    # a motor symbol drawn inside a device (circle around "M", brushes as small boxes): a part of that device,
    # named by its printed label, whose leads end on it like a block's
    geo_ = geometry(page)
    for t in small:
        if t.text.strip() != "M" or t.bold:
            continue
        cs = [c for c in geo_.curves if all(_dist(q, t.c) < 12 for q in (c[0][0], c[0][3]))]
        if len(cs) < 3:
            continue
        xs = [q[0] for c in cs for q in c[0]]; ys = [q[1] for c in cs for q in c[0]]
        r = [min(xs), min(ys), max(xs), max(ys)]
        if not (r[0] < t.c[0] < r[2] and r[1] < t.c[1] < r[3]):
            continue
        circ = tuple(r)                              # brushes hugging the circle: small boxes or three-line U's
        for sh in geo_.shapes:
            if sh.rect_like and max(sh.size) < 9 and _bbox_gap(sh.bbox, circ) < 2:
                r = [min(r[0], sh.bbox[0]), min(r[1], sh.bbox[1]), max(r[2], sh.bbox[2]), max(r[3], sh.bbox[3])]
        for st in geo_.strokes:
            if st.kind == "l" and _dist(st.a, st.b) < 10 and all(_rect_dist(q, circ) < 5 for q in (st.a, st.b)):
                r = [min(r[0], st.a[0], st.b[0]), min(r[1], st.a[1], st.b[1]),
                     max(r[2], st.a[0], st.b[0]), max(r[3], st.a[1], st.b[1])]
        r = tuple(r)
        hosts = [b for b in boxes if b["rect"][0] <= r[0] and b["rect"][1] <= r[1] and b["rect"][2] >= r[2]
                 and b["rect"][3] >= r[3] and b.get("connector")]
        if not hosts:
            continue                                  # a motor that is a device of its own has its own body
        host = min(hosts, key=lambda b: (b["rect"][2] - b["rect"][0]) * (b["rect"][3] - b["rect"][1]))
        near = [l for l in read_name_lines(page) if _rect_dist(l["c"], r) < 22]
        grp, grew = near[:1], True
        while grew and grp:
            grew = False
            for l in near:
                if l not in grp and l["dir"] == grp[0]["dir"] and any(_bbox_gap(l["bbox"], g["bbox"]) < 2.5 for g in grp):
                    grp.append(l); grew = True
        d0 = grp[0]["dir"] if grp else (1, 0)
        label = " ".join(g["text"] for g in sorted(grp, key=lambda g: g["c"][0] * -d0[1] + g["c"][1] * d0[0]))
        pname = host.get("name") or host["connector"].replace("PART:", "")
        if pname.rstrip().endswith("Motor"):
            continue                                  # the device is the motor itself
        if "Motor" not in label or label.strip() == pname.strip():
            label = "Motor"                           # damper positions ("HOT", "DEF") and the device's own name
        nm = f"{label} in {pname}"
        same = [b for b in boxes if b.get("connector") == f"PART:{nm}"]
        for k, b in enumerate(same, 1):                # a second motor of the same name here (a mirror's two)
            b["nth"] = f".{k}"
        boxes.append({"rect": r, "connector": f"PART:{nm}", "name": nm, "block": True,
                      "nth": f".{len(same) + 1}" if same else ""})

    # named fuse / relay drawn without pin numbers (inside a J/B): its leads still connect.
    # Which pin number a lead is can't be read, so it becomes an unnumbered pin "<id>-*".
    pinned = {t.connector for t in terminals if t.kind == "pin"}
    for b in boxes:
        conn = b.get("connector")
        if not conn or conn in pinned or not conn.startswith(("FUSE:", "RELAY:", "PART:")):
            continue
        r = b["rect"]
        leads = []
        for sg in segs:
            for p_, q_ in ((sg.a, sg.b), (sg.b, sg.a)):
                if _rect_dist(p_, r) <= 1.5 and _rect_dist(q_, r) > 3:
                    # which side of the body the lead leaves from
                    side = min((("L", abs(p_[0] - r[0])), ("R", abs(p_[0] - r[2])),
                                ("T", abs(p_[1] - r[1])), ("B", abs(p_[1] - r[3]))), key=lambda x: x[1])[0]
                    if not any(_dist(p_, l[1]) < 2 for l in leads):
                        leads.append((side, p_))
        by_side = {}
        for side, p_ in leads:
            by_side.setdefault(side, []).append(p_)
        for side, pts in by_side.items():
            pts.sort(key=lambda q: q[1] if side in "LR" else q[0])
            for k, p_ in enumerate(pts, 1):
                pin = f"*{side}{k}"            # unnumbered lead, named by where it leaves the body
                if b.get("block"):             # an internal block's leads differ page to page, and a name can
                    pin = f"*p{pno}{b.get('nth', '')}{side}{k}"      # repeat on a page (three "I/F" blocks)
                elif conn.startswith("RELAY:"):
                    # a relay drawn without pin numbers is drawn mirrored on some pages (FR FOG: switch on the
                    # left on p195, coil on the left on p367): its "top-left lead" is a different pin per page
                    pin = f"*p{pno}{side}{k}"
                terminals.append(Terminal(f"{conn}-{pin}", "pin", p_, conn, pin,
                                          {"ctype": "part", "radius": 4.5, "name": b.get("name", ""),
                                           "label": (p_[0] - 1, p_[1] - 1, p_[0] + 1, p_[1] + 1),
                                           "box": r, "unnumbered": True}))

    for k, r in enumerate(octagons):
        terminals.append(Terminal(f"p{pno}:S{k}", "splice", ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2),
                                  extra={"rect": r}))
    # case grounds: a ground symbol hung straight off a device body (no ground-point code) grounds the device:
    # it gets pin "E" wired to the shared body-ground node GND:BODY
    case_grounds = []
    for gs in find_ground_symbols(page):
        tx, ty = gs["top"]
        for sg in segs:
            if sg.width >= 2 or abs(sg.a[0] - sg.b[0]) > 0.3:
                continue
            lo, hi = sorted((sg.a[1], sg.b[1]))
            if abs(sg.a[0] - tx) > 0.6 or abs(hi - ty) > 1.0:
                continue
            # the battery's - terminal: a lead from a pin well inside its body down to an unlabelled ground
            inner = next((b for b in boxes if b["connector"] and b["rect"][0] < tx < b["rect"][2]
                          and b["rect"][1] < lo < b["rect"][3] - 3), None)
            if inner and any(t.kind == "pin" and t.connector == inner["connector"] and _dist(t.xy, (tx, lo)) < 2
                             for t in terminals):
                terminals.append(Terminal("GND:BODY", "ground", (tx, ty), "GND:BODY", "",
                                          {"label": (tx - 0.5, ty - 0.5, tx + 0.5, ty + 0.5)}))
                break
            body = next((b for b in boxes if b["connector"] and b["rect"][0] < tx < b["rect"][2]
                         and abs(b["rect"][3] - lo) <= 1.5), None)
            if body:
                conn, top = body["connector"], (tx, lo)
                terminals.append(Terminal(f"{conn}-E", "pin", top, conn, "E",
                                          {"ctype": "part", "radius": 2.5, "name": body.get("name", ""), "case_ground": True,
                                           "label": (top[0] - 0.5, top[1] - 0.5, top[0] + 0.5, top[1] + 0.5)}))
                terminals.append(Terminal("GND:BODY", "ground", (tx, ty), "GND:BODY", "",
                                          {"label": (tx - 0.5, ty - 0.5, tx + 0.5, ty + 0.5)}))
                case_grounds.append(conn)
                break
    # switch contacts on a device's internal wiring (not reached from its pins): an internal pin each ("*c1"...)
    from .behavior import internal_contacts
    pins_at = {}
    for t in terminals:
        if t.kind == "pin":
            pins_at.setdefault(t.connector, []).append(t.xy)
    done_conn = set()
    for b in boxes:
        conn = b.get("connector")
        if not conn:
            continue
        r_ = b["rect"]
        on_box = lambda xy: r_[0] - 12 <= xy[0] <= r_[2] + 12 and r_[1] - 12 <= xy[1] <= r_[3] + 12
        if b.get("multi"):    # body labelled for several connectors: the one whose pins sit on it
            counts = Counter(t.connector for t in terminals if t.kind == "pin" and on_box(t.xy)
                             and t.connector in conn.split("/"))
            if not counts:
                continue
            conn = counts.most_common(1)[0][0]
        if conn in done_conn:
            continue
        found = internal_contacts(page, r_, pins_at.get(conn, []))     # the same pins the blade reader uses
        if found:
            done_conn.add(conn)
        for k, (cx, cy, rad) in enumerate(found, 1):
            terminals.append(Terminal(f"{conn}-*c{k}", "pin", (cx, cy), conn, f"*c{k}",
                                      {"ctype": "part", "radius": rad + 1.5, "name": b.get("name", ""),
                                       "internal": True,
                                       "label": (cx - rad - 0.3, cy - rad - 0.3, cx + rad + 0.3, cy + rad + 0.3)}))
    # resistors: a two-pin part per zigzag whose both ends meet a lead (pins 1, 2)
    lead_ends = [q for sg in segs for q in (sg.a, sg.b)]
    for k, rz in enumerate(find_resistors(page)):
        if not all(any(_dist(e, q) <= 2.5 for q in lead_ends) for e in rz["ends"]):
            continue
        host = next((b for b in boxes if _inside_any(rz["c"], [b["rect"]], pad=0)), None)
        conn = f"RES:p{pno}-{k + 1}"
        sub = classify_resistor(page, rz)
        nm = {"resistor": "Resistor", "variable": "Variable resistor", "thermistor": "Thermistor",
              "tapped": "Tapped resistor"}[sub] + \
            (f" in {host['name'] or host['connector']}" if host and (host.get("name") or host.get("connector")) else "")
        for pin, pt in zip(("1", "2"), sorted(rz["ends"])):
            terminals.append(Terminal(f"{conn}-{pin}", "pin", pt, conn, pin,
                                      {"ctype": "part", "radius": 2.5, "name": nm, "resistor": True, "sub": sub,
                                       "label": (pt[0] - 0.5, pt[1] - 0.5, pt[0] + 0.5, pt[1] + 0.5)}))
    # fuses drawn inside another body (the fusible link block's 140A ALT and 80A MAIN between the battery lead
    # and its terminals): a fuse of their own, named by the rating label beside them
    from .symbols import find_link_fuses
    tblocks = [(ln["bbox"], norm_dash("".join(sp["text"] for sp in ln["spans"])).strip())
               for b in page.get_text("dict")["blocks"] for ln in b.get("lines", [])]
    for lf in find_link_fuses(page):
        host = next((b for b in boxes if _inside_any(lf["c"], [b["rect"]], pad=0)), None)
        if not host or (host.get("connector") or "").startswith("FUSE:"):
            continue
        lab = None
        for bb, t in tblocks:
            m = re.match(r"^(\d+(?:\.\s?\d+)?A)\s+(\S.*)$", t)
            if m and _dist(((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2), lf["c"]) < 22:
                lab = (re.sub(r"\s", "", m.group(1)), m.group(2).strip())
                break
        if not lab:
            continue
        hx0, hy0, hx1, hy1 = host["rect"]
        edge = lambda q: min(q[0] - hx0, hx1 - q[0], q[1] - hy0, hy1 - q[1])
        # pin 1 toward the body's edge (its terminal), 2 inward
        e1, e2 = sorted(lf["ends"], key=edge)
        conn = f"FUSE:{lab[1]}"
        for pin, pt in (("1", e1), ("2", e2)):
            terminals.append(Terminal(f"{conn}-{pin}", "pin", pt, conn, pin,
                                      {"ctype": "fuse", "radius": 2.5, "name": f"{lab[0]} {lab[1]}", "link": True,
                                       "label": (pt[0] - 0.5, pt[1] - 0.5, pt[0] + 0.5, pt[1] + 0.5)}))
    # bulbs drawn inside a switch (the map light's bulb between +B and its slide switch): a load, conducting
    # like a resistor, so the switch's pivot behind it is wired. Bulbs that are a device of their own are not.
    from .symbols import find_lamps
    blade_bodies = [b["rect"] for b in boxes if b.get("connector")]
    for k, lp in enumerate(find_lamps(page)):
        host = next((b for b in boxes if _inside_any(lp["c"], [b["rect"]], pad=0)), None)
        if not host or not host.get("connector"):
            continue
        hr = host["rect"]
        has_contacts = sum(1 for t in terminals if t.connector == host["connector"] and t.extra.get("internal")) or \
            any(_inside_any(sg.a, [hr], pad=0) and _inside_any(sg.b, [hr], pad=0) and _axis(sg) == "d" for sg in segs)
        if not has_contacts:
            continue
        conn = f"LAMP:p{pno}-{k + 1}"
        nm = f"Lamp in {host['name'] or host['connector']}"
        for pin, pt in zip(("1", "2"), sorted(lp["ends"], key=lambda q: (q[1], q[0]))):
            terminals.append(Terminal(f"{conn}-{pin}", "pin", pt, conn, pin,
                                      {"ctype": "part", "radius": 2.5, "name": nm, "resistor": True, "sub": "lamp",
                                       "label": (pt[0] - 0.5, pt[1] - 0.5, pt[0] + 0.5, pt[1] + 0.5)}))
    # diodes: a two-pin part per symbol, A (anode) -> K (cathode)
    for k, dd in enumerate(diodes):
        host = next((b for b in boxes if _inside_any(dd["c"], [b["rect"]], pad=0)), None)
        conn = f"DIODE:p{pno}-{k + 1}"
        sub = classify_diode(page, dd)
        nm = {"diode": "Diode", "led": "LED", "photodiode": "Photodiode", "zener": "Zener diode"}[sub] + \
            (f" in {host['name'] or host['connector']}" if host and (host.get("name") or host.get("connector")) else "")
        for pin, pt in (("A", dd["anode"]), ("K", dd["cathode"])):
            terminals.append(Terminal(f"{conn}-{pin}", "pin", pt, conn, pin,
                                      {"ctype": "part", "radius": 2.5, "name": nm, "diode": True, "sub": sub,
                                       "label": (pt[0] - 0.5, pt[1] - 0.5, pt[0] + 0.5, pt[1] + 0.5)}))

    # ------------------------------------------------ conductor graph
    uf = UF()
    nbrs: dict[int, set] = {i: set() for i in range(len(segs))}

    why = {}         # (i, j) -> rule name

    def join(i, j, rule):
        uf.u(i, j); nbrs[i].add(j); nbrs[j].add(i)
        why.setdefault((min(i, j), max(i, j)), rule)

    for si in range(len(segs)):
        uf.f(si)
    pin_lbls = [(t.extra["label"], 4.5 if "box" not in t.extra else 8.0) for t in terminals if t.kind == "pin"]

    def at_pin(p, width):
        return any(_rect_dist(p, lab) <= (r if width >= 2 else 4.5) for lab, r in pin_lbls)

    for si, s in enumerate(segs):
        for p in (s.a, s.b):
            if at_pin(p, s.width):
                continue           # wires are split at pins
            for sj, s2 in enumerate(segs):
                if sj != si and _pt_seg_dist(p, s2.a, s2.b) <= SNAP:
                    rule = _contact_rule(s, s2, p, dots)
                    if rule:
                        join(si, sj, rule)
    # a junction dot on a crossing of two unbroken lines (a lead drawn straight across a busbar) joins them:
    # the endpoint rule above never sees it because neither line ends there
    for d in dots:
        through = [si for si, s in enumerate(segs) if _pt_seg_dist(d, s.a, s.b) <= 2.0]
        for i in through:
            for j in through:
                if i < j and (segs[i].width >= 2) == (segs[j].width >= 2) and _axis(segs[i]) != _axis(segs[j]):
                    join(i, j, "cross-dot")
    # a wire is several overlapping strokes (white spine + colour + stripe edges): join strokes that lie
    # on top of each other even when both ends sit at pins (no free end to join through)
    for si, s1 in enumerate(segs):
        if s1.width < 2:
            continue
        ax1 = _axis(s1)
        if ax1 == "d":
            continue
        for sj in range(si + 1, len(segs)):
            s2 = segs[sj]
            if s2.width < 2 or _axis(s2) != ax1:
                continue
            if ax1 == "v":
                if abs(s1.a[0] - s2.a[0]) > 1.0:
                    continue
                lo1, hi1 = sorted((s1.a[1], s1.b[1])); lo2, hi2 = sorted((s2.a[1], s2.b[1]))
            else:
                if abs(s1.a[1] - s2.a[1]) > 1.0:
                    continue
                lo1, hi1 = sorted((s1.a[0], s1.b[0])); lo2, hi2 = sorted((s2.a[0], s2.b[0]))
            if min(hi1, hi2) - max(lo1, lo2) > 2.0:
                join(si, sj, "overlap")
    # corners of striped wires: the white spine is mitred short, so perpendicular thick ends
    # that meet within a wire's width are one wire turning a corner
    thick_ends = [(si, p) for si, s in enumerate(segs) if s.width >= 2 for p in (s.a, s.b)
                  if not at_pin(p, 1.0)]       # corners near a pin label still join
    corner_pts = set()
    for i, (si, p) in enumerate(thick_ends):
        for sj, q in thick_ends[i + 1:]:
            if sj != si and _dist(p, q) <= 6.0 and _axis(segs[si]) != _axis(segs[sj]):
                join(si, sj, "corner")
                corner_pts.add((si, p)); corner_pts.add((sj, q))
    # pass-through markers join the segments ending at them
    near_sets = [[si for si, s in enumerate(segs) if min(_dist(c, s.a), _dist(c, s.b)) <= 10.0] for c in passthru]
    near_sets += [[si for si, s in enumerate(segs) if min(_rect_dist(s.a, o), _rect_dist(s.b, o)) <= 4.5] for o in pass_rects]
    for near in near_sets:
        for a in near:
            for b2 in near:
                if a < b2:
                    join(a, b2, "marker")

    seg_terms: dict[int, set] = {}
    end_used = set()
    claims = {}   # (si, end) -> (score, terminal index)

    def claim(si, e, ti, score):
        if (si, e) not in claims or score < claims[(si, e)][0]:
            claims[(si, e)] = (score, ti)

    for ti, term in enumerate(terminals):
        if term.kind == "splice":
            r = term.extra["rect"]
            rr = (r[0] - 2, r[1] - 2, r[2] + 2, r[3] + 2)
            for si, s in enumerate(segs):
                for e, p in enumerate((s.a, s.b)):
                    if _rect_dist(p, rr) == 0:
                        claim(si, e, ti, 0)
            continue
        lab = term.extra["label"]
        if "box" not in term.extra or term.extra.get("unnumbered"):   # pin in a circle / oval, or bare lead
            # in-line joints / J/B pins: the wire on the chevron side stops a little further out
            reach = 9.0 if term.extra.get("ctype") in ("joint", "jb") else 4.5
            penalty = 10.0 if term.extra.get("resistor") else 0.0     # a resistor end never takes a lead
            for si, s in enumerate(segs):                               # end another terminal wants
                for e, p in enumerate((s.a, s.b)):
                    d = _rect_dist(p, lab)
                    if d <= reach:
                        claim(si, e, ti, d + penalty)
            continue
        box = term.extra["box"]
        bb = (box[0] - 2.5, box[1] - 2.5, box[2] + 2.5, box[3] + 2.5)
        c = ((lab[0] + lab[2]) / 2, (lab[1] + lab[3]) / 2)
        for si, s in enumerate(segs):
            for e, p in enumerate((s.a, s.b)):
                d = _rect_dist(p, lab)
                if d <= 7:
                    claim(si, e, ti, d)
                elif _rect_dist(p, bb) == 0 and _pt_seg_dist(c, s.a, s.b) <= 7:
                    claim(si, e, ti, 1 + _pt_seg_dist(c, s.a, s.b))
    for (si, e), (score, ti) in claims.items():
        seg_terms.setdefault(si, set()).add(ti)
        end_used.add((si, e))

    groups: dict[int, list[int]] = {}
    for si in range(len(segs)):
        groups.setdefault(uf.f(si), []).append(si)

    def is_free_end(si, p):
        if (si, p) in corner_pts:
            return False
        if any(_dist(p, c) <= 10.0 for c in passthru) or any(_rect_dist(p, o) <= 4.5 for o in pass_rects):
            return False
        if _inside_any(p, [b["rect"] for b in boxes], pad=1.5) and M.lead_l < p[0] < M.lead_r and not _at_cut(p):
            return False          # lead disappearing into a component body (a body cut by the page edge continues)
        A, B = segs[si].a, segs[si].b
        L = max(_dist(A, B), 1e-6)
        on_line = lambda q: abs((B[0] - A[0]) * (A[1] - q[1]) - (A[0] - q[0]) * (B[1] - A[1])) / L < 0.6
        for sj, s2 in enumerate(segs):
            if sj != si and _pt_seg_dist(p, s2.a, s2.b) <= SNAP:
                # the same stroke drawn twice (casing + colour, or a duplicate) ending here too: still an end
                far = s2.b if _dist(p, s2.a) <= _dist(p, s2.b) else s2.a
                if on_line(s2.a) and on_line(s2.b) and min(_dist(p, s2.a), _dist(p, s2.b)) <= SNAP \
                        and _pt_seg_dist(far, A, B) < 0.6:
                    continue          # it lies back along this stroke (a duplicate), not on past it (a continuation)
                return False
        return True

    pin_texts = {small[j].text for j in consumed}
    ground_texts = [t for t in small if not t.bold and t.dir == (1, 0)
                    and re.match(r"^[A-Za-z]{1,2}\d{1,2}$", t.text) and not RE_JOINT.match(t.text)]
    # wire labels -> nearest harness segment (pin letters like "B" in a circle are not colours)
    pin_letter_pts = [small[j].c for j in consumed]
    body_rects = [b["rect"] for b in boxes]
    wire_lbls = [l for l in read_wire_labels(page)
                 if not any(_dist(l["c"], q) < 1.5 for q in pin_letter_pts)
                 and not _inside_any(l["c"], body_rects, pad=-1.0)]   # labels of a device's internal leads
    seg_labels: dict[int, list] = {}
    for l in wire_lbls:
        ds = [(_pt_seg_dist(l["c"], sg.a, sg.b), si) for si, sg in enumerate(segs) if sg.width >= 2]
        ds = [x for x in ds if x[0] < 9.0]
        if ds:
            # a wire drawn as a white casing plus its coloured stroke gives two segments the same distance
            # from the label, and either can end up on the stub: label both
            bd, b0 = min(ds)
            A, B = segs[b0].a, segs[b0].b
            L = max(_dist(A, B), 1e-6)
            off = lambda p: abs((B[0] - A[0]) * (A[1] - p[1]) - (A[0] - p[0]) * (B[1] - A[1])) / L
            for d, si in ds:
                if si == b0 or (d <= bd + 0.4 and off(segs[si].a) < 1.0 and off(segs[si].b) < 1.0):
                    seg_labels.setdefault(si, []).append(l)
    term_segs: dict[int, set] = {}
    for si, ts in seg_terms.items():
        for ti in ts:
            term_segs.setdefault(ti, set()).add(si)

    def branch_owner(sids, tids):
        """Each segment belongs to its nearest terminal along the wire (graph Voronoi)."""
        import heapq
        dist, owner, pq = {}, {}, []
        for ti in tids:
            for si in term_segs.get(ti, ()):
                if si in sids:
                    heapq.heappush(pq, (0.0, si, ti))
        sset = set(sids)
        while pq:
            d, si, ti = heapq.heappop(pq)
            if si in dist:
                continue
            dist[si], owner[si] = d, ti
            L = _dist(segs[si].a, segs[si].b)
            for sj in nbrs[si]:
                if sj in sset and sj not in dist:
                    heapq.heappush(pq, (d + L, sj, ti))
        return owner, dist

    def private_branches(sids, tids):
        """Segments only on terminal T's own branch: on every path from T to the others, and on no
        path between two other terminals. Tags are read only from these, so a lead shared by two
        option variants isn't claimed by either."""
        import heapq
        sset = set(sids)
        tid_list = [t for t in tids if term_segs.get(t, set()) & sset]
        paths = {}
        for t in tid_list:
            dist, par, pq = {}, {}, [(0.0, si, None) for si in term_segs[t] & sset]
            heapq.heapify(pq)
            while pq:
                d, si, pr = heapq.heappop(pq)
                if si in dist:
                    continue
                dist[si], par[si] = d, pr
                L = _dist(segs[si].a, segs[si].b)
                for sj in nbrs[si]:
                    if sj in sset and sj not in dist:
                        heapq.heappush(pq, (d + L, sj, si))
            for u in tid_list:
                if u == t:
                    continue
                ends = [si for si in term_segs[u] & sset if si in dist]
                if not ends:
                    continue
                si = min(ends, key=dist.get)
                path = set()
                while si is not None:
                    path.add(si); si = par[si]
                paths[(t, u)] = path
        out = {}
        for t in tid_list:
            mine = [paths[(t, u)] for u in tid_list if u != t and (t, u) in paths]
            if not mine:
                continue
            inter = set.intersection(*mine)
            others = set()
            for (a, b), pth in paths.items():
                if a != t and b != t:
                    others |= pth
            out[t] = inter - others
        return out

    def label_owners(sids, tids):
        """Colour of each terminal's branch: every colour label belongs to the terminal nearest to it along
        the drawn wire, measured from where the label sits (one stroke can run pin to pin with a branch
        joining its side, so whole segments can't be shared out)."""
        import heapq
        sset = sorted(set(sids))
        labs = [(si, l) for si in sset for l in seg_labels.get(si, ()) if l["color"]]
        if not labs:
            return {}
        P, on = [], {si: [] for si in sset}             # points; (param along seg, point id) per segment
        E = defaultdict(list)

        def proj(q, si):
            a, b = segs[si].a, segs[si].b
            L2 = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2 or 1e-9
            u = max(0.0, min(1.0, ((q[0] - a[0]) * (b[0] - a[0]) + (q[1] - a[1]) * (b[1] - a[1])) / L2))
            return u, (a[0] + u * (b[0] - a[0]), a[1] + u * (b[1] - a[1]))

        def point(si, q):
            u, xy = proj(q, si)
            P.append(xy); on[si].append((u, len(P) - 1))
            return len(P) - 1

        def link(i, j, w):
            E[i].append((j, w)); E[j].append((i, w))

        for si in sset:
            point(si, segs[si].a); point(si, segs[si].b)
        for si in sset:                                  # where strokes touch: endpoint to its foot on the other
            for sj in nbrs[si]:
                if sj <= si or sj not in on:
                    continue
                best = min(((_pt_seg_dist(q, segs[y].a, segs[y].b), x, q, y)
                            for x, y in ((si, sj), (sj, si)) for q in (segs[x].a, segs[x].b)), key=lambda z: z[0])
                d0, x, q, y = best
                link(point(x, q), point(y, q), d0)
        for x in sset:                                   # overlapping strokes (casing + colour) share points
            for y in sset:
                if x != y:
                    for q in (segs[x].a, segs[x].b):
                        if _pt_seg_dist(q, segs[y].a, segs[y].b) < 1.0:
                            link(point(x, q), point(y, q), 0.0)
        tnode = {}
        for t in tids:
            tnode[t] = len(P); P.append(terminals[t].xy)
            for si in term_segs.get(t, set()):
                if si in on:
                    link(tnode[t], point(si, terminals[t].xy), 0.0)
        lnode = []
        for si, l in labs:
            lnode.append(point(si, l["c"]))
        for si in sset:                                  # consecutive points along each segment
            L = _dist(segs[si].a, segs[si].b)
            pts = sorted(on[si])
            for (u0, p0), (u1, p1) in zip(pts, pts[1:]):
                link(p0, p1, (u1 - u0) * L)
        best = {}
        for t in tids:
            dist, pq = {}, [(0.0, tnode[t])]
            while pq:
                d0, n = heapq.heappop(pq)
                if n in dist:
                    continue
                dist[n] = d0
                for m, w in E[n]:
                    if m not in dist:
                        heapq.heappush(pq, (d0 + w, m))
            for li, n in enumerate(lnode):
                if n in dist:
                    best.setdefault(li, []).append((dist[n], t))
        out = {}
        for li, ds in best.items():
            d0, t = min(ds)
            if t not in out or d0 < out[t][0]:
                out[t] = (d0, labs[li][1]["color"])
        return {t: c for t, (d0, c) in out.items()}

    def by_stroke(t, sids):
        """A terminal with no colour label of its own: the group's label whose base colour is the colour of
        the stroke the terminal sits on (a white casing is drawn under every wire, so white only counts when
        nothing else is there)."""
        cols = {l["color"] for si in sids for l in seg_labels.get(si, ()) if l["color"]}
        sset = set(sids)
        near = term_segs.get(t, set()) & sset
        for _ in range(2):                      # a pin's thin lead: step on to the harness stroke it meets
            if any(segs[si].width > 2.05 for si in near):
                break
            near = near | {sj for si in near for sj in nbrs[si] if sj in sset}
        own = term_segs.get(t, set()) & sset
        if own and all(segs[si].width <= 2.05 for si in own):
            # a pin's thin lead ending where wires of different colours leave (a relay-block oval feeding W-R
            # and W-B): which of them is "its" colour isn't drawn
            ends = [q for si in own for q in (segs[si].a, segs[si].b)]
            ovals_at = [o for o in pass_rects if any(_rect_dist(e, o) <= 4.5 for e in ends)]
            near_end = lambda q: any(_dist(q, e) < 7 for e in ends) or any(_rect_dist(q, o) <= 6 for o in ovals_at)
            leaving = {stroke_code(segs[sj].color) for sj in sset if segs[sj].width >= 1.3 and sj not in own
                       and any(near_end(q) for q in (segs[sj].a, segs[sj].b))} | {"W"}
            # two different labels both drawn leaving there (W-R and W-B out of one oval): no colour of its own
            fit = {c for c in cols if set(c.split("-")) <= leaving}
            fit = {c for c in fit if not any(set(c.split("-")) < set(o.split("-")) for o in fit)}   # B inside R-B
            if len(fit) > 1:
                return "?"
        # every stroke drawn along the same line (white casing, base colour, stripe)
        wide = [segs[si] for si in near if segs[si].width > 2.05]
        along = [sg for sg in (segs[si] for si in sset)
                 if any(_pt_seg_dist(sg.a, w.a, w.b) < 1.5 and _pt_seg_dist(sg.b, w.a, w.b) < 1.5 for w in wide)]
        # the colours drawn there, base or stripe or edge (a B-O wire can be two black edges around an orange
        # stripe); white always counts, a white casing is drawn under every wire
        present = {stroke_code(sg.color) for sg in along} | {"W"}
        base_codes = [stroke_code(sg.color) for sg in along if sg.width > 2.05]
        base = next((c for c in base_codes if c and c != "W"), None)
        hits = sorted(c for c in cols if set(c.split("-")) <= present and (base is None or c.split("-")[0] == base))
        if len(hits) > 1:                   # prefer the label using the most of what is drawn (B-O over B)
            most = max(len(set(c.split("-")) - {"W"}) for c in hits)
            hits = [c for c in hits if len(set(c.split("-")) - {"W"}) == most]
        return hits[0] if len(hits) == 1 else None

    def label_of(seglist, dist=None):
        col, tags, best = "", [], 1e18
        for si in seglist:
            for l in seg_labels.get(si, ()):
                tags += [t for t in l["tags"] if t not in tags]
                key = dist.get(si, 0) if dist else 0
                if l["color"] and key < best:
                    best, col = key, l["color"]
        return col, tags

    name_lines = [l for l in read_name_lines(page) if not _inside_any(l["c"], body_rects, pad=-1.0)]
    arrow_strokes = [(st.a, st.b) for st in geometry(page).strokes
                     if st.kind == "l" and st.color is not None and st.width >= 0.8
                     and 2.5 < _dist(st.a, st.b) < 16 and abs(st.a[0] - st.b[0]) > 0.8 and abs(st.a[1] - st.b[1]) > 0.8]
    # arrowhead = two diagonal strokes meeting at a common tip, mirrored about the wire
    tips = []
    for i, (a1, b1) in enumerate(arrow_strokes):
        for a2, b2 in arrow_strokes[i + 1:]:
            for t1, o1 in ((a1, b1), (b1, a1)):
                for t2, o2 in ((a2, b2), (b2, a2)):
                    if _dist(t1, t2) < 0.6 and _dist(o1, o2) > 3 and abs((o1[1] + o2[1]) / 2 - t1[1]) + \
                            abs((o1[0] + o2[0]) / 2 - t1[0]) > 2:
                        tips.append(t1)

    def has_arrowhead(p, other):
        """Chevron drawn on the wire a little before its end, pointing at the end."""
        dx, dy = p[0] - other[0], p[1] - other[1]
        L = math.hypot(dx, dy) or 1
        ux, uy = dx / L, dy / L
        for t in tips:
            along = (t[0] - p[0]) * ux + (t[1] - p[1]) * uy
            across = abs((t[0] - p[0]) * uy - (t[1] - p[1]) * ux)
            if -28 <= along <= 4 and across <= 2.0:
                return True
        return False

    def find_destination(p, other):
        """A harness wire ending in an arrowhead points at a component drawn elsewhere; its name is printed
        just past the arrow (in line with the wire, or over a bracket grouping several arrows)."""
        dx, dy = p[0] - other[0], p[1] - other[1]
        L = math.hypot(dx, dy) or 1
        ux, uy = dx / L, dy / L
        best = []
        for l in name_lines:
            cx, cy = l["c"]
            along = (cx - p[0]) * ux + (cy - p[1]) * uy           # distance past the end
            across = abs((cx - p[0]) * uy - (cy - p[1]) * ux)      # sideways offset
            bx0, by0, bx1, by1 = l["bbox"]
            # near edge of the text along the wire direction
            near_edge = min(abs((bx - p[0]) * ux + (by - p[1]) * uy) for bx in (bx0, bx1) for by in (by0, by1))
            if along <= 0:
                continue
            in_line = across <= 9 and near_edge <= 30           # rotated name straight past the arrow
            over_bracket = near_edge <= 26 and across <= 140      # label over a bracket of arrows
            if in_line:
                best.append((0, near_edge, l))
            elif over_bracket:
                best.append((1, near_edge + across * 0.15, l))
        if not best:
            return None
        best.sort(key=lambda b: (b[0], b[1]))
        tier, _, first = best[0]
        names = [first["text"]]
        if tier == 0:
            # parallel lines next to it: "(Liquid Tube ...)" continues the name, anything else is a 2nd target
            for t2, _, l in best[1:]:
                if t2 == 0 and l is not first and _bbox_gap(l["bbox"], first["bbox"]) < 4:
                    if l["text"].startswith("("):
                        names[0] += " " + l["text"]
                    else:
                        names.append(l["text"])
        else:
            # a bracket label printed over two lines ("Junction" / "Connector"): the lines in reading order
            # (for text running along d, the next line sits to the right of d rotated a quarter turn)
            d = first["dir"]
            pool = [l for t2, _, l in best[1:] if t2 == 1 and l["dir"] == d]
            lines, grew = [first], True
            while grew:                                  # each line touching the next
                grew = False
                for l in pool:
                    if l not in lines and any(_bbox_gap(l["bbox"], m["bbox"]) < 4 for m in lines):
                        lines.append(l); grew = True
            if len(lines) > 1:
                order = lambda l: l["c"][0] * -d[1] + l["c"][1] * d[0]
                names = [l["text"] for l in sorted(lines, key=order)]
        return names

    wires: list[Wire] = []
    seen_pairs = {}
    for root, sids in groups.items():
        terms = set()
        for si in sids:
            terms |= seg_terms.get(si, set())
        real = {k for k in terms if terminals[k].kind in ("pin", "splice")}
        thick = max(segs[si].width for si in sids)
        # resistor pins inside a device don't make its internal busbar a page continuation on their own
        real_border = {k for k in real if not terminals[k].extra.get("resistor")}
        # a dashed line running to the border is a shielded cable or drain carried across the page
        if not real_border and all(_is_dashed(segs[si]) for si in sids):
            real_border = {"dashed"}
        # so is a device's internal line reaching the wavy line where its body is cut by the page break
        if not real_border and any(_at_cut(q) for si in sids for q in (segs[si].a, segs[si].b)):
            real_border = {"cut"}
        extra_terms = set()
        for si in sids:
            for e, p in enumerate((segs[si].a, segs[si].b)):
                if (si, e) in end_used or not is_free_end(si, p):
                    continue
                # harness wires leave the page past the edge margins; thin J/B busbar leads run right to the
                # page border (a relay's supply lead continuing from the facing page)
                if ((p[0] <= M.wire_l or p[0] >= M.wire_r) and thick >= 2) or \
                        (real_border and (p[0] <= M.lead_l or p[0] >= M.lead_r or _at_cut(p))):
                    side = "L" if p[0] < 300 else "R"
                    terminals.append(Terminal(f"p{pno}:{side}{round(p[1])}", "offpage", p,
                                              extra={"side": side, "y": round(p[1], 1),
                                                     "thin": segs[si].width < 2}))
                    extra_terms.add(len(terminals) - 1)
                    term_segs.setdefault(len(terminals) - 1, set()).add(si)
                    continue
                # a lead ending at a "{" brace away from the page edge: the drawing continues elsewhere (a J/B
                # relay's contacts drawn on another page). Recorded as such, not as a loose end
                if real and not _inside_any(p, blue, pad=0) and any(_pt_seg_dist(p, a, b) < 3.5 for a, b in brace_strokes):
                    terminals.append(Terminal(f"p{pno}:C{round(p[0])},{round(p[1])}", "brace", p))
                    extra_terms.add(len(terminals) - 1)
                    term_segs.setdefault(len(terminals) - 1, set()).add(si)
                    continue
                g = min(ground_texts, key=lambda t: _dist(p, t.c), default=None)
                # ground labels sit in a triangle under the wire end; wires converging on one ground point
                # sometimes stop at the start of their short diagonal into the triangle
                if g and (_dist(p, g.c) < 16 and g.c[1] > p[1] - 2
                          or _dist(p, g.c) < 42 and g.c[1] > p[1] + 8 and abs(g.c[0] - p[0]) < 32):
                    terminals.append(Terminal(f"GND:{g.text}", "ground", p, connector=f"GND:{g.text}"))
                    extra_terms.add(len(terminals) - 1)
                    term_segs.setdefault(len(terminals) - 1, set()).add(si)
                    continue
                if thick >= 2 and real:
                    other = segs[si].b if e == 0 else segs[si].a
                    dest = find_destination(p, other) if has_arrowhead(p, other) else None
                    if dest:
                        terminals.append(Terminal(f"p{pno}:REF{round(p[0])},{round(p[1])}", "ref", p,
                                                  extra={"dest": dest}))
                        extra_terms.add(len(terminals) - 1)
                        term_segs.setdefault(len(terminals) - 1, set()).add(si)
                        continue
                    terminals.append(Terminal(f"p{pno}:E{round(p[0])},{round(p[1])}", "end", p))
                    extra_terms.add(len(terminals) - 1)
                    term_segs.setdefault(len(terminals) - 1, set()).add(si)
        terms |= extra_terms
        if DBG_PT and any(_pt_seg_dist(DBG_PT, segs[si].a, segs[si].b) < 2 for si in sids):   # WIRED_DBG_PT=x,y
            ss = set(sids)
            print("group", [tuple(round(v) for v in (*segs[si].a, *segs[si].b)) + (segs[si].width,) for si in sids][:12],
                  "terms", [terminals[k].id for k in terms],
                  "joins", sorted({r for (i, j), r in why.items() if i in ss}))
        if not (real or any(terminals[k].kind in ("ground", "offpage") for k in terms)):
            continue
        if len(terms) < 2:
            continue
        col, gtags = label_of(sids)
        path = [[round(v, 1) for v in (*segs[si].a, *segs[si].b)] for si in sids]
        tl = sorted(terms, key=lambda k: terminals[k].id)
        ids = list(dict.fromkeys(terminals[k].id for k in tl))
        if len(ids) < 2:
            continue
        conns = {terminals[k].connector for k in tl}
        if len(conns) == 1 and "" not in conns:
            kind = "internal"
        elif thick < 2:
            kind = "jb"            # thin lines: junction-block busbars / short leads
        else:
            kind = "wire"
        if len(ids) == 2:
            key = tuple(ids)
            if key in seen_pairs:          # duplicate piece of the same wire: keep whichever has the label
                w0 = wires[seen_pairs[key]]
                if not w0.color and col:
                    w0.color = col
                w0.tags += [t for t in gtags if t not in w0.tags]
                w0.path += [q for q in path if q not in w0.path]     # its strokes are this wire's too
                continue
            seen_pairs[key] = len(wires)
            wires.append(Wire(ids[0], ids[1], col, kind, path, gtags))
        else:
            hub = f"p{pno}:N{len(wires)}"
            terminals.append(Terminal(hub, "splice", _centroid([terminals[k].xy for k in tl]),
                                      extra={"implicit": True}))
            owner, dist = branch_owner(sids, tl)
            private = private_branches(sids, tl)
            lab_owner = label_owners(sids, tl)
            done = set()
            for k in tl:
                tid = terminals[k].id
                if tid in done:
                    continue
                done.add(tid)
                mine = [si for si in sids if owner.get(si) is not None and terminals[owner[si]].id == tid]
                bst = by_stroke(k, sids)
                if bst == "?" and not lab_owner.get(k):
                    bcol = None        # its lead ends where wires of two colours leave: no colour of its own
                else:
                    bcol = lab_owner.get(k) or (bst if bst != "?" else None) or label_of(mine, dist)[0]
                _, btags = label_of(private.get(k, ()))
                bpath = [[round(v, 1) for v in (*segs[si].a, *segs[si].b)] for si in mine] or path
                wires.append(Wire(hub, tid, "" if bcol is None else (bcol or col), kind, bpath, btags or []))

    # ------------------------------------------------ shielded cables
    # a shield is one dashed polyline: three sides of a box around the shielded wires, then a run to the drain
    shield_texts = [l for l in read_name_lines(page) if "Shield" in l["text"]]
    sid = 0
    # every dashed straight stroke, whether drawn as lines, a rectangle or a quad
    dashed_lines = [(st.a, st.b) for st in geometry(page).strokes
                    if st.dashed and st.color is not None and st.kind in ("l", "re", "qu")]
    # split into separate polylines (one per shield)
    ufd = UF()
    for i, (a, b) in enumerate(dashed_lines):
        ufd.f(i)
        for j in range(i):
            c, d2 = dashed_lines[j]
            if min(_pt_seg_dist(a, c, d2), _pt_seg_dist(b, c, d2), _pt_seg_dist(c, a, b), _pt_seg_dist(d2, a, b)) < 1.0:
                ufd.u(i, j)
    polys = {}
    for i in range(len(dashed_lines)):
        polys.setdefault(ufd.f(i), []).append(dashed_lines[i])
    for dl in polys.values():
        if len(dl) < 3:
            continue
        xs = [q[0] for ln in dl for q in ln]; ys = [q[1] for ln in dl for q in ln]
        bb = (min(xs), min(ys), max(xs), max(ys))
        if not any(_rect_dist(t["c"], bb) < 20 for t in shield_texts):
            continue
        # shielded wires cross the box twice (in and out); a drain run crosses a wire at most once
        members = []
        for wi, w in enumerate(wires):
            if w.kind != "wire":
                continue
            crossed = set()
            for x0, y0, x1, y1 in w.path:
                for li, (a, b) in enumerate(dl):
                    if _segs_cross((x0, y0), (x1, y1), a, b):
                        crossed.add(li)
            if len(crossed) >= 2:
                members.append(wi)
        if not members:
            continue
        # drain: the polyline end that doesn't touch the rest of it
        ends_ = []
        for i, (a, b) in enumerate(dl):
            for q in (a, b):
                if not any(j != i and _pt_seg_dist(q, *dl[j]) < 1.0 for j in range(len(dl))):
                    ends_.append(q)
        sh_id = f"p{pno}:SH{sid}"; sid += 1
        cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
        terminals.append(Terminal(sh_id, "shield", (cx, cy), extra={"rect": bb}))
        for wi in members:
            wires[wi].shield = sh_id
        drain = None
        for q in ends_:
            best, bd = None, 9.0
            for t in terminals:
                if t.kind == "pin":
                    d0 = _rect_dist(q, t.extra["label"])
                elif t.kind in ("ground", "splice"):
                    d0 = _dist(q, t.xy) - (6 if t.kind == "splice" else 0)
                elif t.kind == "offpage":
                    d0 = _dist(q, t.xy)                  # drain carried on to the next page
                else:
                    continue
                if d0 < bd:
                    best, bd = t, d0
            if best is None:                         # drain landing on a wire (junction dot): use that wire
                for w in wires:
                    if w.kind == "wire" and any(_pt_seg_dist(q, (x0, y0), (x1, y1)) < 3.5 for x0, y0, x1, y1 in w.path):
                        tb = next((t for t in terminals if t.id == w.b and t.kind in ("pin", "ground", "splice")), None)
                        ta = next((t for t in terminals if t.id == w.a and t.kind in ("pin", "ground", "splice")), None)
                        best = tb or ta
                        if best:
                            break
            if best is not None and (drain is None or best.id != drain.id):
                # a shield may be drained at both ends (p123: to AL1 above and to the module's own pin below)
                wires.append(Wire(sh_id, best.id, "", "drain",
                                  [[round(v, 1) for v in (*a, *b)] for a, b in dl]))
                drain = drain or best
        if drain is None:
            warnings.append(f"shield {sh_id} drain not found")

    # merge wires that share both terminals with a hub duplicate (stripe edges) handled by seen_pairs
    # dangling harness ends that meet each other = splice whose symbol we missed
    ends = [t for t in terminals if t.kind == "end"]
    uf2 = UF()
    for i, a in enumerate(ends):
        uf2.f(i)
        for j in range(i):
            if _dist(a.xy, ends[j].xy) <= 14:
                uf2.u(i, j)
    clusters = {}
    for i in range(len(ends)):
        clusters.setdefault(uf2.f(i), []).append(ends[i])
    rename = {}
    for k, members in enumerate(clusters.values()):
        if len(members) < 2:
            continue
        sid = f"p{pno}:J{k}"
        terminals.append(Terminal(sid, "splice", _centroid([m.xy for m in members]), extra={"implicit": True}))
        for m in members:
            rename[m.id] = sid
    if rename:
        for w in wires:
            w.a = rename.get(w.a, w.a)
            w.b = rename.get(w.b, w.b)
        terminals = [t for t in terminals if t.id not in rename]

    # pin function labels (CANH, PSW, ACP ...) printed inside the body next to each pin
    func_cands = [t for j, t in enumerate(small) if not t.bold and j not in consumed and t.dir == (1, 0)
                  and re.fullmatch(r"(?:[A-Z]|\+[A-Z0-9])[A-Z0-9+\-\u2013/()*#]{0,9}", t.text)   # "+B", "+S", "+1" too
                  and not RE_PIN.match(t.text) and not RE_JB.match(t.text)]
    bodies = [b["rect"] for b in boxes]
    taken = {}
    for ti, term in enumerate(terminals):
        if term.kind != "pin" or term.extra.get("ctype") in ("jb", "joint"):
            continue
        ax, ay = term.xy
        body = min(bodies, key=lambda r: _rect_dist((ax, ay), r), default=None)
        if body is None or _rect_dist((ax, ay), body) > 12:
            continue
        best, bd = None, 16.5          # labels beside a side pin sit up to ~15-16 pt off (WF, EW on the wiper switch)
        for t in func_cands:
            cx, cy = t.c
            if not (body[0] - 1 <= cx <= body[2] + 1 and body[1] - 1 <= cy <= body[3] + 1):
                continue
            side = ax < body[0] - 0.5 or ax > body[2] + 0.5          # pin on the left/right edge
            # labels sit straight above/below a top/bottom pin, or straight beside a side pin
            d = math.hypot(cx - ax, (cy - ay) * 1.6) if side else math.hypot((cx - ax) * 1.6, cy - ay)
            if not side and -3 <= t.bbox[0] - ax <= 12 and abs(cy - ay) < 16:
                d = min(d, math.hypot(t.bbox[0] - ax, cy - ay))     # label set just right of the pin
            if d < bd:
                best, bd = t, d
        if best is not None:
            k = id(best)
            if k not in taken or taken[k][0] > bd:
                taken[k] = (bd, ti, best.text)
    func_pts = []
    for bd, ti, txt in taken.values():
        terminals[ti].extra["func"] = norm_dash(txt)
    func_pts = [t.c for t in func_cands if id(t) in taken]

    # relay / switch internals (coil, contacts, wipers) -> state-dependent connectivity
    from .behavior import analyze
    body_of, pins_by_body = {}, {}
    for t in terminals:
        if t.kind == "pin" and t.connector and "box" in t.extra:
            body_of.setdefault(t.connector, t.extra["box"])
    for t in terminals:
        if t.kind == "pin" and t.connector in body_of:
            pins_by_body.setdefault(t.connector, []).append((t.pin, t.xy))
    # lettered pins (switch assemblies like D55) sit on their body too
    for t in terminals:
        if t.kind == "pin" and t.connector not in body_of and t.extra.get("ctype") == "connector":
            b = min(boxes, key=lambda bb: _rect_dist(t.xy, bb["rect"]), default=None)
            if b is not None and _rect_dist(t.xy, b["rect"]) <= 8:
                body_of.setdefault(t.connector, b["rect"])
                pins_by_body.setdefault(t.connector, []).append((t.pin, t.xy))
    # internal contact pins (*c1...) belong to their connector's body too
    for t in terminals:
        if t.kind == "pin" and t.extra.get("internal"):
            cur_r = body_of.get(t.connector)
            if cur_r is None or _rect_dist(t.xy, cur_r) > 0:       # the body that holds the contact
                holding = [bb["rect"] for bb in boxes if _rect_dist(t.xy, bb["rect"]) == 0]
                if holding:
                    body_of[t.connector] = max(holding, key=lambda rr: (rr[2] - rr[0]) * (rr[3] - rr[1]))
            if (t.pin, t.xy) not in pins_by_body.get(t.connector, []):
                pins_by_body.setdefault(t.connector, []).append((t.pin, t.xy))
    # bodies of every coded component on the page (for switch tables) and their pin function names
    from .behavior import analyze_tables
    pin_funcs, body_all = {}, dict(body_of)
    for t in terminals:
        if t.kind == "pin" and t.extra.get("func"):
            pin_funcs.setdefault(t.connector, {})[t.extra["func"]] = t.pin
            if t.connector not in body_all:
                bb = min(boxes, key=lambda b0: _rect_dist(t.xy, b0["rect"]), default=None)
                if bb is not None and _rect_dist(t.xy, bb["rect"]) <= 8:
                    body_all[t.connector] = bb["rect"]
    try:
        behaviors = analyze(page, body_of, pins_by_body)
    except Exception as ex:  # never let symbol analysis break extraction
        behaviors = {}
        warnings.append(f"behaviour analysis failed: {ex}")
    try:
        pin_xy = {}
        for t in terminals:
            if t.kind == "pin":
                pin_xy.setdefault(t.connector, []).append((t.pin, t.xy))
        found = analyze_tables(page, body_all, pin_funcs, pin_xy)
        # a body labelled for two connectors (D57 / D58) offers each table to both: it belongs to the one whose
        # pins it names most
        owner = {}
        for conn, tables in found.items():
            for k, tb in enumerate(tables):
                key = tuple(tb.get("rect", ())) or (conn, k)           # one drawn table
                n = len(tb.get("pins", {}))
                if n and (key not in owner or n > owner[key][0]):
                    owner[key] = (n, conn, tb)
        for n, conn, tb in owner.values():
            behaviors.setdefault(conn, {"kind": "switch", "coil": [], "switches": [], "ganged": False})
            behaviors[conn].setdefault("tables", []).append(tb)
    except Exception as ex:
        warnings.append(f"switch table analysis failed: {ex}")

    # pin labels stacked on one lead end for two variants ("1 (A) (*5)" over "12 (B) (*4)"): the same wire
    # lands on whichever connector the car has, so the unwired one gets a copy of the wired one's wire
    from dataclasses import replace as _replace
    wired_ids = {x for w in wires for x in (w.a, w.b)}
    pin_t = [t for t in terminals if t.kind == "pin" and not t.extra.get("diode") and not t.extra.get("resistor")
             and not t.extra.get("internal") and not t.extra.get("unnumbered")]
    for q in pin_t:
        if q.id in wired_ids:
            continue
        sib = [t for t in pin_t if t.id in wired_ids and t.connector != q.connector
               and abs(t.xy[0] - q.xy[0]) < 1.5 and 0 < abs(t.xy[1] - q.xy[1]) <= 11]
        if len(sib) == 1:
            for w in [w for w in wires if sib[0].id in (w.a, w.b)]:
                wires.append(_replace(w, a=q.id if w.a == sib[0].id else w.a, b=q.id if w.b == sib[0].id else w.b))
            wired_ids.add(q.id)

    # an LED / diode / resistor inside a device named by its own label ("SPORT", "Driver's Seat Belt") rather
    # than "LED in Combination Meter Assembly"; a resistor wired only to such a labelled element shares its label
    elem = {}                                   # connector -> (centre, host rect, kind word)
    for t in terminals:
        if t.extra.get("diode") or t.extra.get("resistor"):
            e = elem.setdefault(t.connector, {"pts": [], "word": {"led": "LED", "diode": "Diode", "photodiode": "Photodiode",
                                                                 "zener": "Zener diode"}.get(t.extra["sub"]) if t.extra.get("diode")
                                              else {"resistor": "Resistor", "variable": "Variable resistor",
                                                    "thermistor": "Thermistor", "tapped": "Tapped resistor",
                                                    "lamp": "Lamp"}[t.extra["sub"]]})
            e["pts"].append(t.xy)
    block_rects = [b["rect"] for b in boxes if b.get("block")]
    dev_pins = [t for t in terminals if t.kind == "pin" and not t.extra.get("diode") and not t.extra.get("resistor")
                and not t.extra.get("internal") and not t.extra.get("unnumbered")]
    lab_lines = [l for l in read_name_lines(page)
                 if _inside_any(l["c"], [b["rect"] for b in boxes], pad=0) and not _inside_any(l["c"], block_rects, pad=0.5)
                 and not any(_dist(l["c"], q) < 1.0 for q in func_pts) and not l["text"].startswith("(")
                 and not any(_rect_dist(t.xy, l["bbox"]) < 12 for t in dev_pins)]       # a pin's terminal name
    # a label printed over two lines (rotated "Multi-information" / "Indicator Lamp"): lines touching side by side
    merged, used = [], set()
    for i, l in enumerate(lab_lines):
        if i in used:
            continue
        grp, grew = [l], True
        while grew:
            grew = False
            for j, m in enumerate(lab_lines):
                if j not in used and j != i and m not in grp and m["dir"] == l["dir"] \
                        and any(_bbox_gap(m["bbox"], g["bbox"]) < 2.5 for g in grp):
                    grp.append(m); used.add(j); grew = True
        used.add(i)
        d = l["dir"]
        grp.sort(key=lambda g: g["c"][0] * -d[1] + g["c"][1] * d[0])
        xs = [v for g in grp for v in (g["bbox"][0], g["bbox"][2])]; ys = [v for g in grp for v in (g["bbox"][1], g["bbox"][3])]
        merged.append({"text": " ".join(g["text"] for g in grp), "bbox": (min(xs), min(ys), max(xs), max(ys))})
    cen = {c: ((sum(p[0] for p in e["pts"]) / len(e["pts"])), sum(p[1] for p in e["pts"]) / len(e["pts"])) for c, e in elem.items()}
    near = lambda c, lab: _rect_dist(cen[c], lab["bbox"])
    label_of_elem = {}
    for li, lab in enumerate(merged):           # mutual nearest, within 14 pt
        c = min(elem, key=lambda c: near(c, lab), default=None)
        if c is None or near(c, lab) > 14:
            continue
        if min(range(len(merged)), key=lambda k: near(c, merged[k])) == li:
            label_of_elem[c] = lab["text"]
    # resistor in series with one labelled element only: the node between them holds nothing else
    nb = defaultdict(set)
    for w in wires:
        nb[w.a].add(w.b); nb[w.b].add(w.a)
    kind_of = {t.id: t.kind for t in terminals}

    def reach(tid):                             # terminals on the same page net, through splices
        out, st, seen = set(), [tid], {tid}
        while st:
            for y in nb[st.pop()]:
                if y not in seen:
                    seen.add(y)
                    if kind_of.get(y) == "splice":
                        st.append(y)
                    else:
                        out.add(y)
        return out
    for c, e in elem.items():
        if c in label_of_elem or not c.startswith(("RES:", "LAMP:")):
            continue
        for pin in ("1", "2"):
            other = reach(f"{c}-{pin}")
            if len(other) == 1:
                oc = next(iter(other)).rsplit("-", 1)[0]
                if oc in label_of_elem and oc.startswith("DIODE:"):
                    label_of_elem[c] = label_of_elem[oc]
                    break
    for t in terminals:
        lab = label_of_elem.get(t.connector)
        if lab:
            host = t.extra["name"].split(" in ", 1)[1] if " in " in t.extra["name"] else ""
            t.extra["name"] = f"{lab} {elem[t.connector]['word'].lower() if elem[t.connector]['word'] != 'LED' else 'LED'}" \
                + (f" in {host}" if host else "")
            t.extra["label"] = t.extra.get("label")
            t.extra["elem_label"] = lab

    # components seen on this page (code -> name)
    comps = {}
    n_codes = {}
    for lab in labels:
        for code, letter in lab["codes"]:
            # a label naming this connector alone ("z5(D) Cruise Control Main Switch") is more specific than one
            # it shares with others ("D51(A), z5(D) Roll Connector": the plug where the two meet)
            if code not in comps or len(lab["codes"]) < n_codes[code]:
                comps[code] = {"name": lab["name"], "letter": letter}
                n_codes[code] = len(lab["codes"])
    for b in boxes:
        if b.get("connector") and b["connector"] not in comps:
            comps[b["connector"]] = {"name": b["name"], "letter": ""}

    return {
        "page": pno,
        "title": title,
        "terminals": [asdict(t) for t in terminals],
        "wires": [asdict(w) for w in wires],
        "components": comps,
        "warnings": warnings,
        "variants": read_variant_legend(page),
        "behaviors": behaviors,
    }


def consumed_texts(small, consumed):
    return {small[j].text for j in consumed}


def _inside_any(p, rects, pad=1.0):
    return any(r[0] - pad <= p[0] <= r[2] + pad and r[1] - pad <= p[1] <= r[3] + pad for r in rects)


def _centroid(ps):
    return (sum(p[0] for p in ps) / len(ps), sum(p[1] for p in ps) / len(ps))


if __name__ == "__main__":
    import json, sys
    doc = fitz.open(sys.argv[1])
    for pn in map(int, sys.argv[2:]):
        r = extract_page(doc[pn - 1], pn)
        print(json.dumps({k: r[k] for k in ("page", "title", "components", "warnings")}, indent=1))
        for w in r["wires"]:
            print(f"  {w['kind']:8} {w['a']:>24} --[{w['color']:5}]-- {w['b']}")
