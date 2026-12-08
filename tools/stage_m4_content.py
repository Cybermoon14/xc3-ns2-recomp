"""Stage and hash the selected Program 1 RomFS and AOC trees from the local NUP."""
import argparse
import csv
import hashlib
import io
import os
from pathlib import Path
import re
import sys
import tempfile

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

import zstandard

from audit_nup import DIR, NO_DIR, PACKAGE, TOC, Nup, require

UPGRADE = 0x010074F013263009
ADDONS = {0x010074F013263000 + n for n in (1, 2, 3, 4)}
CHUNK = 4 * 1024 * 1024
FIELDS = ("path", "source", "title_id", "status", "bytes", "offset", "detail")


class Extent(io.RawIOBase):
    def __init__(self, source, offset, size):
        super().__init__()
        self.remaining = size
        self.source = source
        source.seek(offset)

    def readable(self):
        return True

    def readinto(self, out):
        if not self.remaining:
            return 0
        size = self.source.readinto(memoryview(out)[:min(len(out), self.remaining)])
        require(size > 0, "truncated extent")
        self.remaining -= size
        return size


def segment(name):
    require(name not in ("", ".", "..") and not name.endswith((" ", ".")), "unsafe archive path")
    require(not re.search(r'[<>:"/\\|?*\x00-\x1f]', name), "unsafe archive path")
    require(not re.match(r"(?i)^(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(\.|$)", name),
            "reserved Windows path")
    return name


def walk(reader, root, prefix=(), seen=None):
    if seen is None:
        seen = set()
    require(root not in seen and len(prefix) <= 64, "directory cycle or excessive depth")
    seen.add(root)
    names = set()
    for node in reader.children(root):
        if node < reader.dirs:
            offset, length, *_ = DIR.unpack_from(reader.data, reader.dir_table + DIR.size * node)
            record = None
            name = reader.name(offset, length)
        else:
            record = reader.file_record(node)
            name = record["name"]
        component = segment(name)
        folded = component.casefold()
        require(folded not in names, "case-insensitive archive path collision")
        names.add(folded)
        path = (*prefix, component)
        if record is None:
            yield from walk(reader, node, path, seen)
        else:
            yield path, record


def transfer(source, record, destination, check=lambda: None):
    digest = hashlib.sha256()
    count = 0
    with Extent(source, record["offset"], record["stored_size"]) as raw:
        if record["codec"]:
            read = zstandard.ZstdDecompressor().stream_reader(raw, closefd=False)
        else:
            read = io.BufferedReader(raw)
        with read:
            while block := read.read(CHUNK):
                check()
                count += len(block)
                require(count <= record["size"], "decoded extent exceeds declared size")
                digest.update(block)
                destination.write(block)
            require(raw.remaining == 0, "encoded extent was not consumed")
    require(count == record["size"] and digest.hexdigest() == record["sha256"], "extent digest or size differs")


def stage(nup, target, receipt, check=lambda: None):
    require(not target.exists(), "staging target already exists")
    target.parent.mkdir(parents=True, exist_ok=True)
    receipt.parent.mkdir(parents=True, exist_ok=True)
    with nup.open("rb") as source, tempfile.TemporaryDirectory(dir=target.parent, prefix=".m4-") as temp:
        reader = Nup(source)
        output = Path(temp) / "content"
        output.mkdir()
        rows = []
        selected = set()
        for pkg in reader.packages():
            title = int(pkg["title_id"], 16)
            if title == 0x040074F013262001:
                root = PACKAGE.unpack_from(reader.data, TOC.size + PACKAGE.size * pkg["index"])[1]
                control, = (index for index, path in reader.dirs_under(root).items()
                            if path == "program/1/control")
                record, = (record for parts, record in walk(reader, control) if parts == ("control.nacp",))
                with (output / "control.nacp").open("xb") as dest:
                    transfer(source, record, dest, check)
                rows.append(("control.nacp", "NUP program/1/control", pkg["title_id"], "FOUND_IN_UPDATE",
                             record["size"], record["offset"], "SHA-256 and decoded size verified"))
            if title not in ADDONS | {UPGRADE}:
                continue
            require(title not in selected and pkg["kind"] == "addon", "ambiguous addon package")
            selected.add(title)
            romfs = PACKAGE.unpack_from(reader.data, TOC.size + PACKAGE.size * pkg["index"])[3]
            require(romfs != NO_DIR, "addon without canonical RomFS")
            mount = Path("aoc") / pkg["title_id"] / "romfs"
            print(f"Verifying {pkg['title_id']} -> {mount}", flush=True)
            for parts, record in walk(reader, romfs):
                relative = mount.joinpath(*parts)
                path = output / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                try:
                    with path.open("xb") as dest:
                        transfer(source, record, dest, check)
                except (ValueError, OSError, zstandard.ZstdError) as error:
                    raise ValueError(f"{pkg['title_id']} {relative}: {error}") from error
                rows.append((relative.as_posix(), "NUP RomFS", pkg["title_id"], "FOUND_IN_ADDON",
                             record["size"], record["offset"], "SHA-256 and decoded size verified"))
                if record["size"] > 1024**3:
                    print(f"Verified {relative}: {record['size']} bytes", flush=True)
        require(selected == ADDONS | {UPGRADE}, "incomplete addon set")
        require(all((output / "aoc" / f"{UPGRADE:016x}" / "romfs" / name).is_file() for name in ("bf3.arh", "bf3.ard")),
                "main data archives missing")
        if target.exists():
            raise FileExistsError(target)
        output.rename(target)
    with receipt.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(FIELDS)
        writer.writerows(rows)
    print(f"Verified {len(rows)} members and {sum(int(row[4]) for row in rows)} bytes", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nup", type=Path)
    parser.add_argument("destination", type=Path)
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    stage(args.nup, args.destination, args.receipt)


if __name__ == "__main__":
    main()
