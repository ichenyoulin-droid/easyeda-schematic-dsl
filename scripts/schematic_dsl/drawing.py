"""Electrical objects and the native geometry resolved for one generated sheet."""

from dataclasses import dataclass, field, replace
from itertools import combinations
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from bisect import bisect_left, bisect_right
from math import sqrt
import re

from .geometry import Box, Direction, bad_intersection, on_segment, plus, rotate, text_box
from .clearance import Mark, STUB_ROW_CLEARANCE, bounds, neighboring_stub_labels, wire_runs, violations
from .geometry import step
from . import _use_c_resolver

if _use_c_resolver:
    from ._rect_scan import Rectangles


_fixed_geometry = ContextVar("fixed_geometry", default=None)


@contextmanager
def reuse_fixed_geometry(placements):
    """Snapshot authored placements for this solve. Candidate wires and labels stay live."""
    fixed = {}
    token = _fixed_geometry.set(fixed)
    try:
        for ref, placement in placements.items():
            single = Drawing({ref: placement})
            fixed[id(placement)] = (tuple(single.boxes()), tuple(single.spacing_marks()))
        yield
    finally:
        _fixed_geometry.reset(token)


@dataclass(eq=False, frozen=True)
class Net:
    name: str
    style: object = "auto"


@dataclass(frozen=True)
class Pin:
    part: object
    number: str

    @property
    def net(self):
        try:
            return self.part.connections[self.number]
        except KeyError:
            raise ValueError(f"Assign a net to {self.part.ref}.{self.number}") from None

    @property
    def key(self):
        return f"{self.part.ref}.{self.number}"


@dataclass(eq=False)
class Part:
    ref: str
    proto: object
    connections: dict
    value: str
    caption_positions: dict = field(default_factory=dict)

    def __getitem__(self, key):
        return Pin(self, self.proto.pin(key).number)


@dataclass(frozen=True)
class End:
    net: Net
    symbol: object = None
    rotation: int = 0

    @property
    def power(self):
        return self.symbol is not None


def label(net):
    return End(net)


def _quarter_turn(rotation):
    if rotation not in (0, 90, 180, 270):
        raise ValueError("Use a quarter turn for a power or ground flag")
    return rotation


def ground(net, *, rotation=0):
    return End(net, "GND", _quarter_turn(rotation))


def power(net, *, rotation=0):
    return End(net, "3V3", _quarter_turn(rotation))


def custom(net, prototype, *, rotation=0):
    return End(net, prototype, _quarter_turn(rotation))


def endpoint(net):
    style = net.style
    if style == "auto":
        if net.name.upper() in {"GND", "AGND", "DGND", "PGND", "SGND", "GNDA", "GNDD"}:
            return ground(net)
        if re.fullmatch(r"(?:\+?\d+V\d*|A?V(?:CC|DD)\d*)", net.name.upper()):
            return power(net)
        return label(net)
    if style in ("label", "local"):
        return label(net)
    if style == "power":
        return power(net)
    if style == "ground":
        return ground(net)
    return custom(net, style)


@dataclass(frozen=True)
class Text:
    value: str
    at: tuple
    align: str
    size: float
    width: float | None = None
    font: str | None = None
    color: str | None = None

    @property
    def box(self):
        return text_box(self.value, self.at, self.align, self.size, self.width)


