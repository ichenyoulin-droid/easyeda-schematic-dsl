"""Draw single-unit schematic devices in local, Y-up coordinates."""

from itertools import combinations, pairwise
from math import isfinite, hypot

from .clearance import distance
from .diagnostics import GeometryFailure
from .geometry import Box, DOWN, LEFT, RIGHT, UP, point, step, text_box
from .native import STAMP, compact, record, uid


TAG = "schematic-dsl-symbol"
ANGLES = {LEFT: 0, DOWN: 90, RIGHT: 180, UP: 270}


def stroke_style(width=None, color=None):
    style = {}
    if width is not None:
        if not isfinite(width) or width <= 0:
            raise ValueError("Stroke width must be positive and finite")
        style["strokeWidth"] = width
    if color is not None:
        style["strokeColor"] = color_value(color)
    return style


def color_value(value):
    if not isinstance(value, str):
        raise ValueError("Expected a #RGB or #RRGGBB colour")
    value = value.strip()
    if len(value) not in (4, 7) or not value.startswith("#"):
        raise ValueError("Expected a #RGB or #RRGGBB colour")
    try:
        int(value[1:], 16)
    except ValueError as error:
        raise ValueError("Expected a #RGB or #RRGGBB colour") from error
    if len(value) == 4:
        value = "#" + "".join(c * 2 for c in value[1:])
    return value.upper()


def text_layout(at, size, align, font, color):
    x, y = point(*at)
    if not isfinite(size) or size <= 0:
        raise ValueError("Expected a positive font size")
    if align not in (
        "LEFT_BOTTOM", "CENTER_BOTTOM", "RIGHT_BOTTOM",
        "LEFT_MIDDLE", "CENTER_MIDDLE", "RIGHT_MIDDLE",
        "LEFT_TOP", "CENTER_TOP", "RIGHT_TOP",
    ):
        raise ValueError(f"Unsupported symbol text alignment {align!r}")
    layout = dict(x=x, y=y, fontSize=size, rotation=0, align=align)
    if font is not None:
        layout["fontFamily"] = font
    if color is not None:
        layout["color"] = color_value(color)
    return layout


