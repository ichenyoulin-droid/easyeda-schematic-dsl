"""Build the bundled C solver for Windows CPython with Cython 3 and MinGW GCC."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile

# A requested rebuild must also work when no matching extension exists yet.
sys.path.insert(0, str(Path(__file__).resolve().parent / "schematic_dsl"))
from _solver_build import MODULES, SUFFIX, build_directory, source_path


def main():
    if sys.platform != "win32":
        raise SystemExit("This prototype builds with Windows CPython and MinGW GCC.")
    target = build_directory()
    if target.exists():
        print(target)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory(dir=target.parent) as stage:
        ready = Path(stage) / "extensions"
        ready.mkdir()
        def compile_module(name):
            source = source_path(name)
            generated = Path(work) / (name + ".c")
            subprocess.run([sys.executable, "-B", "-m", "cython", "-3",
                            "-X", "annotation_typing=False", "-X", "binding=True",
                            "--module-name", "schematic_dsl." + name,
                            "-o", str(generated), str(source)], check=True)
            subprocess.run([os.environ.get("CC", "gcc"), "-shared", "-O3", "-ffp-contract=off",
                            "-I" + sysconfig.get_path("include"), str(generated),
                            str(Path(sys.base_prefix) / "libs" / f"python{sys.version_info.major}{sys.version_info.minor}.lib"),
                            "-o", str(ready / (name + SUFFIX))], check=True)
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(compile_module, MODULES))
        try:
            ready.rename(target)
        except FileExistsError:
            if not all((target / (name + SUFFIX)).is_file() for name in MODULES):
                raise
    print(target)


if __name__ == "__main__":
    main()
