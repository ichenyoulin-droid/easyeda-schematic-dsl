"""Minimum-length independent cycles in the local symbol and wire drawing."""

from collections import defaultdict
from heapq import heappop, heappush
from itertools import count, pairwise

from .sheet_graph import straight_vertices


def cycle_masks(graph):
    # Strip trees before building shortest-path trees. Most sheet wiring is a tree.
    degree = {v: len(entries) for v, entries in graph.adj.items()}
    leaves = [v for v, n in degree.items() if n < 2]
    while leaves:
        v = leaves.pop()
        for u, _ in graph.adj[v]:
            if degree[u] > 1:
                degree[u] -= 1
                if degree[u] == 1:
                    leaves.append(u)
    core = {v for v, n in degree.items() if n >= 2}
    available = [(i, e) for i, e in enumerate(graph.edges) if e.a in core and e.b in core]
    weights = {i: e.weight for i, e in available}
    candidates = set()
    for root in sorted(core, key=repr):
        # Each tree plus one non-tree edge yields one simple cycle (Horton set).
        distance, paths = {root: 0}, {root: 0}
        serial = count()
        pending = [(0, next(serial), root)]
        while pending:
            cost, _, v = heappop(pending)
            if cost != distance[v]:
                continue
            for u, i in graph.adj[v]:
                if u not in core:
                    continue
                extended = cost + weights[i]
                if extended < distance.get(u, float("inf")):
                    distance[u], paths[u] = extended, paths[v] ^ (1 << i)
                    heappush(pending, (extended, next(serial), u))
        for i, e in available:
            if e.a in paths:
                mask = paths[e.a] ^ paths[e.b] ^ (1 << i)
                if mask:
                    candidates.add(mask)

    def indices(mask):
        while mask:
            bit = mask & -mask
            yield bit.bit_length() - 1
            mask ^= bit

    basis = {}
    for mask in sorted(candidates, key=lambda m: (sum(weights[i] for i in indices(m)), m)):
        reduced = mask
        while reduced:
            pivot = reduced.bit_length() - 1
            if pivot not in basis:
                basis[pivot] = reduced
                yield list(indices(mask))
                break
            reduced ^= basis[pivot]


def polygon_for(graph, indices):
    neighbors = defaultdict(list)
    for i in indices:
        e = graph.edges[i]
        neighbors[e.a].append(i)
        neighbors[e.b].append(i)
    if any(len(links) != 2 for links in neighbors.values()):
        return []
    previous = None
    start = graph.edges[indices[0]].a
    v = start
    points = []
    for _ in indices:
        i = next(edge for edge in neighbors[v] if edge != previous)
        e = graph.edges[i]
        pts = e.points if v == e.a else list(reversed(e.points))
        points.extend(pts[:-1])
        v, previous = (e.b if v == e.a else e.a), i
    return straight_vertices(points + [points[0]]) if v == start and points else []


def simple_polygon(points):
    if len(points) < 4 or len(set(points[:-1])) != len(points) - 1:
        return False

    def side(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    lines = list(pairwise(points))
    for i, (a, b) in enumerate(lines):
        for j, (c, d) in enumerate(lines[i + 2 :], i + 2):
            if i == 0 and j == len(lines) - 1:
                continue
            if (
                all(
                    max(min(a[k], b[k]), min(c[k], d[k])) <= min(max(a[k], b[k]), max(c[k], d[k]))
                    for k in (0, 1)
                )
                and side(a, b, c) * side(a, b, d) <= 0
                and side(c, d, a) * side(c, d, b) <= 0
            ):
                return False
    return True


def areas(points, boxes):
    """Integrate vertical slices of polygon ∩ union(boxes), including partial boxes."""
    total = abs(sum(x * v - u * y for (x, y), (u, v) in pairwise(points))) / 2
    xmin, xmax = min(p[0] for p in points), max(p[0] for p in points)
    ymin, ymax = min(p[1] for p in points), max(p[1] for p in points)
    boxes = [b for b in boxes if b[0] < xmax and xmin < b[2] and b[1] < ymax and ymin < b[3]]
    cuts = {p[0] for p in points}
    for x, _, u, _ in boxes:
        cuts.update((max(x, xmin), min(u, xmax)))
    lines = [(a, b) for a, b in pairwise(points) if a[0] != b[0]]
    for (x, y), (u, v) in lines:
        for h in {b[k] for b in boxes for k in (1, 3)}:
            if min(y, v) < h < max(y, v):
                cuts.add(x + (h - y) * (u - x) / (v - y))
    occupied = 0
    for left, right in pairwise(sorted(cuts)):
        x = (left + right) / 2
        ys = sorted(
            y + (x - a) * (v - y) / (b - a) for (a, y), (b, v) in lines if min(a, b) < x < max(a, b)
        )
        intervals = sorted((b[1], b[3]) for b in boxes if b[0] < x < b[2])
        for low, high in zip(ys[::2], ys[1::2]):
            top = low
            for a, b in intervals:
                occupied += (right - left) * max(0, min(high, b) - max(top, a))
                top = max(top, b)
    return total, occupied


def visual_loops(graph, pitch):
    loops = []
    skipped = 0
    for indices in cycle_masks(graph):
        polygon = polygon_for(graph, indices)
        if not simple_polygon(polygon):
            skipped += 1
            continue
        total, occupied = areas(polygon, [s.box for s in graph.symbols.values() if not s.flag])
        if total <= 0:
            skipped += 1
            continue
        nodes = {v for i in indices for v in (graph.edges[i].a, graph.edges[i].b)}
        refs = sorted(graph.symbols[uid].ref for net, uid in nodes if net is None)
        loops.append(
            dict(
                objects=refs,
                points=polygon,
                area=round(total, 3),
                area_p2=round(total / pitch**2, 4),
                occupied=round(occupied, 3),
                void_fraction=round(1 - occupied / total, 5),
            )
        )
    return loops, skipped
