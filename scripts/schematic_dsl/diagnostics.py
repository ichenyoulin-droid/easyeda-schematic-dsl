"""Report all confirmed issues from one generation attempt."""

import json
from pathlib import Path
import tempfile


class GeometryFailure(ValueError):
    def __init__(self, stage, problems, report=None):
        problems = list(dict.fromkeys(problems))
        self.report = dict(report or {}, stage=stage, problems=problems)
        self.report.setdefault("status", "FAIL")
        super().__init__(
            f"Geometry {self.report['status']} ({stage}, {len(problems)} issues)\n"
            + "\n".join(f"  {i}. {message}" for i, message in enumerate(problems, 1))
        )

    def save(self, directory):
        folder = Path(directory)
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as f:
            pending = Path(f.name)
        try:
            pending.write_text(json.dumps(self.report, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
            pending.replace(folder / "last-geometry-failure.json")
        finally:
            pending.unlink(missing_ok=True)
