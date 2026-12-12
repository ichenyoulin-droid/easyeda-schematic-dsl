"""Review the resolved design in sheet coordinates, before project publication."""
import json

from .geometry import step
from .readability import analyze, load_profile, report_layout
from .sheet_graph import Symbol


def review_source(sheet, drawing, evidence):
    review_pages([(sheet, drawing)], evidence)


def review_pages(pairs, evidence):
    results = [_review(sheet, drawing) for sheet, drawing in pairs]
    if evidence is not None:
        report = {"stage": "source", "status": "PASS", "sheets": results}
        evidence["source-geometry.json"] = (json.dumps(report, ensure_ascii=False, indent=2)
                                            + "\n").encode("utf-8")


def _review(sheet, drawing):
    symbols = {}
    for ref, placement in drawing.placements.items():
        pins = []
        for pad in placement.part.proto.pins.values():
            tip = placement.tip(pad)
            inner = step(tip, placement.direction(pad), -pad.length)
            pins.append((tip, inner, pad.number, pad.name))
        b = placement.body
        symbols[ref] = Symbol(ref, (b.left, b.bottom, b.right, b.top), pins, placement.power)
    wires = [(f"{wire.key}/{i}", net.name, a, b) for wire in drawing.wires
             for i, (a, b, net) in enumerate(wire.segments())]
    frame = sheet.frame
    metrics = analyze(symbols, wires, list(drawing.spacing_marks()),
                      (frame.left, frame.bottom, frame.right, frame.top),
                      sheet.clearance, load_profile(sheet.readability_profile))
    return {"sheet": sheet.name, "readability": report_layout(sheet.name, metrics)}
