#!/usr/bin/env python3
"""Translate offline shader candidates in restartable, integrity-checked batches."""
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from stage_r4_candidate import read_rows, sha256, VALID_STATUS

KEY = re.compile(r"[a-f0-9]{16}\Z")
BATCH_SIZE = 256


def safe_shader_jobs():
    """Return bounded worker count for lightweight shader translation and spirv-val."""
    override = os.environ.get("OUROBOROS_SHADER_JOBS", "").strip()
    if override.isdigit() and int(override) >= 1:
        return min(16, int(override))
    cpus = os.cpu_count() or 4
    return min(8, max(2, cpus // 2 if cpus >= 8 else cpus))


def tool_digest(exe):
    files = [file for file in exe.parent.iterdir() if file.is_file() and file.suffix.lower() in (".dll", ".json")]
    files.append(exe)
    return {file.name: sha256(file) for file in sorted(files)}


def manifest_rows(source):
    manifest = source / "manifest.tsv"
    with manifest.open(encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file, delimiter="\t")
        columns = reader.fieldnames
        rows = {}
        for row in reader:
            key = row["code_sha1_16"]
            if not KEY.fullmatch(key) or key in rows:
                raise ValueError(f"duplicate or invalid input shader key: {key}")
            if row["code_file"] != f"code_{key}.bin" or row["ctrl_file"] != f"ctrl_{key}.bin":
                raise ValueError(f"invalid shader pair paths: {key}")
            with (source / row["code_file"]).open("rb") as stream:
                if hashlib.file_digest(stream, "sha1").hexdigest()[:16] != key:
                    raise ValueError(f"input code digest differs: {key}")
            rows[key] = row
    return columns, rows


def cache_id(items, columns, source, tool_ids):
    files = {}
    for key, row in items:
        for field in ("code_file", "ctrl_file"):
            name = row[field]
            files[name] = sha256(source / name)
    record = {"rows": items, "columns": columns, "input_digests": files, "translator": tool_ids, "vulkan": "1.3"}
    return hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest()


def verify_batch(path, keys):
    receipt = json.loads((path / "complete.json").read_text(encoding="utf-8"))
    header, rows = read_rows(path)
    if rows.keys() != keys or receipt["results"] != sha256(path / "results.tsv"):
        raise ValueError(f"cached shader translation manifest differs: {path.name}")
    modules = receipt["modules"]
    statuses = {key: dict(zip(header.split("\t"), line.split("\t")))["status"] for key, line in rows.items()}
    if modules.keys() != {key for key, status in statuses.items() if status in VALID_STATUS}:
        raise ValueError(f"cached shader outputs do not match success statuses: {path.name}")
    for key, digest in modules.items():
        spv = path / f"{key}.spv"
        if sha256(spv) != digest:
            raise ValueError(f"cached shader SPIR-V digest differs: {key}")
    return header, rows, modules


def publish_batch(staging, destination):
    for attempt in range(6):
        try:
            staging.rename(destination)
            return
        except PermissionError:
            if destination.exists() or attempt == 5:
                raise
            time.sleep(0.25 * (attempt + 1))


def batch(source, out, items, columns, identity, translator, validator, reuse):
    dest = out / "batches" / identity
    keys = {key for key, _ in items}
    if dest.is_dir():
        return (*verify_batch(dest, keys), dest)
    if reuse is not None:
        cache = reuse / "batches" / identity
        if cache.is_dir():
            return (*verify_batch(cache, keys), cache)
    with tempfile.TemporaryDirectory(prefix=".translate-", dir=out) as tmp:
        scratch = Path(tmp)
        inputs, results = scratch / "inputs", scratch / "results"
        inputs.mkdir()
        results.mkdir()
        with (inputs / "manifest.tsv").open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, columns, delimiter="\t", lineterminator="\n")
            writer.writeheader()
            for _, row in items:
                writer.writerow(row)
                for field in ("code_file", "ctrl_file"):
                    name = row[field]
                    shutil.copyfile(source / name, inputs / name)
        jobs = safe_shader_jobs()
        command = [str(translator), "--batch", str(inputs), "--out", str(results),
                   "--jobs", str(jobs), "--target-env", "vulkan1.3", "--spirv-val", str(validator)]
        with (results / "translation.log").open("wb") as log:
            process = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT)
        if process.returncode:
            shutil.copyfile(results / "translation.log", out / f"failed-{identity}.log")
            process.check_returncode()
        header, rows = read_rows(results)
        if rows.keys() != keys:
            raise ValueError("translator results differ from requested batch")
        fields = header.split("\t")
        to_validate = []
        for key, line in rows.items():
            metadata = dict(zip(fields, line.split("\t")))
            if metadata["status"] not in VALID_STATUS:
                continue
            to_validate.append((key, results / f"{key}.spv"))

        def validate_module(item):
            key, shader = item
            subprocess.run([str(validator), "--target-env", "vulkan1.3", str(shader)], check=True)
            return key, sha256(shader)

        modules = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
            for key, digest in pool.map(validate_module, to_validate):
                modules[key] = digest
        receipt = {"results": sha256(results / "results.tsv"), "modules": modules}
        (results / "complete.json").write_text(json.dumps(receipt, sort_keys=True), encoding="utf-8")
        publish_batch(results, dest)
    return (*verify_batch(dest, keys), dest)


