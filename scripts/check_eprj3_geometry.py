"""Audit EasyEDA folder sheets and their searchable, vector, default-colour PDF."""
import argparse
from collections import Counter, defaultdict
from itertools import combinations
import hashlib
import json
import math
from pathlib import Path
import sys

import pymupdf as pdf
from schematic_dsl.clearance import (
    Mark, STUB_ROW_CLEARANCE, bounds as line_bounds, distance, neighboring_stub_labels,
    violations, wire_runs,
)
from schematic_dsl.readability import analyze, load_profile, report_layout
from schematic_dsl.sheet_graph import Symbol
from schematic_dsl.symbols import TAG, check_symbol
from schematic_dsl.diagnostics import GeometryFailure


def native_sheet(path, pin_geometry=None, clearance=2, *, symbol_issues=None):
    docs = []
    for number, line in enumerate(path.read_text("utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        head, separator, tail = line.partition("||")
        if not separator:
            raise ValueError(f"{path.name}:{number}: invalid record")
        header = json.loads(head)
        payload = tail.removesuffix("|")
        body = json.loads(payload) if payload else {}
        if header["type"] == "DOCHEAD":
            docs.append((body, []))
        docs[-1][1].append((header["type"], header.get("id"), body))
    symbols = {}
    pin_defs = {}
    internal_text = {}
    pages = []
    for head, records in docs:
        if head["docType"] == "SYMBOL":
            for kind, _, meta in records:
                if kind == "META" and TAG in (meta.get("tags") or []):
                    try:
                        check_symbol(records, meta["title"], clearance)
                    except GeometryFailure as error:
                        if symbol_issues is None:
                            raise
                        symbol_issues[head["uuid"]] = error.report["problems"]
            fields=defaultdict(dict)
            for k,rid,b in records:
                if k=="ATTR":
                    fields[b.get("parentId")][b.get("key")]=b.get("value")
            pin_defs[head["uuid"]] = [(b,fields[rid]) for k,rid,b in records if k=="PIN"]
            symbols[head["uuid"]] = {rid: b["BBOX"] for k, rid, b in records
                                     if k == "PART" and "BBOX" in b}
            internal_text[head["uuid"]] = {
                str(b.get("value")) for k, _, b in records
                if k == "TEXT" or (k == "ATTR" and b.get("key") in ("Pin Number", "Pin Name"))
            }
        if head["docType"] == "SCH_PAGE":
            pages.append((head, records))
    if len(pages) != 1:
        raise ValueError("expected one SCH_PAGE in " + path.name)
    head, records = pages[0]
    attrs = defaultdict(dict)
    for k, _, b in records:
        if k == "ATTR":
            attrs[b.get("parentId")][b["key"]] = b.get("value")
    parts, wires, frames, limits = [], [], [], set()
    for k, rid, b in records:
        if k == "LINE":
            wires.append((rid, attrs[b.get("lineGroup")].get("NET"),
                          (b["startX"], b["startY"]), (b["endX"], b["endY"])))
        elif k == "COMPONENT":
            a = attrs[rid]
            if "Width" in a and "Height" in a and "Blade Width" in a:
                frames.append((b, a))
                continue
            choices = symbols.get(a.get("Symbol"), {})
            bounds = choices.get(b.get("partId"))
            if bounds is None and len(choices) == 1:
                bounds = next(iter(choices.values()))
            if not bounds:
                limits.add(f"missing symbol bounds for {rid}")
                continue
            corners = []
            angle = math.radians(b.get("rotation") or 0)
            if pin_geometry is not None:
                def transform(x,y):
                    if b.get("isMirror"): x=-x
                    return (round(b["x"]+x*math.cos(angle)-y*math.sin(angle),6),
                            round(b["y"]+x*math.sin(angle)+y*math.cos(angle),6))
                pins=[]
                for pad,fields in pin_defs.get(a.get("Symbol"),[]):
                    if pad.get("partId") not in (None,b.get("partId")) and len(choices)!=1:
                        continue
                    x,y=pad["x"],pad["y"]
                    direction=math.radians(pad.get("rotation") or 0)
                    length=pad.get("length") or 0
                    pins.append((transform(x,y),transform(x+length*math.cos(direction),y+length*math.sin(direction)),
                                 fields.get("Pin Number"),fields.get("Pin Name")))
                pin_geometry[rid]=(a.get("Designator") or a.get("Global Net Name") or rid,pins)
            for x in (bounds[0], bounds[2]):
                for y in (bounds[1], bounds[3]):
                    if b.get("isMirror"):
                        x_local = -x
                    else:
                        x_local = x
                    corners.append((b["x"] + x_local*math.cos(angle) - y*math.sin(angle),
                                    b["y"] + x_local*math.sin(angle) + y*math.cos(angle)))
            allowed = internal_text.get(a.get("Symbol"), set()) | {
                str(value) for value in (a.get("Designator"), a.get("Name")) if value
            }
            parts.append((rid, a.get("Designator"), enclosing(corners), allowed))
        elif k not in {"DOCHEAD", "META", "ATTR", "TEXT", "RECT", "WIRE", "CANVAS"}:
            limits.add(f"unsupported sheet primitive {k}")
    if len(frames) != 1 or not wires:
        raise ValueError("expected one parametrized drawing frame and wire geometry")
    b, a = frames[0]
    if b.get("rotation") or b.get("isMirror"):
        raise ValueError("unsupported frame transform")
    border = float(a["Blade Width"]) if str(a.get("Border")) == "1" else 0
    frame = (b["x"]+border, b["y"]+border,
             b["x"]+float(a["Width"])-border, b["y"]+float(a["Height"])-border)
    return head["uuid"], parts, wires, frame, limits, records


def enclosing(points):
    xs, ys = zip(*points)
    return pdf.Rect(min(xs), min(ys), max(xs), max(ys))


def register(wires, paths, frame=None):
    # Confirm exported geometry and page order by matching every wire segment.
    native = [((a[0], -a[1]), (b[0], -b[1])) for _, _, a, b in wires]
    drawn = []
    for path in paths:
        color = path["color"]
        if color and tuple(round(c*255) for c in color) == (0, 136, 0):
            for item in path["items"]:
                if item[0] != "l":
                    raise ValueError("unsupported PDF wire geometry")
                drawn.append((item[1], item[2]))
    if len(native) != len(drawn):
        raise ValueError("source/PDF wire counts or export palette differ")
    if not native:
        raise ValueError("no wire segments available to register page")
    src = enclosing([p for line in native for p in line])
    dst = enclosing([p for line in drawn for p in line])
    if max(src.width, src.height) <= 0:
        raise ValueError("all source wire segments have zero length")
    # The vector print uses uniform scaling. One straight run still determines
    # the scale and both offsets. Check its missing axis against the drawn frame.
    one_axis = src.width == 0 or src.height == 0
    scale = dst.width/src.width if src.width else dst.height/src.height
    sx = dst.width/src.width if src.width else scale
    sy = dst.height/src.height if src.height else scale
    if min(sx, sy) <= 0:
        raise ValueError("collapsed wire geometry in PDF")
    if abs(sx-sy) > .001*max(sx,sy):
        raise ValueError("source/PDF axis scales differ")

    def project(x, y):
        return pdf.Point(dst.x0+(x-src.x0)*sx, dst.y0+(-y-src.y0)*sy)

    def key(a, b):
        return tuple(sorted((round(p[0], 2), round(p[1], 2)) for p in (a, b)))
    if Counter(key(project(*a), project(*b)) for _, _, a, b in wires) != Counter(
            key(a, b) for a, b in drawn):
        raise ValueError("wire endpoints differ between project and PDF")
    if one_axis:
        if frame is None:
            raise ValueError("collinear wire registration needs the source drawing frame")
        expected = enclosing([project(*frame[:2]), project(*frame[2:])])
        rectangles = (item[1] for path in paths if path["color"] and
                      tuple(round(c*255) for c in path["color"]) == (160,0,0)
                      for item in path["items"] if item[0] == "re")
        if not any(all(abs(u-v) <= .1 for u,v in zip(rect,expected)) for rect in rectangles):
            raise ValueError("collinear wires align, but the PDF drawing frame does not match the source")
    return project


def printable_box(box):
    return [round(n, 2) for n in box]


def audit(path, page, groups, min_fraction, clearance=2, readability_profile=None, *, source=None,
          symbol_issues=None):
    if symbol_issues is None:
        symbol_issues = {}
    if source is None:
        pin_geometry = {}
        sheet = native_sheet(path, pin_geometry, clearance, symbol_issues=symbol_issues)
    else:
        sheet, pin_geometry = source
    uuid, parts, wires, frame, limits, records = sheet
    paths = page.get_drawings()
    project = register(wires, paths, frame)
    def project_box(box):
        return enclosing([project(box[0], box[1]), project(box[2], box[3])])

    inner = project_box(frame)
    scale=project(1,0).x-project(0,0).x
    findings = []
    def issue(rule, objects, box):
        findings.append(dict(rule=rule, objects=objects, pdf_pt=printable_box(box)))

    def check_border(label, box):
        if any((box.x0 < inner.x0-.1, box.y0 < inner.y0-.1,
                box.x1 > inner.x1+.1, box.y1 > inner.y1+.1)):
            issue("outside-frame", [label], box)

    # Frame strokes occupy the band outside the printable interior. Identify
    # them by colour AND geometry; regular signal/part strokes crossing the
    # border are still findings. Ignore only the white PDF background fill.
    outer_edges = [p["rect"] for p in paths if any(
        item[0] == "re" and item[1].contains(inner + (.2,.2,-.2,-.2))
        for item in p["items"]) and p["color"] and tuple(round(c*255) for c in p["color"]) == (160,0,0)]
    outer = max(outer_edges, key=lambda r: r.get_area(), default=inner)
    for draw in paths:
        box = draw["rect"]
        if (draw["seqno"] == 0 and draw["fill"] and draw["color"] is None
                and len(draw["items"]) == 1 and draw["items"][0][0] == "re"
                and all(abs(a-b) < 1 for a,b in zip(box,page.rect))):
            continue
        frame_color = draw["color"] and tuple(round(c*255) for c in draw["color"]) == (160,0,0)
        if frame_color and (box in outer_edges or (
                (outer+(-.1,-.1,.1,.1)).contains(box) and
                not (inner+(.2,.2,-.2,-.2)).intersects(box+(-.05,-.05,.05,.05)))):
            continue
        check_border("PDF path " + str(draw["seqno"]), box)

    bodies = []
    refs = {}
    own_text = {}
    symbol_ids = {b.get("parentId"): b.get("value") for k, _, b in records
                  if k == "ATTR" and b.get("key") == "Symbol"}
    for rid, ref, bounds, allowed in parts:
        box = project_box(bounds)
        for problem in symbol_issues.get(symbol_ids[rid], ()):
            issue("symbol-geometry", [ref or rid, problem], box)
        check_border(ref or rid, box)
        bodies.append((ref or rid, box))
        own_text[ref or rid] = allowed
        if ref:
            refs[ref] = box
    for (a, first), (b, second) in combinations(bodies, 2):
        overlap = first & second
        if overlap.get_area() > .01:
            issue("body-box-overlap", [a, b], overlap)

    for k, rid, b in records:
        if k == "RECT":
            check_border(rid, project_box((b["dotX1"], b["dotY1"], b["dotX2"], b["dotY2"])))
        elif k == "TEXT":
            p = project(b["x"], b["y"])
            check_border(rid, pdf.Rect(p, p))
        elif k == "ATTR" and (b.get("keyVisible") or b.get("valueVisible")):
            if b.get("x") is not None and b.get("y") is not None and b.get("value"):
                p = project(b["x"], b["y"])
                check_border(rid, pdf.Rect(p, p))
    segments = []
    for rid, net, a, b in wires:
        start, end = project(*a), project(*b)
        box = enclosing([start, end])
        check_border(rid, box)
        segments.append((rid, net, start, end, box))
        for ref, body in bodies:
            if cuts(body, start, end):
                issue("wire-body", [rid, net, ref], box)

    # PDF texttrace is per drawing operation. Use individual non-space glyphs;
    # unrelated words in one span may be far apart. Trim a small fraction of
    # each glyph's font box to ignore touching bearings and line leading.
    texts = []
    for span in page.get_texttrace():
        if span["type"] == 3 or span.get("opacity", 1) <= 0:
            continue
        title = "".join(chr(ch[0]) for ch in span["chars"]).strip()
        glyphs = [pdf.Rect(ch[3]) for ch in span["chars"] if not chr(ch[0]).isspace()]
        if not glyphs:
            continue
        box = enclosing([(r.x0,r.y0) for r in glyphs]+[(r.x1,r.y1) for r in glyphs])
        color = span["color"]
        # The client's regional letters and numbers occupy the dedicated frame band.
        if (isinstance(color, (tuple,list)) and tuple(round(c*255) for c in color) == (160,0,0)
                and len(title) <= 2 and title.isalnum() and not inner.contains(box)):
            continue
        check_border(title, box)
        ink = [r + (r.width*.08, r.height*.08, -r.width*.08, -r.height*.08) for r in glyphs]
        texts.append((title, box, ink))
    if not texts or page.get_images() or page.rotation:
        limits.add("unsupported raster, textless or rotated export")
    for (a, ab, ag), (b, bb, bg) in combinations(texts, 2):
        area = ab & bb
        if area.get_area() and any(r.intersects(s) for r in ag for s in bg):
            issue("text-text", [a,b], area)
    for title, box, glyphs in texts:
        for rid, net, start, end, linebox in segments:
            if not (box & (linebox+(-.1,-.1,.1,.1))).get_area():
                continue
            if any(cuts(r, start, end) for r in glyphs):
                issue("text-wire", [title, net, rid], box)
        for ref, body in bodies:
            overlap = box & body
            if not overlap.get_area() or not any(body.intersects(r) for r in glyphs):
                continue
            # Pin names/numbers and other text purposely inside a symbol are legal.
            # Crossing the outline or importing an external label requires review.
            # Native ownership distinguishes a foreign designator inside a body.
            if not body.contains(box) or title not in own_text[ref]:
                issue("text-body", [title,ref], overlap)

    # Hidden designators still identify physical parts and their groups.
    visible_refs = {b["value"] for k, _, b in records
                    if k == "ATTR" and b.get("key") == "Designator" and b.get("valueVisible", True)}
    for ref in refs.keys() & visible_refs:
        if not any(t == ref for t, _, _ in texts):
            limits.add(f"visible designator {ref} absent from PDF")
    marks=[]
    library_text=[]
    for rid,ref,body,allowed in parts:
        name,pins=pin_geometry[rid]
        tips=[]
        for tip,inner_pin,num,pin_name in pins:
            a,b=tuple(project(*tip)),tuple(project(*inner_pin))
            tips.append(a)
            rect=line_bounds(a,b)
            marks.append(Mark(f"{name}.{num}","pin",rect,rid,(a,),radius=.5*scale))
            library_text.append((rid,rect,{str(num),str(pin_name)},(a,)))
        rect=tuple(project_box(body))
        library_text.append((rid,rect,allowed,()))
        marks.append(Mark(name,"body",rect,rid,tuple(tips),radius=.5*scale))
    group_ids={rid:b.get("lineGroup") for k,rid,b in records if k=="LINE"}
    def segkey(a,b):
        return tuple(sorted(tuple(round(v,2) for v in p) for p in (a,b)))
    widths={segkey(item[1],item[2]):path["width"] or 0 for path in paths if path["color"] and
            tuple(round(c*255) for c in path["color"])==(0,136,0)
            for item in path["items"] if item[0]=="l"}
    marks.extend(wire_runs((f"{net or 'wire'} {rid}",net or group_ids[rid] or rid,tuple(a),tuple(b),
                            widths[segkey(a,b)]/2) for rid,net,a,b,_ in segments))
    captions=defaultdict(list)
    for k,rid,b in records:
        if k=="ATTR" and b.get("valueVisible") and b.get("x") is not None and b.get("y") is not None:
            captions[str(b.get("value"))].append((b,tuple(project(b["x"],b["y"]))))
    for title,box,ink in texts:
        owners=[(distance(tuple(box),(*p,*p)),b,p) for b,p in captions[title]]
        nearest=min(owners,key=lambda item:item[0],default=None)
        owner=anchor=net=None
        kind="text"
        pins=()
        if nearest is not None and nearest[0]<=max(2,0.75*(nearest[1].get("fontSize") or 7))*scale:
            _,attr,anchor=nearest
            owner=attr.get("parentId")
            if attr["key"] in ("NET","_NETLABEL_"):
                kind,net="label",title
        else:
            candidates=[(distance(tuple(box),rect),rid,points) for rid,rect,values,points in library_text
                        if title in values]
            best=min(candidates,key=lambda t:(t[0],not t[2]),default=None)
            if best and best[0]<=5*scale:
                _,owner,pins=best
                kind="pintext" if pins else "text"
        # Keep a PDF text run together so clearance is measured between labels.
        glyph_box=enclosing([p for g in ink for p in (g.tl,g.br)])
        marks.append(Mark(title,kind,tuple(glyph_box),owner,pins,net,anchor=anchor))
    for a,b,measured in violations(marks,clearance*scale,unit=scale):
        area=enclosing([(m.box[i],m.box[i+1]) for m in (a,b) for i in (0,2)])
        issue("minimum-clearance",[a.name,b.name],area)
        findings[-1].update(actual=round(measured/scale,3),required=clearance)
        if neighboring_stub_labels(a,b):
            findings[-1].update(required=STUB_ROW_CLEARANCE,comparison=">")
    symbols = {rid: Symbol(pin_geometry[rid][0], tuple(body), pin_geometry[rid][1], not ref)
               for rid, ref, body, _ in parts}
    zero = project(0, 0)
    sy = zero.y - project(0, 1).y
    def sheet_point(x, y):
        return (round((x-zero.x)/scale, 4), round((zero.y-y)/sy, 4))
    native_marks = []
    for mark in marks:
        left, top, right, bottom = mark.box
        rect = (*sheet_point(left, bottom), *sheet_point(right, top))
        anchor = sheet_point(*mark.anchor) if mark.anchor is not None else None
        native_marks.append(Mark(mark.name, mark.kind, rect, owner=mark.owner, net=mark.net,
                                 radius=mark.radius/scale, anchor=anchor))
    readability = analyze(symbols, wires, native_marks, frame, clearance,
                          readability_profile if readability_profile is not None else load_profile())
    for warning in readability["warnings"]:
        warning["pdf_pt"] = printable_box(enclosing([project(*p) for p in warning["points"]]))
    metrics = []
    for group in groups:
        names = group.split(",")
        if not all(name in refs for name in names):
            raise ValueError(f"group {group} is missing a component on {path.name}")
        boxes = [refs[name] for name in names]
        extent = enclosing([(b.x0,b.y0) for b in boxes]+[(b.x1,b.y1) for b in boxes])
        fraction = union_area(boxes) / extent.get_area()
        if min_fraction is not None and fraction < min_fraction:
            issue("group-body-fraction", names, extent)
        metrics.append(dict(refs=names, width_pt=round(extent.width,2),
                            height_pt=round(extent.height,2),
                            body_area_fraction=round(fraction,4)))
    return dict(sheet=path.name, uuid=uuid, wires=len(wires), components=len(parts),
                bounds_pdf_pt=printable_box(inner), groups=metrics, findings=findings,
                readability=report_layout(path.name, readability), coverage_gaps=sorted(limits))


def cuts(rect, start, end):
    """Clip the segment to the interior of the glyph rectangle."""
    lo, hi = 0., 1.
    for origin, delta, low, high in ((start.x,end.x-start.x,rect.x0,rect.x1),
                                     (start.y,end.y-start.y,rect.y0,rect.y1)):
        if abs(delta) < 1e-9:
            if not low < origin < high:
                return False
            continue
        a, b = sorted(((low-origin)/delta,(high-origin)/delta))
        lo, hi = max(lo,a), min(hi,b)
    return hi-lo > 1e-6


def union_area(boxes):
    xs = sorted({x for b in boxes for x in (b.x0,b.x1)})
    total = 0.
    for left,right in zip(xs,xs[1:]):
        intervals = sorted((b.y0,b.y1) for b in boxes if b.x0 < right and left < b.x1)
        top = -math.inf
        for y0,y1 in intervals:
            total += (right-left)*max(0., y1-max(top,y0))
            top = max(top,y1)
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("sheets", type=Path, nargs="*", help="source sheets in PDF page order")
    parser.add_argument("--project", type=Path, help=".eprj3 index for the complete project")
    parser.add_argument("--group", action="append", default=[], metavar="PAGE:REF,REF")
    parser.add_argument("--min-body-fraction", type=float,
                        help="optional project limit for the specified local groups")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--readability-profile", type=Path, help="JSON overrides for layout review")
    parser.add_argument("--clearance",type=float,default=2,help="minimum separation in native sheet units")
    args = parser.parse_args()
    try:
        readability_profile = load_profile(args.readability_profile)
    except (ValueError, OSError) as error:
        parser.error(str(error))
    if not math.isfinite(args.clearance) or args.clearance<=0:
        parser.error("clearance must be finite and positive")
    expected_ids = set()
    if args.project:
        profile = json.loads(args.project.read_text("utf-8-sig"))["profile"]
        expected_ids = set(profile["sheets"])
        if not args.sheets:
            def order(item):
                sch = profile["schematics"][item["schematic_uuid"]]
                return (sch.get("zIndex", 0), sch["name"], item["zIndex"])
            for item in sorted(profile["sheets"].values(), key=order):
                name = profile["schematics"][item["schematic_uuid"]]["name"]
                args.sheets.append(args.project.parent / "sch" / name / (item["title"]+".esch2"))
    if not args.sheets:
        parser.error("supply the project index or source sheets")
    if args.min_body_fraction is not None and (not args.group or not 0 <= args.min_body_fraction <= 1):
        parser.error("--min-body-fraction requires a group and a fraction from 0 to 1")
    groups = defaultdict(list)
    for spec in args.group:
        idx, names = spec.split(":",1)
        if not 1 <= int(idx) <= len(args.sheets):
            parser.error(f"group page outside project: {idx}")
        groups[int(idx)].append(names)
    report = {"sheets": [], "errors": [], "sha256": {}}
    for file in [args.pdf, *args.sheets, *([args.project] if args.project else [])]:
        report["sha256"][str(file)] = hashlib.sha256(file.read_bytes()).hexdigest()
    source_ids = []
    with pdf.open(args.pdf) as doc:
        if len(doc) != len(args.sheets):
            report["errors"].append("sheet and PDF page counts differ")
        for number, file in enumerate(args.sheets,1):
            try:
                pin_geometry = {}
                symbol_issues = {}
                sheet = native_sheet(file, pin_geometry, args.clearance, symbol_issues=symbol_issues)
                source_ids.append(sheet[0])
                if number <= len(doc):
                    report["sheets"].append(audit(file,doc[number-1],groups[number],args.min_body_fraction,
                                                  args.clearance,readability_profile,source=(sheet,pin_geometry),
                                                  symbol_issues=symbol_issues))
            except (IndexError, KeyError, TypeError, ValueError) as error:
                report["errors"].append(f"{file.name}: {error}")
    if args.project and len(source_ids) == len(args.sheets) and Counter(expected_ids) != Counter(source_ids):
        report["errors"].append(f"source sheet UUIDs differ from the project index: "
                                f"index={sorted(expected_ids)}, sheets={sorted(source_ids)}")
    incomplete = report["errors"] or any(s["coverage_gaps"] for s in report["sheets"])
    failed = any(s["findings"] for s in report["sheets"])
    report["status"] = "INCOMPLETE" if incomplete else "FAIL" if failed else "PASS"
    output = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(output+"\n", encoding="utf-8")
    else:
        print(output)
    return 2 if incomplete else 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