@dataclass
class Placement:
    part: Part
    at: tuple
    angle: int
    power: bool = False

    def tip(self, pad):
        return plus(self.at, rotate(pad.at, self.angle))

    def direction(self, pad):
        return Direction(rotate(pad.outward.value, self.angle))

    @property
    def body(self):
        return Box.enclosing(
            plus(self.at, rotate(p, self.angle)) for p in self.part.proto.body.corners()
        )

    def captions(self):
        b = self.body
        if self.power:
            pad = next(iter(self.part.proto.pins.values()))
            if self.direction(pad).name == "DOWN":
                return {"Name": Text(self.part.value, (self.at[0], b.top + 2), "CENTER_BOTTOM", 7)}
            return {"Name": Text(self.part.value, (self.at[0], b.bottom - 2), "CENTER_TOP", 7)}
        values = {"Designator": self.part.ref, "Name": self.part.value}
        layout = self.part.proto.caption_layout
        if layout is None:
            pads = list(self.part.proto.pins.values())
            vertical = len(pads) == 2 and self.tip(pads[0])[0] == self.tip(pads[1])[0]
            if vertical:
                locations = [(b.right + 4, self.at[1] + 1), (b.right + 4, self.at[1] - 9)]
            else:
                locations = [(b.left, b.top + 3), (b.left, b.bottom - 11)]
            captions = {key: Text(values[key], at, "LEFT_BOTTOM", 7)
                        for key, at in zip(values, locations)}
        else:
            captions = {}
            for key, style in layout.items():
                at = plus(self.at, rotate((style["x"], style["y"]), self.angle))
                # The caption stays horizontal as its symbol-local SVG baseline moves.
                at = plus(at, (0, style.get("baselineOffset", 0)))
                captions[key] = Text(values[key], at, style["align"], style["fontSize"],
                                     font=style.get("fontFamily"), color=style.get("color"))
        for key, (anchor, offset, align) in self.part.caption_positions.items():
            vertical_side, horizontal_side = anchor.split("_")
            corner = (getattr(b, horizontal_side), getattr(b, vertical_side))
            at = plus(corner, offset)
            if key in captions:
                captions[key] = replace(captions[key], at=at, align=align)
            else:
                captions[key] = Text(values[key], at, align, 7)
        return captions


@dataclass
class Wire:
    key: str
    net: Net
    points: list

    def segments(self):
        return [(a, b, self.net) for a, b in zip(self.points, self.points[1:])]


