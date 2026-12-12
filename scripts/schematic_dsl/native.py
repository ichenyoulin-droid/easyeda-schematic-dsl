"""Publish deterministic schematic pages in one EasyEDA folder project."""

from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import tempfile

from .library import records


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def uid(*keys):
    return hashlib.sha256(compact(keys).encode()).hexdigest()[:16]


def record(kind, ticket, body, rid=None):
    head = {"type": kind, "ticket": ticket}
    if rid is not None:
        head["id"] = rid
    return compact(head) + "||" + compact(body) + "|"


# A reproducible build timestamp. The desktop client manages subsequent edit times.
STAMP = 1704067200000


def anonymous_nets(drawing):
    """Only a single, physically joined region without a label or flag can lose its name."""
    nets = Counter(region[0].net for region in drawing.regions())
    named = {text.value for text in drawing.labels.values()}
    named.update(p.part.value for p in drawing.placements.values() if p.power)
    return {net.name for net, count in nets.items()
            if net.style == "local" and count == 1 and net.name not in named}


class Writer:
    def __init__(self, sheet, *, project_name=None, number=1, count=1):
        self.sheet = sheet
        self.name = name = project_name or sheet.name
        self.number, self.count = number, count
        self.title = f"P{number}"
        self.path = f"sch/Circuit/{self.title}.esch2"
        self.owner = uid("author", name) + uid("owner", name)
        self.client = hashlib.md5(self.owner.encode()).hexdigest()[:16]
        self.board = uid(name, "board")
        self.sch = uid(name, "schematic")
        self.page = uid(name, "page") if number == 1 else uid(name, "page", number)
        self.library_docs = {}
        self.rows = []
        self.ids = set()

    def header(self, kind, doc, ticket):
        return record(
            "DOCHEAD",
            ticket,
            dict(
                docType=kind,
                client=self.client,
                uuid=doc,
                updateTime=STAMP,
                version=str(STAMP),
                editVersion="2.3.0",
                user={},
            ),
        )

    def embed(self, source, ids):
        for doc in filter(None, ids):
            head, lines = source.docs[doc]
            updated = dict(head, client=self.client)
            first = next(records(lines[:1]))[0]
            content = [compact(first) + "||" + compact(updated) + "|", *lines[1:]]
            if doc in self.library_docs:
                previous = self.library_docs[doc]
                old_head = next(records(previous[:1]))[1]
                bookkeeping = {"client", "user", "updateTime"}
                if previous[1:] != content[1:] or any(
                    old_head.get(k) != updated.get(k)
                    for k in (old_head.keys() | updated.keys()) - bookkeeping
                ):
                    raise ValueError(f"Conflicting embedded library definition {doc}")
                continue
            self.library_docs[doc] = content

    def add(self, kind, key, body):
        rid = uid(self.page, key)
        if rid in self.ids:
            raise ValueError(f"Duplicate generated record {key}")
        self.ids.add(rid)
        # A ticket is an edit revision shared by records, not an array index.
        self.rows.append(record(kind, 2, body, rid))
        return rid

    def instance(self, key, body, attrs, updates):
        rid = self.add("COMPONENT", ("component", key), body)
        for name in sorted(attrs.keys() | updates.keys()):
            a = dict(attrs.get(name, {}), key=name, parentId=rid)
            a.update(updates.get(name, {}))
            self.add("ATTR", ("attr", key, name), a)

    def frame(self):
        lib = self.sheet.library
        if not lib.frame:
            raise ValueError("A native sheet with a drawing frame is required as the library")
        comp, attrs = lib.frame
        self.embed(lib, [attrs[k]["value"] for k in ("Symbol", "Device")])
        values = {
            "Width": str(self.sheet.width),
            "Height": str(self.sheet.height),
            "Title Block": "0",
            "@Project Name": self.name,
            "@Schematic Name": "Circuit",
            "@Page Name": self.title,
            "@Board Name": "Board1",
            "@Page No": str(self.number),
            "@Page Count": str(self.count),
        }
        self.instance(
            "$frame",
            dict(comp, x=0, y=0, rotation=0, isMirror=False),
            attrs,
            {k: {"value": v} for k, v in values.items()},
        )

    def component(self, w):
        p = w.part
        proto = p.proto
        self.embed(proto.source, (proto.symbol_id, proto.device_id, proto.footprint_id))
        body = dict(
            proto.component,
            x=w.at[0],
            y=w.at[1],
            rotation=w.angle % 360,
            isMirror=False,
            partId=proto.unit_id,
            zIndex=20,
        )
        updates = {}
        # Reposition inherited visible fields; pin-specific customizations belong
        # to the donor instance and are intentionally not copied to a new instance.
        for k, a in proto.attrs.items():
            if a.get("keyVisible") or a.get("valueVisible"):
                updates[k] = {"keyVisible": False, "valueVisible": False}
        if not w.power:
            updates["Unique ID"] = {"value": "gge" + uid(self.page, p.ref)}
            for key, value in (("Designator", p.ref), ("Name", p.value)):
                updates[key] = dict(value=value, keyVisible=False, valueVisible=False)
        else:
            updates["Global Net Name"] = {
                "value": p.value,
                "keyVisible": False,
                "valueVisible": False,
            }
        for k, t in w.captions().items():
            updates[k] = dict(
                value=t.value,
                x=t.at[0],
                y=t.at[1],
                rotation=0,
                align=t.align,
                fontSize=t.size,
                keyVisible=False,
                valueVisible=True,
            )
            if t.font is not None:
                updates[k]["fontFamily"] = t.font
            if t.color is not None:
                updates[k]["color"] = t.color
        self.instance(p.ref, body, proto.attrs, updates)

    def sheet_bytes(self, drawing):
        self.frame()
        self.anonymous = anonymous_nets(drawing)
        for key in sorted(drawing.placements):
            self.component(drawing.placements[key])
        for region in drawing.regions():
            wires = sorted(region, key=lambda w: w.key)
            points = {p for w in wires for p in w.points}
            wid = self.add(
                "WIRE", ("wire", wires[0].key), dict(groupId="", locked=False, zIndex=10)
            )
            for wire in wires:
                for i, (a, b, _) in enumerate(wire.segments()):
                    self.add(
                        "LINE",
                        ("segment", wire.key, i),
                        dict(
                            startX=a[0],
                            startY=a[1],
                            endX=b[0],
                            endY=b[1],
                            lineGroup=wid,
                            strokeColor=None,
                            strokeWidth=None,
                            yAxisDirection="up",
                        ),
                    )
            labels = [
                (k, t)
                for k, t in sorted(drawing.labels.items())
                if t.at in points and t.value == wires[0].net.name
            ]
            # EasyEDA can restore visibility on reopen. Match its unnamed wire
            # record exactly, leaving the DSL name out of the native NET value.
            has_power = any(
                w.power and w.part.value == wires[0].net.name and w.tip(p) in points
                for w in drawing.placements.values()
                for p in w.part.proto.pins.values()
            )
            if not labels and not has_power:
                if wires[0].net.name not in self.anonymous:
                    raise ValueError(f"Missing label or power flag for {wires[0].net.name}")
                x, y = wires[0].points[0]
                self.add(
                    "ATTR",
                    ("label", "local", wires[0].key),
                    dict(
                        parentId=wid,
                        key="NET",
                        value="",
                        x=x,
                        y=y,
                        rotation=0,
                        align="LEFT_BOTTOM",
                        fontSize=7,
                        keyVisible=False,
                        valueVisible=True,
                        zIndex=30,
                        yAxisDirection="up",
                    ),
                )
            for i, (key, t) in enumerate(labels):
                self.add(
                    "ATTR",
                    ("label", key),
                    dict(
                        parentId=wid if i == 0 else "$$root",
                        key="NET" if i == 0 else "_NETLABEL_",
                        value=t.value,
                        x=t.at[0],
                        y=t.at[1],
                        rotation=0,
                        align=t.align,
                        fontSize=t.size,
                        keyVisible=False,
                        valueVisible=True,
                        zIndex=30,
                        yAxisDirection="up",
                    ),
                )
        embedded = [line for doc in sorted(self.library_docs) for line in self.library_docs[doc]]
        meta = record("META", 1, dict(title=self.title, schematic=self.sch,
                                      source="", zIndex=self.number), "META")
        return (
            "\n".join([*embedded, self.header("SCH_PAGE", self.page, 2), meta, *self.rows]) + "\n"
        ).encode()

    def scaffolding(self, writers=None):
        sch_info = dict(
            uuid=self.sch,
            name="Circuit",
            board=self.board,
            source="",
            updateTime=STAMP,
            version=str(STAMP),
        )
        sheets = {w.page: dict(
            uuid=w.page,
            title=w.title,
            schematic_uuid=self.sch,
            zIndex=w.number,
            source="",
            updateTime=STAMP,
            version=str(STAMP),
        ) for w in (writers or [self])}
        profile = dict(
            boards={self.board: dict(uuid=self.board, title="Board1", zIndex=1)},
            schematics={self.sch: sch_info},
            sheets=sheets,
            pcbs={},
            panels={},
            blockSymbols={},
            owner=dict(uuid=self.owner),
            simSchematics={},
            simulations={},
        )
        index = dict(
            name=self.name,
            owner_uuid=self.owner,
            creator_uuid=self.owner,
            modifier_uuid=self.owner,
            created_at="2024-01-01 00:00:00",
            updated_at="2024-01-01 00:00:00",
            content="",
            archive=False,
            cbb_project=0,
            thumb="",
            ticket=1,
            g_ticket=1,
            boards=[],
            block_symbol_attrs_groups={},
            default_sheet="",
            branch_uuid="",
            pcb_count=0,
            format="folder",
            profile=profile,
            config=dict(defaultSheet="", settings={}),
        )
        config = (
            self.header("SCH", self.sch, 1)
            + "\n"
            + record(
                "META", 1, dict(title="Circuit", source="", board=self.board, zIndex=None), "META"
            )
        )
        return {
            self.name + ".eprj3": (
                json.dumps(index, indent=2, ensure_ascii=False) + "\n"
            ).encode(),
            "sch/Circuit/Circuit.ecfg": config.encode(),
            "sch/Circuit/Circuit.evar": b"",
        }