class _Symbol:
    """Native pins, editable vector strokes and labels in symbol-local coordinates."""

    def __init__(self, name, *, body, outline=True, explicit_labels=False):
        if not isinstance(name, str) or not name.strip():
            raise ValueError("A symbol needs a name")
        left, bottom, right, top = body
        point(left, bottom)
        point(right, top)
        if left >= right or bottom >= top:
            raise ValueError("Expected body=(left, bottom, right, top)")
        self.name = name
        self.box = (left, bottom, right, top)
        self.outline = outline
        self.borders = set()
        self.items = []
        self.pin_attributes = {}
        self.caption_layout = {} if explicit_labels else None

    def line(
        self, *points, closed=False, filled=False, border=False,
        stroke_width=None, stroke_color=None, fill_color=None,
    ):
        style = stroke_style(stroke_width, stroke_color)
        points = [point(*p) for p in points]
        if len(points) < 2 or any(a == b for a, b in pairwise(points)):
            raise ValueError("A stroke needs distinct consecutive points")
        # The editor exports the segments in points even when closed is set.
        if (closed or filled) and points[-1] != points[0]:
            points.append(points[0])
        if border:
            self.borders.add(len(self.items) + 1)
        fill = color_value(fill_color) if fill_color is not None else ("#A00000" if filled else None)
        self.items.append(("POLY", dict(points=[dict(x=x, y=y) for x, y in points],
                                        closed=closed or bool(fill), fillColor=fill, **style)))

    def circle(
        self, center, radius, *, border=True, filled=False,
        stroke_width=None, stroke_color=None, fill_color=None,
    ):
        style = stroke_style(stroke_width, stroke_color)
        x, y = point(*center)
        if not isfinite(radius) or radius <= 0:
            raise ValueError("Circle radius must be positive")
        if border:
            self.borders.add(len(self.items) + 1)
        fill = color_value(fill_color) if fill_color is not None else ("#A00000" if filled else None)
        self.items.append(("CIRCLE", dict(centerX=x, centerY=y, radius=radius,
                                         fillColor=fill, **style)))

    def text(self, value, *, at, size=7, align="LEFT_BOTTOM", font=None, color=None):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Expected nonempty symbol text")
        self.items.append(("TEXT", dict(value=value, **text_layout(at, size, align, font, color))))

    def pin(
        self, number, name, *, at, side, length=20, show_name=None, show_number=None,
        color=None,
    ):
        number = str(number).strip()
        if not number or number in self.pin_attributes or not isinstance(name, str) or not name.strip():
            raise ValueError(f"Invalid or duplicate pin {number!r}")
        root = point(*at)
        if side not in ANGLES or not isfinite(length) or length <= 0:
            raise ValueError("Expected a pin side and positive length")
        x, y = step(root, side, length)
        self.items.append(("PIN", dict(x=x, y=y, length=length, rotation=ANGLES[side],
                                      pinShape="NONE", display=True,
                                      color=color_value(color) if color is not None else None)))
        pin_id = f"e{len(self.items)}"
        inside = step(root, side, -7)
        outside = step(root, side, length / 2)
        x, y = inside
        if side in (RIGHT, LEFT):
            name_align = "RIGHT_BOTTOM" if side == RIGHT else "LEFT_BOTTOM"
            name_at = (x, y - 4)
            number_at = (outside[0], outside[1] + 2)
            number_align = "CENTER_BOTTOM"
        else:
            name_align = "CENTER_TOP" if side == UP else "CENTER_BOTTOM"
            name_at = inside
            number_at = (outside[0] + 2, outside[1] - 4)
            number_align = "LEFT_BOTTOM"
        attrs = {}
        for key, value, pos, align, visible in (
            ("Pin Name", name, name_at, name_align, show_name),
            ("Pin Number", number, number_at, number_align, show_number),
            ("Pin Type", "Undefined", root, "LEFT_BOTTOM", False),
        ):
            if visible is None:
                visible = self.caption_layout is None
            attrs[key] = dict(parentId=pin_id, key=key, value=value, x=pos[0], y=pos[1],
                              fontSize=7, rotation=0, align=align, keyVisible=False, valueVisible=visible)
            self.items.append(("ATTR", attrs[key]))
        self.pin_attributes[number] = attrs

    def pin_label(self, number, field, *, at, size=7, align="LEFT_BOTTOM", font=None, color=None):
        number = str(number)
        if number not in self.pin_attributes or field not in ("Pin Name", "Pin Number"):
            raise ValueError(f"Unknown label {field!r} on pin {number!r}")
        self.pin_attributes[number][field].update(text_layout(at, size, align, font, color),
                                                  valueVisible=True)

    def caption(self, field, *, at, size=7, align="LEFT_BOTTOM", font=None, color=None,
                baseline_offset=0):
        if self.caption_layout is None or field not in ("Designator", "Name"):
            raise ValueError("Explicit symbol captions support Designator and Name")
        layout = text_layout(at, size, align, font, color)
        if not isfinite(baseline_offset):
            raise ValueError("Expected a finite caption baseline offset")
        if baseline_offset:
            layout["baselineOffset"] = baseline_offset
        self.caption_layout[field] = layout

    def prototype(self, library, clearance):
        identity = [TAG, self.name, self.box, self.items, self.outline, sorted(self.borders)]
        meta = dict(title=self.name, tags=[TAG], docType=2)
        if self.caption_layout is not None:
            captions = dict(sorted(self.caption_layout.items()))
            meta["schematicDslCaptions"] = captions
            identity.append(captions)
        sid = uid(*identity)
        did, unit = uid("device", sid), uid("unit", sid)
        x, y, u, v = self.box
        definition = [
            ("META", "META", meta),
            ("CANVAS", "CANVAS", dict(originX=0, originY=0, yAxisDirection="up")),
            ("PART", unit, dict(BBOX=list(self.box), title="")),
        ]
        if self.outline:
            definition.append(("RECT", "outline", dict(partId=unit, dotX1=x, dotY1=y, dotX2=u,
                              dotY2=v, rotation=0, radiusX=0, radiusY=0)))
        for i, (kind, body) in enumerate(self.items, 1):
            rid = f"border-{i}" if i in self.borders else f"e{i}"
            definition.append((kind, rid, dict(partId=unit, groupId="", locked=False,
                               zIndex=i+1, yAxisDirection="up", **body)))
        check_symbol(definition, self.name, clearance)
        attributes = dict(Symbol=sid, Name=self.name, Designator="U")
        for kind, key, rows in (
            ("SYMBOL", sid, definition),
            ("DEVICE", did, [("META", "META", dict(title=self.name, attributes=attributes))]),
        ):
            head = dict(docType=kind, uuid=key, version=str(STAMP), updateTime=STAMP,
                        editVersion="2.3.0", user={})
            lines = [record("DOCHEAD", 1, head)]
            lines.extend(record(k, i, b, rid) for i, (k, rid, b) in enumerate(rows, 2))
            library.docs[key] = head, lines
        attrs = {k: dict(key=k, value=v, keyVisible=False, valueVisible=False, yAxisDirection="up")
                 for k, v in dict(attributes, Device=did).items()}
        comp = dict(partId=unit, yAxisDirection="up",
                    attrs=dict(DeviceName=compact(dict(name=self.name, uuid=did, source=""))))
        return library._prototype(comp, attrs)


