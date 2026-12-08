"""Inventory a local NUP v1 and optionally stage verified ExeFS files.

Format: https://github.com/a55uka/nup/blob/meow/SPEC.md
No payload is written unless --stage-exefs is specified.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import sys
import tempfile

SUPER = struct.Struct("<4sHHQQ32sQQII16s32s")
TOC = struct.Struct("<4sI5Q")
PACKAGE = struct.Struct("<Q4I2BHIQI20s")
DIR = struct.Struct("<4IQ")
FILE = struct.Struct("<II3Q32sBBH12s")
KINDS = {0: "base", 1: "update", 2: "addon", 3: "addon_update", 4: "system"}
NO_DIR = 0xFFFFFFFF
MAX_TOC = 128 * 1024 * 1024
MAX_META = 16 * 1024 * 1024
MAX_EXEFS_FILE = 256 * 1024 * 1024
SAFE_BASENAME = re.compile(r"(main(?:\.npdm)?|rtld|sdk|subsdk[0-9]+|code\.bin)\Z")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def checked_read(stream, offset, count):
    stream.seek(offset)
    result = stream.read(count)
    require(len(result) == count, f"short read at 0x{offset:x}")
    return result


class Nup:
    def __init__(self, stream):
        self.stream = stream
        size = os.fstat(stream.fileno()).st_size
        fields = SUPER.unpack(checked_read(stream, 0, SUPER.size))
        magic, header_size, version, start, count, expected_hash, self.blob, declared_size, packages, flags, uuid, _ = fields
        require((magic, header_size, version, start, flags) == (b"NUP\x01", 128, 1, 128, 0), "unsupported NUP superblock")
        require(declared_size == size and count <= MAX_TOC, "invalid file length or TOC exceeds local limit")
        require(start + count <= self.blob <= size and self.blob % 16 == 0, "invalid blob offset")
        self.size = size
        self.data = checked_read(stream, start, count)
        require(len(self.data) >= TOC.size, "short TOC")
        require(hashlib.sha256(self.data).digest() == expected_hash, "TOC SHA-256 mismatch")
        magic, package_count, self.dirs, self.files, self.pool, pool_size, _ = TOC.unpack_from(self.data)
        require(magic == b"TOC\x01" and 0 < package_count == packages, "invalid TOC magic or package count")
        self.package_count = package_count
        self.dir_table = TOC.size + PACKAGE.size * packages
        self.file_table = self.dir_table + DIR.size * self.dirs
        self.child_table = self.file_table + FILE.size * self.files
        require(self.child_table <= self.pool <= len(self.data) - pool_size, "TOC tables exceed bounds")
        require((self.pool - self.child_table) % 4 == 0, "unaligned children array")
        self.slots = (self.pool - self.child_table) // 4
        self.pool_size = pool_size
        self.header = {"size": size, "toc_size": count, "toc_sha256": expected_hash.hex(),
                       "blob_offset": self.blob, "uuid": uuid.hex(), "directories": self.dirs,
                       "file_nodes": self.files, "package_count": packages}

    def name(self, offset, length):
        require(offset + length <= self.pool_size, "invalid name reference")
        return self.data[self.pool + offset:self.pool + offset + length].decode("utf-8")

    def children(self, index):
        require(index < self.dirs, "invalid directory node")
        _, _, start, count, _ = DIR.unpack_from(self.data, self.dir_table + DIR.size * index)
        require(start + count <= self.slots, "invalid child range")
        for slot in range(start, start + count):
            child, = struct.unpack_from("<I", self.data, self.child_table + 4 * slot)
            require(child < self.dirs + self.files, "invalid child node")
            yield child

    def file_record(self, node):
        require(self.dirs <= node < self.dirs + self.files, "expected file node")
        name_off, name_len, size, offset, length, digest, codec, flags, _, _ = FILE.unpack_from(
            self.data, self.file_table + FILE.size * (node - self.dirs))
        require(codec in (0, 1) and flags == 0, "unsupported file codec")
        if size:
            require(self.blob <= offset and offset % 16 == 0 and 0 < length <= self.size - offset,
                    "invalid file extent")
        else:
            require((offset, length, codec) == (0, 0, 0), "invalid empty extent")
        require(codec != 0 or size == length, "raw extent size mismatch")
        return {"name": self.name(name_off, name_len), "size": size, "offset": offset,
                "stored_size": length, "sha256": digest.hex(), "codec": codec}

    def metadata(self, offset, size):
        if not size:
            return {}
        require(self.blob <= offset <= self.size - size and size <= MAX_META, "invalid metadata offset or size")
        data = checked_read(self.stream, offset, size)
        fields = {4: "display_version", 5: "title", 6: "publisher"}
        result = {}
        pos = 0
        while pos < len(data):
            require(len(data) - pos >= 8, "truncated metadata record")
            kind, _, count = struct.unpack_from("<HHI", data, pos)
            pos += 8
            require(count <= len(data) - pos, "metadata record exceeds block")
            value = data[pos:pos + count]
            if kind in fields:
                result[fields[kind]] = value.decode("utf-8")
            if kind == 7:
                require(count == 32, "invalid metadata Build ID size")
                result["declared_main_build_id"] = value.hex()
            pos += count
        return result

    def romfs_counts(self, root):
        if root == NO_DIR:
            return None
        stack = [root]
        seen = set()
        count = 0
        size = 0
        while stack:
            index = stack.pop()
            require(index not in seen, "repeated directory in RomFS")
            seen.add(index)
            for node in self.children(index):
                if node < self.dirs:
                    stack.append(node)
                else:
                    size += self.file_record(node)["size"]
                    count += 1
        return {"files": count, "uncompressed_bytes": size}

    def dirs_under(self, root):
        pending = [root]
        paths = {root: ""}
        while pending:
            parent = pending.pop()
            for child in self.children(parent):
                if child < self.dirs:
                    require(child not in paths, "repeated directory in package")
                    offset, length, _, _, _ = DIR.unpack_from(
                        self.data, self.dir_table + DIR.size * child)
                    path = self.name(offset, length)
                    paths[child] = f"{paths[parent]}/{path}".lstrip("/")
                    pending.append(child)
        return paths

    def packages(self):
        for index in range(self.package_count):
            fields = PACKAGE.unpack_from(self.data, TOC.size + PACKAGE.size * index)
            title_id, root, exefs, romfs, version, kind, flags, _, _, offset, size, _ = fields
            require(kind in KINDS and flags in (0, 1), "unsupported package kind or flags")
            descendants = self.dirs_under(root)
            for directory in (exefs, romfs):
                require(directory == NO_DIR or directory in descendants,
                        "ExeFS/RomFS points outside its package tree")
            files = [] if exefs == NO_DIR else [
                self.file_record(node) for node in self.children(exefs) if node >= self.dirs]
            yield {"index": index, "title_id": f"{title_id:016x}", "kind": KINDS[kind],
                   "version_raw": version, "standalone_update": bool(flags & 1),
                   "metadata": self.metadata(offset, size), "romfs": self.romfs_counts(romfs),
                   "exefs_path": descendants.get(exefs),
                   "romfs_directories": {path: self.romfs_counts(node)
                                         for node, path in descendants.items()
                                         if path.rsplit("/", 1)[-1] == "romfs"},
                   "exefs": files}

    def verified_exefs(self, record):
        require(record["size"] <= MAX_EXEFS_FILE and record["stored_size"] <= MAX_EXEFS_FILE,
                "ExeFS file exceeds local size limit")
        body = checked_read(self.stream, record["offset"], record["stored_size"])
        if record["codec"]:
            import zstandard
            frame_size = zstandard.frame_content_size(body)
            require(frame_size == record["size"], "Zstd frame content size mismatch")
            try:
                body = zstandard.ZstdDecompressor(max_window_size=MAX_EXEFS_FILE // 1024).decompress(
                    body, max_output_size=record["size"], allow_extra_data=False)
            except zstandard.ZstdError as error:
                raise ValueError(f"invalid Zstd payload: {record['name']}") from error
        require(len(body) == record["size"] and hashlib.sha256(body).hexdigest() == record["sha256"],
                f"payload integrity mismatch: {record['name']}")
        return body


def describe_exefs(body):
    if body[:4] == b"NSO0" and len(body) >= 0x100:
        return {"format": "NSO0", "build_id": body[0x40:0x60].hex()}
    if body[:4] == b"META" and len(body) >= 0x80:
        start, length = struct.unpack_from("<II", body, 0x70)
        if length >= 0x18 and 0x80 <= start <= len(body) - length and body[start:start + 4] == b"ACI0":
            program_id, = struct.unpack_from("<Q", body, start + 0x10)
            return {"format": "NPDM", "program_id": f"{program_id:016x}"}
        return {"format": "META", "program_id": None}
    return {"format": "unknown"}


def audit(path, destination=None):
    with path.open("rb") as stream:
        nup = Nup(stream)
        packages = list(nup.packages())
        if destination is not None:
            destination.mkdir(parents=True, exist_ok=False)
        for package in packages:
            package_path = None
            if destination is not None and package["exefs"]:
                package_path = destination / f"{package['index']:02d}-{package['title_id']}-{package['kind']}"
                package_path.mkdir()
            names = set()
            for record in package["exefs"]:
                if not SAFE_BASENAME.fullmatch(record["name"]):
                    continue
                require(record["name"] not in names, "duplicate ExeFS basename")
                names.add(record["name"])
                body = nup.verified_exefs(record)
                record.update(describe_exefs(body), payload_verified=True)
                if package_path is not None:
                    with (package_path / record["name"]).open("xb") as output:
                        output.write(body)
        return {"container": nup.header, "packages": packages}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nup", type=Path)
    parser.add_argument("--stage-exefs", type=Path, help="new directory for verified modules and NPDM")
    args = parser.parse_args()
    try:
        destination = args.stage_exefs
        if destination is None:
            result = audit(args.nup)
        else:
            require(not destination.exists(), "staging destination already exists")
            with tempfile.TemporaryDirectory(dir=destination.parent, prefix=".exefs-") as scratch:
                temporary = Path(scratch) / "exefs"
                result = audit(args.nup, temporary)
                temporary.rename(destination)
        print(json.dumps(result, ensure_ascii=True, indent=2))
    except (OSError, ValueError, ImportError, struct.error) as error:
        print(f"NUP audit failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
