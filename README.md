# easyeda-schematic-dsl

[简体中文](README.zh-CN.md) · [English Skill Guide](SKILL.md) · [中文技能说明](SKILL.zh-CN.md) · [API & Geometry Reference](references/guide.en.md)

**Write editable, netlist-verified EasyEDA Pro schematics in Python—iterate in seconds with searchable vector PDFs, audit every pin and wire with a dual-stage geometry & readability checker, and export lossless `.eprj3` projects from the same source.**

AI-generated schematics usually fail in one of two ways: either an AI draws pretty vector illustrations with fake pins that cannot become a real EDA project, or it dumps parts into disconnected "BOM islands" full of overlapping text, floating stubs, and unreadable spaghetti wires. `easyeda-schematic-dsl` bridges that gap with a deterministic Python DSL, a lossless ReportLab-style symbol canvas, and an automated layout auditor.

---

## Key Capabilities

### 1. One Source, Two-Stage Workflow
- **Stage 1 — Instant Vector PDF Review (`sheet.preview_pdf`)**: Solves routing, runs hard source-geometry and clearance checks, emits readability diagnostics, and renders a searchable vector PDF via PyMuPDF in seconds—no EasyEDA GUI or CLI needed during design iteration.
- **Stage 2 — Lossless EasyEDA Pro Export (`sheet.write(..., native=True)`)**: Exports the exact same design into an editable `.eprj3` / `.esch2` folder project, launches the EasyEDA CLI to extract a Protel2 netlist, verifies electrical connectivity against declared pins (`verify_protel2`), records anonymous IDs and pins in `net-map.json` when `review_dir` is set, and audits the rendered PDF glyph boxes against the source geometry.

### 2. Lossless `SymbolCanvas` (ReportLab-Style Functional Modeling)
- Draw detailed functional internals (op-amp polarity, buck converter waveforms, relay contacts, MCU block diagrams, pinout notes) with a familiar ReportLab-like API (`rect`, `circle`, `line`, `beginPath`, `draw*String`).
- Bind electrical endpoints semantically with `pin()`, and lay out every visible `pinNumber()`, `pinName()`, and `caption()` explicitly—no automatic text shrinking or squeezing.
- Strict lossless validation rejects unsupported EasyEDA primitives (transparency, dashed strokes, canvas transforms, Bézier curves, fill-only shapes) upfront instead of silently approximating them.

### 3. Topology-First Spatial Routing
- **`stub()`**: Automatically sizes and aligns banks of horizontal net-label stubs to the longest net name in the group, turning vertical pins cleanly into open space.
- **`branch()`**: Chains local two-pin parts (decoupling caps, series resistors, pull-ups) directly off an IC pin to a power/ground flag or net.
- **`rows_at_pins(...).shared_rail()`**: Connects aligned pin/part banks to a shared rail, automatically centering power/ground flags along horizontal rails (`label_at=UP/DOWN`) or placing labels at rail ends.
- **`wire(..., via=[...])` & `tap(pin, at=..., via=...)`**: Routes point-to-point connections and taps pull-ups, bypass caps, or reset switches straight onto existing wires or rails (auto-splitting segments and placing T-junction dots automatically).
- **Clean Orthogonal Crossings**: Permits distinct-net horizontal/vertical crossings strictly inside wire segments (clear of bends, pins, junctions, and labels) so parallel buses with pull-up banks stay compact instead of collapsing into floating stubs, while still blocking pseudo-T touches and parallel clearance violations.
- **`local_nets()` / `style="local"` & Rotated Flags**: Omits redundant visible labels on single-region point-to-point wires (e.g., bypass caps, crystal leads, regulator `SW` nodes) by exporting anonymous wires. EasyEDA generates IDs that may change between exports. Use `sheet.nets()` for stable PCB names. The DSL supports quarter-turn rotated `ground()` and `power()` flags.

