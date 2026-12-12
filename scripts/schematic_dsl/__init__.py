"""Objects, pin connections and relative placement for EasyEDA folder schematics."""

import os as _os

from ._solver_build import activate as _activate

_backend = _os.environ.get("SCHEMATIC_RESOLVER", "auto")
_use_c_resolver = _backend in ("auto", "c") and _activate(__path__, required=_backend == "c")

from .drawing import ground, label, power, custom
from .geometry import DOWN, LEFT, OUTWARD, RIGHT, UP
from .layout import Sheet
from .library import Library
from .project import Project
from .reportlab_canvas import SymbolCanvas
from .verify import verify_protel2

__all__ = [
    "Sheet",
    "Project",
    "Library",
    "SymbolCanvas",
    "ground",
    "power",
    "custom",
    "label",
    "DOWN",
    "LEFT",
    "OUTWARD",
    "RIGHT",
    "UP",
    "verify_protel2",
]
