"""Consecutive horizontal pin rows, in schematic or PDF coordinates."""

from collections import defaultdict
from itertools import pairwise
from math import isclose


def adjacent_stub_groups(pins, eligible):
    """pins contains (key, symbol, tip, outward_x) for every horizontal pin."""
    sides = defaultdict(list)
    for key, symbol, (x, y), direction in pins:
        sides[symbol, direction].append((y, x, key))
    for side in sides.values():
        side.sort(key=lambda row: (row[0], row[1]))
        pitch = min((b[0] - a[0] for a, b in pairwise(side) if b[0] > a[0]), default=0)
        if not pitch:
            continue
        group = []
        previous = None
        for y, x, key in side:
            consecutive = (previous is not None and x == previous[1]
                           and isclose(y - previous[0], pitch, rel_tol=1e-6, abs_tol=1e-8))
            if key not in eligible or not consecutive:
                if len(group) >= 2:
                    yield group
                group = []
            if key in eligible:
                group.append(key)
            previous = (y, x)
        if len(group) >= 2:
            yield group
