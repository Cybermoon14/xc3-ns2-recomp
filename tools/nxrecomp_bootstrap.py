"""Run the verified nxrecomp source in an isolated installer Python process."""
import importlib
import importlib.util
import json
from pathlib import Path
import runpy
import sys


DEPENDENCIES = ("capstone", "lz4.block", "zstandard", "PIL.Image")
WORKERS = ("build_inputs", "build_shaders", "m4_relocations", "stage_m4_content",
           "prepare_controller_prompts", "lift_sdk_extra_entries")


def bind_lifter(root):
    root = root.resolve(strict=True)
    package = root / "nxrecomp"
    entry = package / "__init__.py"
    if not entry.is_file() or not (package / "__main__.py").is_file():
        raise ValueError("The verified lifter directory is missing nxrecomp/__init__.py or nxrecomp/__main__.py.")
    spec = importlib.util.find_spec("nxrecomp")
    if spec is not None and (not spec.origin or Path(spec.origin).resolve() != entry.resolve()):
        raise ImportError(f"An unexpected nxrecomp package is already visible: {spec.origin}.")
    # Windows spawn workers inherit this explicit path. Keep bundled libraries first.
    sys.path.append(str(root))
    importlib.import_module("nxrecomp")


def preflight():
    root = Path(__file__).resolve().parents[1]
    sys.path.extend(str(root / directory) for directory in ("launcher", "tools"))
    modules = (*DEPENDENCIES, "nxrecomp.__main__", "nxrecomp.program", "nxrecomp.nso", *WORKERS)
    origins = {}
    for name in modules:
        try:
            origins[name] = importlib.import_module(name).__file__
        except (ImportError, OSError) as exc:
            raise ImportError(f"{name}: {exc}") from exc
    print(json.dumps({"python": sys.executable, "isolated": bool(sys.flags.isolated),
                      "paths": sys.path, "modules": origins}), flush=True)


def main():
    root = Path(sys.argv[1])
    args = sys.argv[2:]
    try:
        bind_lifter(root)
        if args == ["--preflight"]:
            preflight()
            return
        sys.argv = [str(root / "nxrecomp" / "__main__.py"), *args]
        runpy.run_module("nxrecomp", run_name="__main__", alter_sys=True)
    except (ImportError, OSError, ValueError) as exc:
        prefix = "Python dependency preflight" if args == ["--preflight"] else "nxrecomp"
        print(f"{prefix}: {exc}", file=sys.stderr, flush=True)
        sys.exit(2)


if __name__ == "__main__":
    main()
