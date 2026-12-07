"""Local, visible sheet connectivity. Coordinates and symbols stay read-only."""

from collections import defaultdict
from dataclasses import dataclass
from math import hypot
from statistics import median

from .geometry import on_segment


@dataclass
class Symbol:
    ref: str
    box: tuple
    pins: list  # (hotspot, inner end, number, name)
    flag: bool = False

    @property
    def center(self):
        x, y, u, v = self.box
        return (x + u) / 2, (y + v) / 2

    def pitch(self):
        sides = defaultdict(set)
        for at, inner, *_ in self.pins:
            if at == inner:
                continue
            axis = int(at[0] == inner[0])
            sides[axis, at[axis], inner[axis] > at[axis]].add(at[1 - axis])
        gaps = []
        for positions in sides.values():
            points = sorted(positions)
            if len(points) >= 3:
                gaps.extend(b - a for a, b in zip(points, points[1:]))
        return median(gaps) if gaps else None


def reference_pitch(symbols, fallback):
    pitches = [s.pitch() for s in symbols.values() if not s.flag]
    dense = [p for p in pitches if p]
    if dense:
        return median(dense), "median multi-pin side pitch"
    sizes = [
        max(b[2] - b[0], b[3] - b[1]) / 2
        for s in symbols.values()
        if not s.flag and len(s.pins) == 2
        for b in [s.box]
    ]
    return (
        (median(sizes), "half the median two-pin body length") if sizes else (fallback, "fallback")
    )


def length(a, b):
    return hypot(a[0] - b[0], a[1] - b[1])


def straight_vertices(points):
    result = []
    for p in points:
        if result and p == result[-1]:
            continue
        if len(result) >= 2 and on_segment(result[-1], result[-2], p):
            result.pop()
        result.append(p)
    return result


def physical_nets(wires, flags):
    """Resolve unnamed wire runs only through visible endpoint contacts."""
    lines = [w for w in wires if w[2] != w[3]]
    if all(w[1] for w in lines):
        return lines
    roots = list(range(len(lines)))
    names = [w[1] for w in lines]

    def root(i):
        while roots[i] != i:
            roots[i] = roots[roots[i]]
            i = roots[i]
        return i

    for i, (_, _, a, b) in enumerate(lines):
        for j, (_, _, c, d) in enumerate(lines[:i]):
            u, v = root(i), root(j)
            if u == v or (names[u] and names[v] and names[u] != names[v]):
                continue
            if any(on_segment(p, a, b) for p in (c, d)) or any(on_segment(p, c, d) for p in (a, b)):
                roots[u] = v
                names[v] = names[v] or names[u]
    for i, (_, _, a, b) in enumerate(lines):
        group = root(i)
        if not names[group]:
            names[group] = next((name for p, name in flags.items() if on_segment(p, a, b)), None)
    return [
        (rid, names[root(i)] or f"wire/{lines[root(i)][0]}", a, b)
        for i, (rid, _, a, b) in enumerate(lines)
    ]


@dataclass
class Route:
    net: str
    start: tuple
    end: tuple
    points: list


@dataclass
class Edge:
    a: tuple
    b: tuple
    points: list
    net: str = ""

    @property
    def weight(self):
        return sum(length(a, b) for a, b in zip(self.points, self.points[1:]))


class SheetGraph:
    def __init__(self, symbols, wires):
        self.symbols = symbols
        self.at = defaultdict(list)
        for uid, symbol in symbols.items():
            for tip, inner, number, _ in symbol.pins:
                self.at[tip].append((uid, number, inner))
        groups = defaultdict(list)
        flags = {tip: s.ref for s in symbols.values() if s.flag for tip, *_ in s.pins}
        for _, net, a, b in physical_nets(wires, flags):
            groups[net].append((a, b))
        self.routes = []
        self.pins = defaultdict(list)
        self.degree = {}
        for net, segments in sorted(groups.items()):
            self._trace(net, segments)
        self.edges = []
        for path in self.routes:
            for a, b in zip(path.points, path.points[1:]):
                self.edges.append(Edge((path.net, a), (path.net, b), [a, b], path.net))
        for node, pins in self.pins.items():
            for uid, _, inner in pins:
                symbol = symbols[uid]
                self.edges.append(
                    Edge(node, (None, uid), straight_vertices([node[1], inner, symbol.center]))
                )
        self.adj = defaultdict(list)
        for i, e in enumerate(self.edges):
            self.adj[e.a].append((e.b, i))
            self.adj[e.b].append((e.a, i))

    def _trace(self, net, segments):
        candidates = self.at.keys() | {p for seg in segments for p in seg}
        adj = defaultdict(set)
        for a, b in segments:
            middle = sorted(p for p in candidates if on_segment(p, a, b))
            for u, v in zip(middle, middle[1:]):
                adj[u].add(v)
                adj[v].add(u)
        stops = set()
        for p, neighbors in adj.items():
            node = net, p
            self.degree[node] = len(neighbors)
            if self.at.get(p):
                self.pins[node] = self.at[p]
            if len(neighbors) != 2 or p in self.at:
                stops.add(p)
        visited = set()
        for start in sorted(stops) + sorted(adj.keys() - stops):
            for nxt in sorted(adj[start]):
                if frozenset((start, nxt)) in visited:
                    continue
                points = [start]
                previous, here = start, nxt
                while True:
                    visited.add(frozenset((previous, here)))
                    points.append(here)
                    if here in stops or here == start:
                        break
                    previous, here = here, next(iter(adj[here] - {previous}))
                self.routes.append(Route(net, (net, start), (net, here), straight_vertices(points)))

    def describe(self, node):
        names = []
        for uid, number, _ in self.pins.get(node, ()):
            symbol = self.symbols[uid]
            names.append(symbol.ref if symbol.flag else f"{symbol.ref}.{number}")
        if names:
            return "/".join(sorted(names))
        x, y = node[1]
        role = "junction" if self.degree.get(node, 0) >= 3 else "wire"
        return f"{role}({x:g},{y:g})"
