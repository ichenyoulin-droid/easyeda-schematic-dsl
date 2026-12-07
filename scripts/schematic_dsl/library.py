"""Read placed device prototypes and embedded symbol geometry from an EasyEDA sheet."""

from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
from functools import lru_cache

from .geometry import Box, Direction, point, rotate


@dataclass(frozen=True)
class Pad:
    number: str
    name: str
    at: tuple
    outward: Direction
    length: float = 0


@dataclass
class Prototype:
    source: object
    component: dict
    attrs: dict
    symbol_id: str
    device_id: str
    footprint_id: str
    unit_id: str
    title: str
    body: Box
    pins: dict
    caption_layout: dict | None = None

    def pin(self, key):
        key = str(key)
        if key in self.pins:
            return self.pins[key]
        matches = [pin for pin in self.pins.values() if pin.name == key]
        if len(matches) != 1:
            raise ValueError(
                f"{self.title}: ambiguous or unknown pin {key!r}; use the physical pin number"
            )
        return matches[0]


def records(lines):
    for line in lines:
        if line.strip():
            header, payload = line.split("||", 1)
            yield json.loads(header), json.loads(payload.removesuffix("|") or "{}")


class Library:
    def __init__(self, sheet):
        self.file = Path(sheet).resolve()
        self.docs = {}
        self.refs = {}
        self.flags = {}
        self.frame = None
        current = None
        for line in self.file.read_text("utf-8-sig").splitlines():
            if not line.strip():
                continue
            head, body = next(records([line]))
            if head["type"] == "DOCHEAD":
                current = body["uuid"]
                if current in self.docs:
                    raise ValueError(f"Duplicate document {current}")
                self.docs[current] = (body, [])
            self.docs[current][1].append(line)
        pages = [lines for head, lines in self.docs.values() if head["docType"] == "SCH_PAGE"]
        if len(pages) != 1:
            raise ValueError("Expected exactly one SCH_PAGE in the donor file")
        grouped = defaultdict(dict)
        parts = {}
        for h, b in records(pages[0]):
            if h["type"] == "ATTR":
                grouped[b.get("parentId")][b.get("key")] = b
            if h["type"] == "COMPONENT":
                parts[h["id"]] = b
        for rid, comp in parts.items():
            attrs = grouped[rid]

            def get(k):
                return attrs.get(k, {}).get("value")

            if {"Width", "Height", "Blade Width"}.issubset(attrs):
                self.frame = (comp, attrs)
            elif get("Designator"):
                ref = get("Designator")
                if ref in self.refs:
                    raise ValueError(f"Ambiguous prototype {ref} in {self.file.name}")
                self.refs[ref] = (comp, attrs)
            elif get("Global Net Name"):
                self.flags[get("Global Net Name")] = (comp, attrs)

    def __getitem__(self, ref):
        return self._prototype(*self.refs[ref])

    def power(self, net):
        if net not in self.flags:
            raise ValueError(f"Donor needs a native power symbol for {net}")
        return self._prototype(*self.flags[net])

    def flag(self, source):
        if isinstance(source, Prototype):
            if "Global Net Name" not in source.attrs:
                raise ValueError("Custom endpoint needs a native net flag prototype")
            return source
        if source in ("GND", "3V3"):
            return standard_flags().power(source)
        return self.power(source)

    def _prototype(self, component, attrs):
        symbol = attrs["Symbol"]["value"]
        device = attrs["Device"]["value"]
        _, lines = self.docs[symbol]
        data = list(records(lines))
        symbol_meta = next((b for h, b in data if h["type"] == "META"), {})
        units = {h["id"]: b["BBOX"] for h, b in data if h["type"] == "PART" and "BBOX" in b}
        unit = component["partId"]
        if unit not in units and len(units) == 1:
            unit = next(iter(units))
        if unit not in units:
            raise ValueError(f"Unknown unit {unit} in {symbol}")
        pin_attrs = defaultdict(dict)
        for h, b in data:
            if h["type"] == "ATTR":
                pin_attrs[b.get("parentId")][b.get("key")] = b.get("value")
        pins = {}
        for h, b in data:
            if h["type"] != "PIN" or b.get("partId") not in (unit, None):
                continue
            a = pin_attrs[h["id"]]
            num = str(a.get("Pin Number") or a.get("Pin Name") or "")
            if not num or num in pins:
                raise ValueError(f"Missing or duplicate pin number in {symbol}/{unit}")
            # Native PIN rotation points from its connection hotspot into the body.
            outward = Direction(rotate((-1, 0), b.get("rotation") or 0))
            pins[num] = Pad(
                num,
                str(a.get("Pin Name") or num),
                point(b["x"], b["y"]),
                outward,
                b.get("length") or 0,
            )
        meta = next(b for h, b in records(self.docs[device][1]) if h["type"] == "META")
        fp = attrs.get("Footprint", {}).get("value") or meta.get("attributes", {}).get("Footprint")
        x1, y1, x2, y2 = units[unit]
        return Prototype(
            self,
            component,
            attrs,
            symbol,
            device,
            fp,
            unit,
            meta["title"],
            Box.enclosing([(x1, y1), (x2, y2)]),
            pins,
            symbol_meta.get("schematicDslCaptions"),
        )


@lru_cache(maxsize=1)
def standard_flags():
    return Library(Path(__file__).resolve().parents[2] / "assets" / "flags.esch2")
