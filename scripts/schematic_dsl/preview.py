"""Render a resolved DSL sheet directly to a vector PDF preview via PyMuPDF."""

from collections import Counter, defaultdict
import os
from pathlib import Path
import tempfile

import pymupdf

from .geometry import on_segment, plus, rotate
from .library import records
from .native import Writer, uid


_DEFAULT_GRAPHIC = "#A00000"
_DEFAULT_PIN = "#880000"
_DEFAULT_TEXT = "#000000"
_WIRE_COLOR = "#008800"
_JUNCTION_COLOR = "#CC0000"
_LABEL_COLOR = "#0000FF"
_DESIGNATOR_COLOR = "#000080"
_BG_COLOR = "#FFFCF8"


def _rgb(value, fallback):
    text = (value or fallback).strip()
    if text.startswith("#"):
        text = text[1:]
    if len(text) == 3:
        text = "".join(c * 2 for c in text)
    if len(text) != 6:
        return _rgb(fallback, "#000000")
    return tuple(int(text[i : i + 2], 16) / 255.0 for i in (0, 2, 4))


def _font_name(text, family):
    if any(ord(ch) > 127 for ch in text):
        return "china-s"
    return {
        "Courier": "cour",
        "Courier New": "cour",
        "Times-Roman": "tiro",
        "Times New Roman": "tiro",
    }.get(family, "helv")


def _draw_text(page, height, value, at, align="LEFT_BOTTOM", size=7, family=None, color=None, angle=0):
    if not value:
        return
    font = _font_name(value, family)
    rgb = _rgb(color, _DEFAULT_TEXT)
    width = pymupdf.get_text_length(value, fontname=font, fontsize=size)
    ascent = size * 0.80
    descent = size * 0.20
    horiz, vert = (align.split("_") if "_" in align else (align, "BOTTOM"))
    x, y = at
    rot = angle % 360
    if rot == 180:
        horiz = {"LEFT": "RIGHT", "RIGHT": "LEFT"}.get(horiz, horiz)
        vert = {"BOTTOM": "TOP", "TOP": "BOTTOM"}.get(vert, vert)
        rot = 0
    if rot in (90, 270):
        # Rotate text baseline along symbol orientation; adjust vertical offset in sheet coords.
        if vert == "TOP":
            dy = -ascent if rot == 90 else ascent
        elif vert == "MIDDLE":
            dy = -(ascent - descent) / 2 if rot == 90 else (ascent - descent) / 2
        else:
            dy = 0.0
        shift = 0.0
        if horiz == "CENTER":
            shift = -width / 2
        elif horiz == "RIGHT":
            shift = -width
        if rot == 90:
            px, py = x + dy, height - (y + shift)
        else:
            px, py = x + dy, height - (y - shift)
        page.insert_text((px, py), value, fontname=font, fontsize=size, color=rgb, rotate=rot)
        return
    if horiz == "CENTER":
        x -= width / 2
    elif horiz == "RIGHT":
        x -= width
    if vert == "TOP":
        y -= ascent
    elif vert == "MIDDLE":
        y -= (ascent - descent) / 2
    elif vert == "BOTTOM":
        y += descent
    page.insert_text((x, height - y), value, fontname=font, fontsize=size, color=rgb)


def _draw_placement(page, height, w, captions):
    proto = w.part.proto
    _, lines = proto.source.docs[proto.symbol_id]
    parsed = list(records(lines))
    attrs = {}
    for h, b in parsed:
        if h["type"] == "ATTR":
            attrs.setdefault(b.get("parentId"), {})[b.get("key")] = b

    def xform(lx, ly):
        return plus(w.at, rotate((lx, ly), w.angle))

    def pdf_pt(pt):
        return (pt[0], height - pt[1])

    for h, b in parsed:
        kind = h["type"]
        if b.get("partId") not in (proto.unit_id, None):
            continue
        if kind == "RECT":
            p1 = pdf_pt(xform(b["dotX1"], b["dotY1"]))
            p2 = pdf_pt(xform(b["dotX2"], b["dotY2"]))
            rect = pymupdf.Rect(min(p1[0], p2[0]), min(p1[1], p2[1]), max(p1[0], p2[0]), max(p1[1], p2[1]))
            fill = _rgb(b.get("fillColor"), _DEFAULT_GRAPHIC) if b.get("fillColor") else None
            stroke = _rgb(b.get("strokeColor"), _DEFAULT_GRAPHIC)
            page.draw_rect(rect, color=stroke, fill=fill, width=b.get("strokeWidth") or 1.0)
        elif kind == "POLY":
            pts = [pdf_pt(xform(p["x"], p["y"])) for p in b["points"]]
            if len(pts) >= 2:
                if b.get("closed") and pts[-1] != pts[0]:
                    pts.append(pts[0])
                fill = _rgb(b.get("fillColor"), _DEFAULT_GRAPHIC) if b.get("fillColor") else None
                stroke = _rgb(b.get("strokeColor"), _DEFAULT_GRAPHIC)
                page.draw_polyline(pts, color=stroke, fill=fill, width=b.get("strokeWidth") or 1.0, closePath=bool(b.get("closed")))
        elif kind == "CIRCLE":
            cx, cy = pdf_pt(xform(b["centerX"], b["centerY"]))
            fill = _rgb(b.get("fillColor"), _DEFAULT_GRAPHIC) if b.get("fillColor") else None
            stroke = _rgb(b.get("strokeColor"), _DEFAULT_GRAPHIC)
            page.draw_circle((cx, cy), b["radius"], color=stroke, fill=fill, width=b.get("strokeWidth") or 1.0)
        elif kind == "PIN" and b.get("display", True):
            tx, ty = b["x"], b["y"]
            length = b.get("length") or 0
            rot = (b.get("rotation") or 0) % 360
            dx, dy = {0: (length, 0), 90: (0, length), 180: (-length, 0), 270: (0, -length)}[rot]
            tip = pdf_pt(xform(tx, ty))
            root = pdf_pt(xform(tx + dx, ty + dy))
            page.draw_line(tip, root, color=_rgb(b.get("color"), _DEFAULT_PIN), width=1.0)
            pin_attr = attrs.get(h["id"], {})
            for field in ("Pin Number", "Pin Name"):
                a = pin_attr.get(field)
                if not a or not a.get("valueVisible"):
                    continue
                pos = xform(a["x"], a["y"])
                _draw_text(
                    page,
                    height,
                    str(a.get("value") or ""),
                    pos,
                    align=a.get("align") or "LEFT_BOTTOM",
                    size=a.get("fontSize") or 7,
                    family=a.get("fontFamily"),
                    color=a.get("color") or _DEFAULT_TEXT,
                    angle=w.angle,
                )
        elif kind == "TEXT":
            pos = xform(b["x"], b["y"])
            _draw_text(
                page,
                height,
                str(b.get("value") or ""),
                pos,
                align=b.get("align") or "LEFT_BOTTOM",
                size=b.get("fontSize") or 7,
                family=b.get("fontFamily"),
                color=b.get("color") or _DEFAULT_TEXT,
                angle=w.angle,
            )

    for caption in captions:
        fallback = _DESIGNATOR_COLOR if caption["key"] == "Designator" else _LABEL_COLOR
        _draw_text(
            page,
            height,
            str(caption["value"]),
            (caption["x"], caption["y"]),
            align=caption["align"],
            size=caption["fontSize"],
            family=caption.get("fontFamily"),
            color=caption.get("color") or fallback,
        )


