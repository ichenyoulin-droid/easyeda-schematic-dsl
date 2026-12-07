"""Read-only rigid-translation test for a visible straight wire section."""

from collections import defaultdict
from math import sqrt

from .clearance import bounds
from .geometry import on_segment


def swept_gap(moving, fixed, axis, sign, gap):
    """Available forward travel until two expanded rectangles first approach."""
    other = 1 - axis
    lateral = max(0, moving[other] - fixed[other + 2], fixed[other] - moving[other + 2])
    if lateral >= gap:
        return float("inf")
    if sign > 0:
        ahead, behind = fixed[axis] - moving[axis + 2], moving[axis] - fixed[axis + 2]
    else:
        ahead, behind = moving[axis] - fixed[axis + 2], fixed[axis] - moving[axis + 2]
    if behind >= 0:
        return float("inf")
    return max(0, ahead - sqrt(max(0, gap * gap - lateral * lateral)))


class MotionTest:
    def __init__(self, graph, marks, frame, clearance, locked, wire_radius):
        self.graph, self.frame, self.clearance = graph, frame, clearance
        self.locked = {(None, uid) for uid, s in graph.symbols.items() if s.ref in locked}
        self.features = []
        self.labels = defaultdict(list)
        self.edges = {}
        for i, e in enumerate(graph.edges):
            if e.net:
                self.edges[(e.net, frozenset(e.points))] = i
                self.features.append((e.a, i, bounds(*e.points), wire_radius))
        for m in marks:
            if m.kind == "wire":
                continue
            owner = (None, m.owner) if m.owner in graph.symbols else None
            edge = None
            if m.kind == "label" and m.anchor is not None:
                edge = next(
                    (
                        i
                        for i, e in enumerate(graph.edges)
                        if e.net == m.net and on_segment(m.anchor, *e.points)
                    ),
                    None,
                )
                if edge is not None:
                    owner = graph.edges[edge].a
                    self.labels[edge].append(m.box)
            self.features.append((owner, edge, m.box, m.radius))

    def side(self, start, edge):
        seen, stack = {start}, [start]
        while stack:
            for neighbor, i in self.graph.adj[stack.pop()]:
                if i != edge and neighbor not in seen:
                    seen.add(neighbor)
                    stack.append(neighbor)
        return seen

    def _travel(self, group, cut, start, stop):
        axis = int(start[0] == stop[0])
        sign = 1 if stop[axis] > start[axis] else -1
        maximum = max(0, abs(stop[axis] - start[axis]) - self.clearance)
        moved, fixed = [], []
        for owner, edge, box, radius in self.features:
            if edge == cut:
                continue
            (moved if owner in group else fixed).append((box, radius))
        # Keep a label on the shrinking wire fully supported at its original position.
        for b in self.labels[cut]:
            fixed.append((b, 0))
            limit = b[axis] - start[axis] if sign > 0 else start[axis] - b[axis + 2]
            maximum = min(maximum, max(0, limit - self.clearance))
        for box, radius in moved:
            border = (
                self.frame[axis + 2] - box[axis + 2] if sign > 0 else box[axis] - self.frame[axis]
            )
            maximum = min(maximum, max(0, border - radius))
            for obstacle, other_radius in fixed:
                maximum = min(
                    maximum,
                    swept_gap(box, obstacle, axis, sign, self.clearance + radius + other_radius),
                )
                if maximum <= 0:
                    return 0
        return maximum

    def measure(self, net, start, stop):
        i = self.edges[net, frozenset((start, stop))]
        e = self.graph.edges[i]
        first = self.side(e.a, i)
        if e.b in first:
            return {"state": "alternate-path"}
        results = []
        for source, target, group in ((e.a, e.b, first), (e.b, e.a, self.side(e.b, i))):
            if group & self.locked:
                continue
            travel = self._travel(group, i, source[1], target[1])
            refs = sorted(
                self.graph.symbols[uid].ref
                for n, uid in group
                if n is None and not self.graph.symbols[uid].flag
            )
            results.append((travel, refs, source[1]))
        if not results:
            return {"state": "both-sides-anchored"}
        travel, refs, source = max(results, key=lambda r: (r[0], -len(r[1])))
        return {
            "state": "measured",
            "travel": round(travel, 4),
            "fraction": round(travel / e.weight, 5),
            "moving_from": source,
            "moving_refs": refs,
        }
