"""Reconcile generated shader identities against the XC3 3.0.0 reference fingerprints."""

from dataclasses import dataclass
import csv
import json
import re
import struct
import sys
from pathlib import Path

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from stage_r4_candidate import HASH, VALID_STATUS, sha256
from translate_r4_incremental import manifest_rows

REFERENCE = Path(__file__).resolve().parents[1] / "launcher/shader-reference-r4.tsv"
REFERENCE_SHA256 = "feb26295dfed384bedf59381b84c728f0aaaaa7ed9c14e6e49e6a7ca481a3002"
EXCLUSIONS = REFERENCE.with_name("shader-reference-exclusions.json")
EXCLUSIONS_SHA256 = "29790b5e5852897b5bc8585807bb3c43daade51aaf032f7476095509e089e613"
STAGES = ("vertex", "tess_control", "tess_eval", "geometry", "fragment", "compute")
DIGEST = re.compile(r"[0-9a-f]{64}\Z")
COLUMNS = ("key", "stage", "code_sha256", "control_sha256")


@dataclass(frozen=True)
class ShaderIdentity:
    stage: str
    code_sha256: str
    control_sha256: str


def reference(path=REFERENCE, digest=REFERENCE_SHA256):
    if sha256(path) != digest:
        raise ValueError("Shader reference fingerprint file failed SHA-256 verification.")
    identities = {}
    with path.open(encoding="ascii", newline="") as file:
        reader = csv.DictReader(file, delimiter="\t")
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError("Unexpected shader reference format.")
        for row in reader:
            key, stage, code, control = (row[column] for column in COLUMNS)
            if (not HASH.fullmatch(key) or key in identities or stage not in STAGES
                    or not DIGEST.fullmatch(code) or not DIGEST.fullmatch(control)):
                raise ValueError(f"Invalid or duplicate reference shader: {key}.")
            identities[key] = ShaderIdentity(stage, code, control)
    if not identities:
        raise ValueError("Empty shader reference.")
    return identities


def required_reference(identities):
    """Keep every executable identity and reject only the proven legacy mispairs."""
    if sha256(EXCLUSIONS) != EXCLUSIONS_SHA256:
        raise ValueError("Shader exclusion evidence failed SHA-256 verification.")
    exclusions = json.loads(EXCLUSIONS.read_text(encoding="ascii"))
    excluded = exclusions.keys()
    if not excluded <= identities.keys():
        raise ValueError("Shader exclusions are outside the reference set.")
    required = {key: identity for key, identity in identities.items() if key not in excluded}
    for key, witness in exclusions.items():
        if (witness["classification"] != "legacy_hcps_control_run_mispair"
                or witness["code_owner"] not in required or witness["control_owner"] not in required
                or witness["code_owner"] == witness["control_owner"]
                or not DIGEST.fullmatch(witness["reference_spirv_sha256"])):
            raise ValueError(f"Invalid original-selector evidence for {key}.")
    return required


def reconcile(source, expected):
    _, rows = manifest_rows(source)
    missing = sorted(expected.keys() - rows.keys())
    unexpected = sorted(rows.keys() - expected.keys())
    mismatched = []
    for key in sorted(rows.keys() & expected.keys()):
        row = rows[key]
        actual = ShaderIdentity(row["stage"], sha256(source / row["code_file"]),
                                sha256(source / row["ctrl_file"]))
        if actual != expected[key]:
            mismatched.append(key)
    return {
        "required": len(expected), "extracted": len(rows),
        "matched": len(expected) - len(missing) - len(mismatched),
        "missing": missing, "unexpected": unexpected, "mismatched": mismatched,
    }


def spirv_stages(path):
    body = path.read_bytes()
    if len(body) < 20 or len(body) % 4 or body[:4] != b"\x03\x02\x23\x07":
        raise ValueError(f"Invalid SPIR-V module: {path.name}.")
    stages = set()
    offset = 20
    while offset < len(body):
        word, = struct.unpack_from("<I", body, offset)
        count, opcode = word >> 16, word & 0xFFFF
        if not count or offset + count * 4 > len(body):
            raise ValueError(f"Invalid SPIR-V instruction extent: {path.name}.")
        if opcode == 15:
            if count < 4:
                raise ValueError(f"Invalid SPIR-V entry point: {path.name}.")
            model, = struct.unpack_from("<I", body, offset + 4)
            stages.add(STAGES[model] if model < len(STAGES) else str(model))
        offset += count * 4
    return stages


def validated_rows(header, rows, directory, expected):
    status = header.split("\t").index("status")
    stage = header.split("\t").index("stage")
    validated = {}
    for key, row in rows.items():
        fields = row.split("\t")
        if fields[status] not in VALID_STATUS:
            continue
        identity = expected.get(key)
        if identity is not None:
            if fields[stage] != identity.stage or spirv_stages(directory / f"{key}.spv") != {identity.stage}:
                raise ValueError(f"SPIR-V stage differs from reference: {key}.")
            validated[key] = row
    missing = sorted(expected.keys() - validated.keys())
    if missing:
        raise ValueError(f"Shader translations are missing {len(missing)} required identities. First keys: {', '.join(missing[:8])}.")
    return validated