def point_segment(p, a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    norm = dx*dx + dy*dy
    t = min(1, max(0, ((p[0]-a[0])*dx + (p[1]-a[1])*dy)/norm)) if norm else 0
    return hypot(p[0]-a[0]-t*dx, p[1]-a[1]-t*dy)


def segment_box(a, b, box):
    corners = Box(*box).corners()
    lo, hi = 0., 1.
    for axis in (0, 1):
        delta = b[axis] - a[axis]
        if delta:
            t1, t2 = sorted(((box[axis]-a[axis])/delta, (box[axis+2]-a[axis])/delta))
            lo, hi = max(lo,t1), min(hi,t2)
        elif not box[axis] <= a[axis] <= box[axis+2]:
            break
    else:
        if lo <= hi:
            return 0.
    return min(distance((*a,*a),box), distance((*b,*b),box),
               *(point_segment(p,a,b) for p in corners))


def check_symbol(records, name, gap=None):
    """Check visible border-to-text and text-to-text distances in native units."""
    from pymupdf import get_text_length

    borders, circles, labels, problems = [], [], [], []
    for kind, rid, b in records:
        radius = (b.get("strokeWidth") or 1)/2
        if kind == "RECT" and rid == "outline":
            x,y,u,v = (b[k] for k in ("dotX1","dotY1","dotX2","dotY2"))
            pts = [(x,y),(u,y),(u,v),(x,v),(x,y)]
            borders.extend((a,z,radius) for a,z in pairwise(pts))
        elif kind == "POLY" and rid.startswith("border-"):
            pts = [(p["x"],p["y"]) for p in b["points"]]
            if b["closed"]:
                pts.append(pts[0])
            borders.extend((a,z,radius) for a,z in pairwise(pts))
        elif kind == "CIRCLE" and rid.startswith("border-"):
            circles.append(((b["centerX"],b["centerY"]),b["radius"],radius))
        elif kind == "TEXT" or (kind == "ATTR" and b.get("valueVisible")):
            value, size = b["value"], b["fontSize"]
            metric_font = {"Courier New": "cour", "Times New Roman": "tiro"}.get(b.get("fontFamily"), "helv")
            width = get_text_length(value,fontname=metric_font,fontsize=size)
            box = text_box(value,(b["x"],b["y"]),b["align"],size,width)
            labels.append((value,(box.left,box.bottom,box.right,box.top),
                           get_text_length("0",fontname=metric_font,fontsize=size)))
    for value, box, _ in labels:
        gaps = [segment_box(a,b,box)-r for a,b,r in borders]
        for center, radius, stroke in circles:
            near = distance((*center,*center),box)
            far = max(hypot(x-center[0],y-center[1]) for x,y in Box(*box).corners())
            gaps.append(max(0,near-radius,radius-far)-stroke)
        if gaps and min(gaps) <= .5 + 1e-9:
            problems.append(f"{value}: border gap {min(gaps):g} must exceed 0.5")
    for (a,ba,wa),(b,bb,wb) in combinations(labels,2):
        actual, required = distance(ba,bb), 2*max(wa,wb)
        if actual <= required + 1e-9:
            problems.append(f"{a} / {b}: text gap {actual:g} must exceed {required:g}")
    if problems:
        raise GeometryFailure("symbol", [f"{name}: {p}" for p in problems])
