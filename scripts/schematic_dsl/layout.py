"""Resolve short stubs, two-terminal branches and shared rails on a single page."""

from dataclasses import dataclass
from math import ceil
import re

from .diagnostics import GeometryFailure
from .drawing import Drawing, End, Net, Part, Pin, Placement, Text, Wire, endpoint, reuse_fixed_geometry
from . import _use_c_resolver
from .stub_rows import adjacent_stub_groups
from .reportlab_canvas import SymbolCanvas
from .symbols import _Symbol
from .geometry import (
    A4_LANDSCAPE,
    Box,
    Direction,
    DOWN,
    LEFT,
    RIGHT,
    UP,
    label_width,
    minus,
    on_axes,
    on_segment,
    point,
    project,
    rotate,
    step,
)


@dataclass
class Bank:
    rows: list
    side: Direction
    max_span: float = None
    end: object = None
    label_at: Direction = None

    def shared_rail(self, net, *, label_at=None):
        self.end = net if isinstance(net, End) else endpoint(net)
        if self.end.power and self.side in (UP, DOWN):
            default = self.side
        elif self.end.symbol == "GND" and self.side.tangent == UP:
            default = DOWN
        else:
            default = self.side.tangent
        self.label_at = label_at or default
        if self.label_at == Direction(tuple(-n for n in self.side.value)):
            raise ValueError("Rail label cannot point back toward the components")
        if self.label_at == self.side and not self.end.power:
            raise ValueError("Only power/ground flags can sit centered along a rail")
        return self


