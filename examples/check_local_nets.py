"""Offline regression checks for local wires, project links and Protel2 matching."""

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from schematic_dsl import Library, Project, Sheet, verify_protel2
from schematic_dsl.library import records


def page(first, names):
    sheet = Sheet(f"Page{first}", Library(ROOT / "examples/PinGroups/sch/Circuit/P1.esch2"))
    for i, name in enumerate(names):
        net, = sheet.local_nets(name)
        left = sheet.part(f"R{first+2*i}", "R2", pins={2: net})
        right = sheet.part(f"R{first+2*i+1}", "R2", pins={1: net})
        sheet.place(left, at=(100, 160 + 100*i))
        sheet.place(right, at=(240, 160 + 100*i))
        sheet.wire(left[2], right[1])
    return sheet


class LocalNetChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def verify(self, design, nets):
        path = self.root / "test.net"
        path.write_text("PROTEL NETLIST 2.0\n" + "".join(
            f"(\n{name}\n" + "\n".join(pins) + "\n)\n" for name, pins in nets.items()
        ), encoding="utf8")
        return verify_protel2(design, path)

    def test_single_split_and_cross_page(self):
        first = page(1, ["LOCAL", "LINK", "SPLIT", "SPLIT"])
        project = Project("Links", [first, page(9, ["LINK"])])
        out = self.root / "project"
        project.write(out)
        for i, expected in [(1, ["", "LINK", "SPLIT", "SPLIT"]), (2, ["LINK"])]:
            data = (out / f"sch/Circuit/P{i}.esch2").read_text("utf8")
            rows = list(records(data.splitlines()))
            wires = {h["id"] for h, _ in rows if h["type"] == "WIRE"}
            attrs = [b for h, b in rows if h["type"] == "ATTR" and b.get("key") == "NET"
                     and b.get("parentId") in wires]
            self.assertCountEqual([b["value"] for b in attrs], expected)
            self.assertTrue(all(b["valueVisible"] for b in attrs))
        self.assertEqual(first._nets["LINK"].style, "local")
        pins = {n: sorted(f"{r}-{p}" for r, p in group)
                for n, group in project.expected_nets().items()}
        for fixed in ["SPLIT", "LINK"]:
            wrong = pins.copy()
            wrong["$1N99"] = wrong.pop(fixed)
            with self.assertRaisesRegex(ValueError, f"{fixed}: missing net"):
                self.verify(project, wrong)

    def test_exact_pin_sets_only(self):
        design = page(1, ["A", "B"])
        a, b = ["R1-2", "R2-1"], ["R3-2", "R4-1"]
        self.assertEqual(self.verify(design, {"$2N3": a, "$1N8": b}),
                         {"A": set(a), "B": set(b)})
        for invalid in [
            {"$1N1": a[:1], "$1N2": b},
            {"$1N1": a + b},
            {"$1N1": a + ["R1-1"], "$1N2": b},
            {"$1N1": [a[0], b[1]], "$1N2": [b[0], a[1]]},
            {"$1N1": a, "$1N2": b, "$1N3": a},
            {"RENAMED": a, "$1N2": b},
        ]:
            with self.subTest(nets=invalid), self.assertRaises(ValueError):
                self.verify(design, invalid)


if __name__ == "__main__":
    unittest.main()
