---
name: easyeda-schematic-dsl
description: Create editable single-sheet EasyEDA schematics in Python. Use when the user wants to define electrical pins, place and wire components with the DSL, preview a vector PDF, or audit the resulting drawing.
---

# Draw EasyEDA schematics in Python

Import `schematic_dsl` from this skill's `scripts/` directory. Use `Library` to read a native `.esch2` sheet containing a drawing frame and any donor symbols. For a fully custom design, load `assets/flags.esch2` for the frame and power-symbol prototypes. Each `Sheet` builds one editable EasyEDA folder project. [API and runnable examples](references/guide.en.md) · [简体中文](SKILL.zh-CN.md)

1. Declare nets and assign physical pins with `part(..., pins=...)`. Place each part explicitly. The default sheet is landscape A4 in native units. The default grid is 2 units, and the clearance defaults to the grid. One unit is 10 mil.
2. Route with `stub()` for short named connections, `branch()` for local chains through two-pin components, and `rows_at_pins().shared_rail()` for a bank of connections. Use `wire(..., via=[...])` when feedback paths or other long routes need explicit bends.
3. Call `sheet.preview_pdf(path, review_dir=...)`. This resolves the design, runs source geometry checks, and renders a searchable vector PDF through PyMuPDF. Review the preview and the layout warnings.
4. Call `sheet.write(project_dir)` to export the same design. Keep the preview and its reports outside the initial project directory. Run `scripts/check_eprj3_geometry.py` on the preview PDF and its matching project. Use the sheet's clearance in the standalone command. When EasyEDA netlist verification is needed, use `write(..., native=True, review_dir=...)` to save the audited preview, Protel2 netlist, and report together.

## Custom symbols

Use `SymbolCanvas` to draw the details that explain the part's function, such as relay contacts or amplifier polarity. Define electrical endpoints with `pin()`. Place visible pin numbers, pin names, and captions explicitly with `pinNumber()`, `pinName()`, and `caption()`. Check the physical pinout against the exact device and package. Show relevant alternate functions on the symbol and use net names for board-level signals such as `OLED_CS`.

Use solid strokes and line-based paths that map to native EasyEDA records. The canvas rejects transparency, dashed strokes, transforms, Bézier curves, and fill-only shapes. Reserve `SymbolCanvas.drawOn()` for an isolated ReportLab symbol preview. Use `Sheet.preview_pdf()` for the entire schematic.

## Review findings

Inspect hard failures and advisory layout warnings separately. The geometry checker measures visible spacing and allows the special positive-gap rule for neighboring rows of aligned stubs. If the build raises a geometry failure and a review directory was supplied, find the details in `last-geometry-failure.json`. Use the PDF to review feedback paths, local decoupling, and repeated channels. Check pin functions and electrical behavior against the design requirements.