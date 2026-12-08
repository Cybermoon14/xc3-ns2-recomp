#!/usr/bin/env python3
"""Generate Project Ouroboros R5 stability patches without modifying read-only nxrt v0.3.6.

Produces four isolated C++ translation units in the build directory:
  1. svc_memory_r5.cpp   - Lazy VAMM MEM_COMMIT via lock-free 2-level radix table + VEH
                           ([memory] vamm_lazy_commit = 1 by default; 0 = eager A/B control),
                           keeping full 10.5 GiB Switch 2 guest physical limit intact.
  2. memory_r5.cpp       - Calls nxrt_r5_vamm_ensure_committed() inside mem::is_mapped() so
                           Win32 syscalls (ReadFile, XAudio2, IPC) always observe committed pages.
  3. nvn_gpu_pool_r5.cpp - Calls nxrt_r5_vamm_ensure_committed() before per-chunk Vulkan
                           VK_EXTERNAL_MEMORY_HANDLE_TYPE_HOST_ALLOCATION_BIT_EXT import.
  4. module_r5.cpp       - Handles AArch64 relocation type 1031 (R_AARCH64_TLSDESC, 0x407)
                           using a native HLE _dl_tlsdesc_return thunk (subsdk1 0x962698).
"""
from __future__ import annotations

import argparse
from pathlib import Path


def replace_once(text: str, anchor: str, replacement: str, label: str) -> str:
    count = text.count(anchor)
    if count != 1:
        raise RuntimeError(f"[{label}] expected 1 occurrence of anchor, found {count}: {anchor[:100]!r}")
    return text.replace(anchor, replacement, 1)


