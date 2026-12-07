"""Locate the bundled geometry solver for this source revision and Python ABI."""
import hashlib
from pathlib import Path
import sysconfig


MODULES = ("geometry", "stub_rows", "clearance", "drawing", "layout", "_rect_scan")
PACKAGE = Path(__file__).resolve().parent
SUFFIX = sysconfig.get_config_var("EXT_SUFFIX")


def source_path(name):
    return PACKAGE / (name + (".pyx" if name == "_rect_scan" else ".py"))


def build_directory():
    digest = hashlib.sha256()
    for source in [Path(__file__), PACKAGE.parent / "build_resolver.py",
                   *(source_path(name) for name in MODULES)]:
        digest.update(source.read_bytes().replace(b"\r\n", b"\n"))
    abi = SUFFIX.rsplit(".", 1)[0]
    return PACKAGE / "prebuilt" / f"resolver-{digest.hexdigest()[:16]}{abi}"


def activate(search_path, *, required):
    directory = build_directory()
    if not all((directory / (name + SUFFIX)).is_file() for name in MODULES):
        if required:
            raise ImportError("Build the solver for this interpreter with scripts/build_resolver.py")
        return False
    search_path.insert(0, str(directory))
    return True
