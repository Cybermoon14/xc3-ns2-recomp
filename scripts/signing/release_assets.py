"""Public-key approval and release verification. This tool never opens a private key."""
from __future__ import annotations

import argparse
import ast
import base64
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "launcher"))
import qol_transaction as Tx
import qol_update as U
from package_qol import index, unsupported_removals

WORKER = "launcher/qol_update.py"
FULL_NAME = "xc3-ns2-recomp-{tag}-windows-x64.zip"
DELTA_NAME = "xc3-ns2-recomp-{tag}-launcher-update.zip"
PENDING = U.SIGNATURE + ".pending"
PEM_SECRET = re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")


def der(tag, data):
    size = len(data)
    if size < 128:
        length = bytes([size])
    else:
        encoded = size.to_bytes((size.bit_length() + 7) // 8, "big")
        length = bytes([0x80 | len(encoded)]) + encoded
    return bytes([tag]) + length + data


def spki_sha256(parts):
    if not isinstance(parts, (tuple, list)) or len(parts) != 2 or not all(type(x) is str for x in parts):
        raise ValueError("Expected only public RSA modulus and exponent.")
    n, e = [base64.b64decode(x, validate=True) for x in parts]
    if not (384 <= len(n) <= 512 and n[0] >= 0x80 and int.from_bytes(n, "big") & 1 and e == b"\x01\x00\x01"):
        raise ValueError("Expected an RSA 3072–4096-bit public key with exponent 65537.")
    rsa = der(0x30, der(0x02, b"\x00" + n) + der(0x02, e))
    rsa_identifier = bytes.fromhex("300d06092a864886f70d0101010500")
    return hashlib.sha256(der(0x30, rsa_identifier + der(0x03, b"\x00" + rsa))).hexdigest()


def trust_assignment(source):
    tree = ast.parse(source)
    assignments = [node for node in tree.body if isinstance(node, ast.Assign) and len(node.targets) == 1
                   and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "TRUSTED_KEYS"]
    if len(assignments) != 1:
        raise ValueError("The updater must contain one literal public trust map.")
    return assignments[0]


def embedded_keys(source):
    keys = ast.literal_eval(trust_assignment(source).value)
    if not isinstance(keys, dict) or len(keys) > 4:
        raise ValueError("Unexpected updater trust map.")
    for key_id, parts in keys.items():
        if key_id != "ouroboros-" + spki_sha256(parts)[:24]:
            raise ValueError("Updater trust map has an invalid publisher key ID.")
    return keys


def validate_fingerprint(fingerprint):
    if not isinstance(fingerprint, str) or not U.HEX.fullmatch(fingerprint):
        raise ValueError("Enter the full lowercase SHA-256 fingerprint shown by the owner terminal.")


def approve_public(public, fingerprint, target):
    validate_fingerprint(fingerprint)
    supplied = U.parse(public.read_bytes())
    if not isinstance(supplied, dict) or set(supplied) != {"algorithm", "key_id", "sha256", "modulus", "exponent"}:
        raise ValueError("Expected the public JSON exported by the owner tool.")
    pair = (supplied["modulus"], supplied["exponent"])
    calculated = spki_sha256(pair)
    key_id = "ouroboros-" + calculated[:24]
    if (calculated != fingerprint or supplied["sha256"] != fingerprint or supplied["key_id"] != key_id
            or supplied["algorithm"] != "rsa-pkcs1-sha256"):
        raise ValueError("Public-key fingerprint or key ID differs from owner approval.")
    source = target.read_text(encoding="utf-8")
    keys = embedded_keys(source)
    if key_id in keys:
        if keys[key_id] != pair:
            raise ValueError("Approved key ID collides with existing trust.")
        return key_id
    if len(keys) >= 4:
        raise ValueError("Retire obsolete keys in a separately reviewed trust change.")
    if keys and pair in keys.values():
        raise ValueError("The public key already exists under another ID.")
    keys[key_id] = pair
    node = trust_assignment(source)
    lines = source.splitlines(keepends=True)
    lines[node.lineno - 1:node.end_lineno] = [
        "TRUSTED_KEYS = {\n",
        *(f"    {key!r}: ({values[0]!r}, {values[1]!r}),\n" for key, values in sorted(keys.items())),
        "}\n",
    ]
    Tx.atomic_data(target, data="".join(lines).encode("utf-8"))
    return key_id


def require_key(keys, expected):
    validate_fingerprint(expected)
    matching = [(key_id, parts) for key_id, parts in keys.items() if spki_sha256(parts) == expected]
    if len(matching) != 1:
        raise ValueError("The approved production public key is not embedded in this launcher.")
    return dict(matching)


def build_version(raw):
    data = U.parse(raw)
    if not isinstance(data, dict) or not isinstance(data.get("launcher_version"), str):
        raise ValueError("Missing launcher build version.")
    return data, data["launcher_version"]


def reject_new_private(name, payload):
    path = Path(name)
    forbidden = {"launcher.user.json", "launcher.paths.json", "ouroboros-install.json", "toolchain.local.json",
                 "contexto_transferencia_atual.md", "boot.log", ".env", "id_rsa", "id_ed25519",
                 "publisher-key.encrypted.pk8", "xc3.exe"}
    private_extensions = {".pk8", ".pfx", ".p12", ".pem", ".key", ".keys", ".pvk", ".log", ".dmp",
                          ".sav", ".nup", ".nso", ".nca", ".xci", ".nsp", ".ard", ".arh", ".obj", ".profdata", ".spv"}
    if (path.name.casefold() in forbidden or path.suffix.casefold() in private_extensions
            or PEM_SECRET.search(payload)):
        raise ValueError(f"Private or generated content rejected: {name}")


def inspect_release(directory, baseline, baseline_sha, fingerprint):
    directory = U.canonical(directory)
    baseline = U.canonical(baseline)
    if not U.HEX.fullmatch(baseline_sha) or U.digest(baseline) != baseline_sha:
        raise ValueError("The published baseline ZIP failed the expected SHA-256 check.")
    raw = U.child(directory, U.MANIFEST).read_bytes()
    top = U.parse(raw)
    if not isinstance(top, dict) or not isinstance(top.get("version"), str) or not top["version"].startswith("v"):
        raise ValueError("The manifest must identify a release tag.")
    data = U.manifest(raw, top["version"])
    scope = data["compatibility"]["scope"]
    files = {asset["kind"]: asset for asset in data["assets"]}
    if scope == U.RUNTIME_COMPAT_SCOPE:
        if len(data["assets"]) != 1 or set(files) != {"full"}:
            raise ValueError("Expected exactly one full ZIP for a launcher+runtime release.")
        expected = {"full": FULL_NAME.format(tag=data["version"])}
        asset = files["full"]
        path = U.child(directory, asset["name"])
        if asset["name"] != expected["full"] or path.stat().st_size != asset["size"] or U.digest(path) != asset["sha256"]:
            raise ValueError("The full payload failed its signed size or SHA-256 check.")
        with zipfile.ZipFile(baseline) as previous, zipfile.ZipFile(directory / expected["full"]) as archive:
            _, previous_version = build_version(previous.read("BUILD_INFO.json"))
            build, target_version = build_version(archive.read("BUILD_INFO.json"))
            if (data["version"] != f"v{target_version}" or build.get("source_commit") != data["source_commit"]
                    or build.get("production_signing_configured") is not True
                    or U.version_key(previous_version) >= U.version_key(target_version)):
                raise ValueError("Wrong source version, missing production trust, or attempted downgrade.")
            if asset["from"] != [f"v{previous_version}"]:
                raise ValueError("The signed asset route disagrees on the baseline version.")
            checked_key = require_key(embedded_keys(archive.read(WORKER)), fingerprint)
            if embedded_keys((ROOT / WORKER).read_bytes()) != embedded_keys(archive.read(WORKER)):
                raise ValueError("Source and packaged trust maps differ.")
            new = index(archive)
            for name, _, _ in new.values():
                if Path(name).suffix.casefold() in {".pk8", ".pfx", ".p12", ".pvk"}:
                    raise ValueError(f"The full portable ZIP contains a private key container: {name}")
                if not name.startswith("toolchain/"):
                    reject_new_private(name, archive.read(name))
            internal = archive.read("SHA256SUMS.txt").decode("utf-8").splitlines()
            declared = dict()
            for line in internal:
                identity, name = line.split("  ", 1)
                if name in declared:
                    raise ValueError("Duplicate packaged checksum entry.")
                declared[name] = identity
            if declared != {name: digest for name, _, digest in new.values() if name != "SHA256SUMS.txt"}:
                raise ValueError("The full portable ZIP internal checksum list is inconsistent.")
        return raw, data, checked_key, [expected["full"]]
    if len(data["assets"]) != 2 or set(files) != {"full", "incremental"}:
        raise ValueError("Expected exactly one full ZIP and one launcher delta ZIP.")
    expected = {"full": FULL_NAME.format(tag=data["version"]), "incremental": DELTA_NAME.format(tag=data["version"])}
    for kind, asset in files.items():
        path = U.child(directory, asset["name"])
        if asset["name"] != expected[kind] or path.stat().st_size != asset["size"] or U.digest(path) != asset["sha256"]:
            raise ValueError(f"The {kind} payload failed its signed size or SHA-256 check.")
    with (zipfile.ZipFile(baseline) as previous, zipfile.ZipFile(directory / expected["full"]) as archive,
          zipfile.ZipFile(directory / expected["incremental"]) as delta):
        _, previous_version = build_version(previous.read("BUILD_INFO.json"))
        build, target_version = build_version(archive.read("BUILD_INFO.json"))
        if (data["version"] != f"v{target_version}" or build.get("source_commit") != data["source_commit"]
                or build.get("production_signing_configured") is not True
                or U.version_key(previous_version) >= U.version_key(target_version)):
            raise ValueError("Wrong source version, missing production trust, or attempted downgrade.")
        checked_key = require_key(embedded_keys(archive.read(WORKER)), fingerprint)
        if embedded_keys((ROOT / WORKER).read_bytes()) != embedded_keys(archive.read(WORKER)):
            raise ValueError("Source and packaged trust maps differ.")
        old, new, patch = index(previous), index(archive), index(delta)
        if any(Path(name).suffix.casefold() in {".pk8", ".pfx", ".p12", ".pvk"} for name, _, _ in new.values()):
            raise ValueError("The full portable ZIP contains a private key container.")
        if unsupported_removals(old, new):
            raise ValueError("Released files would be removed by a schema 1 update.")
        base = [f"v{previous_version}"]
        records = [record for record in files["full"]["files"]]
        if files["full"]["from"] != base or files["incremental"]["from"] != base or files["incremental"]["files"] != records:
            raise ValueError("The signed asset routes disagree on their exact version base or replacements.")
        delta_keys = {record["path"].casefold() for record in records}
        if patch.keys() != delta_keys or delta_keys != {key for key, value in new.items() if old.get(key) != value}:
            raise ValueError("The delta does not describe exactly the files changed against the published baseline.")
        for row in records:
            key = row["path"].casefold()
            wanted = row["path"], row["size"], row["sha256"]
            if new.get(key) != wanted or patch.get(key) != wanted or row["previous"] != (old[key][2] if key in old else None):
                raise ValueError(f"Managed file identity differs: {row['path']}")
            reject_new_private(row["path"], archive.read(row["path"]))
        internal = archive.read("SHA256SUMS.txt").decode("utf-8").splitlines()
        declared = dict()
        for line in internal:
            identity, name = line.split("  ", 1)
            if name in declared:
                raise ValueError("Duplicate packaged checksum entry.")
            declared[name] = identity
        if declared != {name: digest for name, _, digest in new.values() if name != "SHA256SUMS.txt"}:
            raise ValueError("The full portable ZIP internal checksum list is inconsistent.")
    return raw, data, checked_key, list(expected.values())


def checksum_list(directory, payload_names):
    return "".join(f"{U.digest(U.child(directory, filename))}  {filename}\n" for filename in
                   (*payload_names, U.MANIFEST, U.SIGNATURE))


def seal(directory, baseline, baseline_sha, fingerprint):
    directory = U.canonical(directory)
    raw, data, keys, payloads = inspect_release(directory, baseline, baseline_sha, fingerprint)
    target = U.child(directory, U.SIGNATURE)
    pending = U.child(directory, PENDING)
    if target.exists() and pending.exists():
        raise ValueError("An existing final signature will not be replaced.")
    signature = (target if target.exists() else pending).read_bytes()
    U.authenticate(raw, signature, keys)
    if U.child(directory, U.MANIFEST).read_bytes() != raw:
        raise ValueError("Manifest changed during signing verification.")
    if not target.exists():
        pending.rename(target)
    Tx.atomic_data(U.child(directory, "SHA256SUMS.txt"), data=checksum_list(directory, payloads).encode("ascii"))
    return data["version"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    add = commands.add_parser("embed-public")
    add.add_argument("public_key", type=Path)
    add.add_argument("fingerprint")
    key = commands.add_parser("key-check")
    key.add_argument("fingerprint")
    for name in ("preflight", "seal", "verify"):
        sub = commands.add_parser(name)
        sub.add_argument("directory", type=Path)
        sub.add_argument("baseline", type=Path)
        sub.add_argument("baseline_sha")
        sub.add_argument("fingerprint")
    args = parser.parse_args()
    try:
        if args.action == "embed-public":
            result = {"key_id": approve_public(U.canonical(args.public_key), args.fingerprint, ROOT / WORKER)}
        elif args.action == "key-check":
            keys = require_key(embedded_keys((ROOT / WORKER).read_bytes()), args.fingerprint)
            result = {"key_id": next(iter(keys))}
        elif args.action == "seal":
            result = {"version": seal(args.directory, args.baseline, args.baseline_sha, args.fingerprint), "signed": True}
        else:
            raw, data, keys, payloads = inspect_release(args.directory, args.baseline, args.baseline_sha, args.fingerprint)
            result = {"version": data["version"], "manifest_sha256": hashlib.sha256(raw).hexdigest(),
                      "key_id": next(iter(keys)), "signed": args.action == "verify"}
            if args.action == "verify":
                U.authenticate(raw, U.child(args.directory, U.SIGNATURE).read_bytes(), keys)
                if U.child(args.directory, "SHA256SUMS.txt").read_bytes() != checksum_list(args.directory, payloads).encode("ascii"):
                    raise ValueError("Release checksum list is inconsistent.")
        print(json.dumps(result))
    except (ValueError, OSError, KeyError, TypeError, SyntaxError, zipfile.BadZipFile) as error:
        parser.exit(1, f"Release verification failed: {error}\n")


if __name__ == "__main__":
    main()