def _plan_with_total(source, rows, columns, tools, roots):
    remaining = dict(rows)
    cached = []
    for root in roots:
        for path in sorted((root / "batches").glob("*/complete.json")):
            _, existing = read_rows(path.parent)
            if existing.keys() <= remaining.keys():
                items = [(key, remaining[key]) for key in sorted(existing)]
                identity = cache_id(items, columns, source, tools)
                if identity == path.parent.name:
                    cached.append((items, identity))
                    for key in existing:
                        del remaining[key]
    total_batches = len(cached) + math.ceil(len(remaining) / BATCH_SIZE)

    def iterate():
        yield from cached
        ordered = sorted(remaining.items())
        for offset in range(0, len(ordered), BATCH_SIZE):
            items = ordered[offset:offset + BATCH_SIZE]
            yield items, cache_id(items, columns, source, tools)

    return total_batches, iterate()


def planned_batches(source, rows, columns, tools, roots):
    _, iterator = _plan_with_total(source, rows, columns, tools, roots)
    return iterator


def retain_batch(out, cache, identity, modules):
    """Keep an imported receipt with locally owned modules so resume needs no old checkout."""
    if cache.parent == out / "batches":
        return
    with tempfile.TemporaryDirectory(prefix=".retain-", dir=out) as scratch:
        owned = Path(scratch) / identity
        owned.mkdir()
        for name in ("results.tsv", "complete.json"):
            shutil.copyfile(cache / name, owned / name)
        for key in modules:
            name = f"{key}.spv"
            try:
                os.link(out / name, owned / name)
            except OSError:
                shutil.copyfile(out / name, owned / name)
        publish_batch(owned, out / "batches" / identity)


def translate(source, out, translator, validator, required=None, reuse=None, check=lambda: None):
    out.mkdir(parents=True, exist_ok=True)
    (out / "batches").mkdir(exist_ok=True)
    columns, rows = manifest_rows(source)
    if required is not None:
        rows = {key: row for key, row in rows.items() if key in required}
    if not rows:
        raise ValueError("no shader candidates in manifest")
    tools = {"translator": tool_digest(translator), "validator": sha256(validator)}
    collected = {}
    expected_header = None
    roots = (out,) if reuse is None else (out, reuse)
    total_batches, batches = _plan_with_total(source, rows, columns, tools, roots)
    for index, (items, identity) in enumerate(batches, 1):
        check()
        header, ledger, modules, cache = batch(source, out, items, columns, identity, translator, validator, reuse)
        print(f"Batch {index}/{total_batches}: {identity} {len(ledger)} inputs, {len(modules)} validated", flush=True)
        if expected_header is not None and expected_header != header:
            raise ValueError("translator batches use different result schemas")
        expected_header = header
        millis = header.split("\t").index("ms")
        for key, row in ledger.items():
            fields = row.split("\t")
            fields[millis] = "0.0"  # Timing stays in the original batch ledger and log.
            collected[key] = "\t".join(fields)
        for key, digest in modules.items():
            target = out / f"{key}.spv"
            if target.is_file() and sha256(target) == digest:
                continue
            temporary = target.with_suffix(".tmp")
            source_module = cache / target.name
            if cache.parent == out / "batches":
                try:
                    os.link(source_module, temporary)
                except OSError:
                    shutil.copyfile(source_module, temporary)
            else:
                shutil.copyfile(source_module, temporary)
            temporary.replace(target)
        retain_batch(out, cache, identity, modules)
    check()
    pending = out / "results.tsv.tmp"
    pending.write_text(expected_header + "\n" + "\n".join(collected[key] for key in sorted(collected)) + "\n",
                       encoding="utf-8", newline="\n")
    pending.replace(out / "results.tsv")
    (out / "TRANSLATOR_IDENTITY.json").write_text(json.dumps(tools, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "out", "translator", "validator"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    translate(args.source.resolve(strict=True), args.out.resolve(), args.translator.resolve(strict=True),
              args.validator.resolve(strict=True))


if __name__ == "__main__":
    main()
