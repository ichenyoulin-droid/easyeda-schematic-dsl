"""Measure visible, local schematic layout in sheet units without modifying it."""

from collections import defaultdict
from itertools import pairwise
import json
import sys
from math import ceil, isfinite
from pathlib import Path

from .clearance import distance
from .geometry import on_segment
from .sheet_graph import SheetGraph, reference_pitch, length
from .sheet_slack import MotionTest
from .visual_cycles import visual_loops


def report_layout(sheet_name, metrics):
    """Print each diagnostic once and keep its count in the serialized report."""
    for note in metrics["coverage_notes"]:
        print(f"Layout review: {note}", file=sys.stderr)
    for item in metrics["warnings"]:
        rule, info = item["rule"], item["details"]
        if rule == "loop-void":
            measurement = f"area {info['area_p2']:g} P², empty {info['void_fraction']:.0%}"
        elif rule == "pin-asymmetry":
            measurement = " / ".join(f"{s['pin']} {s['length']:g}" for s in info["sides"])
        elif rule == "compressible-run":
            measurement = f"travel {info['travel']:g}, {info['fraction']:.0%}"
        elif rule == "empty-corridor":
            measurement = f"run {info['length_p']:g} P, empty {info['empty_fraction']:.0%}"
        else:
            measurement = f"H {info['horizontal']:g}, V {info['vertical']:g}, cost {info['cost_p']:g} P"
        print(f"Layout warning [{rule}] {sheet_name} {' / '.join(item['objects'])} {item['net'] or ''}: {measurement} at {item['points']}",
              file=sys.stderr)
    if metrics["warnings"]:
        print("Layout review: 若出现成组长线或大块留白，必须重新试排并复测布局，禁止直接交付。", file=sys.stderr)
    report = {key: value for key, value in metrics.items() if key != "warnings"}
    report["warning_count"] = len(metrics["warnings"])
    return report


def load_profile(path=None):
    defaults = Path(__file__).resolve().parents[2] / "assets" / "readability.json"
    config = json.loads(defaults.read_text("utf-8-sig"))
    if path is not None:
        custom = json.loads(Path(path).read_text("utf-8-sig"))
        if not isinstance(custom, dict) or set(custom) - config.keys():
            raise ValueError("Unknown readability settings or invalid profile object")
        config.update(custom)
    for key, value in config.items():
        if key == "locked_refs":
            if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
                raise ValueError("locked_refs needs a list of component designators")
            continue
        if key == "pitch" and value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
            raise ValueError(f"Expected finite number for {key}")
        if value < 0 or (key not in ("bend_cost_p", "cross_cost_p", "body_factor") and value == 0):
            raise ValueError(f"Invalid readability value {key}")
        if key in ("corridor_fraction", "slack_fraction", "loop_void") and value > 1:
            raise ValueError(f"{key} must be at most 1")
    return config


def crossing_count(path, others):
    crossings = set()
    for a, b in pairwise(path.points):
        for other in others:
            if other is path:
                continue
            for c, d in pairwise(other.points):
                if (a[0] == b[0]) == (c[0] == d[0]):
                    continue
                p = (a[0], c[1]) if a[0] == b[0] else (c[0], a[1])
                if p not in (a, b, c, d) and on_segment(p, a, b) and on_segment(p, c, d):
                    crossings.add(p)
    return len(crossings)


def endpoint_scores(graph, path, effective, pitch, config):
    scores = []
    for node, first in ((path.start, path.points[1]), (path.end, path.points[-2])):
        axis = int(node[1][0] == first[0])
        for uid, number, _ in graph.pins.get(node, ()):
            symbol = graph.symbols[uid]
            if symbol.flag:
                continue
            span = symbol.box[axis + 2] - symbol.box[axis]
            local_pitch = symbol.pitch()
            scale = local_pitch or span
            budget = pitch * (
                config["lead_base_p"]
                + config["body_factor"] * (scale / pitch) ** config["body_exponent"]
            )
            scores.append(
                dict(
                    pin=f"{symbol.ref}.{number}",
                    scale=round(scale, 3),
                    scale_source="pin pitch" if local_pitch else "body projection",
                    body_span=round(span, 3),
                    budget=round(budget, 3),
                    score=round(effective / budget, 4),
                )
            )
    return scores


def corridor(a, b, pitch, obstacles, radius):
    count = max(1, ceil(length(a, b) / (pitch / 2)))
    readings = []
    for i in range(count):
        t = (i + 0.5) / count
        x, y = (a[k] + (b[k] - a[k]) * t for k in (0, 1))
        readings.append(min((distance((x, y, x, y), r) for r in obstacles), default=float("inf")))
    return dict(
        mean_clearance_p=round(sum(readings) / (count * pitch), 3) if obstacles else None,
        empty_fraction=round(sum(d >= radius * pitch for d in readings) / count, 4),
    )