class Sheet:
    def __init__(
        self,
        name,
        library,
        *,
        width=A4_LANDSCAPE[0],
        height=A4_LANDSCAPE[1],
        grid=2,
        clearance=None,
        readability_profile=None,
    ):
        if not name or re.search(r'[\\/:*?"<>|\x00-\x1f]', name) or name.rstrip(". ") != name:
            raise ValueError("Use a project name suitable for a file name")
        if (
            not all(isinstance(v, int) and v > 0 for v in (width, height, grid))
            or min(width, height) <= 20
        ):
            raise ValueError("Invalid grid or sheet size")
        self.name, self.library, self.grid = name, library, grid
        from pathlib import Path

        self.readability_profile = (
            Path(readability_profile).resolve() if readability_profile else None
        )
        from math import isfinite

        self.clearance = grid if clearance is None else clearance
        if not isfinite(self.clearance) or self.clearance <= 0:
            raise ValueError("Clearance must be positive")
        self.width, self.height = width, height
        self.frame = Box(10, 10, width - 10, height - 10)
        self._nets, self.parts, self.fixed = {}, {}, {}
        self.stubs, self.branches, self.banks, self.links, self.taps = [], [], [], [], []

    def nets(self, *names, style=None):
        result = []
        for name in names:
            if not isinstance(name, str) or not name.strip():
                raise ValueError("A net needs a nonempty name")
            if style is not None and name in self._nets and self._nets[name].style != style:
                raise ValueError(f"Conflicting endpoint styles for {name}")
            result.append(self._nets.setdefault(name, Net(name, style or "auto")))
        return tuple(result)

    def local_nets(self, *names):
        """Declare locally wired nets whose single-region wires omit visible net labels."""
        return self.nets(*names, style="local")

    def part(self, ref, prototype, *, pins, value=None):
        if not re.fullmatch(r"[A-Za-z][\w-]*", ref) or ref in self.parts:
            raise ValueError(f"Invalid or duplicate designator {ref}")
        proto = self.library[prototype] if isinstance(prototype, str) else prototype
        if isinstance(proto, SymbolCanvas):
            proto = proto._as_symbol()
        if isinstance(proto, _Symbol):
            proto = proto.prototype(self.library, self.clearance)
        connections = {}
        for key, net in pins.items():
            number = proto.pin(key).number
            if self._nets.get(net.name) is not net:
                raise ValueError(f"{ref}.{number} uses a net from another sheet")
            if number in connections:
                raise ValueError(f"Pin {ref}.{number} assigned twice")
            connections[number] = net
        part = Part(
            ref,
            proto,
            connections,
            str(
                value
                if value is not None
                else proto.attrs.get("Name", {}).get("value") or proto.title
            ),
        )
        self.parts[ref] = part
        return part

    def place(self, part, *, at, rotation=0):
        if self.parts.get(part.ref) is not part or part.ref in self.fixed:
            raise ValueError(f"Invalid fixed placement {part.ref}")
        at = point(*at)
        if any(v % self.grid for v in at):
            raise ValueError(f"{part.ref} anchor must be on the {self.grid}-unit grid")
        rotate((0, 0), rotation)
        self.fixed[part.ref] = Placement(part, at, rotation)

    def caption(self, part, field, *, anchor, offset=(0, 0), align="LEFT_BOTTOM"):
        """Position an instance field relative to a corner of the rotated body in sheet axes."""
        if self.parts.get(part.ref) is not part:
            raise ValueError(f"{part.ref} belongs to another sheet")
        if field not in ("Designator", "Name"):
            raise ValueError("Choose the Designator or Name caption")
        if anchor not in ("bottom_left", "bottom_right", "top_left", "top_right"):
            raise ValueError(f"Unknown body corner {anchor!r}")
        if align not in ("LEFT_TOP", "CENTER_TOP", "RIGHT_TOP",
                         "LEFT_BOTTOM", "CENTER_BOTTOM", "RIGHT_BOTTOM"):
            raise ValueError(f"Unknown caption alignment {align!r}")
        part.caption_positions[field] = (anchor, point(*offset), align)

    def wire(self, a, b, *, via=()):
        """Join two fixed pins on the same net, optionally through explicit bends."""
        if a == b or a.net is not b.net:
            raise ValueError(f"Expected distinct pins on one net: {a.key}, {b.key}")
        bends = tuple(point(*p) for p in via)
        if any(n % self.grid for p in bends for n in p):
            raise ValueError("Wire bends must be on the sheet grid")
        if a.key > b.key:
            a, b, bends = b, a, bends[::-1]
        self.links.append((a, b, bends))

    def tap(self, pin, *, at=None, via=()):
        """Connect a fixed pin to an existing wire of the same net, forming a T-junction."""
        if not isinstance(pin, Pin) or self.parts.get(pin.part.ref) is not pin.part:
            raise ValueError(f"Pin {getattr(pin, 'key', pin)} belongs to another sheet")
        target = None if at is None else point(*at)
        if target is not None and any(n % self.grid for n in target):
            raise ValueError("Tap target must be on the sheet grid")
        bends = tuple(point(*p) for p in via)
        if any(n % self.grid for p in bends for n in p):
            raise ValueError("Wire bends must be on the sheet grid")
        if target is None and bends:
            raise ValueError("Explicit via bends require an explicit tap target at=(x, y)")
        self.taps.append((pin, target, bends))

    def expected_nets(self):
        """Physical pin identifiers in the declaration, independent of the drawing."""
        groups = {}
        for part in self.parts.values():
            for number, net in part.connections.items():
                groups.setdefault(net.name, set()).add((part.ref, number))
        return groups

    def stub(self, pin, *, end=None, direction=None):
        """Attach a net label on a wire spanning its text, or attach a power symbol."""
        self.stubs.append((pin, end or endpoint(pin.net), direction))

    def branch(self, pin, *, exit=None, through, end):
        chain = tuple(through)
        if not chain:
            raise ValueError("Use stub for a branch without components")
        self.branches.append((pin, exit, chain, end))

    def rows_at_pins(self, rows, *, side, max_span=None):
        pairs = [(row, None) if isinstance(row, Pin) else row for row in rows]
        bank = Bank(pairs, side, max_span)
        if not bank.rows:
            raise ValueError("A bank needs one or more pin/part pairs")
        if len({p.key for p, _ in pairs}) != len(pairs):
            raise ValueError("A rail cannot use one source pin twice")
        if any(p is None for _, p in pairs) and any(p is not None for _, p in pairs):
            raise ValueError("Group bare pins or rows with one component each")
        if max_span is not None and max_span <= 0:
            raise ValueError("max_span must be positive")
        self.banks.append(bank)
        return bank

    def _anchor(self, pin, side):
        w = self.fixed.get(pin.part.ref)
        if w is None or pin.part is not w.part:
            raise ValueError(f"Place {pin.part.ref} as an anchor first")
        pad = pin.part.proto.pins[pin.number]
        outward = w.direction(pad)
        if side is not None and side != outward:
            raise ValueError(f"{pin.key} faces {outward.name}, requested {side.name}")
        return w.tip(pad), outward

    def _finish(self, d, key, end, net, at, approach):
        if end.net is not net:
            raise ValueError(f"{key}: reached {net.name}, requested {end.net.name}")
        if end.power:
            proto = self.library.flag(end.symbol)
            if len(proto.pins) != 1:
                raise ValueError(f"{net.name} flag needs one terminal")
            pad = next(iter(proto.pins.values()))
            if approach is not None and rotate(pad.outward.value, end.rotation) == approach.value:
                # The final run would double back beneath the flag body.
                elbow = step(at, approach.tangent, 2 * self.grid + self.clearance)
                d.line(key + "/flag-lead", net, at, elbow)
                at = elbow
            part = Part("#" + key, proto, {pad.number: net}, net.name)
            d.placements[part.ref] = Placement(
                part, minus(at, rotate(pad.at, end.rotation)), end.rotation, True
            )
        else:
            if approach == LEFT:
                alignment = "RIGHT_BOTTOM"
            elif approach == DOWN:
                alignment = "LEFT_TOP"
            else:
                alignment = "LEFT_BOTTOM"
            d.labels[key] = Text(net.name, at, alignment, 7)

    def _terminals(self, part, net, direction):
        if self.parts.get(part.ref) is not part:
            raise ValueError(f"{part.ref} belongs to another sheet")
        if len(part.proto.pins) != 2 or len(part.connections) != 2:
            raise ValueError(f"{part.ref} needs two connected terminals")
        incoming = [part[n] for n, assigned in part.connections.items() if assigned is net]
        if len(incoming) != 1:
            raise ValueError(f"{part.ref} needs exactly one terminal on {net.name}")
        first = incoming[0]
        last = next(part[n] for n in part.connections if n != first.number)
        self._anchor(last, direction)
        self._anchor(first, Direction(tuple(-v for v in direction.value)))
        return first, last

    def _power_stub(self, pin, start, outward, end, reach):
        drawing = Drawing()
        terminal = step(start, outward, reach)
        drawing.line(pin.key + "/end", pin.net, start, terminal)
        self._finish(drawing, pin.key, end, pin.net, terminal, outward)
        return drawing

    def _label_stub(self, pin, start, outward, along, reach, *, row_width=None):
        # The anchor is just outside the pin. The wire continues under the full
        # label and sticks out at its far end. Keep text horizontal on top/bottom pins.
        net = pin.net
        drawing = Drawing()
        horizontal = outward == along
        corner = start if horizontal else step(start, outward, reach)
        bend_gap = ceil((self.clearance + 0.5) / self.grid) * self.grid
        anchor = step(corner, along, reach if horizontal else bend_gap)
        size = 7
        width = label_width(net.name, size)
        span = width if row_width is None else row_width
        tail = step(anchor, along, self.grid * (ceil(span / self.grid) + 1))
        alignment = "RIGHT_BOTTOM" if along == LEFT else "LEFT_BOTTOM"
        drawing.line(pin.key + "/end", net, start, corner, anchor, tail)
        drawing.labels[pin.key] = Text(net.name, anchor, alignment, size, width)
        return drawing

    def _stub_group(self, rows, reach):
        drawing = Drawing()
        width = max(label_width(pin.net.name, 7) for pin, _, _ in rows)
        for pin, start, outward in rows:
            drawing.add(self._label_stub(pin, start, outward, outward, reach, row_width=width))
        return drawing

    def _fit(self, result, key, variants, known):
        first_problem = None
        existing_label_failures = None
        def name_failures(drawing):
            return drawing.copy_for_labels().name_regions(
                self.frame, self.grid, self.clearance, self._finish, known
            )
        for reach in range(self.grid, max(self.width, self.height), self.grid):
            for build, args in variants:
                trial = Drawing(dict(result.placements), list(result.wires), dict(result.labels))
                trial.add(build(*args, reach))
                problem = trial.conflict(self.frame, self.clearance, known)
                if not problem:
                    failures = name_failures(trial)
                    if not failures:
                        return trial
                    if existing_label_failures is None:
                        existing_label_failures = set(name_failures(result))
                    problem = next((p for p in failures if p not in existing_label_failures), None)
                    if not problem:
                        return trial
                if first_problem is None:
                    first_problem = f"at reach {reach}: {problem}"
        raise ValueError(f"No free lane for {key}; first candidate {first_problem}")

    def _bank(self, bank, pins, reach):
        tangent = bank.side.tangent
        taps = [(p.key, self._anchor(p, bank.side)[0]) for p in pins]
        taps.sort(key=lambda item: project(item[1], tangent))
        heights = [project(at, tangent) for _, at in taps]
        if bank.max_span is not None and max(heights) - min(heights) > bank.max_span:
            raise ValueError(f"Pins exceed rail max_span {bank.max_span}")
        if len(set(heights)) != len(heights):
            raise ValueError("Rail rows need distinct positions along the rail")
        rail_u = max(project(at, bank.side) for _, at in taps) + reach
        return self._rail(Drawing(), bank, taps, rail_u)

    def _rail_center(self, nodes, rail_u, side, tangent):
        coords = [project(n, tangent) for n in nodes]
        mid_u = round((coords[0] + coords[-1]) / (2 * self.grid)) * self.grid
        nearest = min(nodes, key=lambda n: abs(project(n, tangent) - mid_u))
        offset = abs(project(nearest, tangent) - mid_u)
        if offset < self.clearance:
            return nearest
        # Snap to an existing tap node when mid_u hugs one end of an enclosing span.
        if len(coords) >= 3:
            for u0, u1 in zip(coords, coords[1:]):
                if u0 <= mid_u <= u1 and offset * 3 <= (u1 - u0):
                    return nearest
        return on_axes(rail_u, mid_u, side)

    def _rail(self, d, bank, taps, rail_u):
        side, tangent = bank.side, bank.side.tangent
        rail = bank.end.net
        nodes = []
        for ref, p in taps:
            node = on_axes(rail_u, project(p, tangent), side)
            d.line(ref + "/tap", rail, p, node)
            nodes.append(node)
        key = "rail/" + "/".join(r for r, _ in taps)
        if bank.label_at == side:
            mid = self._rail_center(nodes, rail_u, side, tangent)
            for (ref, _), a, b in zip(taps, nodes, nodes[1:]):
                if mid not in (a, b) and on_segment(mid, a, b):
                    d.line(key + "/" + ref + "/a", rail, a, mid)
                    d.line(key + "/" + ref + "/b", rail, mid, b)
                else:
                    d.line(key + "/" + ref, rail, a, b)
            anchor = mid
        else:
            for (ref, _), a, b in zip(taps, nodes, nodes[1:]):
                d.line(key + "/" + ref, rail, a, b)
            anchor = nodes[-1] if bank.label_at == tangent else nodes[0]
        end_at = step(anchor, bank.label_at, 2 * self.grid)
        d.line(key + "/end", rail, anchor, end_at)
        self._finish(d, key, bank.end, rail, end_at, bank.label_at)
        return d

    def _routing_jobs(self, issues, blocked):
        links, stubs, rails = self.links.copy(), self.stubs.copy(), []
        for pin, side, chain, end in self.branches:
            tail = pin
            chain_links = []
            try:
                self._anchor(pin, side)
                for part, direction in chain:
                    first, last = self._terminals(part, tail.net, direction)
                    chain_links.append((tail, first, ()))
                    tail = last
                if tail.net is not end.net:
                    raise ValueError(f"reached {tail.net.name}, requested {end.net.name}")
            except ValueError as error:
                issues.append(f"Branch from {pin.key}: {error}")
                blocked.add(pin.key)
                blocked.update(part[n].key for part, _ in chain for n in part.connections)
                continue
            links.extend(chain_links)
            stubs.append((tail, end, None))
        for bank in self.banks:
            outputs = []
            for source, part in bank.rows:
                try:
                    if bank.end is None:
                        raise ValueError("rows_at_pins requires shared_rail(net)")
                    self._anchor(source, bank.side)
                    output = source
                    if part is not None:
                        first, output = self._terminals(part, source.net, bank.side)
                    if output.net is not bank.end.net:
                        raise ValueError(f"All bare pins and row outputs must use {bank.end.net.name}: {output.key}")
                    if part is not None:
                        links.append((source, first, ()))
                    outputs.append(output)
                except ValueError as error:
                    issues.append(f"Rail row {source.key}: {error}")
                    blocked.add(source.key)
                    if part is not None:
                        blocked.update(part[n].key for n in part.connections)
            # A partial rail would have different geometry from the declared group.
            if len(outputs) == len(bank.rows):
                rails.append((bank, outputs))
            else:
                blocked.update(p.key for p in outputs)
        return links, stubs, rails

    def _route_candidates(self, start, leave, stop, enter, bends):
        if bends:
            return [bends]
        routes = [(), ((stop[0], start[1]),), ((start[0], stop[1]),)]
        if enter is None or leave.value == tuple(-v for v in enter.value):
            axis = int(leave in (UP, DOWN))
            lane = (start[axis] + stop[axis]) // (2 * self.grid) * self.grid
            first, second = list(start), list(stop)
            first[axis] = second[axis] = lane
            routes.append((tuple(first), tuple(second)))
        return routes

    @staticmethod
    def _split_wires_at(wires, net, target):
        updated = []
        matched = False
        for w in wires:
            if w.net is not net:
                updated.append(w)
                continue
            points = list(w.points)
            for idx, (a, b, _) in enumerate(w.segments()):
                if on_segment(target, a, b):
                    matched = True
                    if target not in (a, b):
                        points.insert(idx + 1, target)
                    break
            updated.append(Wire(w.key, w.net, points) if len(points) != len(w.points) else w)
        return updated, matched

    def _ray_tap_targets(self, wires, net, start, leave):
        axis = int(leave in (UP, DOWN))
        sign = leave.value[axis]
        fixed = start[1 - axis]
        hits = {}
        for w in wires:
            if w.net is not net:
                continue
            for a, b, _ in w.segments():
                if a[axis] == b[axis] and min(a[1 - axis], b[1 - axis]) <= fixed <= max(a[1 - axis], b[1 - axis]):
                    candidates = ((fixed, a[1]) if axis == 1 else (a[0], fixed),)
                elif a[1 - axis] == b[1 - axis] == fixed:
                    candidates = (a, b)
                else:
                    continue
                for pt in candidates:
                    dist = (pt[axis] - start[axis]) * sign
                    if dist > 0 and not any(n % self.grid for n in pt):
                        if pt not in hits or dist < hits[pt]:
                            hits[pt] = dist
        return [pt for pt, _ in sorted(hits.items(), key=lambda item: item[1])]

    def _try_wire_routes(self, result, key, net, start, leave, stop, enter, bends, known, *, base_wires=None, keep_authored=True):
        routes = self._route_candidates(start, leave, stop, enter, bends)
        problem = "give orthogonal bends using via=..."
        first_conflicting_path = None
        wires = result.wires if base_wires is None else base_wires
        for route in routes:
            path = [start]
            for pt in (*route, stop):
                if path[-1] != pt:
                    path.append(pt)
            if len(path) < 2 or any(x[0] != y[0] and x[1] != y[1] for x, y in zip(path, path[1:])):
                continue
            if project(minus(path[1], start), leave) <= 0 or (
                enter is not None and project(minus(path[-2], stop), enter) <= 0
            ):
                problem = "wire must leave each pin on its exposed side"
                continue
            trial = Drawing(dict(result.placements), list(wires), dict(result.labels))
            trial.line(key, net, *path)
            problem = trial.conflict(self.frame, self.clearance, known)
            if not problem:
                return trial
            if keep_authored and (bends or not route):
                # Keep valid authored geometry for the remainder of the scan,
                # including later wires that cross this already-conflicting path.
                known.update(trial.conflicts(self.frame, self.clearance))
                return trial
            if first_conflicting_path is None:
                first_conflicting_path = trial
        if first_conflicting_path is not None:
            conflicts = (p for p in first_conflicting_path.conflicts(self.frame, self.clearance)
                         if p not in known)
            problem = "No valid route; first orthogonal candidate: " + " | ".join(conflicts)
        raise ValueError(problem)

    def _connect(self, result, a, b, bends, known):
        start, leave = self._anchor(a, None)
        stop, enter = self._anchor(b, None)
        return self._try_wire_routes(
            result, f"link/{a.key}/{b.key}", a.net, start, leave, stop, enter, bends, known
        )

    def _tap_connect(self, result, pin, target, bends, known):
        start, leave = self._anchor(pin, None)
        if target is not None:
            wires, matched = self._split_wires_at(result.wires, pin.net, target)
            if not matched:
                raise ValueError(f"Tap target {target} is not on any {pin.net.name} wire")
            return self._try_wire_routes(
                result, f"tap/{pin.key}", pin.net, start, leave, target, None, bends, known,
                base_wires=wires,
            )
        targets = self._ray_tap_targets(result.wires, pin.net, start, leave)
        if not targets:
            raise ValueError(f"No {pin.net.name} wire found ahead of {pin.key} ({leave.name}); pass at=(x, y)")
        first_error = None
        for hit in targets:
            wires, _ = self._split_wires_at(result.wires, pin.net, hit)
            try:
                return self._try_wire_routes(
                    result, f"tap/{pin.key}", pin.net, start, leave, hit, None, (), known,
                    base_wires=wires, keep_authored=False,
                )
            except ValueError as error:
                if first_error is None:
                    first_error = error
        raise first_error

    def resolve(self):
        if _use_c_resolver:
            with reuse_fixed_geometry(self.fixed):
                return self._resolve()
        return self._resolve()

    def _resolve(self):
        issues, blocked = [], set()
        missing = sorted(self.parts.keys() - self.fixed.keys())
        if missing:
            issues.append(
                f"Missing explicit placement for {', '.join(missing)}; use sheet.place(part, at=...)"
            )
        result = Drawing(dict(self.fixed))
        known = set(result.conflicts(self.frame, self.clearance))
        links, stubs, rails = self._routing_jobs(issues, blocked)
        for a, b, bends in sorted(links, key=lambda item: (item[0].key, item[1].key)):
            try:
                result = self._connect(result, a, b, bends, known)
            except ValueError as error:
                issues.append(f"Link {a.key} to {b.key}: {error}")
                blocked.update((a.key, b.key))
        deferred_taps = []
        for pin, target, bends in self.taps:
            try:
                start, leave = self._anchor(pin, None)
            except ValueError as error:
                issues.append(f"Tap {pin.key}: {error}")
                blocked.add(pin.key)
                continue
            has_target = (
                self._split_wires_at(result.wires, pin.net, target)[1]
                if target is not None
                else bool(self._ray_tap_targets(result.wires, pin.net, start, leave))
            )
            if not has_target and rails:
                deferred_taps.append((pin, target, bends))
                continue
            try:
                result = self._tap_connect(result, pin, target, bends, known)
            except ValueError as error:
                issues.append(f"Tap {pin.key}: {error}")
                blocked.add(pin.key)
        jobs = []
        horizontal_stubs = {}
        for pin, end, side in stubs:
            try:
                start, outward = self._anchor(pin, side)
                if pin.net is not end.net:
                    raise ValueError(f"requested {end.net.name} on {pin.net.name}")
            except ValueError as error:
                issues.append(f"Stub {pin.key}: {error}")
                blocked.add(pin.key)
                continue
            if end.power:
                variants = [(self._power_stub, (pin, start, outward, end))]
            elif outward in (LEFT, RIGHT):
                if pin.key in horizontal_stubs:
                    issues.append(f"Duplicate label stub on {pin.key}")
                horizontal_stubs[pin.key] = (pin, start, outward)
                continue
            else:
                variants = [(self._label_stub, (pin, start, outward, along)) for along in (RIGHT, LEFT)]
            jobs.append(((0, pin.key), variants, [pin.key]))
        side_pins = [(w.part[pad.number].key, w.part.ref, w.tip(pad), w.direction(pad).value[0])
                     for w in self.fixed.values() for pad in w.part.proto.pins.values()
                     if w.direction(pad) in (LEFT, RIGHT)]
        groups = list(adjacent_stub_groups(side_pins, horizontal_stubs))
        grouped = {key for group in groups for key in group}
        groups.extend([key] for key in horizontal_stubs if key not in grouped)
        for group in groups:
            rows = [horizontal_stubs[key] for key in group]
            jobs.append(((0, min(group)), [(self._stub_group, (rows,))], group))
        for bank, pins in rails:
            jobs.append(((1, min(p.key for p in pins)), [(self._bank, (bank, pins))], [p.key for p in pins]))
        for key, variants, pins in sorted(jobs, key=lambda item: item[0]):
            try:
                result = self._fit(result, ", ".join(pins), variants, known)
            except ValueError as error:
                issues.append(f"{', '.join(pins)}: {error}")
                blocked.update(pins)
        for pin, target, bends in deferred_taps:
            try:
                result = self._tap_connect(result, pin, target, bends, known)
            except ValueError as error:
                issues.append(f"Tap {pin.key}: {error}")
                blocked.add(pin.key)
        endpoints = {(p, net) for a, b, net in result.segments() for p in (a, b)}
        for w in result.placements.values():
            for n, net in w.part.connections.items():
                pin = f"{w.part.ref}.{n}"
                if pin not in blocked and (w.tip(w.part.proto.pins[n]), net) not in endpoints:
                    issues.append(f"No wire endpoint on {pin} ({net.name})")
        issues.extend(result.name_regions(self.frame, self.grid, self.clearance, self._finish, known))
        issues.extend(result.conflicts(self.frame, self.clearance))
        if issues:
            raise GeometryFailure("source", issues, {"sheet": self.name, "frame": vars(self.frame)})
        return result

    def _run_with_review(self, review_dir, action):
        from pathlib import Path

        evidence = {} if review_dir is not None else None
        try:
            drawing = self.resolve()
            outcome = action(drawing, evidence)
        except GeometryFailure as error:
            if review_dir is not None:
                error.save(review_dir)
            raise
        if evidence is not None:
            review = Path(review_dir)
            review.mkdir(parents=True, exist_ok=True)
            for name, data in evidence.items():
                (review / name).write_bytes(data)
        return outcome

    def preview_pdf(self, path, *, review_dir=None):
        """Resolve placements/routes and render a standalone vector PDF preview without EasyEDA CLI."""
        from .preview import render_pdf
        from .source_review import review_source

        def render(drawing, evidence):
            review_source(self, drawing, evidence)
            return render_pdf(self, drawing, path)

        return self._run_with_review(review_dir, render)

    def write(self, directory, *, review_dir=None, native=False):
        from .native import write_project

        return self._run_with_review(
            review_dir,
            lambda drawing, evidence: write_project(
                self, drawing, directory, evidence, native=native
            ),
        )