def _junction_points(drawing):
    segments_by_net = {}
    degree = Counter()
    for wire in drawing.wires:
        for a, b, net in wire.segments():
            segments_by_net.setdefault(net.name, []).append((a, b))
            degree[(net.name, a)] += 1
            degree[(net.name, b)] += 1
    pin_tips = {}
    for w in drawing.placements.values():
        for num, net in w.part.connections.items():
            tip = w.tip(w.part.proto.pins[num])
            degree[(net.name, tip)] += 1
            pin_tips.setdefault(net.name, set()).add(tip)
    dots = {pt for (_, pt), count in degree.items() if count >= 3}
    for net, segs in segments_by_net.items():
        endpoints = {pt for a, b in segs for pt in (a, b)} | pin_tips.get(net, set())
        for pt in endpoints:
            if pt in dots:
                continue
            for a, b in segs:
                if pt not in (a, b) and on_segment(pt, a, b):
                    dots.add(pt)
                    break
    return sorted(dots)


def render_pdf(sheet, drawing, path, *, page_bytes=None):
    """Render the resolved drawing as a searchable, vector PDF preview."""
    writer = Writer(sheet)
    if page_bytes is None:
        page_bytes = writer.sheet_bytes(drawing)
    return render_pages([(writer, drawing, page_bytes)], path)


def _draw_page(doc, writer, drawing, page_bytes):
    sheet = writer.sheet
    height = sheet.height
    captions = defaultdict(list)
    in_page = False
    for header, body in records(page_bytes.decode("utf-8").splitlines()):
        if header["type"] == "DOCHEAD":
            in_page = body["docType"] == "SCH_PAGE"
        if (in_page and header["type"] == "ATTR" and body.get("valueVisible")
                and body.get("key") in {"Designator", "Name"}
                and body.get("value") is not None):
            captions[body["parentId"]].append(body)

    page = doc.new_page(width=sheet.width, height=height)
    page.draw_rect(pymupdf.Rect(0, 0, sheet.width, height), color=None, fill=_rgb(_BG_COLOR, _BG_COLOR))
    frame_rgb = _rgb(_DEFAULT_GRAPHIC, _DEFAULT_GRAPHIC)
    page.draw_rect(pymupdf.Rect(2, 2, sheet.width - 2, height - 2), color=frame_rgb, width=0.8)
    f = sheet.frame
    inner = pymupdf.Rect(f.left, height - f.top, f.right, height - f.bottom)
    page.draw_rect(inner, color=frame_rgb, width=1.0)
    for key in sorted(drawing.placements):
        component_id = uid(writer.page, ("component", key))
        _draw_placement(page, height, drawing.placements[key], captions[component_id])

    wire_rgb = _rgb(_WIRE_COLOR, _WIRE_COLOR)
    for wire in drawing.wires:
        for a, b, _ in wire.segments():
            page.draw_line((a[0], height - a[1]), (b[0], height - b[1]), color=wire_rgb, width=1.0)

    junction_rgb = _rgb(_JUNCTION_COLOR, _JUNCTION_COLOR)
    for jx, jy in _junction_points(drawing):
        page.draw_circle((jx, height - jy), 1.5, color=junction_rgb, fill=junction_rgb, width=0.5)

    for t in drawing.labels.values():
        _draw_text(page, height, t.value, t.at, align=t.align, size=t.size, family=t.font, color=_LABEL_COLOR)



def render_pages(pages, path):
    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    try:
        for writer, drawing, page_bytes in pages:
            _draw_page(doc, writer, drawing, page_bytes)

        with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".pdf", delete=False) as tmp:
            pending = Path(tmp.name)
        try:
            doc.save(str(pending))
            os.replace(pending, target)
        finally:
            pending.unlink(missing_ok=True)
    finally:
        doc.close()
    return target
