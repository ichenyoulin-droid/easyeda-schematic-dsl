"""Audit the PyMuPDF preview and verify the candidate EasyEDA netlist."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from .diagnostics import GeometryFailure
from .preview import render_pages
from .verify import _verify_protel2

HERE = Path(__file__).resolve().parent


def executable(override, candidates):
    names = [os.environ[override]] if os.environ.get(override) else candidates
    for name in names:
        match = shutil.which(name) or (name if Path(name).is_file() else None)
        if match:
            return str(Path(match).resolve())
    raise RuntimeError(f"Cannot find {names[0]}. Set {override} to the executable path.")


def run(args, directory, timeout=60):
    return subprocess.run(
        args,
        cwd=directory,
        timeout=timeout,
        capture_output=True,
        encoding="utf8",
        errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def editor(cli, directory, *args):
    # A headless child can outlive "session close" and lock its cwd on Windows.
    # All project and script paths are absolute.
    result = run([cli, *args], directory.parent if os.name == "nt" else directory)
    for line in result.stdout.splitlines():
        if line.lstrip().startswith("{"):
            data = json.loads(line)
            if data.get("ok") and result.returncode == 0:
                return data["value"]
            raise RuntimeError(f"EasyEDA {args[0]} failed: {data.get('error')}")
    raise RuntimeError(f"EasyEDA {args[0]} returned no result: {result.stderr[-500:]}")


def check_candidate(design, pages, files, evidence=None):
    sheet = pages[0][0].sheet
    for writer, _, _ in pages[1:]:
        other = writer.sheet
        if (other.clearance, other.readability_profile) != (sheet.clearance, sheet.readability_profile):
            raise ValueError("Native audit requires one clearance and readability profile across pages")
    scratch = Path("D:/temp") if os.name == "nt" and Path("D:/temp").is_dir() else None
    with tempfile.TemporaryDirectory(prefix="schematic-audit-", dir=scratch) as tmp:
        work = Path(tmp)
        project = work / "candidate"
        for name, content in files.items():
            target = project / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        index = project / (design.name + ".eprj3")
        pdf = render_pages(pages, work / "schematic.pdf")
        result = run(
            [
                sys.executable,
                "-B",
                "-X",
                "utf8",
                str(HERE.parent / "check_eprj3_geometry.py"),
                str(pdf),
                "--project",
                str(index),
                "--clearance", str(sheet.clearance),
                *(["--readability-profile", str(sheet.readability_profile)] if sheet.readability_profile else []),
            ],
            work,
        )
        if result.stderr:
            print(result.stderr, end="", file=sys.stderr)
        if not result.stdout.strip():
            raise RuntimeError("Geometry checker failed: " + result.stderr[-1000:])
        report = json.loads(result.stdout)
        report["sha256"] = {
            Path(name).relative_to(project).as_posix() if Path(name).is_relative_to(project)
            else "schematic.pdf": digest for name, digest in report["sha256"].items()
        }
        if result.returncode or report.get("status") != "PASS":
            details = list(report["errors"])
            for page in report["sheets"]:
                details.extend(page["coverage_gaps"])
                details.extend(
                    f"{item['rule']} {item['objects']} at {item['pdf_pt']} pt"
                    for item in page["findings"]
                )
            raise GeometryFailure("native-export", details, report)

        cli = executable(
            "LCEDA_PRO_CLI",
            [
                "lceda-pro",
                "easyeda-pro",
                "D:/lceda-pro/lceda-pro.exe",
                "C:/Program Files/lceda-pro/lceda-pro.exe",
            ],
        )
        script = work / "export.js"
        ids = [writer.page for writer, _, _ in pages]
        script.write_text(
            f"const expectedPageIds = {json.dumps(ids)};\n"
            + (HERE / "export_page.js").read_text(encoding="utf8"), encoding="utf8"
        )
        session = editor(cli, work, "open", "--headless", "true", "--path", str(index))["sessionId"]
        try:
            export = editor(
                cli,
                work,
                "invoke",
                "--session",
                session,
                "--code-file",
                str(script),
                "--timeout",
                "40000",
            )
        finally:
            editor(cli, work, "session", "close", "--session", session, "--destroy", "true")
        netlist = work / "page.net"
        netlist.write_text(export["netlist"], encoding="utf8")
        try:
            anonymous = {name for writer, _, _ in pages for name in writer.anonymous}
            _, mapping = _verify_protel2(design, netlist, anonymous)
        except ValueError as error:
            report["status"] = "FAIL"
            raise GeometryFailure(
                "native-export", [f"Netlist: {line}" for line in str(error).splitlines()], report
            ) from error
        if evidence is not None:
            evidence.update({
                "schematic.pdf": pdf.read_bytes(),
                "schematic.net": netlist.read_bytes(),
                "net-map.json": (json.dumps(mapping, ensure_ascii=False, indent=2) + "\n").encode(),
                "geometry.json": (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode(),
            })
