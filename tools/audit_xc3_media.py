import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from collections import defaultdict
import struct
import zlib

import json
from pathlib import Path
import subprocess
import sys

_TOOLS_DIR = str(Path(__file__).resolve().parent)
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

import zstandard

from audit_xc3_corpus import ArchiveIndex, archive_pairs

KEYS = ("codec_type", "codec_name", "width", "height", "avg_frame_rate", "r_frame_rate",
        "pix_fmt", "bits_per_raw_sample", "bits_per_sample", "channels", "sample_rate")

def probe(ffprobe, root, path):
    command = [ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)]
    process = subprocess.run(command, capture_output=True, timeout=45)
    stdout_text = (process.stdout or b"").decode("utf-8", errors="replace")
    stderr_text = (process.stderr or b"").decode("utf-8", errors="replace")
    if process.returncode:
        return {"path": path.relative_to(root).as_posix(), "status": "error", "error": stderr_text.strip()}
    raw = json.loads(stdout_text)
    return {"path": path.relative_to(root).as_posix(), "status": "ok",
            "container": raw.get("format", {}).get("format_name"),
            "streams": [{key: stream[key] for key in KEYS if key in stream} for stream in raw.get("streams", [])]}


def prefix(stream, entry, max_prefix=256 << 10):
    stream.seek(entry.offset)
    header = stream.read(0x30)
    if not header.startswith(b"xbc1"):
        stream.seek(entry.offset)
        return stream.read(min(entry.size, max_prefix))
    codec, _, stored = struct.unpack_from("<III", header, 4)
    if stored > entry.size - 0x30:
        raise ValueError("indexed media frame exceeds extent")
    payload = stream.read(min(stored, max_prefix * 2))
    if codec == 1:
        return zlib.decompressobj().decompress(payload, max_prefix)
    if codec == 3:
        with zstandard.ZstdDecompressor().stream_reader(payload) as decoded:
            return decoded.read(max_prefix)
    return b""


def indexed_media(content, out, ffprobe):
    inventory = out / "MEDIA_INDEXED.jsonl"
    counts = Counter()
    audio_groups = defaultdict(set)
    with inventory.open("w", encoding="utf-8", newline="") as report:
        for ard, arh in archive_pairs(content):
            if ard is None or arh is None:
                continue
            index = ArchiveIndex(arh.read_bytes())
            source = ard.relative_to(content).as_posix()
            with ard.open("rb") as stream:
                for entry in sorted(index.entries, key=lambda value: value.offset):
                    names = [name for name in index.paths.get(entry.index, [])
                             if name.lower().endswith((".webm", ".mp4", ".aab", ".bnk", ".wem", ".opus", ".ogg", ".wav"))]
                    if not names:
                        continue
                    is_video = any(name.lower().endswith((".webm", ".mp4")) for name in names)
                    row = {"archive": source, "offset": entry.offset, "names": sorted(names)}
                    try:
                        raw = prefix(stream, entry, (256 << 10) if is_video else 4096)
                        if is_video:
                            cmd = [ffprobe, "-v", "error", "-probesize", "262144", "-analyzeduration", "0",
                                   "-show_format", "-show_streams", "-of", "json", "pipe:0"]
                            result = subprocess.run(cmd, input=raw, capture_output=True, timeout=15)
                            probed = json.loads(result.stdout or b"{}")
                            row["streams"] = [{key: stream[key] for key in KEYS if key in stream}
                                              for stream in probed.get("streams", [])]
                            row["container"] = probed.get("format", {}).get("format_name")
                            row["status"] = "stream_header" if row["streams"] else "needs_full_payload"
                        else:
                            row["status"] = "audio_header"
                            row["magic"] = raw[:8].hex()
                            row["signatures"] = [tag.decode() for tag in (b"RIFF", b"FORM", b"OggS", b"OpusHead", b"AFS2", b"BKHD")
                                                 if tag in raw]
                            for name in names:
                                audio_groups[Path(name).suffix.lower()].add(raw[:4].hex())
                    except (ValueError, OSError, subprocess.TimeoutExpired, zstandard.ZstdError, zlib.error) as error:
                        row.update(status="probe_failed", error=str(error))
                    counts[row["status"]] += 1
                    report.write(json.dumps(row, sort_keys=True) + "\n")
    return {"record_status": dict(counts), "audio_prefixes": {kind: sorted(magic) for kind, magic in audio_groups.items()}}


def main():
    p = argparse.ArgumentParser(description="Inventory loose audio and video with ffprobe.")
    p.add_argument("content", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--ffprobe", default="ffprobe")
    p.add_argument("--indexed", action="store_true", help="Also inspect archived video streams and audio container prefixes")
    args = p.parse_args()
    media = sorted(path for path in args.content.rglob("*") if path.suffix.lower() in
                   (".webm", ".mp4", ".mkv", ".opus", ".ogg", ".wav", ".bk2", ".ivf") and path.is_file())
    args.out.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    errors = []
    with (args.out / "MEDIA_INVENTORY.jsonl").open("w", encoding="utf-8", newline="\n") as output:
        with ThreadPoolExecutor(max_workers=2) as pool:
            for row in pool.map(lambda path: probe(args.ffprobe, args.content, path), media):
                output.write(json.dumps(row, sort_keys=True) + "\n")
                if row["status"] != "ok":
                    errors.append(row["path"])
                else:
                    counts[json.dumps([row["container"], row["streams"]], sort_keys=True)] += 1
    result = {"files": len(media), "errors": errors,
              "profiles": [{"count": n, "profile": json.loads(k)} for k, n in sorted(counts.items())]}
    if args.indexed:
        result["indexed"] = indexed_media(args.content, args.out, args.ffprobe)
    print(json.dumps(result, indent=2))

if __name__ == "__main__":
    main()
