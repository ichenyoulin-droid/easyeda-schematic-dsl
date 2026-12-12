"""Compare an exported EasyEDA Protel2 netlist with the DSL pin declarations."""

from collections import Counter
from pathlib import Path
import re


def read_protel2(path):
    rows = [s.strip() for s in Path(path).read_text("utf-8-sig").splitlines() if s.strip()]
    if not rows or rows[0] != "PROTEL NETLIST 2.0":
        raise ValueError("Expected an EasyEDA Protel2 netlist")
    nets = {}
    component = False
    current = None
    pending_name = False
    for row in rows[1:]:
        if component:
            if row == "]":
                component = False
        elif pending_name:
            if row in {"[", "]", "(", ")"} or row in nets:
                raise ValueError(f"Invalid or repeated net name {row}")
            current = row
            nets[current] = set()
            pending_name = False
        elif current is not None:
            if row == ")":
                current = None
            else:
                token = row.split()[0]
                if "-" not in token or token in nets[current]:
                    raise ValueError(f"Invalid or repeated pin in {current}: {row}")
                nets[current].add(token)
        elif row == "[":
            component = True
        elif row == "(":
            pending_name = True
        else:
            raise ValueError(f"Unexpected Protel2 record {row}")
    if component or pending_name or current is not None:
        raise ValueError("Truncated Protel2 netlist")
    return nets


def _anonymous_candidates(design, missing):
    """For a standalone check, reconstruct the label decisions only where needed."""
    from .native import anonymous_nets

    sheets = getattr(design, "sheets", (design,))
    counts = Counter(name for sheet in sheets for name in sheet.expected_nets())
    for sheet in sheets:
        if any(n.style == "local" and n.name in missing and counts[n.name] == 1
               for n in sheet._nets.values()):
            yield from (name for name in anonymous_nets(sheet.resolve()) if counts[name] == 1)


def verify_protel2(sheet, path):
    """Return verified pins keyed by DSL name, including native anonymous wires."""
    return _verify_protel2(sheet, path)[0]


def _verify_protel2(sheet, path, anonymous=None):
    expected = {n: {f"{r}-{p}" for r, p in members} for n, members in sheet.expected_nets().items()}
    actual = read_protel2(path)
    missing_names = expected.keys() - actual.keys()
    if anonymous is None:
        anonymous = set(_anonymous_candidates(sheet, missing_names)) if missing_names else set()

    # Only consume native auto IDs with an exact pin set. Never borrow a
    # declared net, even if its design name happens to look like an auto ID.
    by_pins = {frozenset(actual[name]): name for name in actual.keys() - expected.keys()
               if re.fullmatch(r"\$[0-9]+N[0-9]+", name)}
    mapping = {}
    for name in sorted(anonymous & missing_names):
        auto = by_pins.pop(frozenset(expected[name]), None)
        if auto is not None:
            actual[name] = actual.pop(auto)
            mapping[name] = {"native": auto, "pins": sorted(actual[name])}

    issues = []
    for net in sorted(expected.keys() | actual.keys()):
        if net not in actual:
            issues.append(f"{net}: missing net")
        elif net not in expected:
            issues.append(f"{net}: unexpected net")
        else:
            missing = sorted(expected[net] - actual[net])
            extra = sorted(actual[net] - expected[net])
            if missing or extra:
                issues.append(f"{net}: missing {missing}, unexpected {extra}")
    if issues:
        raise ValueError("\n".join(issues))
    return actual, mapping
