"""A lossless, ReportLab-like drawing surface for electrically usable symbols."""

from math import hypot, isfinite

from .geometry import DOWN, LEFT, RIGHT, UP, point
from .symbols import _Symbol, color_value


GRAPHIC_COLOR = "#A00000"
PIN_COLOR = "#880000"
TEXT_COLOR = "#000000"


def _color(value):
    if isinstance(value, str):
        if value.lower().startswith("0x"):
            value = "#" + value[2:]
        return color_value(value)
    if isinstance(value, (tuple, list)) and len(value) == 3:
        channels = value
    else:
        channels = [getattr(value, key, None) for key in ("red", "green", "blue")]
    alpha = getattr(value, "alpha", 1)
    if alpha != 1:
        raise ValueError("EasyEDA symbols cannot preserve transparent colours")
    if hasattr(value, "hexval"):
        return _color(value.hexval())
    if any(channel is None for channel in channels):
        raise ValueError("Expected a ReportLab colour or #RGB/#RRGGBB string")
    if any(not isfinite(channel) or not 0 <= channel <= 1 for channel in channels):
        raise ValueError("RGB colour channels must be between 0 and 1")
    return color_value("#" + "".join(f"{round(channel * 255):02X}" for channel in channels))


def _positive(value, message):
    if not isfinite(value) or value <= 0:
        raise ValueError(message)
    return value


def _align(value):
    value = value.upper()
    if value in ("LEFT", "CENTER", "RIGHT"):
        return value + "_BOTTOM"
    allowed = {
        horizontal + "_" + vertical
        for horizontal in ("LEFT", "CENTER", "RIGHT")
        for vertical in ("BOTTOM", "MIDDLE", "TOP")
    }
    if value not in allowed:
        raise ValueError(f"Unsupported text alignment {value!r}")
    return value


class SymbolPath:
    """Line-only counterpart of ReportLab's PDFPathObject."""

    def __init__(self):
        self.subpaths = []
        self._current = None
        self._closed = False

    def _finish(self):
        if self._current is not None:
            self.subpaths.append((self._current, self._closed))
        self._current = None
        self._closed = False

    def moveTo(self, x, y):
        self._finish()
        self._current = [point(x, y)]

    def lineTo(self, x, y):
        if self._current is None:
            raise ValueError("Call moveTo() before lineTo()")
        target = point(x, y)
        if target == self._current[-1]:
            raise ValueError("A path needs distinct consecutive points")
        self._current.append(target)

    def close(self):
        if self._current is None or len(self._current) < 2:
            raise ValueError("Close a path after at least two points")
        self._closed = True

    def curveTo(self, *unused):
        raise ValueError(
            "Bézier paths have no lossless EasyEDA mapping; use lines and circles"
        )

    def _take(self):
        self._finish()
        if not self.subpaths:
            raise ValueError("Cannot draw an empty path")
        return list(self.subpaths)