def prepare_pages(name, pairs):
    pages = []
    for i, (sheet, drawing) in enumerate(pairs, 1):
        writer = Writer(sheet, project_name=name, number=i, count=len(pairs))
        pages.append((writer, drawing, writer.sheet_bytes(drawing)))
    return pages


def write_project(sheet, drawing, directory, evidence=None, *, native=False):
    return publish(sheet, [(sheet, drawing)], directory, evidence, native=native)


def publish(design, pairs, directory, evidence=None, *, native=False):
    directory = Path(directory).resolve()
    pages = prepare_pages(design.name, pairs)
    writers = [writer for writer, _, _ in pages]
    files = writers[0].scaffolding(writers)
    files.update({writer.path: content for writer, _, content in pages})
    index = directory / (design.name + ".eprj3")
    if native:
        from .audit import check_candidate
        check_candidate(design, pages, files, evidence)
    else:
        from .source_review import review_pages
        review_pages(pairs, evidence)
    directory.parent.mkdir(parents=True, exist_ok=True)
    if not directory.exists():
        with tempfile.TemporaryDirectory(dir=directory.parent) as temp:
            ready = Path(temp) / "project"
            for name, data in files.items():
                file = ready / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(data)
            try:
                ready.rename(directory)
                return index
            except OSError:
                if not directory.exists():
                    raise
    # Generated projects keep a stable native sheet identity. Never overwrite
    # another project's files, even when the directory has the same name.
    existing = json.loads(index.read_text("utf-8-sig"))["profile"]["sheets"] if index.is_file() else {}
    if (set(existing) != {w.page for w in writers}
            or any(existing[w.page]["title"] != w.title
                   or existing[w.page]["schematic_uuid"] != w.sch
                   or existing[w.page]["zIndex"] != w.number for w in writers)):
        raise ValueError(f"Choose a new directory or an existing DSL output: {directory}")
    sources = {w.sheet.library.file for w in writers}
    changes = {}
    for writer, _, content in pages:
        target = directory / writer.path
        if target.resolve() in sources:
            raise ValueError("Use separate input library and output project paths")
        if target.read_bytes() != content:
            changes[target] = content
    for target, content in changes.items():
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as f:
            pending = Path(f.name)
        try:
            pending.write_bytes(content)
            os.replace(pending, target)
        finally:
            pending.unlink(missing_ok=True)
    return index
