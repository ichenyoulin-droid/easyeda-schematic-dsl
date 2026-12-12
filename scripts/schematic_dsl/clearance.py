"""Minimum visible spacing for independent schematic marks in a common coordinate system."""

from collections import defaultdict
from dataclasses import dataclass
from math import hypot, ulp

from .stub_rows import adjacent_stub_groups
from . import _use_c_resolver

if _use_c_resolver:
    from ._rect_scan import Rectangles


STUB_ROW_CLEARANCE = 0.0  # native sheet units, measured edge to edge


@dataclass
class Mark:
    name: str
    kind: str
    box: tuple
    owner: object = None
    pins: tuple = ()
    net: object = None
    radius: float = 0
    anchor: tuple | None = None
    stub_row: tuple | None = None


def bounds(a, b):
    return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])


def distance(a, b):
    return hypot(max(0, a[0] - b[2], b[0] - a[2]), max(0, a[1] - b[3], b[1] - a[3]))


def wire_runs(segments):
    """Coalesce consecutive collinear pieces, retaining the actual electrical nodes."""
    groups = defaultdict(list)
    for key, net, a, b, radius in segments:
        vertical = a[0] == b[0]
        axis = int(vertical)
        groups[net, vertical, a[1 - axis]].append(
            (min(a[axis], b[axis]), max(a[axis], b[axis]), key, a, b, radius)
        )
    for (net, _, _), pieces in groups.items():
        run = None
        stop = float("-inf")
        for lo, hi, key, a, b, radius in sorted(pieces):
            if run is None or lo > stop:
                if run is not None:
                    yield run
                run = Mark(str(key), "wire", bounds(a, b), net=net, radius=radius, pins=(a, b))
                stop = hi
            else:
                u = bounds(a, b)
                run.box = (
                    min(u[0], run.box[0]),
                    min(u[1], run.box[1]),
                    max(u[2], run.box[2]),
                    max(u[3], run.box[3]),
                )
                run.pins += (a, b)
                run.radius = max(run.radius, radius)
                stop = max(stop, hi)
        if run is not None:
            yield run


def identify_stub_rows(marks):
    """Recognize a labelled, open-ended straight wire on a single physical pin."""
    pins_by_y = defaultdict(list)
    labels = defaultdict(list)
    vertical = []
    horizontal = []
    side_pins = []
    for mark in marks:
        mark.stub_row = None
        left, bottom, right, top = mark.box
        if mark.kind == "pin" and mark.pins:
            x, y = mark.pins[0]
            pins_by_y[y].append((x, mark))
            if bottom == top and left < right:
                outward = -1 if x == left else 1
                side_pins.append((id(mark), mark.owner, (x, y), outward))
        elif mark.kind == "label" and mark.anchor is not None:
            labels[mark.net, mark.anchor].append(mark)
        elif mark.kind == "wire":
            if bottom == top:
                horizontal.append(mark)
            elif left == right:
                vertical.append(mark.box)
    rows = {}
    for wire in horizontal:
        left, y, right, _ = wire.box
        contacts = [(x, p) for x, p in pins_by_y[y] if left <= x <= right]
        if len(contacts) != 1:
            continue
        x, pin = contacts[0]
        extends_outward = right == x == pin.box[0] or left == x == pin.box[2]
        if pin.box[1] != pin.box[3] or not extends_outward:
            continue
        captions = [t for p in set(wire.pins) for t in labels.get((wire.net, p), ())]
        if len(captions) != 1 or any(left <= vx <= right and lo <= y <= hi for vx, lo, _, hi in vertical):
            continue
        caption = captions[0]
        if left <= caption.box[0] and caption.box[2] <= right:
            rows[id(pin)] = (wire, caption)
    for number, group in enumerate(adjacent_stub_groups(side_pins, rows)):
        for index, key in enumerate(group):
            for mark in rows[key]:
                mark.stub_row = (number, index)


def neighboring_stub_labels(a, b):
    """Only net text versus the adjacent row's text or carrier wire qualifies."""
    if a.stub_row is None or b.stub_row is None or (a.kind != "label" and b.kind != "label"):
        return False
    return a.stub_row[0] == b.stub_row[0] and abs(a.stub_row[1] - b.stub_row[1]) == 1


def attached(a, b):
    if a.kind == "wire" or b.kind == "wire":
        w, m = (a, b) if a.kind == "wire" else (b, a)
        if m.kind == "wire":
            return w.net == m.net and bool(set(w.pins).intersection(m.pins))
        if m.kind in ("body", "pin", "pintext"):
            return bool(set(w.pins).intersection(m.pins))
        if m.kind == "label":
            return w.net == m.net and m.anchor in w.pins
        return False
    if a.kind == "label" or b.kind == "label" or a.owner is None or a.owner != b.owner:
        return False
    # Library drawings, their pins and their owned display fields form one symbol.
    return True


def _clean_wire_crossing(a, b, gap, tolerance):
    """Allow an interior perpendicular crossing of distinct nets clear of bends and junctions."""
    if a.kind != "wire" or b.kind != "wire" or a.net == b.net:
        return False
    a_h = a.box[1] == a.box[3] and a.box[0] < a.box[2]
    a_v = a.box[0] == a.box[2] and a.box[1] < a.box[3]
    b_h = b.box[1] == b.box[3] and b.box[0] < b.box[2]
    b_v = b.box[0] == b.box[2] and b.box[1] < b.box[3]
    if a_h and b_v:
        horiz, vert = a, b
    elif a_v and b_h:
        horiz, vert = b, a
    else:
        return False
    vx, hy = vert.box[0], horiz.box[1]
    if not (horiz.box[0] < vx < horiz.box[2] and vert.box[1] < hy < vert.box[3]):
        return False
    h_nodes = horiz.pins or ((horiz.box[0], hy), (horiz.box[2], hy))
    v_nodes = vert.pins or ((vx, vert.box[1]), (vx, vert.box[3]))
    return (
        all(abs(vx - px) - vert.radius >= gap - tolerance for px, _ in h_nodes)
        and all(abs(hy - py) - horiz.radius >= gap - tolerance for _, py in v_nodes)
    )


def violations(marks, gap, *, unit=1):
    marks = sorted(marks, key=lambda m: m.box[0] - m.radius)
    identify_stub_rows(marks)
    row_gap = STUB_ROW_CLEARANCE * unit
    tolerance = 1e-6 * unit
    scan_gap = max(gap, row_gap) + tolerance
    rectangles = Rectangles(marks, marks=True) if _use_c_resolver else None
    for i, a in enumerate(marks):
        candidates = rectangles.nearby(i, scan_gap) if rectangles is not None else range(i + 1, len(marks))
        for j in candidates:
            b = marks[j]
            if b.box[0] - b.radius - a.box[2] - a.radius > scan_gap:
                break
            edge = distance(a.box, b.box) - a.radius - b.radius
            if neighboring_stub_labels(a, b):
                # Allow only coordinate roundoff at exact equality after PDF scaling.
                precision = 4 * max(ulp(v) for v in (*a.box, *b.box))
                too_close = edge <= row_gap + precision
            else:
                too_close = edge < gap - tolerance
            if too_close and not attached(a, b) and not _clean_wire_crossing(a, b, gap, tolerance):
                yield a, b, max(0, edge)