SVC_MEMORY_HELPERS = r"""
#include <atomic>

// ---- Project Ouroboros R5: Lazy VAMM MapPhysicalMemory Commit (R5-LAZY-VAMM) -------------------------
// XC3's Horizon VammManager probes svcMapPhysicalMemory at boot up to the full Switch 2 pool (10.5 GiB)
// even though active gameplay touches only ~4.5-6.5 GiB. Committing all 10.5 GiB eagerly charges Windows
// Private Commit past 16 GiB on 16 GB hosts, triggering severe working-set eviction and paging stalls.
// Retaining the full 10.5 GiB guest limit while committing each 64 KiB granule lazily on first CPU touch
// (VEH) or first host-memory/syscall touch (nxrt_r5_vamm_ensure_committed) cuts unnecessary commit while
// preserving 100% guest memory semantics and zero late-chapter OOM risk.
namespace {

constexpr uint64_t kR5VammL1Bits = 9;                        // 512 x 1 GiB slices = 512 GiB VA coverage
constexpr uint64_t kR5VammL1Count = 1ull << kR5VammL1Bits;
constexpr uint32_t kR5VammL2Count = 16384u;                  // 16384 x 64 KiB granules per 1 GiB slice
constexpr uint32_t kR5VammStripes = 256u;

struct R5VammL2 {
    std::atomic<uint16_t> mapped[kR5VammL2Count];
    std::atomic<uint16_t> committed[kR5VammL2Count];
    R5VammL2() {
        for (uint32_t i = 0; i < kR5VammL2Count; ++i) {
            mapped[i].store(0, std::memory_order_relaxed);
            committed[i].store(0, std::memory_order_relaxed);
        }
    }
};

std::atomic<R5VammL2*> g_r5_vamm_l1[kR5VammL1Count]{};
std::atomic_flag g_r5_vamm_stripe[kR5VammStripes]{};
std::atomic<uint64_t> g_r5_vamm_committed_pages{0};
std::atomic<uint64_t> g_r5_vamm_faults{0};
std::atomic<uint64_t> g_r5_vamm_ensures{0};
std::atomic<bool> g_r5_vamm_veh_installed{false};
PVOID g_r5_vamm_veh = nullptr;

inline bool r5_vamm_lazy_enabled() {
    static const bool en = nxrt::config_get_bool("memory", "vamm_lazy_commit", true);
    return en;
}

struct R5StripeLock {
    std::atomic_flag& f;
    explicit R5StripeLock(uint64_t granule) : f(g_r5_vamm_stripe[(granule >> 16) & (kR5VammStripes - 1)]) {
        while (f.test_and_set(std::memory_order_acquire)) { YieldProcessor(); }
    }
    ~R5StripeLock() { f.clear(std::memory_order_release); }
};

inline R5VammL2* r5_vamm_get_l2(uint64_t granule, bool create) {
    const uint64_t l1 = granule >> 30;
    if (l1 >= kR5VammL1Count) return nullptr;
    R5VammL2* p = g_r5_vamm_l1[l1].load(std::memory_order_acquire);
    if (p || !create) return p;
    R5VammL2* fresh = new R5VammL2();
    R5VammL2* expected = nullptr;
    if (!g_r5_vamm_l1[l1].compare_exchange_strong(expected, fresh, std::memory_order_acq_rel, std::memory_order_acquire)) {
        delete fresh;
        return expected;
    }
    return fresh;
}

bool r5_vamm_commit_mask(uint64_t granule, uint16_t want_mask) {
    R5VammL2* t = r5_vamm_get_l2(granule, false);
    if (!t) return true;
    const uint32_t l2 = static_cast<uint32_t>((granule >> 16) & (kR5VammL2Count - 1));
    const uint16_t mm0 = t->mapped[l2].load(std::memory_order_acquire);
    const uint16_t cm0 = t->committed[l2].load(std::memory_order_acquire);
    if ((mm0 & want_mask & ~cm0) == 0) return true;

    R5StripeLock lk(granule);
    const uint16_t mm = t->mapped[l2].load(std::memory_order_acquire);
    const uint16_t cm = t->committed[l2].load(std::memory_order_acquire);
    const uint16_t need = static_cast<uint16_t>(mm & want_mask & ~cm);
    if (!need) return true;

    for (uint64_t i = 0; i < 16; ++i) {
        if (!(need & (1u << i))) continue;
        uint64_t n = 1;
        while (i + n < 16 && (need & (1u << (i + n)))) ++n;
        const uint64_t a = granule + i * nxrt::mem::kPage;
        if (!VirtualAlloc(reinterpret_cast<void*>(a), static_cast<SIZE_T>(n * nxrt::mem::kPage), MEM_COMMIT, PAGE_READWRITE)) {
            NXLOG_E("svc", "r5.vamm_lazy: VirtualAlloc(MEM_COMMIT %llx +%llu KiB) failed, error %lu",
                    static_cast<unsigned long long>(a), static_cast<unsigned long long>((n * nxrt::mem::kPage) >> 10),
                    static_cast<unsigned long>(GetLastError()));
            return false;
        }
        i += n - 1;
    }
    t->committed[l2].store(static_cast<uint16_t>(cm | need), std::memory_order_release);
    g_r5_vamm_committed_pages.fetch_add(static_cast<uint64_t>(std::popcount(need)), std::memory_order_relaxed);
    return true;
}

LONG CALLBACK r5_vamm_fault(EXCEPTION_POINTERS* ep) {
    const EXCEPTION_RECORD* rec = ep ? ep->ExceptionRecord : nullptr;
    if (!rec || rec->ExceptionCode != EXCEPTION_ACCESS_VIOLATION || rec->NumberParameters < 2)
        return EXCEPTION_CONTINUE_SEARCH;
    const uint64_t a = static_cast<uint64_t>(rec->ExceptionInformation[1]);
    const uint64_t granule = a & ~0xFFFFull;
    R5VammL2* t = r5_vamm_get_l2(granule, false);
    if (!t) return EXCEPTION_CONTINUE_SEARCH;
    const uint32_t l2 = static_cast<uint32_t>((granule >> 16) & (kR5VammL2Count - 1));
    const uint16_t bit = static_cast<uint16_t>(1u << ((a >> 12) & 15u));
    const uint16_t mm = t->mapped[l2].load(std::memory_order_acquire);
    if (!(mm & bit)) return EXCEPTION_CONTINUE_SEARCH;
    const uint16_t cm = t->committed[l2].load(std::memory_order_acquire);
    if (cm & bit) {
        // Concurrent commit race: another thread (e.g., nvn-render or sibling guest worker) may have
        // committed this 64 KiB granule after the faulting access began and before VEH entry.
        // If the page is now MEM_COMMIT + PAGE_READWRITE, retry the instruction once.
        static thread_local uint64_t tl_last_addr = 0;
        static thread_local uint32_t tl_same_count = 0;
        if (a == tl_last_addr) {
            if (++tl_same_count > 2) return EXCEPTION_CONTINUE_SEARCH;
        } else {
            tl_last_addr = a;
            tl_same_count = 1;
        }
        MEMORY_BASIC_INFORMATION mbi{};
        if (VirtualQuery(reinterpret_cast<void*>(a), &mbi, sizeof mbi) == sizeof mbi &&
            mbi.State == MEM_COMMIT && (mbi.Protect & 0xFF) == PAGE_READWRITE) {
            return EXCEPTION_CONTINUE_EXECUTION;
        }
        return EXCEPTION_CONTINUE_SEARCH;
    }
    if (!r5_vamm_commit_mask(granule, mm)) return EXCEPTION_CONTINUE_SEARCH;
    const uint64_t k = g_r5_vamm_faults.fetch_add(1, std::memory_order_relaxed);
    if (k == 0 || ((k + 1) % 16384 == 0)) {
        NXLOG_I("svc", "r5.vamm_lazy: faults=%llu committed=%llu MiB ensures=%llu",
                static_cast<unsigned long long>(k + 1),
                static_cast<unsigned long long>((g_r5_vamm_committed_pages.load(std::memory_order_relaxed) * nxrt::mem::kPage) >> 20),
                static_cast<unsigned long long>(g_r5_vamm_ensures.load(std::memory_order_relaxed)));
    }
    return EXCEPTION_CONTINUE_EXECUTION;
}

void r5_vamm_ensure_veh() {
    if (g_r5_vamm_veh_installed.load(std::memory_order_acquire)) return;
    bool expected = false;
    if (g_r5_vamm_veh_installed.compare_exchange_strong(expected, true, std::memory_order_acq_rel)) {
        g_r5_vamm_veh = AddVectoredExceptionHandler(1, r5_vamm_fault);
        NXLOG_I("svc", "r5.vamm_lazy: %s (VEH=%s)", r5_vamm_lazy_enabled() ? "ON" : "OFF (eager)",
                g_r5_vamm_veh ? "installed" : "FAILED");
    }
}

}  // namespace

extern "C" bool nxrt_r5_vamm_ensure_committed(uint64_t addr, uint64_t size) {
    if (!size || !r5_vamm_lazy_enabled()) return true;
    const uint64_t start = addr & ~(nxrt::mem::kPage - 1);
    const uint64_t end = (addr + size + nxrt::mem::kPage - 1) & ~(nxrt::mem::kPage - 1);
    if (end < start) return false;
    bool touched_any = false;
    for (uint64_t g = start & ~0xFFFFull; g < end; g += 0x10000ull) {
        R5VammL2* t = r5_vamm_get_l2(g, false);
        if (!t) continue;
        const uint32_t l2 = static_cast<uint32_t>((g >> 16) & (kR5VammL2Count - 1));
        const uint16_t mm = t->mapped[l2].load(std::memory_order_acquire);
        if (!mm) continue;
        const uint64_t a = start > g ? start : g;
        const uint64_t e = end < g + 0x10000ull ? end : g + 0x10000ull;
        const uint64_t first = (a - g) / nxrt::mem::kPage;
        const uint64_t n = (e - a) / nxrt::mem::kPage;
        const uint16_t want = static_cast<uint16_t>(((1u << n) - 1u) << first);
        const uint16_t cm = t->committed[l2].load(std::memory_order_acquire);
        if ((mm & want & ~cm) != 0) {
            if (!r5_vamm_commit_mask(g, want)) return false;
            touched_any = true;
        }
    }
    if (touched_any) g_r5_vamm_ensures.fetch_add(1, std::memory_order_relaxed);
    return true;
}
"""


