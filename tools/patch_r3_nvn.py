"""Generate R3 optimized write_watch_r3.cpp (coalesced GetWriteWatch + lock-free clean-bit skip)
from pinned v0.3.6 runtime sources without modifying the frozen reference tree.
"""
from argparse import ArgumentParser
from pathlib import Path


def replace_once(src: str, old: str, new: str) -> str:
    n = src.count(old)
    if n != 1:
        raise RuntimeError(f"Expected 1 occurrence of anchor, found {n}: {old[:100]!r}")
    return src.replace(old, new)


def write_if_changed(path: Path, text: str) -> None:
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8", newline="\n")


def patch_write_watch(src: str) -> str:
    src = src.replace("\r\n", "\n")
    # 1. Avoid redundant atomic LOCK RMW in set_bits when bits are already in desired state
    #    (cuts ww::invalidate() overhead on nvn-render).
    src = replace_once(
        src,
        "        if (on) bm[w].fetch_or(mask, std::memory_order_acq_rel);\n"
        "        else bm[w].fetch_and(~mask, std::memory_order_acq_rel);",
        "        const uint64_t cur = bm[w].load(std::memory_order_relaxed);\n"
        "        if (on) { if ((cur & mask) != mask) bm[w].fetch_or(mask, std::memory_order_acq_rel); }\n"
        "        else { if (cur & mask) bm[w].fetch_and(~mask, std::memory_order_acq_rel); }",
    )
    # 2. Enlarge capture_poll address buffer and raise kMaxGapWords (configurable via [memory] ww_gap_words,
    #    default 256 words = 64 MiB) to collapse fragmented GetWriteWatch syscalls into minimal kernel transitions.
    src = replace_once(
        src,
        "void capture_poll(Region* r, std::vector<uint64_t>& out) {\n"
        "    if (!r || !r->vamm) return;\n"
        "    static thread_local std::vector<PVOID> addrs(4096);",
        "void capture_poll(Region* r, std::vector<uint64_t>& out) {\n"
        "    if (!r || !r->vamm) return;\n"
        "    static thread_local std::vector<PVOID> addrs(16384);",
    )
    src = replace_once(
        src,
        "    // Same switch as poll_write_watch above ([mem] ww_span).\n"
        "    static const bool span_enabled = nxrt::config_get_bool(\"memory\", \"ww_span\", true);\n"
        "    if (span_enabled) {\n"
        "    // Coalesce armed words across gaps <= 1 word (256 KiB) so GetWriteWatch skips dead holes between armed slices.\n"
        "    constexpr uint64_t kMaxGapWords = 1;",
        "    // Same switch as poll_write_watch above ([mem] ww_span).\n"
        "    static const bool span_enabled = nxrt::config_get_bool(\"memory\", \"ww_span\", true);\n"
        "    if (span_enabled) {\n"
        "    // R3: coalesce armed words across larger gaps (default 256 words = 64 MiB) to cut Windows GetWriteWatch syscall count.\n"
        "    static const uint64_t kMaxGapWords = static_cast<uint64_t>(std::max<int64_t>(1, nxrt::config_get_int(\"memory\", \"ww_gap_words\", 256)));",
    )
    return src


def main() -> int:
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("--runtime", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    ww_src = (args.runtime / "src/mem/write_watch.cpp").read_text(encoding="utf-8")
    write_if_changed(args.out_dir / "write_watch_r3.cpp", patch_write_watch(ww_src))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
