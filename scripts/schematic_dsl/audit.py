"""Audit a fresh native export of the candidate bytes before publishing a DSL page."""

import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

from .diagnostics import GeometryFailure
from .geometry import A4_LANDSCAPE
from .verify import verify_protel2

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
    result = run([cli, *args], directory)
    for line in result.stdout.splitlines():
        if line.lstrip().startswith("{"):
            data = json.loads(line)
            if data.get("ok") and result.returncode == 0:
                return data["value"]
            raise RuntimeError(f"EasyEDA {args[0]} failed: {data.get('error')}")
    raise RuntimeError(f"EasyEDA {args[0]} returned no result: {result.stderr[-500:]}")


def print_svg(svg, directory, *, a4_landscape=False):
    root = ET.fromstring(svg)
    if root.tag != "{http://www.w3.org/2000/svg}svg":
        raise ValueError("Expected the editor's single-page SVG")
    width, height = (float(root.attrib[k]) for k in ("width", "height"))
    if not all(math.isfinite(n) and n > 0 for n in (width, height)):
        raise ValueError("Invalid native page dimensions")
    html = directory / "render.html"
    paper_size = f"{width}px {height}px"
    paper_style = ""
    if a4_landscape:
        paper_size = "297mm 210mm"
        # Paint the background across the paper, including the letterboxed edges.
        paper_style = "html{background:#FFFCF8}#fillBg{display:none}"
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="297mm" height="210mm" '
               f'viewBox="0 0 {width} {height}">{svg}</svg>')
    html.write_text(
        '<!doctype html><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" '
        "content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:\">"
        f"<style>@page{{size:{paper_size};margin:0}}"
        f"{paper_style}"
        "*{margin:0;padding:0;-webkit-print-color-adjust:exact}svg{display:block}#gridBg{display:none}</style>"
        + svg,
        encoding="utf8",
    )
    dest = directory / "render.pdf"
    chrome = executable(
        "SCHEMATIC_CHROME",
        [
            "chrome",
            "chromium",
            "google-chrome",
            "C:/Program Files/Google/Chrome/Application/chrome.exe",
            "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
        ],
    )
    result = run(
        [
            chrome,
            "--headless",
            "--disable-gpu",
            "--no-pdf-header-footer",
            "--disable-extensions",
            "--disable-background-networking",
            "--user-data-dir=" + str(directory / "profile"),
            "--print-to-pdf=" + str(dest),
            html.as_uri(),
        ],
        directory,
    )
    if result.returncode or not dest.is_file():
        raise RuntimeError(f"Native page printing failed: {result.stderr[-500:]}")
    return dest


def check_candidate(sheet, files, evidence=None):
    cli = executable(
        "LCEDA_PRO_CLI",
        [
            "lceda-pro",
            "easyeda-pro",
            "D:/lceda-pro/lceda-pro.exe",
            "C:/Program Files/lceda-pro/lceda-pro.exe",
        ],
    )
    scratch = Path("D:/temp") if os.name == "nt" and Path("D:/temp").is_dir() else None
    with tempfile.TemporaryDirectory(prefix="schematic-audit-", dir=scratch) as tmp:
        work = Path(tmp)
        project = work / "candidate"
        for name, content in files.items():
            target = project / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        index = project / (sheet.name + ".eprj3")
        session = editor(cli, work, "open", "--headless", "true", "--path", str(index))["sessionId"]
        try:
            export = editor(
                cli,
                work,
                "invoke",
                "--session",
                session,
                "--code-file",
                str(HERE / "export_page.js"),
                "--timeout",
                "40000",
            )
        finally:
            editor(cli, work, "session", "close", "--session", session, "--destroy", "true")
        netlist = work / "page.net"
        netlist.write_text(export["netlist"], encoding="utf8")
        netlist_problems = []
        try:
            verify_protel2(sheet, netlist)
        except ValueError as error:
            netlist_problems = [f"Netlist: {line}" for line in str(error).splitlines()]
        pdf = print_svg(export["svg"], work, a4_landscape=(sheet.width, sheet.height) == A4_LANDSCAPE)
        # Compare the export with the exact pre-open candidate, since the client
        # may normalize the copy it opens.
        for name, content in files.items():
            (project / name).write_bytes(content)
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
                "--clearance",str(sheet.clearance),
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
        if result.returncode or report.get("status") != "PASS" or netlist_problems:
            details = netlist_problems + list(report["errors"])
            if report["status"] == "PASS":
                report["status"] = "FAIL"
            for page in report["sheets"]:
                details.extend(page["coverage_gaps"])
                details.extend(
                    f"{item['rule']} {item['objects']} at {item['pdf_pt']} pt"
                    for item in page["findings"]
                )
            raise GeometryFailure("native-export", details, report)
        if evidence is not None:
            evidence.update({
                "schematic.pdf": pdf.read_bytes(),
                "schematic.net": netlist.read_bytes(),
                "geometry.json": (json.dumps(report, ensure_ascii=False, indent=2)+"\n").encode(),
            })