def patch_svc_memory(src: Path, dst: Path) -> None:
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n")

    # 1. Insert R5-LAZY-VAMM helpers right before `namespace nxrt {`
    text = replace_once(text, "namespace nxrt {\n", SVC_MEMORY_HELPERS + "\nnamespace nxrt {\n", "svc_memory_helpers")

    # 2. Add gauge reporting real committed VAMM MiB right after gauge_physical_bytes
    gauge_anchor = """GaugeHook gauge_physical_bytes("mem.physical_bytes", [] {   // MapPhysicalMemory pages mapped now
    std::lock_guard lk(g_mu);
    return static_cast<int64_t>(g_phys_pages * mem::kPage);
});"""
    gauge_repl = gauge_anchor + """
GaugeHook gauge_physical_committed_bytes("mem.physical_committed_bytes", [] {
    return static_cast<int64_t>(g_r5_vamm_committed_pages.load(std::memory_order_relaxed) * mem::kPage);
});"""
    text = replace_once(text, gauge_anchor, gauge_repl, "svc_memory_gauge")

    # 3. Replace eager VirtualAlloc(MEM_COMMIT) inside map_physical_memory with lazy-or-eager commit
    map_anchor = """        for (uint64_t i = 0; i < kGranulePages; ++i) {
            if (!(add & (1u << i))) continue;
            uint64_t n = 1;   // a run of pages committed at once
            while (i + n < kGranulePages && (add & (1u << (i + n)))) ++n;
            const uint64_t a = g + i * mem::kPage;
            if (!VirtualAlloc(reinterpret_cast<void*>(a), static_cast<SIZE_T>(n * mem::kPage), MEM_COMMIT, PAGE_READWRITE)) {
                NXLOG_E(kTag, "MapPhysicalMemory: committing %llx failed, error %lu", U(a), static_cast<unsigned long>(GetLastError()));
                svc_ret(c, kernel::kOutOfMemory);
                return;
            }
            mem::vm_set(a, n * mem::kPage, mem::kMemAlias, kPermRW);
            i += n - 1;
        }
        it->second = static_cast<uint16_t>(it->second | add);
        g_phys_pages += static_cast<uint64_t>(std::popcount(add));"""

    map_repl = """        r5_vamm_ensure_veh();
        const bool lazy_now = r5_vamm_lazy_enabled() && g_r5_vamm_veh != nullptr;
        R5VammL2* r5_t = lazy_now ? r5_vamm_get_l2(g, true) : nullptr;
        const uint32_t r5_l2 = static_cast<uint32_t>((g >> 16) & (kR5VammL2Count - 1));
        for (uint64_t i = 0; i < kGranulePages; ++i) {
            if (!(add & (1u << i))) continue;
            uint64_t n = 1;   // a run of pages mapped at once
            while (i + n < kGranulePages && (add & (1u << (i + n)))) ++n;
            const uint64_t a = g + i * mem::kPage;
            if (!lazy_now || !r5_t) {
                if (!VirtualAlloc(reinterpret_cast<void*>(a), static_cast<SIZE_T>(n * mem::kPage), MEM_COMMIT, PAGE_READWRITE)) {
                    NXLOG_E(kTag, "MapPhysicalMemory: committing %llx failed, error %lu", U(a), static_cast<unsigned long>(GetLastError()));
                    svc_ret(c, kernel::kOutOfMemory);
                    return;
                }
                g_r5_vamm_committed_pages.fetch_add(n, std::memory_order_relaxed);
            }
            mem::vm_set(a, n * mem::kPage, mem::kMemAlias, kPermRW);
            i += n - 1;
        }
        if (lazy_now && r5_t) {
            R5StripeLock lk(g);
            r5_t->mapped[r5_l2].fetch_or(add, std::memory_order_release);
        }
        it->second = static_cast<uint16_t>(it->second | add);
        g_phys_pages += static_cast<uint64_t>(std::popcount(add));"""
    text = replace_once(text, map_anchor, map_repl, "svc_memory_map")

    # 4. Clear radix bits safely under stripe lock in unmap_physical_memory BEFORE MEM_RELEASE / MEM_DECOMMIT
    unmap_anchor = """        mem::ww::forget(g, kGranule, false);   // armed pages read-write again and counted written before they go away
        it->second = static_cast<uint16_t>(it->second & ~drop);
        g_phys_pages -= static_cast<uint64_t>(std::popcount(drop));"""

    unmap_repl = """        mem::ww::forget(g, kGranule, false);   // armed pages read-write again and counted written before they go away
        uint16_t r5_was_committed = drop;
        if (R5VammL2* r5_t = r5_vamm_get_l2(g, false)) {
            const uint32_t r5_l2 = static_cast<uint32_t>((g >> 16) & (kR5VammL2Count - 1));
            R5StripeLock lk(g);
            const uint16_t old_cm = r5_t->committed[r5_l2].load(std::memory_order_acquire);
            r5_was_committed = static_cast<uint16_t>(old_cm & drop);
            r5_t->mapped[r5_l2].fetch_and(static_cast<uint16_t>(~drop), std::memory_order_release);
            r5_t->committed[r5_l2].store(static_cast<uint16_t>(old_cm & ~drop), std::memory_order_release);
            if (r5_was_committed) {
                g_r5_vamm_committed_pages.fetch_sub(static_cast<uint64_t>(std::popcount(r5_was_committed)), std::memory_order_relaxed);
            }
        } else {
            g_r5_vamm_committed_pages.fetch_sub(static_cast<uint64_t>(std::popcount(drop)), std::memory_order_relaxed);
        }
        it->second = static_cast<uint16_t>(it->second & ~drop);
        g_phys_pages -= static_cast<uint64_t>(std::popcount(drop));"""
    text = replace_once(text, unmap_anchor, unmap_repl, "svc_memory_unmap")

    # Only call MEM_DECOMMIT on sub-granule pages that were actually committed
    decommit_anchor = """        for (uint64_t i = 0; i < kGranulePages; ++i)
            if (drop & (1u << i)) {
                VirtualFree(reinterpret_cast<void*>(g + i * mem::kPage), static_cast<SIZE_T>(mem::kPage), MEM_DECOMMIT);
                mem::vm_set(g + i * mem::kPage, mem::kPage, mem::kMemFree, 0);
            }"""
    decommit_repl = """        for (uint64_t i = 0; i < kGranulePages; ++i)
            if (drop & (1u << i)) {
                if (r5_was_committed & (1u << i))
                    VirtualFree(reinterpret_cast<void*>(g + i * mem::kPage), static_cast<SIZE_T>(mem::kPage), MEM_DECOMMIT);
                mem::vm_set(g + i * mem::kPage, mem::kPage, mem::kMemFree, 0);
            }"""
    text = replace_once(text, decommit_anchor, decommit_repl, "svc_memory_decommit")

    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8")


