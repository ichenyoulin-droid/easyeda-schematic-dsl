---
name: easyeda-schematic-dsl
description: Create editable single- and multi-page EasyEDA schematics in Python with ReportLab-style SymbolCanvas modeling, explicit pins/nets/spatial routing, default EasyEDA palette and fine functional symbols, fast PyMuPDF vector PDF preview, and lossless EasyEDA project export and audit.
---

# Draw EasyEDA schematics in Python

Import `schematic_dsl` from this skill's `scripts/` directory. Use `Library` to read a native `.esch2` sheet containing a drawing frame and any donor symbols. When all parts use custom symbols, load `assets/flags.esch2` for the drawing frame and optional default power/ground prototypes. Each `Sheet(name, library)` represents one schematic page (default landscape A4: 297 × 210 mm / `1169 × 827` units, 10 mil per unit, `grid=2`, `clearance=grid`; pass `grid=5` or `grid=1` if aligning to a 50 mil grid). [API and runnable examples](references/guide.en.md) · [简体中文](SKILL.zh-CN.md)

## Choose pages before placement

**Never squeeze a dense design onto one A4 page to accommodate export or netlist verification.** Keep using `Sheet` alone for simple designs. For natural functional partitions (e.g. controller and I/O vs. power tree) or congested interconnects, use separate sheets and one `Project(name, sheets=...)`. Run both stages below on the project, not on independent page exports.

Use unique designators across all pages. Declare matching net names on each participating sheet, not shared Python net objects. For a known interface (e.g. 24 signals), pass its names as `cross_nets=...` to catch missing or misspelled links. Review the combined PDF, then verify one joint Protel2 netlist.

## Required two-stage workflow

1. **Author every full schematic through `Sheet`**: Declare `nets()`, assign physical pins with `part(..., pins=...)`, place every part explicitly with `place(part, at=(x, y), rotation=...)`, and connect pins with `stub()`, `branch()`, `rows_at_pins().shared_rail()`, or `wire()`. **Never bypass `Sheet` to draw a whole schematic with raw ReportLab coordinates**; reserve `SymbolCanvas.drawOn()` strictly for previewing an isolated symbol.
2. **Stage 1 — Fast PDF preview & review**: Call `sheet.preview_pdf(path, review_dir=...)`. This runs `Sheet.resolve()` (automatically using the bundled Cython solver on Windows x64 CPython 3.14, falling back to Python otherwise), source geometry checks, and renders a searchable vector PDF via PyMuPDF in seconds without launching EasyEDA.
3. **Stage 2 — Lossless EasyEDA export & audit**: Once the preview looks right, keep the same design script and call `sheet.write(project_dir)` (keep `review_dir` and preview files outside the initial `project_dir`). Run `scripts/check_eprj3_geometry.py` with the sheet's `clearance` value. For final client netlist and print geometry verification, pass `write(project_dir, review_dir=..., native=True)` to emit `schematic.pdf`, `schematic.net` (Protel2), `net-map.json` (local names and pins for this export), and `geometry.json`. [Geometry check reference](references/geometry.md)

## Schematic style and custom symbols

### Default EasyEDA palette
(Apply by default unless the user explicitly asks for another EDA palette such as Cadence.)
- **Symbol outlines and internal graphics**: `#A00000` (outer body box unfilled)
- **Pin lines**: `#880000`
- **Pin numbers and pin names**: `#000000`
- **Designators (`Designator`)**: `#000080`
- **Part names, R/C values, and net labels**: `#0000FF`
- **Net wires**: `#008800`
- **Wire junctions**: `#CC0000`
- **Endpoint markers**: `#999999`

### Pin verification and typography
- Verify physical pinouts and alternate-function tables against the exact manufacturer datasheet and package (common passives, standard diodes, and generic BJTs need not be re-verified).
- On multi-function pins, keep the port name and separate active on-chip functions plus critical boot/debug/oscillator functions with `/`; put board-level roles in net names (e.g., `OLED_CS`).
- **Match the user's language for schematic annotations**: Write sheet titles, title-block fields, section headers, power-sequencing/layout notes, and review descriptions in the user's language by default (unless explicitly requested otherwise or restricted by an underlying tool). Both `sheet.preview_pdf()` (auto-selecting CJK fonts via PyMuPDF) and native EasyEDA export support Unicode/CJK text cleanly; keep datasheet pin names, component models/values, and Protel2 electrical net names in standard ASCII technical form.
- Finalize complete labels first, then size the symbol outline and pin spacing so every pin name reads in full without crowding.
- In `SymbolCanvas`, `pin()` creates real electrical endpoints only; position visible labels explicitly with `pinNumber()`, `pinName()`, and `caption()` (font, position, size, color, alignment). Never auto-shrink, squeeze, or re-column labels; omit a call only when intentionally hiding a field. Adjust per-instance captions with `sheet.caption(u1, "Name", anchor="bottom_left", offset=(-5, -5), align="RIGHT_TOP")`.

