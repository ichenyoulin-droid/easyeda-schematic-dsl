"""Orthogonal sheet coordinates. One unit equals 10 mil, positive Y points up."""

from dataclasses import dataclass
from enum import Enum
from math import isfinite
from unicodedata import east_asian_width

# Landscape A4 rounded to whole 10-mil drawing units.
A4_LANDSCAPE = (round(297 / 0.254), round(210 / 0.254))


class Direction(Enum):
    RIGHT = (1, 0)
    UP = (0, 1)
    LEFT = (-1, 0)
    DOWN = (0, -1)

    @property
    def tangent(self):
        return UP if self in (LEFT, RIGHT) else RIGHT


RIGHT, UP, LEFT, DOWN = Direction
OUTWARD = None


def step(p, direction, distance):
    x, y = direction.value
    return (p[0] + x * distance, p[1] + y * distance)


def plus(a, b):
    return (a[0] + b[0], a[1] + b[1])


def minus(a, b):
    return (a[0] - b[0], a[1] - b[1])


def rotate(p, angle):
    x, y = p
    options = {0: (x, y), 90: (-y, x), 180: (-x, -y), 270: (y, -x)}
    if angle % 360 not in options:
        raise ValueError("Only quarter turns are supported")
    return options[angle % 360]


def point(x, y):
    if not all(isinstance(n, (int, float)) and isfinite(n) for n in (x, y)):
        raise ValueError(f"Invalid coordinates {x}, {y}")
    return (x, y)


def project(p, direction):
    x, y = direction.value
    return p[0] * x + p[1] * y


def on_axes(u, v, side):
    return step(step((0, 0), side, u), side.tangent, v)


@dataclass(frozen=True)
class Box:
    left: float
    bottom: float
    right: float
    top: float

    @classmethod
    def enclosing(cls, points):
        xs, ys = zip(*points)
        return cls(min(xs), min(ys), max(xs), max(ys))

    def corners(self):
        return [(x, y) for x in (self.left, self.right) for y in (self.bottom, self.top)]

    def overlaps(self, other, gap=0):
        return (
            self.left < other.right + gap
            and other.left < self.right + gap
            and self.bottom < other.top + gap
            and other.bottom < self.top + gap
        )

    def contains(self, other):
        return (
            self.left <= other.left <= other.right <= self.right
            and self.bottom <= other.bottom <= other.top <= self.top
        )


# Printable ASCII widths in thousandths of an em, in character-code order.
# EasyEDA exports the default schematic labels in Arial. These standard
# Helvetica metrics also work when Arial is substituted in a PDF viewer.
# fmt: off
_LATIN_ADVANCES = (
    278,278,355,556,556,889,667,191,333,333,389,584,278,333,278,278,
    556,556,556,556,556,556,556,556,556,556,278,278,584,584,584,556,
    1015,667,667,722,722,667,611,778,722,278,500,667,556,833,722,778,
    667,778,722,667,611,722,667,944,667,667,611,278,278,278,469,556,
    333,556,556,500,556,556,278,556,556,222,222,500,222,833,556,556,
    556,556,333,500,278,556,500,722,500,500,500,334,260,334,584,
)
# fmt: on


def label_width(value, size):
    """Reserve glyph advances plus space for fallback fonts and ink overhang."""
    advances = sum(
        _LATIN_ADVANCES[ord(c) - 32]
        if 32 <= ord(c) < 127
        else (1100 if east_asian_width(c) in "WF" else 1500)
        for c in value
    )
    return size * (1.05 * advances / 1000 + 0.1)


def text_box(value, anchor, align, size, width=None):
    # Conservative font-independent estimate used to reserve layout space.
    if width is None:
        width = size * sum(1.1 if east_asian_width(c) in "WFA" else 0.78 for c in value)
    height = size * 1.25
    x, y = anchor
    if align.startswith("RIGHT"):
        x -= width
    elif align.startswith("CENTER"):
        x -= width / 2
    if align.endswith("TOP"):
        y -= height
    elif align.endswith("MIDDLE"):
        y -= height / 2
    return Box(x, y, x + width, y + height)


def on_segment(p, a, b):
    return (a[0] == b[0] == p[0] and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])) or (
        a[1] == b[1] == p[1] and min(a[0], b[0]) <= p[0] <= max(a[0], b[0])
    )


def bad_intersection(line1, line2):
    a, b, net1 = line1
    c, d, net2 = line2
    overlaps = {p for p in (a, b, c, d) if on_segment(p, a, b) and on_segment(p, c, d)}
    if overlaps:
        return not (
            len(overlaps) == 1
            and net1 == net2
            and next(iter(overlaps)) in {a, b}.intersection({c, d})
        )
    if net1 == net2 and (a[0] == b[0]) != (c[0] == d[0]):
        cross = (a[0], c[1]) if a[0] == b[0] else (c[0], a[1])
        return on_segment(cross, a, b) and on_segment(cross, c, d)
    return False