class SymbolCanvas:
    """ReportLab-like symbol API that records native EasyEDA geometry directly."""

    def __init__(self, name, *, body, outline=True, explicit_labels=True):
        self._symbol = _Symbol(
            name, body=body, outline=outline, explicit_labels=explicit_labels
        )
        self._stroke_color = GRAPHIC_COLOR
        self._fill_color = GRAPHIC_COLOR
        self._line_width = 1
        self._font_name = "Helvetica"
        self._font_size = 7
        self._states = []

    def saveState(self):
        self._states.append(
            (
                self._stroke_color,
                self._fill_color,
                self._line_width,
                self._font_name,
                self._font_size,
            )
        )

    def restoreState(self):
        if not self._states:
            raise ValueError("restoreState() without saveState()")
        (
            self._stroke_color,
            self._fill_color,
            self._line_width,
            self._font_name,
            self._font_size,
        ) = self._states.pop()

    def setLineWidth(self, width):
        self._line_width = _positive(width, "Line width must be positive and finite")

    def setStrokeColor(self, color):
        self._stroke_color = _color(color)

    def setFillColor(self, color):
        self._fill_color = _color(color)

    def setStrokeColorRGB(self, red, green, blue, alpha=1):
        if alpha != 1:
            raise ValueError("EasyEDA symbols cannot preserve transparent colours")
        self.setStrokeColor((red, green, blue))

    def setFillColorRGB(self, red, green, blue, alpha=1):
        if alpha != 1:
            raise ValueError("EasyEDA symbols cannot preserve transparent colours")
        self.setFillColor((red, green, blue))

    def setFont(self, name, size):
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Expected a nonempty font name")
        self._font_name = name
        self._font_size = _positive(size, "Font size must be positive and finite")

    def setDash(self, array=(), phase=0):
        if array or phase:
            raise ValueError("Dashed strokes have no lossless EasyEDA mapping")

    def line(self, x1, y1, x2, y2, *, border=False):
        self._symbol.line(
            point(x1, y1),
            point(x2, y2),
            border=border,
            stroke_width=self._line_width,
            stroke_color=self._stroke_color,
        )

    def lines(self, line_list):
        for x1, y1, x2, y2 in line_list:
            self.line(x1, y1, x2, y2)

    def rect(self, x, y, width, height, stroke=1, fill=0, *, border=False):
        _positive(width, "Rectangle width must be positive and finite")
        _positive(height, "Rectangle height must be positive and finite")
        if not stroke:
            raise ValueError("Fill-only rectangles have no lossless EasyEDA mapping")
        self._symbol.line(
            (x, y),
            (x + width, y),
            (x + width, y + height),
            (x, y + height),
            closed=True,
            filled=bool(fill),
            border=border,
            stroke_width=self._line_width,
            stroke_color=self._stroke_color,
            fill_color=self._fill_color if fill else None,
        )

    def circle(self, x, y, radius, stroke=1, fill=0, *, border=False):
        if not stroke:
            raise ValueError("Fill-only circles have no lossless EasyEDA mapping")
        self._symbol.circle(
            point(x, y),
            _positive(radius, "Circle radius must be positive and finite"),
            border=border,
            filled=bool(fill),
            stroke_width=self._line_width,
            stroke_color=self._stroke_color,
            fill_color=self._fill_color if fill else None,
        )

    def beginPath(self):
        return SymbolPath()

    def drawPath(self, path, stroke=1, fill=0, *, border=False):
        if not isinstance(path, SymbolPath):
            raise ValueError("drawPath() expects a path from beginPath()")
        if not stroke:
            raise ValueError("Fill-only paths have no lossless EasyEDA mapping")
        subpaths = path._take()
        if fill and (len(subpaths) != 1 or not subpaths[0][1]):
            raise ValueError("A filled path must contain one closed contour")
        for points, closed in subpaths:
            if len(points) < 2:
                raise ValueError("A path needs at least two points")
            self._symbol.line(
                *points,
                closed=closed,
                filled=bool(fill),
                border=border,
                stroke_width=self._line_width,
                stroke_color=self._stroke_color,
                fill_color=self._fill_color if fill else None,
            )

    def _text(self, value, x, y, align):
        self._symbol.text(
            value,
            at=point(x, y),
            size=self._font_size,
            align=align,
            font=self._font_name,
            color=self._fill_color,
        )

    def drawString(self, x, y, value):
        self._text(value, x, y, "LEFT_BOTTOM")

    def drawCentredString(self, x, y, value):
        self._text(value, x, y, "CENTER_BOTTOM")

    def drawRightString(self, x, y, value):
        self._text(value, x, y, "RIGHT_BOTTOM")

    def pin(self, number, name, *, root, tip, color=PIN_COLOR):
        root, tip = point(*root), point(*tip)
        dx, dy = tip[0] - root[0], tip[1] - root[1]
        if not (bool(dx) ^ bool(dy)):
            raise ValueError("A pin must be a nonzero horizontal or vertical line")
        side = (RIGHT if dx > 0 else LEFT) if dx else (UP if dy > 0 else DOWN)
        self._symbol.pin(
            number,
            name,
            at=root,
            side=side,
            length=hypot(dx, dy),
            show_name=False,
            show_number=False,
            color=_color(color),
        )

    def _pin_label(
        self, number, field, x, y, *, fontName=None, fontSize=None,
        align="LEFT", color=TEXT_COLOR,
    ):
        self._symbol.pin_label(
            number,
            field,
            at=point(x, y),
            size=self._font_size if fontSize is None else fontSize,
            align=_align(align),
            font=self._font_name if fontName is None else fontName,
            color=_color(color),
        )

    def pinNumber(self, number, x, y, **style):
        self._pin_label(number, "Pin Number", x, y, **style)

    def pinName(self, number, x, y, **style):
        self._pin_label(number, "Pin Name", x, y, **style)

    def caption(
        self, field, x, y, *, fontName=None, fontSize=None,
        align="LEFT", color=TEXT_COLOR,
    ):
        self._symbol.caption(
            field,
            at=point(x, y),
            size=self._font_size if fontSize is None else fontSize,
            align=_align(align),
            font=self._font_name if fontName is None else fontName,
            color=_color(color),
        )

    def _as_symbol(self):
        if self._states:
            raise ValueError("Unbalanced saveState()/restoreState() calls")
        return self._symbol

    def drawOn(self, canvas, *, at=(0, 0), scale=1, captions=None):
        _draw_reportlab(
            canvas, self._as_symbol(), at=at, scale=scale, captions=captions
        )

    def translate(self, *unused):
        raise ValueError("Canvas transforms have no lossless EasyEDA mapping")

    rotate = translate
    scale = translate