### Detailed functional modeling (no empty boxes)
- **Model precision is a delivery requirement.** Draw the internal functional structure needed to read the circuit—for example, LED + isolation barrier/direction + output stage on optocouplers/isolators, coil + mechanical linkage + COM/NO/NC contacts on relays, or triangle + polarity on op-amps.
- Maintain clean proportions, clear contact gaps, and consistent hierarchical line widths. **Avoid replacing readable devices with empty rectangles.** Detail serves function, polarity, switching state, and electrical review—not decorative clutter.
- Use only solid strokes and line-based paths that map losslessly to native EasyEDA records. `SymbolCanvas` rejects transparency, dashed strokes, canvas transforms, Bézier curves, and fill-only shapes immediately rather than silently approximating them.

## How far should a wire go?

Decide routing from a reader standing next to the pin; all three topologies may coexist inside one functional block:

| Topology | What the reader needs locally | DSL expression |
|---|---|---|
| Single-net stub | Signal leaves this block; only the net name needs to be read (e.g., debug or cross-block status). | `sheet.stub(pin)` reserves horizontal wire length for the full net name; adjacent same-side horizontal stubs align to the longest name. Vertical pins automatically turn to a clear side. |
| Simple local branch | Pin goes through one or a few two-pin parts to power, ground, or another net (decoupling, pull-up, series limiting), visibly tied to that pin. | Place each part first, then connect with `branch(pin, through=[...], end=...)`, or `wire(a, b)` for adjacent placed pins. |
| Complex topology | Reader must trace multi-path behavior (op-amp feedback to inverting input, divider taps, etc.). | Place input, core device, and output with room for feedback and taps, then combine `wire(..., via=[...])` with local branches and check bends against physical pins. |

- **Merge nearby targets**: For grouped pull-ups or parallel rows (e.g., three distinct signal pull-ups meeting `3V3` nearby), place the parts and use `rows_at_pins(...).shared_rail(net)` (works on bare pin rows too). Distant pins on the same net use net labels within their own blocks.
- **Keep functional blocks cohesive (avoid BOM-style islands)**:
  - Never group unrelated parts solely by component type (e.g., dumping all `1V1`/`2V5`/`3V3` decoupling caps into a corner island far from the IC, or placing a connector's `VDD` decoupling at the opposite edge of its body). Keep each decoupling group directly beside and visibly tied to the power pin bank or connector `VDD` pin it serves via `branch()` or `rows_at_pins().shared_rail()`.
  - Keep local peripheral circuits physically wired to their target pins or unified on one shared rail: wire crystals and load caps adjacent to `XTAL` pins, `VRA`/`VREF` bypass caps beside their IC pins (`branch()`), and pull-ups, RC dividers, or reset switches directly onto signal/node wires with `tap(pin, at=..., via=...)` (or `rows_at_pins([...], side=...).shared_rail(label(net))`) rather than breaking one branch off as an orphan `stub`.
  - When a bus connects IC to connector and also needs pull-ups (`R1–R5`), place the pull-up bank cleanly above the bus and connect each resistor down onto its signal wire with `tap()` (clean interior perpendicular crossings between distinct nets are permitted when clear of bends, pins, and junctions), or integrate the pull-up bank onto the connector via `rows_at_pins([(j1[pin], r_pu), ...], side=LEFT).shared_rail(vdd)` with aligned `stub()`s on the IC side; never leave a pull-up row hovering above parallel bus wires as orphan stubs touching labels.
- **Endpoint styles**: Nets determine electrical connectivity; endpoint styles (`label()`, `power(..., rotation=...)`, `ground(..., rotation=...)`, `custom()`) determine visual readability. For single-region local point-to-point connections that are never referenced remotely and are already clear from pin names (such as `VRA1/VRA2` bypass caps, `TV_VRN/TV_VRP`, crystal `XI/XO`, or regulator `SW` nodes), declare them with `sheet.local_nets(...)` (or `style="local"`) to export an anonymous wire with `NET.value=""`. EasyEDA can show nonempty names again on reopen. Use `sheet.nets(...)` for names that PCB rules or other tools need. Split regions, cross-page links, explicit labels and power flags keep their names. Never replace `GND` symbols with plain text `"GND"` labels just because vertical space is tight between stacked horizontal parts—either merge their ground pins onto one vertical rail ending in a downward `ground(gnd)` (`rows_at_pins(..., side=RIGHT/LEFT).shared_rail(ground(gnd))`) or rotate the symbol sideways (`ground(gnd, rotation=90/270)`). On horizontal banks (`rows_at_pins(..., side=UP/DOWN)`), center the shared power/ground symbol along the rail (`label_at=UP/DOWN`, default for power/ground flags) rather than sticking it at one corner. Never alter net names, merge distinct nets, or mask power-domain differences.

## Review findings and troubleshooting

- On failure, inspect terminal diagnostics and `review_dir/last-geometry-failure.json` (`stage=source` for design coordinates, `stage=native-export` for client export).
- Positive-gap rule applies to neighboring rows of aligned same-side horizontal text stubs (`gap > 0`); all other independent elements default to `clearance` spacing.
- Review every item in `readability.warnings` against the circuit. Inspect the generated PDF by functional block: verify feedback paths trace continuously, local decoupling maps cleanly to its pin, and repeated channel spacing stays legible. Use `check_eprj3_geometry.py --group` when quantifying body density in dense blocks.