@dataclass
class Drawing:
    placements: dict = field(default_factory=dict)
    wires: list = field(default_factory=list)
    labels: dict = field(default_factory=dict)

    def line(self, key, net, *points):
        clean = []
        for p in points:
            if not clean or p != clean[-1]:
                if clean and p[0] != clean[-1][0] and p[1] != clean[-1][1]:
                    raise ValueError(f"{key}: diagonal wire")
                clean.append(p)
        if len(clean) >= 2:
            self.wires.append(Wire(key, net, clean))

    def add(self, other):
        duplicates = self.placements.keys() & other.placements.keys()
        if duplicates:
            raise ValueError(f"Part placed twice: {sorted(duplicates)}")
        if self.labels.keys() & other.labels.keys():
            raise ValueError("A pin or rail was given two net labels")
        self.placements.update(other.placements)
        self.wires.extend(other.wires)
        self.labels.update(other.labels)

    def boxes(self):
        fixed = _fixed_geometry.get() if _use_c_resolver else None
        for ref, w in self.placements.items():
            if fixed and id(w) in fixed:
                yield from fixed[id(w)][0]
                continue
            yield ref, w.body
            for key, text in w.captions().items():
                yield f"{ref}/{key}", text.box
        for key, text in self.labels.items():
            yield key, text.box

    def segments(self):
        for wire in self.wires:
            yield from wire.segments()

    def regions(self):
        """Physically connected pieces of wire; a passive separates its two pins."""
        at = defaultdict(list)
        for w in self.wires:
            for p in w.points:
                at[(p, w.net)].append(w)
        seen = set()
        for first in sorted(self.wires, key=lambda w: w.key):
            if first.key in seen:
                continue
            group, pending = [], [first]
            while pending:
                w = pending.pop()
                if w.key in seen:
                    continue
                seen.add(w.key)
                group.append(w)
                for p in w.points:
                    pending.extend(at[p, w.net])
            yield group

    def name_regions(self, frame, grid, clearance=2, finish=None, known=()):
        # Reserve one readable native name per region lacking a power flag or
        # an explicit label. Its location becomes the native wire attribute.
        named = {(t.at, t.value) for t in self.labels.values()}
        named.update(
            (w.tip(p), w.part.value)
            for w in self.placements.values()
            if w.power
            for p in w.part.proto.pins.values()
        )
        unresolved = []
        regions = list(self.regions())
        region_counts = defaultdict(int)
        for wires in regions:
            region_counts[wires[0].net] += 1
        for wires in regions:
            net = wires[0].net
            name = net.name
            if any((p, name) in named for w in wires for p in w.points):
                continue
            if net.style == "local" and region_counts[net] == 1:
                continue
            key = "net/" + wires[0].key
            end = endpoint(net)
            alignments = ("symbol",) if end.power else ("LEFT_BOTTOM", "RIGHT_BOTTOM", "LEFT_TOP", "RIGHT_TOP")
            obstacles = () if end.power or known else tuple(self.spacing_marks())
            for w, i, pos, choices in label_candidates(wires, grid, name, alignments, obstacles, clearance):
                insert = pos not in w.points[i : i + 2]
                if insert:
                    w.points.insert(i + 1, pos)
                for align in choices:
                    if end.power:
                        try:
                            finish(self, key, end, end.net, pos, None)
                        except ValueError as error:
                            if insert:
                                w.points.pop(i + 1)
                            unresolved.append(f"Cannot draw {name} on {w.key}: {error}")
                            break
                    else:
                        self.labels[key] = Text(name, pos, align, 7)
                    if not self.conflict(frame, clearance, known):
                        break
                else:
                    self.labels.pop(key, None)
                    self.placements.pop("#" + key, None)
                    if insert:
                        w.points.pop(i + 1)
                    continue
                break
            else:
                self.labels.pop(key, None)
                unresolved.append(f"No room for native net label {name} on {wires[0].key}")
        return unresolved

    def copy_for_labels(self):
        # Label placement can split a wire at its anchor.
        return Drawing(dict(self.placements), [Wire(w.key, w.net, w.points.copy())
                       for w in self.wires], dict(self.labels))

    def spacing_marks(self):
        def rect(b):
            return (b.left, b.bottom, b.right, b.top)

        fixed = _fixed_geometry.get() if _use_c_resolver else None
        for ref, w in self.placements.items():
            if fixed and id(w) in fixed:
                # Only wires and net labels receive mutable stub-row assignments.
                yield from fixed[id(w)][1]
                continue
            pads = list(w.part.proto.pins.values())
            yield Mark(ref, "body", rect(w.body), ref, tuple(w.tip(p) for p in pads), radius=0.5)
            for p in pads:
                at = w.tip(p)
                inner = step(at, w.direction(p), -p.length)
                yield Mark(f"{ref}.{p.number}", "pin", bounds(at, inner), ref, (at,), radius=0.5)
            for key, t in w.captions().items():
                yield Mark(f"{ref}/{key}", "text", rect(t.box), ref)
        for key, t in self.labels.items():
            yield Mark(f"{key} {t.value}", "label", rect(t.box), net=t.value, anchor=t.at)
        yield from wire_runs(
            (w.key, n.name, a, b, 0.5) for w in self.wires for a, b, n in w.segments()
        )

    def conflicts(self, frame, clearance=2):
        boxes = list(self.boxes())
        for key, b in boxes:
            if not frame.contains(b):
                yield f"{key} outside page at ({b.left:g}, {b.bottom:g})..({b.right:g}, {b.top:g})"
        packed_boxes = Rectangles([b for _, b in boxes]) if _use_c_resolver else None
        if packed_boxes is None:
            for (a, b1), (b, b2) in combinations(boxes, 2):
                if b1.overlaps(b2):
                    yield f"{a} overlaps {b}"
        else:
            for i, (a, _) in enumerate(boxes):
                for j in packed_boxes.hits(i, packed_boxes, i + 1, False):
                    yield f"{a} overlaps {boxes[j][0]}"
        lines = [(w.key, a, b, net) for w in self.wires for a, b, net in w.segments()]
        pins_by_x, pins_by_y = defaultdict(list), defaultdict(list)
        for placed in self.placements.values():
            for num, pad in placed.part.proto.pins.items():
                pin = placed.tip(pad)
                entry = (pin, placed.part, num)
                pins_by_x[pin[0]].append(entry)
                pins_by_y[pin[1]].append(entry)
        line_bounds = [Box.enclosing((a, b)) for _, a, b, _ in lines]
        packed_lines = Rectangles(line_bounds) if _use_c_resolver else None
        for i, ((key, a, b, net), bound) in enumerate(zip(lines, line_bounds)):
            if not frame.contains(bound):
                yield f"{key} ({net.name}) wire outside page at {a}..{b}"
            if packed_lines is None:
                for object_id, box in boxes:
                    if bound.overlaps(box):
                        yield f"{key} ({net.name}) wire crosses {object_id} at {a}..{b}"
            else:
                for j in packed_lines.hits(i, packed_boxes, 0, False):
                    yield f"{key} ({net.name}) wire crosses {boxes[j][0]} at {a}..{b}"
            pins = pins_by_x[a[0]] if a[0] == b[0] else pins_by_y[a[1]]
            for p, part, num in pins:
                if on_segment(p, a, b) and (part.connections.get(num) != net or p not in (a, b)):
                    yield f"{key} ({net.name}) wire touches unexpected pin {part.ref}.{num} at {p}"
        for i, one in enumerate(lines):
            bound = line_bounds[i]
            candidates = (packed_lines.hits(i, packed_lines, i + 1, True) if packed_lines is not None
                          else range(i + 1, len(lines)))
            for j in candidates:
                other = line_bounds[j]
                if (bound.right < other.left or other.right < bound.left
                        or bound.top < other.bottom or other.top < bound.bottom):
                    continue
                two = lines[j]
                if bad_intersection(one[1:], two[1:]):
                    yield f"wire intersection {one[0]} ({one[3].name}) {one[1]}..{one[2]} / {two[0]} ({two[3].name}) {two[1]}..{two[2]}"
        for a, b, gap in violations(self.spacing_marks(), clearance):
            limit = f"<= {STUB_ROW_CLEARANCE:g}" if neighboring_stub_labels(a, b) else f"< {clearance:g}"
            yield f"clearance {a.name} / {b.name}: {gap:g} {limit} at {a.box} / {b.box}"

    def conflict(self, frame, clearance=2, known=()):
        return next((p for p in self.conflicts(frame, clearance) if p not in known), None)