### 4. Dual-Stage Geometry & Readability Auditor
- **Precompiled C Acceleration**: Bundles Cython C extensions for Windows x64 CPython 3.14 (`_use_c_resolver`) with automatic pure-Python fallback elsewhere.
- **Hard Geometry Checks**: Catches text-text, text-wire, text-body, wire-body, body-body overlaps, out-of-frame objects, minimum clearance violations, and neighboring aligned stub spacing.
- **Advisory Readability Metrics**: Quantifies `trace-length`, `empty-corridor`, `compressible-run`, two-pin `pin-asymmetry`, and oversized `loop-void` areas with coordinates and measurements.

---

## Example

```python
from pathlib import Path
from schematic_dsl import DOWN, LEFT, RIGHT, UP, Library, Sheet, ground, power

sheet = Sheet("BusAndLocal", Library(Path("assets/flags.esch2")), grid=5, clearance=5)
cmd, dat0, v33, gnd = sheet.nets("SD_CMD", "SD_DAT0", "3V3", "GND")
(sw,) = sheet.local_nets("SW_NODE")  # Single-region local wire: no cluttered label on PDF

# Place parts explicitly on the grid, wire bus lines, and tap pull-ups straight onto the bus
sheet.wire(u1["CMD"], j1["CMD"])
sheet.wire(u1["DAT0"], j1["DAT0"])
sheet.tap(r_cmd[1])                  # T-junction onto SD_CMD
sheet.tap(r_dat0[1])                 # Clean orthogonal crossing over SD_CMD -> SD_DAT0
sheet.rows_at_pins([r_cmd[2], r_dat0[2]], side=UP).shared_rail(power(v33))
sheet.wire(u2["SW"], l1[1])          # Anonymous wire in EasyEDA, SW_NODE in the DSL

# Stage 1: Fast PDF review
sheet.preview_pdf("out/preview.pdf", review_dir="out/review")

# Stage 2: Same source -> editable EasyEDA Pro project + netlist/PDF verification
# sheet.write("out/BusAndLocal", review_dir="out/review", native=True)
```

[Complete runnable example](examples/spatial_dsl.py)

---

## Multiple pages

Keep simple designs on a single `Sheet`. Split dense circuits by function instead of squeezing them onto A4. [Project API](references/guide.en.md#multiple-pages) combines pages into one vector PDF, one editable project and one verified Protel2 netlist.

## Quick Start

Requires Python 3.10+ and `PyMuPDF`. On Windows x64 with standard CPython 3.14, the bundled C solver loads automatically; other environments fall back to pure Python.

```sh
python -m pip install PyMuPDF

# Stage 1: Render a fast vector PDF preview and run source checks
python examples/spatial_dsl.py examples/PinGroups/sch/Circuit/P1.esch2 out/preview --preview-pdf out/preview/PinGroups.pdf

# Stage 2: Export an editable EasyEDA Pro folder project
python examples/spatial_dsl.py examples/PinGroups/sch/Circuit/P1.esch2 out/PinGroups

# Optional: Run EasyEDA CLI Protel2 netlist + rendered PDF verification
# (Requires CLI-capable EasyEDA Pro and Chrome/Edge; override path with LCEDA_PRO_CLI)
python examples/spatial_dsl.py examples/PinGroups/sch/Circuit/P1.esch2 out/PinGroups --native

# Offline checks for anonymous wires, split regions, page links and wiring errors
python examples/check_local_nets.py

# Standalone audit of any EasyEDA project + exported vector PDF
python scripts/check_eprj3_geometry.py out/preview/PinGroups.pdf --project out/PinGroups/PinGroups.eprj3 --clearance 5 --output out/geometry.json
```

Standalone checker exit codes: `0` = all hard checks passed, `1` = geometry/clearance findings, `2` = incomplete coverage (e.g., raster PDF or mismatched wire counts).

---

## Using with AI Coding Agents

Point your agent to [SKILL.md](SKILL.md) (or [SKILL.zh-CN.md](SKILL.zh-CN.md)). The skill instructions enforce datasheet pin verification, EasyEDA/Cadence visual color hierarchy, detailed `SymbolCanvas` modeling (no empty boxes), cohesive functional-block placement (no BOM-style capacitor islands), and mandatory `preview_pdf()` review before exporting.

> **Scope note**: A geometry pass verifies drawing, spacing, and connectivity rules implemented by the checker. Component ratings, electrical behavior, and vendor pinout accuracy remain the designer's responsibility.
