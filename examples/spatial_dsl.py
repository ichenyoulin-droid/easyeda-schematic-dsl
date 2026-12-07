"""Generate the PinGroups schematic with native MCU, capacitor and resistor symbols."""

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from schematic_dsl import DOWN, LEFT, RIGHT, UP, Library, Sheet, ground, label, verify_protel2


def design(library, *, origin=(240, 230), pull_value="10k"):
    sheet = Sheet("PinGroups", library, width=470, height=400, grid=5, clearance=5)
    sense, key, mode, reset, vdd, vdda, gnd = sheet.nets(
        "SENSE", "KEY", "MODE", "RESET_N", "3V3", "VDDA33", "GND"
    )
    if {"U4", "C7", "R9"} <= library.refs.keys():
        mcu, capacitor, resistor = "U4", "C7", "R9"
    else:
        mcu, capacitor, resistor = "U1", "C8", "R2"
    u1 = sheet.part(
        "U1",
        mcu,
        pins={
            "PA0": sense,
            "PB1": key,
            "PF0-OSC_IN(PF0)": mode,
            "NRST": reset,
            "VDD": vdd,
            "VDDA": vdda,
            "VSS": gnd,
        },
    )
    c8 = sheet.part("C8", capacitor, value="100nF", pins={1: vdd, 2: gnd})
    c9 = sheet.part("C9", capacitor, value="1uF", pins={1: vdda, 2: gnd})
    r2 = sheet.part("R2", resistor, value=pull_value, pins={1: key, 2: vdd})
    r3 = sheet.part("R3", resistor, value="10k", pins={1: mode, 2: vdd})
    r4 = sheet.part("R4", resistor, value="10k", pins={1: reset, 2: vdd})

    sheet.place(u1, at=origin)
    x, y = origin
    sheet.place(c8, at=(x - 185, y - 90), rotation=270)
    sheet.place(c9, at=(x - 130, y - 100), rotation=270)
    for resistor, dy in [(r2, 90), (r3, 50), (r4, -10)]:
        sheet.place(resistor, at=(x + 155, y + dy))
    sheet.stub(u1["PA0"], end=label(sense))
    sheet.stub(u1["VSS"], end=ground(gnd))
    sheet.branch(u1["VDD"], exit=LEFT, through=[(c8, DOWN)], end=ground(gnd))
    sheet.branch(u1["VDDA"], exit=LEFT, through=[(c9, DOWN)], end=ground(gnd))
    bank = sheet.rows_at_pins(
        [(u1["PB1"], r2), (u1["PF0-OSC_IN(PF0)"], r3), (u1["NRST"], r4)], side=RIGHT
    )
    bank.shared_rail(vdd, label_at=UP)
    return sheet


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "library", type=Path, help="component source for this example: examples/PinGroups/sch/Circuit/P1.esch2"
    )
    parser.add_argument("output", type=Path, help="new or previously generated project directory")
    parser.add_argument("--preview-pdf", type=Path, help="render a fast vector PDF preview only")
    parser.add_argument("--native", action="store_true", help="export PDF and netlist using EasyEDA")
    parser.add_argument(
        "--verify-netlist",
        type=Path,
        help="check an EasyEDA Protel2 export against every declared pin",
    )
    args = parser.parse_args()
    sheet = design(Library(args.library))
    review = args.output / "review"
    if args.preview_pdf:
        print(sheet.preview_pdf(args.preview_pdf, review_dir=review))
    else:
        print(sheet.write(args.output, review_dir=review, native=args.native))
    if args.verify_netlist:
        groups = verify_protel2(sheet, args.verify_netlist)
        print(f"Verified {len(groups)} nets and {sum(map(len, groups.values()))} physical pins")
