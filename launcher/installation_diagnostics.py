"""Build an allowlisted, shareable installation diagnostic summary."""
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess

from clean_install import host_memory_gib
from maintenance import redact


def read_record(path, limit=32 * 2**20):
    try:
        with path.open("rb") as stream:
            raw = stream.read(limit + 1)
        if len(raw) <= limit:
            value = json.loads(raw)
            if isinstance(value, dict):
                return value
    except (OSError, ValueError):
        pass
    return {}


def clean_text(value):
    value = re.sub(r"https?://[^\s\"'<>]+", "<url>", str(value))
    value = re.sub(r"(?i)\\\\[^\\/\s]+\\[^\r\n\"'|<>;,]+", "<network-path>", value)
    value = re.sub(r"(?i)\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b", "<email>", value)
    value = re.sub(r"(?i)\b(?:authorization|bearer|secret|token|password|api[_-]?key|access[_-]?key)\b"
                   r"(?:\s*[:=]\s*|\s+)(?:bearer\s+)?[^\s,;]+", "<redacted>", value)
    return redact(value).replace("\x00", "")[:800]


def command_summary(command, install, release):
    result = []
    for raw in command if isinstance(command, list) else ():
        argument = str(raw)
        # Preserve replayable argument boundaries, flags, and known tool names.
        for marker, root in (("<INSTALL>", install), ("<LAUNCHER>", release)):
            for separator in ("\\", "/"):
                pattern = re.escape(str(root).replace("\\", separator))
                argument = re.sub(pattern + r"(?=[\\/]|$)", lambda _: marker, argument, flags=re.IGNORECASE)
        if re.search(r"(?i)(?:token|password|secret|key)=", argument):
            argument = "<redacted>"
        elif re.match(r"^(?:[A-Za-z]:[\\/]|\\\\)", argument):
            tool_name = Path(argument).name
            argument = f"<local>/{tool_name}" if tool_name in ("clang-cl.exe", "pwsh.exe", "python.exe",
                                                                "spirv-val.exe", "spirv_harness.exe") else "<local-path>"
        result.append(clean_text(argument))
    return result


def hardware():
    total, available = host_memory_gib()
    system = {"windows": platform.version(), "cpu": platform.processor() or "unavailable",
              "gpu": [], "ram_total_gib": total, "ram_available_gib": available}
    if os.name != "nt":
        return system
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                            r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            system["cpu"] = clean_text(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
    except OSError:
        pass
    shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        result = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command",
                                 "(Get-CimInstance Win32_VideoController).Name"], text=True, capture_output=True,
                                errors="replace", timeout=8, creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode == 0:
            system["gpu"] = [clean_text(line).strip() for line in result.stdout.splitlines() if line.strip()]
    except (OSError, subprocess.SubprocessError):
        pass
    return system


def diagnostics(install, release, ui_stage):
    install, release = install.resolve(), release.resolve()
    meta = read_record(release / "BUILD_INFO.json")
    preflight = read_record(install / "logs/compiler-preflight.json")
    nasm_preflight = read_record(install / "logs/nasm-preflight.json")
    descriptor = read_record(install / "_toolchain/toolchain.local.json")
    paths = descriptor.get("paths", {})
    sdk = re.search(r"\b10\.0\.\d+\.\d+\b", paths.get("SdkInclude", ""))
    crt = re.search(r"\b14\.\d+\.\d+\b", paths.get("VcInclude", ""))
    shard_log = read_record(install / "cpu/objects/build_failures.json")
    shard_failures = []
    for row in shard_log.get("failures", [])[:5]:
        output = str(row.get("output", ""))
        errors = re.findall(r"(?mi)^.*?\b(?:fatal error|error):\s*([^\r\n]+)", output)
        shard_failures.append({"module": clean_text(row.get("module")), "shard": clean_text(row.get("shard")),
                               "exit_code": row.get("exit_code"), "errors": [clean_text(item) for item in errors[:4]],
                               "command": command_summary(row.get("command"), install, release)})
    return {
        "release": meta.get("launcher_version", "development build"),
        "source_commit": meta.get("source_commit", "unavailable"),
        "system": hardware(),
        "destination_free_bytes": shutil.disk_usage(install if install.exists() else install.anchor).free,
        "compiler": clean_text((str(preflight.get("compiler_version") or "unavailable").splitlines() or ["unavailable"])[0]),
        "cpu_instruction_sets": preflight.get("cpu_features", []),
        "windows_sdk": sdk[0] if sdk else "unavailable",
        "msvc_crt": crt[0] if crt else "unavailable",
        "stage": clean_text(ui_stage),
        "checkpoint_stages": [clean_text(stage) for stage in read_record(install / "checkpoints.json")],
        "compiler_preflight_exit_code": preflight.get("exit_code"),
        "compiler_preflight_error": clean_text(preflight.get("error", "")),
        "compiler_preflight_command": command_summary(preflight.get("command"), install, release),
        "link_preflight_command": command_summary(preflight.get("link_command"), install, release),
        "link_preflight_exit_code": preflight.get("link_exit_code"),
        "nasm_preflight_status": clean_text(nasm_preflight.get("status", "")),
        "nasm_preflight_mode": clean_text(nasm_preflight.get("mode", "")),
        "nasm_preflight_version": clean_text(nasm_preflight.get("nasm_version", "")),
        "nasm_preflight_error": clean_text(nasm_preflight.get("error", "")),
        "failed_compiler_shards": shard_log.get("failed_count", 0),
        "unscheduled_compiler_shards": shard_log.get("unscheduled", 0),
        "compiler_failures": shard_failures,
    }
