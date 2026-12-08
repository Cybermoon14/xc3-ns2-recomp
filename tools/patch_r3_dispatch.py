"""Generate R3 fast-dispatch translation units (nxmodule_r3.cpp, abi_glue_r3.cpp)
from the pinned v0.3.6 runtime sources without modifying the frozen reference tree.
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


def patch_nxmodule(src: str) -> str:
    src = src.replace("\r\n", "\n")
    src = replace_once(
        src,
        '#include "nxrt/module.h"',
        '#include "nxrt/memory.h"\n#include "nxrt/module.h"',
    )
    src = replace_once(
        src,
        "    std::unique_ptr<std::atomic<uint64_t>[]> cache;   // per DynSym: resolved target, 0 = not resolved yet\n    size_t ncache = 0;",
        "    std::unique_ptr<std::atomic<uint64_t>[]> cache;   // per DynSym: resolved target, 0 = not resolved yet\n"
        "    std::unique_ptr<std::atomic<GuestFn>[]> fast_fn;  // R3: direct host fn pointer cache for lifted imports\n"
        "    size_t ncache = 0;",
    )
    src = replace_once(
        src,
        "        for (size_t i = 0; i < e->ncache; i++) e->cache[i].store(0, std::memory_order_relaxed);",
        "        for (size_t i = 0; i < e->ncache; i++) {\n"
        "            e->cache[i].store(0, std::memory_order_relaxed);\n"
        "            e->fast_fn[i].store(nullptr, std::memory_order_relaxed);\n"
        "        }",
    )
    src = replace_once(
        src,
        "    e->cache = std::make_unique<std::atomic<uint64_t>[]>(e->ncache ? e->ncache : 1);",
        "    e->cache = std::make_unique<std::atomic<uint64_t>[]>(e->ncache ? e->ncache : 1);\n"
        "    e->fast_fn = std::make_unique<std::atomic<GuestFn>[]>(e->ncache ? e->ncache : 1);",
    )
    fast_impl = """
void host_import_fast(::Ctx* c, uint32_t import_id) {
    Entry* e = by_index(NX_IMPORT_MODULE(import_id));
    const uint32_t sym = NX_IMPORT_SYM(import_id);
    if (e && sym < e->ncache) [[likely]] {
        if (GuestFn fn = e->fast_fn[sym].load(std::memory_order_relaxed)) [[likely]] {
            fn(c);
            return;
        }
        const uint64_t target = import_resolve(import_id);
        if (target) [[likely]] {
            if (!(target - mem::kHleBase < mem::kHleSize)) {
                if (GuestFn fn = fn_lookup(target)) {
                    e->fast_fn[sym].store(fn, std::memory_order_release);
                    fn(c);
                    return;
                }
            }
            const char* name = e->nx->syms[sym].name ? e->nx->syms[sym].name : "";
            const char* saved_name = c->in_import;
            const uint64_t saved_from = c->import_from;
            c->in_import = name;
            c->import_from = c->x[30] - 4;
            dispatch_call(c, target);
            c->in_import = saved_name;
            c->import_from = saved_from;
            return;
        }
    }
    char what[96];
    snprintf(what, sizeof what, "host_import with an unknown import id (module %u, symbol %u)",
             NX_IMPORT_MODULE(import_id), sym);
    trap(what, import_id);
}

namespace detail {"""
    src = replace_once(src, "namespace detail {", fast_impl)
    return src


def patch_abi_glue(src: str) -> str:
    src = src.replace("\r\n", "\n")
    src = replace_once(
        src,
        '#include "nxrt/svc.h"',
        '#include "nxrt/svc.h"\n\nnamespace nxrt { void host_import_fast(::Ctx* c, uint32_t import_id); }',
    )
    old_fn = """void host_import(Ctx* c, uint32_t import_id) {
    const char* name = "";
    const uint64_t target = nxrt::import_resolve_named(import_id, &name);
    if (!target) {
        char what[96];
        snprintf(what, sizeof what, "host_import with an unknown import id (module %u, symbol %u)", NX_IMPORT_MODULE(import_id), NX_IMPORT_SYM(import_id));
        nxrt::trap(what, import_id);
    }
    const char* saved_name = c->in_import;
    const uint64_t saved_from = c->import_from;
    c->in_import = name;
    c->import_from = c->x[30] - 4;
    nxrt::dispatch_call(c, target);
    c->in_import = saved_name;
    c->import_from = saved_from;
}"""
    new_fn = """void host_import(Ctx* c, uint32_t import_id) {
    nxrt::host_import_fast(c, import_id);
}"""
    src = replace_once(src, old_fn, new_fn)
    return src


def main() -> int:
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("--runtime", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path, required=True)
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    nxmod_src = (args.runtime / "src/core/nxmodule.cpp").read_text(encoding="utf-8")
    abi_src = (args.runtime / "src/core/abi_glue.cpp").read_text(encoding="utf-8")
    write_if_changed(args.out_dir / "nxmodule_r3.cpp", patch_nxmodule(nxmod_src))
    write_if_changed(args.out_dir / "abi_glue_r3.cpp", patch_abi_glue(abi_src))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