def blocked_anchors(coords, axis, fixed, box, obstacles, name, clearance):
    """Project obstacle clearance onto the wire and mask grid anchors in each open interval."""
    offsets = (box.left, box.bottom, box.right, box.top)
    cross = 1 - axis
    blocked = 0
    for mark in obstacles:
        if mark.kind == "wire" and mark.net == name:
            continue  # The carrier wire can be attached once the anchor is inserted.
        gap = clearance
        if mark.kind in ("label", "wire"):
            # A new label can form an adjacent stub row. Leave that exemption
            # and boundary cases to the exact checker.
            gap = STUB_ROW_CLEARANCE
        radius = gap + mark.radius - 1e-6
        obstacle = mark.box
        separation = max(0, obstacle[cross] - (fixed + offsets[cross + 2]),
                         fixed + offsets[cross] - obstacle[cross + 2])
        if separation < radius:
            reach = sqrt((radius - separation) * (radius + separation))
        elif separation == 0 and mark.kind == "label":
            # Only strict 2D overlap is guaranteed for another caption.
            if (fixed + offsets[cross + 2] <= obstacle[cross]
                    or fixed + offsets[cross] >= obstacle[cross + 2]):
                continue
            reach = 0
        else:
            continue
        low = bisect_right(coords, obstacle[axis] - offsets[axis + 2] - reach)
        high = bisect_left(coords, obstacle[axis + 2] - offsets[axis] + reach)
        if high > low:
            blocked |= ((1 << (high - low)) - 1) << low
    return blocked


def label_candidates(wires, grid, name, alignments, obstacles, clearance):
    lines = [(w, i, a, b) for w in wires for i, (a, b, _) in enumerate(w.segments())]
    # Prefer the middle of the longest horizontal run. Use an endpoint on a
    # short run or the side of a vertical segment when there is more room.
    lines.sort(
        key=lambda s: (
            s[2][1] != s[3][1],
            -sum(abs(i - j) for i, j in zip(s[2], s[3])),
            s[0].key,
            s[1],
        )
    )
    for w, i, a, b in lines:
        axis = int(a[0] == b[0])
        low, high = sorted((a[axis], b[axis]))
        coords = sorted([low, high, *range(int(low // grid + 1) * grid, int(high), grid)])
        order = sorted(range(len(coords)), key=lambda j: (abs(2 * coords[j] - low - high), coords[j]))
        masks = {}
        for align in alignments:
            masks[align] = (blocked_anchors(coords, axis, a[1-axis], Text(name, (0, 0), align, 7).box,
                                            obstacles, name, clearance) if obstacles else 0)
        for j in order:
            choices = [align for align in alignments if not masks[align] & (1 << j)]
            if not choices:
                continue
            n = coords[j]
            pos = (a[0], n) if axis else (n, a[1])
            yield w, i, pos, choices
