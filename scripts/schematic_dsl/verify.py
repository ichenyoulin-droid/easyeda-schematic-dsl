"""Compare an exported EasyEDA Protel2 netlist with the DSL pin declarations."""

from pathlib import Path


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


def verify_protel2(sheet, path):
    """Compare one complete export with a Sheet or the union of all Project pins."""
    expected = {n: {f"{r}-{p}" for r, p in members} for n, members in sheet.expected_nets().items()}
    actual = read_protel2(path)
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
    return actual
