# Python API and geometry checks

[Quick start](../README.md) · [中文接口](spatial-dsl.md) · [中文几何检查](geometry.md)

## Multiple pages

A `Sheet` represents one page. Keep simple designs on a single sheet. For distinct functional blocks or dense wiring, split before placement and use `Project(name, sheets, *, cross_nets=())`. Call `preview_pdf(path, review_dir=...)` on the project, review the combined vector PDF, then call `write(directory, review_dir=..., native=True)`.

Input order defines P1, P2, … in one Circuit. Use unique designators and identical names for shared nets. Different signals need distinct names even when labels are hidden. Each optional `cross_nets` entry requires connected pins on at least two pages. The joint Protel2 check covers all declared pins.

Native audit uses one clearance and readability profile for all pages. Keep review files outside the project. Use a new output directory when changing page count.

## Define a sheet

Use `Library(path_to_esch2)` with a donor sheet that has a drawing frame. Pass a donor designator or a `SymbolCanvas` to `sheet.part(ref, prototype, pins=..., value=...)`. Bind pins by physical number or pin name. Connect every pin listed in `pins`. Unlisted pins are left open.

Coordinates use a Y-up axis and 10 mil per unit. `Sheet(name, library)` defaults to a `1169 × 827` drawing, approximately landscape A4. Placement anchors and explicit bends follow the grid. `grid=5` selects a 50 mil grid. Set `clearance` separately when the drawing requires it.

| API | Use |
|---|---|
| `place(part, at=(x, y), rotation=...)` | Fix a component's position and quarter-turn orientation. |
| `stub(pin, end=...)` | Place a short named stub or power symbol. Adjacent horizontal text stubs on the same side can align. |
| `branch(pin, through=[(part, direction)], end=...)` | Connect through one or more positioned two-pin components. |
| `rows_at_pins(rows, side=RIGHT).shared_rail(net)` | Tie positioned branches or a row of bare pins to a shared rail. |
| `wire(a, b, via=[...])` | Join positioned pins on the same net, with optional orthogonal bends. |
| `tap(pin, at=None, via=[...])` | Tap a positioned pin onto an existing same-net wire (or rail), forming a T-junction. |
| `caption(part, "Name", anchor="bottom_left", offset=(-5, -5), align="RIGHT_TOP")` | Move a value or designator relative to the rotated body's bounding box. |

Choose endpoint styles with `label(net)`, `power(net, rotation=0)`, `ground(net, rotation=0)`, or `custom(net, prototype, rotation=90)`. Use `sheet.local_nets(...)` (or `sheet.nets(..., style="local")`) for single-region point-to-point wires whose pin names already explain the node (such as bypass caps, crystal leads, or regulator `SW` nodes) to create anonymous wires. An empty wire-owned `NET` value stays blank when EasyEDA restores visibility. Disconnected regions, cross-page signals, explicit labels and power flags keep their names. Use `sheet.nets(...)` when a PCB rule or external tool requires the exact name. Horizontal rails (`side=UP/DOWN`) center power or ground flags along the rail by default (`label_at=UP/DOWN`), while `label_at=LEFT/RIGHT` places them at an end. [Complete PinGroups example](../examples/spatial_dsl.py)

## Model a symbol

Common drawing methods include `setLineWidth()`, `setStrokeColor()`, `line()`, `rect()`, `circle()`, and `beginPath()`. The `root` of a pin is at the body and the `tip` is its electrical contact. They must form a horizontal or vertical segment. Use `pinNumber()` and `pinName()` to position labels. Omit those calls to hide the corresponding label. `SymbolCanvas.drawOn()` additionally requires ReportLab when you want to render a single symbol to a ReportLab canvas.

## Audit a drawing

Give the checker a searchable PyMuPDF preview and the matching `.eprj3` index or `.esch2` sheet. Regenerate both from the same design after an edit. It also accepts a compatible vector PDF with EasyEDA's default palette.

```sh
python scripts/check_eprj3_geometry.py out/preview/PinGroups.pdf --project out/PinGroups/PinGroups.eprj3 --clearance 5 --group 1:R2,R3,R4 --output out/geometry.json
```

The checker aligns the PDF with the source by matching wire segments. It checks text collisions, components and wires that overlap, page bounds, and minimum clearance. The CLI defaults to 2 native units. Use the design's clearance when it differs. The report includes findings and coverage gaps. Exit codes are `0` for pass, `1` for geometry findings, and `2` for incomplete coverage. `--group` accepts a one-based page number and a list of designators to measure.

Layout warnings are advisory and include the affected geometry, measured values, and coordinates. Review long or asymmetric leads, open wire corridors, compressible runs, and oversized routing loops. Pass a design-specific JSON profile with `readability_profile` on `Sheet` or `--readability-profile` in the checker. [Default parameters](../assets/readability.json)

For electrical connectivity, `sheet.expected_nets()` exposes the expected physical pins on each net. `verify_protel2(sheet, path)` compares them to a Protel2 netlist. The example's `--verify-netlist examples/PinGroups.net` option compares against the bundled reference. `--native` verifies a netlist freshly exported by the EasyEDA CLI and checks the PyMuPDF preview before publishing the project.

`verify_protel2` returns pins keyed by DSL name. Only unnamed local wires may match a client ID such as `$1N22` by their exact, complete pin set. Other names must match exactly. With `native=True` and `review_dir`, `net-map.json` maps each renamed DSL net to its `native` ID and sorted `pins` in the accompanying `schematic.net`. Regenerate both together because the IDs can change.