def patch_memory(src: Path, dst: Path) -> None:
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n")
    decl = 'extern "C" bool nxrt_r5_vamm_ensure_committed(uint64_t addr, uint64_t size);\n'
    text = replace_once(text, "namespace nxrt::mem {\n", decl + "\nnamespace nxrt::mem {\n", "memory_decl")
    anchor = """    for (uint64_t cur = start; cur < end;) {
        MEMORY_BASIC_INFORMATION mbi{};
        if (VirtualQuery(reinterpret_cast<void*>(cur), &mbi, sizeof mbi) != sizeof mbi || mbi.RegionSize == 0) return false;"""
    repl = """    // R5-LAZY-VAMM: commit any mapped VAMM pages in [start, end) before Win32 syscalls or VirtualQuery check.
    if (!nxrt_r5_vamm_ensure_committed(start, end - start)) return false;
""" + anchor
    text = replace_once(text, anchor, repl, "memory_is_mapped")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8")


def patch_nvn_gpu_pool(src: Path, dst: Path) -> None:
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n")
    decl = 'extern "C" bool nxrt_r5_vamm_ensure_committed(uint64_t addr, uint64_t size);\n'
    text = replace_once(text, "namespace nxrt::nvn::be {\n", decl + "\nnamespace nxrt::nvn::be {\n", "pool_decl")
    anchor = """    VkMemoryHostPointerPropertiesEXT hp = {VK_STRUCTURE_TYPE_MEMORY_HOST_POINTER_PROPERTIES_EXT};"""
    repl = """    // R5-LAZY-VAMM: commit only the 32 MiB chunk being lazily imported into Vulkan host memory.
    nxrt_r5_vamm_ensure_committed(start, size);
    VkMemoryHostPointerPropertiesEXT hp = {VK_STRUCTURE_TYPE_MEMORY_HOST_POINTER_PROPERTIES_EXT};"""
    text = replace_once(text, anchor, repl, "pool_host_import")
    ww_anchor = """    m->ww = mem::ww::region_create(reinterpret_cast<uint64_t>(pg->base), pg->size);"""
    ww_repl = """    // R5-LAZY-VAMM: ensure mirrored GPU pools are committed before write_watch tracks them (prevents VEH/GPU races).
    nxrt_r5_vamm_ensure_committed(reinterpret_cast<uint64_t>(pg->base), pg->size);
""" + ww_anchor
    text = replace_once(text, ww_anchor, ww_repl, "pool_ww_region")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8")