def _reportlab_text(canvas, body, pdfmetrics, HexColor):
    value = body["value"]
    size = body.get("fontSize") or 7
    font = body.get("fontFamily") or "Helvetica"
    align = body.get("align") or "LEFT_BOTTOM"
    x, y = body["x"], body["y"]
    canvas.setFont(font, size)
    canvas.setFillColor(HexColor(body.get("color") or TEXT_COLOR))
    ascent = pdfmetrics.getAscent(font) * size / 1000
    descent = pdfmetrics.getDescent(font) * size / 1000
    if align.endswith("_TOP"):
        y -= ascent
    elif align.endswith("_MIDDLE"):
        y -= (ascent + descent) / 2
    if align.startswith("RIGHT_"):
        canvas.drawRightString(x, y, value)
    elif align.startswith("CENTER_"):
        canvas.drawCentredString(x, y, value)
    else:
        canvas.drawString(x, y, value)


def _draw_reportlab(canvas, symbol, *, at=(0, 0), scale=1, captions=None):
    """Render the same recorded symbol through a real ReportLab canvas."""
    try:
        from reportlab.lib.colors import HexColor
        from reportlab.pdfbase import pdfmetrics
    except ImportError as error:
        raise RuntimeError("Install ReportLab to render symbol previews") from error
    if isinstance(symbol, SymbolCanvas):
        symbol = symbol._as_symbol()
    if not isinstance(symbol, _Symbol):
        raise ValueError("Expected a SymbolCanvas")
    _positive(scale, "ReportLab scale must be positive and finite")
    x, y = point(*at)
    canvas.saveState()
    try:
        canvas.translate(x, y)
        canvas.scale(scale, scale)
        if symbol.outline:
            left, bottom, right, top = symbol.box
            canvas.setStrokeColor(HexColor(GRAPHIC_COLOR))
            canvas.setLineWidth(1)
            canvas.rect(left, bottom, right - left, top - bottom, stroke=1, fill=0)
        for kind, body in symbol.items:
            if kind == "POLY":
                points = [(p["x"], p["y"]) for p in body["points"]]
                path = canvas.beginPath()
                path.moveTo(*points[0])
                for target in points[1:]:
                    path.lineTo(*target)
                if body.get("closed"):
                    path.close()
                canvas.setStrokeColor(HexColor(body.get("strokeColor") or GRAPHIC_COLOR))
                canvas.setLineWidth(body.get("strokeWidth") or 1)
                fill = body.get("fillColor")
                if fill:
                    canvas.setFillColor(HexColor(fill))
                canvas.drawPath(path, stroke=1, fill=bool(fill))
            elif kind == "CIRCLE":
                canvas.setStrokeColor(HexColor(body.get("strokeColor") or GRAPHIC_COLOR))
                canvas.setLineWidth(body.get("strokeWidth") or 1)
                fill = body.get("fillColor")
                if fill:
                    canvas.setFillColor(HexColor(fill))
                canvas.circle(
                    body["centerX"],
                    body["centerY"],
                    body["radius"],
                    stroke=1,
                    fill=bool(fill),
                )
            elif kind == "TEXT":
                _reportlab_text(canvas, body, pdfmetrics, HexColor)
            elif kind == "PIN":
                tip = body["x"], body["y"]
                length = body["length"]
                root = {
                    0: (tip[0] + length, tip[1]),
                    90: (tip[0], tip[1] + length),
                    180: (tip[0] - length, tip[1]),
                    270: (tip[0], tip[1] - length),
                }[body["rotation"]]
                canvas.setStrokeColor(HexColor(body.get("color") or PIN_COLOR))
                canvas.setLineWidth(1)
                canvas.line(*tip, *root)
            elif kind == "ATTR" and body.get("valueVisible"):
                _reportlab_text(canvas, body, pdfmetrics, HexColor)
        values = captions or {}
        for field, layout in (symbol.caption_layout or {}).items():
            if field in values:
                _reportlab_text(
                    canvas,
                    dict(layout, value=str(values[field])),
                    pdfmetrics,
                    HexColor,
                )
    finally:
        canvas.restoreState()
