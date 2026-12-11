"""Compile an optional local training or PGO variant from the audited standard build."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys

import backend
from clean_install import atomically_write_json, digest, native_environment, read_toolchain

PROJECT = Path(__file__).resolve().parents[1]
CPU_STAGE = "Lift and compile authorized CPU modules"
LINK_STAGE = "Compile the generic runtime and link the new executable"


def build(standard, descriptor, output, profile):
    backend.check_idle()
    standard = standard.resolve(strict=True)
    output = output.resolve()
    if output.is_relative_to(standard) or output.exists():
        raise ValueError("Choose a new variant directory outside the standard installation.")
    outputs = json.loads((standard / "checkpoints.json").read_text(encoding="utf-8"))
    for stage in (CPU_STAGE, LINK_STAGE):
        for path, expected in outputs[stage]["outputs"].items():
            if digest(standard / path) != expected:
                raise ValueError(f"Standard checkpoint failed verification: {path}.")
    settings = json.loads((standard / "source-install.json").read_text(encoding="utf-8"))
    if digest(descriptor) != settings["descriptor_sha256"]:
        raise ValueError("Use the same verified toolchain descriptor as the standard installation.")
    tools = read_toolchain(descriptor)
    environment = native_environment(tools)
    prepared = standard / "game-input/prepared"
    game = backend.validate(prepared if prepared.is_dir() else Path(settings["source"]))
    if game["kind"] != "dump":
        raise ValueError("The source installation has no verified ExeFS.")
    exefs = Path(game["exefs"])
    source = standard / "cpu/generated"
    build = output / "cpu"
    build.mkdir(parents=True)
    shutil.copyfile(standard / "cpu/module_table.inc", build / "module_table.inc")
    sys.path.insert(0, str(PROJECT / "scripts"))
    from build_lifted_r3 import detect_host_march
    host_march, _ = detect_host_march(tools["ClangCl"])
    command = [sys.executable, "-B", PROJECT / "scripts/build_lifted_r3.py", "--clang-cl", tools["ClangCl"],
               "--recomp-include", tools["Lifter"] / "include", "--lift-root", source, "--cold-base",
               standard / "cpu/objects", "--out", build / "objects", "--opt", "/O2",
               "--march", host_march, "--jobs", "1"]
    command.extend(["--pgo-gen"] if profile is None else ["--pgo-use", profile])
    subprocess.run(list(map(str, command)), env=environment, check=True)
    backend.check_idle()
    link = [tools["PowerShell"], "-NoProfile", "-File", PROJECT / "launcher/build_native.ps1",
            "-NxrtCheckout", tools["Nxrt"], "-Media", tools["Media"], "-GraphicsSources", tools["Graphics"],
            "-Validator", tools["Validator"], "-ClangCl", tools["ClangCl"], "-ExeFs", exefs, "-CpuOutput", build,
            "-Output", output / "link", "-VerifiedGenericRuntime", standard / "link/nxrt",
            "-HostMarch", host_march]
    if profile is None:
        link.append("-ProfileInstrumentation")
    subprocess.run(list(map(str, link)), env=environment, check=True)
    executable = output / "link/native/xc3.exe"
    result = {"scope": "training" if profile is None else "experimental PGO variant",
              "executable": str(executable), "sha256": digest(executable),
              "standard_objects_receipt_sha256": outputs[CPU_STAGE]["outputs"][str(Path("cpu/objects/build_manifest.json"))],
              "local_profile_sha256": digest(profile) if profile else None}
    atomically_write_json(output / "PROFILE_VARIANT.json", result)
    print(json.dumps(result))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("standard", "descriptor", "output"):
        cli.add_argument("--" + name, type=Path, required=True)
    cli.add_argument("--profile", type=Path)
    args = cli.parse_args()
    build(args.standard, args.descriptor.resolve(strict=True), args.output, args.profile.resolve(strict=True) if args.profile else None)