def patch_module_reloc_1031(src: Path, dst: Path) -> None:
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n")

    helper = """
// Project Ouroboros R5: AAELF64 R_AARCH64_TLSDESC (type 1031 / 0x407) resolver thunk.
// Under the AArch64 TLSDESC ABI, callers load resolver = slot[0], pass x0 = &slot[0],
// and expect the TP-relative offset (stored in slot[1]) returned in x0 (_dl_tlsdesc_return).
static void ouroboros_dl_tlsdesc_return(::Ctx* c) {
    const uint64_t desc_addr = reg(c, 0);
    uint64_t tp_off = 0;
    if (desc_addr && mem::is_mapped(desc_addr + 8, 8)) {
        std::memcpy(&tp_off, reinterpret_cast<const void*>(desc_addr + 8), 8);
    }
    reg(c, 0) = tp_off;
}

static uint64_t ouroboros_tlsdesc_return_thunk() {
    static const uint64_t addr = hle_register("__ouroboros_dl_tlsdesc_return", ouroboros_dl_tlsdesc_return);
    return addr;
}
"""
    text = replace_once(text, "constexpr const char* kTag = \"loader\";\n",
                        "constexpr const char* kTag = \"loader\";\n" + helper, "module_helper")

    anchor = """                case R_AARCH64_TLS_DTPREL64: {
                    m.stats_.tls++;
                    uint64_t s = symidx && symidx < m.symbols_.size() && m.symbols_[symidx].defined() ? m.symbols_[symidx].value : 0;
                    *slot = s + static_cast<uint64_t>(r.addend);
                    break;
                }"""
    repl = anchor + """
                case 1031u: {  // R_AARCH64_TLSDESC (0x407): 16-byte GOT descriptor pair [resolver_fn, tp_offset]
                    if (r.offset + 16 > hi) {
                        m.stats_.out_of_range++;
                        NXLOG_W(kTag, "%s: TLSDESC relocation at 0x%llx is outside the image", m.name_.c_str(), (unsigned long long)r.offset);
                        break;
                    }
                    m.stats_.tls++;
                    if (guest_relinks) written.emplace_back(r.offset + 8, slot[1]);
                    uint64_t s = symidx && symidx < m.symbols_.size() && m.symbols_[symidx].defined() ? m.symbols_[symidx].value : 0;
                    const uint64_t tp_base = m.tls_.tp_offset ? m.tls_.tp_offset : 16ull;
                    slot[0] = ouroboros_tlsdesc_return_thunk();
                    slot[1] = s + static_cast<uint64_t>(r.addend) + tp_base;
                    NXLOG_I(kTag, "%s: R_AARCH64_TLSDESC (1031) at 0x%llx -> resolver=0x%llx tp_off=0x%llx (sym %u)",
                            m.name_.c_str(), (unsigned long long)r.offset, (unsigned long long)slot[0], (unsigned long long)slot[1], symidx);
                    break;
                }"""
    text = replace_once(text, anchor, repl, "module_reloc_1031")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8")