def analyze(symbols, wires, marks, frame, clearance, config):
    diagonal = [rid for rid, _, a, b in wires if a[0] != b[0] and a[1] != b[1]]
    if diagonal:
        return dict(
            settings=config,
            warnings=[],
            coverage_notes=[
                f"Orthogonal layout metrics skipped for sheet containing diagonal wires: {', '.join(diagonal)}"
            ],
        )
    graph = SheetGraph(symbols, wires)
    pitch, origin = reference_pitch(symbols, 2 * clearance)
    if config["pitch"] is not None:
        pitch, origin = config["pitch"], "profile"
    labels = [m for m in marks if m.kind == "label"]
    obstacles = defaultdict(list)
    for m in marks:
        if m.owner in symbols:
            obstacles[m.owner].append(m.box)
    radius = max((m.radius for m in marks if m.kind == "wire"), default=0)
    motion = MotionTest(graph, marks, frame, clearance, config["locked_refs"], radius)
    warnings, paths = [], []
    pin_lengths = defaultdict(lambda: defaultdict(list))
    for path in graph.routes:
        legs = list(pairwise(path.points))
        if not legs:
            continue
        objects = [graph.describe(path.start), graph.describe(path.end)]
        ends = [path.start, path.end]
        hosts = {uid for node in ends for uid, _, _ in graph.pins.get(node, ())}
        related = []
        for m in labels:
            if m.net == path.net and any(on_segment(m.anchor, a, b) for a, b in legs):
                related.append(m)
        is_stub = bool(
            related and any(graph.degree[n] == 1 and not graph.pins.get(n) for n in ends)
        )
        dx = sum(abs(a[0] - b[0]) for a, b in legs)
        dy = sum(abs(a[1] - b[1]) for a, b in legs)
        allowance = max((m.box[2] - m.box[0] for m in related), default=0) if is_stub else 0
        effective = max(0, dx - allowance) + config["vertical_weight"] * dy
        crosses = crossing_count(path, graph.routes)
        bends = len(legs) - 1
        cost = effective / pitch + bends * config["bend_cost_p"] + crosses * config["cross_cost_p"]
        longest = max(max(0, length(a, b) - (allowance if a[1] == b[1] else 0)) for a, b in legs)
        scores = endpoint_scores(graph, path, effective, pitch, config)
        info = dict(
            net=path.net,
            objects=objects,
            points=path.points,
            horizontal=dx,
            vertical=dy,
            length=dx + dy,
            effective=round(effective, 3),
            label_allowance=round(allowance, 3),
            bends=bends,
            crossings=crosses,
            cost_p=round(cost, 3),
            endpoints=scores,
            runs=[],
        )
        paths.append(info)

        def warn(rule, points, details):
            warnings.append(
                dict(rule=rule, net=path.net, objects=objects, points=points, details=details)
            )

        if (
            cost > config["trace_cost_p"]
            or longest > pitch * config["long_run_p"]
            or any(s["score"] > 1 for s in scores)
        ):
            warn(
                "trace-length",
                path.points,
                dict(
                    horizontal=dx,
                    vertical=dy,
                    cost_p=round(cost, 3),
                    longest_p=round(longest / pitch, 3),
                    endpoints=scores,
                ),
            )
        others = [box for uid, boxes in obstacles.items() if uid not in hosts for box in boxes]
        for a, b in legs:
            size = length(a, b)
            excess = size - (allowance if a[1] == b[1] else 0)
            if excess < config["corridor_min_p"] * pitch:
                continue
            empty = corridor(a, b, pitch, others, config["corridor_radius_p"])
            slack = motion.measure(path.net, a, b)
            run = dict(points=[a, b], length_p=round(size / pitch, 3), corridor=empty, slack=slack)
            info["runs"].append(run)
            if empty["empty_fraction"] >= config["corridor_fraction"]:
                warn("empty-corridor", [a, b], dict(length_p=run["length_p"], **empty))
            if (
                slack["state"] == "measured"
                and slack["travel"] >= config["slack_min_p"] * pitch
                and slack["fraction"] >= config["slack_fraction"]
            ):
                warn("compressible-run", [a, b], slack)
        for n in ends:
            for uid, number, _ in graph.pins.get(n, ()):
                if len(symbols[uid].pins) == 2:
                    if graph.degree[n] >= 2 or len(graph.pins[n]) > 1:
                        # The pin itself is a junction; no wire travel is required.
                        pin_lengths[uid][number] = [
                            dict(info, length=0, effective=0, points=[n[1]])
                        ]
                    else:
                        pin_lengths[uid][number].append(info)
    leads = []
    for uid, by_pin in pin_lengths.items():
        symbol = symbols[uid]
        if len(by_pin) != 2 or any(len(traces) != 1 for traces in by_pin.values()):
            continue
        sides = []
        for number, (trace,) in sorted(by_pin.items()):
            side = next(
                (s for s in trace["endpoints"] if s["pin"] == f"{symbol.ref}.{number}"), None
            )
            if side is not None:
                sides.append(
                    dict(
                        pin=side["pin"],
                        net=trace["net"],
                        length=trace["length"],
                        effective=trace["effective"],
                        points=trace["points"],
                        budget=side["budget"],
                        score=side["score"] if trace["length"] else 0,
                    )
                )
        if len(sides) != 2:
            continue
        short, long = sorted(sides, key=lambda s: s["effective"])
        ratio = long["effective"] / short["effective"] if short["effective"] else None
        row = dict(
            ref=symbol.ref,
            sides=sides,
            ratio=round(ratio, 3) if ratio is not None else None,
            short_at_node=short["length"] == 0,
        )
        leads.append(row)
        if long["score"] > 1 and (ratio is None or ratio > config["asymmetry"]):
            warnings.append(
                dict(
                    rule="pin-asymmetry",
                    net=long["net"],
                    objects=[symbol.ref],
                    points=long["points"],
                    details=row,
                )
            )
    loops, skipped = visual_loops(graph, pitch)
    for loop in loops:
        if loop["area_p2"] > config["loop_area_p2"] and loop["void_fraction"] > config["loop_void"]:
            warnings.append(
                dict(
                    rule="loop-void",
                    net=None,
                    objects=loop["objects"],
                    points=loop["points"],
                    details={k: loop[k] for k in ("area_p2", "void_fraction")},
                )
            )
    return dict(
        pitch=pitch,
        pitch_source=origin,
        settings=config,
        paths=paths,
        loops=loops,
        coverage_notes=[],
        non_simple_cycles_skipped=skipped,
        two_pin_leads=leads,
        warnings=warnings,
    )
