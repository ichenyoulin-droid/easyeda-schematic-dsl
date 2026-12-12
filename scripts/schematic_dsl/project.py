"""An ordered set of schematic pages in one EasyEDA Circuit."""

from collections import Counter
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import re

from .diagnostics import GeometryFailure
from .layout import Sheet


class Project:
    def __init__(self, name, sheets, *, cross_nets=()):
        if (not isinstance(name, str) or not name or name.rstrip(". ") != name
                or re.search(r'[\\/:*?"<>|\x00-\x1f]', name)):
            raise ValueError("Use a project name suitable for a file name")
        self.name = name
        self.sheets = tuple(sheets)
        if not self.sheets or not all(isinstance(s, Sheet) for s in self.sheets):
            raise ValueError("Project requires at least one Sheet")
        if isinstance(cross_nets, str):
            raise TypeError("Pass cross_nets as a collection of net names")
        self.cross_nets = frozenset(cross_nets)

    def expected_nets(self):
        """Union physical pins, checking the interface independently of the export."""
        refs, nets = {}, {}
        counts = Counter()
        for number, sheet in enumerate(self.sheets, 1):
            for ref in sheet.parts:
                key = ref.casefold()
                if key in refs:
                    raise ValueError(f"Duplicate designator {ref} on P{refs[key]} and P{number}")
                refs[key] = number
            groups = sheet.expected_nets()
            counts.update(groups.keys())
            for name, members in groups.items():
                nets.setdefault(name, set()).update(members)
        for name in sorted(self.cross_nets):
            if counts[name] < 2:
                raise ValueError(f"Cross-page net {name} needs connected pins on at least two pages")
        return nets

    def _run(self, review_dir, action):
        self.expected_nets()
        evidence = {} if review_dir is not None else None
        try:
            counts = Counter(name for s in self.sheets for name in s.expected_nets())
            pairs = []
            for sheet in self.sheets:
                # A local declaration can become a project link. Route it with
                # normal label clearance without mutating the caller's Sheet.
                replacements = {
                    id(net): replace(net, style="label")
                    for net in sheet._nets.values()
                    if net.style == "local" and counts[net.name] > 1
                }
                if replacements:
                    replacements[id(sheet.library)] = sheet.library
                    sheet = deepcopy(sheet, replacements)
                pairs.append((sheet, sheet.resolve()))
            result = action(pairs, evidence)
        except GeometryFailure as error:
            if review_dir is not None:
                error.save(review_dir)
            raise
        if evidence is not None:
            folder = Path(review_dir)
            folder.mkdir(parents=True, exist_ok=True)
            for name, data in evidence.items():
                (folder / name).write_bytes(data)
        return result

    def preview_pdf(self, path, *, review_dir=None):
        from .native import prepare_pages
        from .preview import render_pages
        from .source_review import review_pages

        def preview(pairs, evidence):
            review_pages(pairs, evidence)
            return render_pages(prepare_pages(self.name, pairs), path)

        return self._run(review_dir, preview)

    def write(self, directory, *, review_dir=None, native=False):
        from .native import publish

        return self._run(
            review_dir,
            lambda pairs, evidence: publish(self, pairs, directory, evidence, native=native),
        )