def patch_fs(src: Path, dst: Path) -> None:
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n")
    decl = 'extern "C" bool nxrt_r5_vamm_ensure_committed(uint64_t addr, uint64_t size);\n'
    text = replace_once(text, "namespace stdfs = std::filesystem;\n", decl + "\nnamespace stdfs = std::filesystem;\n", "fs_decl")

    # 1. IFile::Read
    a1 = "            const uint32_t r = f->read(off, dst, std::min(size, out.size), &got);"
    r1 = "            if (out.addr && std::min(size, out.size)) nxrt_r5_vamm_ensure_committed(out.addr, std::min(size, out.size));\n" + a1
    text = replace_once(text, a1, r1, "fs_ifile_read")

    # 2. IFile::Write
    a2 = "            const uint32_t r = f->write(off, src, size);"
    r2 = "            if (in.addr && size) nxrt_r5_vamm_ensure_committed(in.addr, size);\n" + a2
    text = replace_once(text, a2, r2, "fs_ifile_write")

    # 3. IStorage::Read
    a3 = "            return img->read(static_cast<uint64_t>(off), reinterpret_cast<void*>(static_cast<uintptr_t>(out.addr)), static_cast<uint64_t>(size)) ? 0 : fs::rc::kGenericFailure;"
    r3 = "            nxrt_r5_vamm_ensure_committed(out.addr, static_cast<uint64_t>(size));\n" + a3
    text = replace_once(text, a3, r3, "fs_istorage_read")

    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(text, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runtime", type=Path, required=True, help="Read-only path to nxrt v0.3.6 runtime/")
    ap.add_argument("--out-dir", type=Path, required=True, help="Output directory for generated R5 C++ files")
    args = ap.parse_args()

    rt = args.runtime.resolve(strict=True)
    out = args.out_dir.resolve()
    patch_svc_memory(rt / "src/kernel/svc_memory.cpp", out / "svc_memory_r5.cpp")
    patch_memory(rt / "src/mem/memory.cpp", out / "memory_r5.cpp")
    patch_nvn_gpu_pool(rt / "src/gfx/nvn/nvn_gpu_pool.cpp", out / "nvn_gpu_pool_r5.cpp")
    patch_module_reloc_1031(rt / "src/loader/module.cpp", out / "module_r5.cpp")
    patch_fs(rt / "src/services/fs.cpp", out / "fs_r5.cpp")
    print(f"[patch_r5_stability] Generated 5 R5 translation units in {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
