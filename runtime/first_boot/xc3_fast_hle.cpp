// SPDX-License-Identifier: GPL-3.0-or-later
// Project Ouroboros — Performance Edition R3
// Native uncontended fast-paths for the 7 hottest XC3 Switch 2 Edition 3.0.0 SDK mutex routines.
// Every struct offset, bitmask, and fallback path was verified directly against sdk-lift/c_002.cpp
// for program 040074F013262001 (sdk SHA-256 verified at load time by boot.cpp).
#include "xc3_fast_hle.h"

#include <cstdint>

#include <nxrt/config.h>
#include <nxrt/dispatch.h>
#include <nxrt/log.h>
#include <nxrt/module.h>
#include <nxrt/nxmodule.h>

namespace ouroboros {
namespace {

constexpr const char* kTag = "ouroboros.hle";

// Verified offsets inside XC3 3.0.0 sdk (base 0x7500000000):
constexpr uint64_t kOffCsEnter      = 0x171de0ULL;
constexpr uint64_t kOffCsLeave      = 0x171ea0ULL;
constexpr uint64_t kOffCsIsLocked   = 0x171ef0ULL;
constexpr uint64_t kOffLockMutex    = 0x166d10ULL;
constexpr uint64_t kOffUnlockMutex  = 0x166de0ULL;
constexpr uint64_t kOffRecLock      = 0x1673a0ULL;
constexpr uint64_t kOffRecUnlock    = 0x167450ULL;

// Verified TLS and mutex layout constants from sdk-lift/c_002.cpp:
constexpr uint64_t kTlsCurrentThreadOff = 504ULL;  // TPIDRRO_EL0 + 0x1F8 -> nn::os::ThreadType*
constexpr uint64_t kThreadTagOff        = 432ULL;  // ThreadType  + 0x1B0 -> u32 lock tag
constexpr uint32_t kWaitersMask         = 0xBFFFFFFFu;

nxrt::GuestFn g_orig_cs_enter      = nullptr;
nxrt::GuestFn g_orig_cs_leave      = nullptr;
nxrt::GuestFn g_orig_cs_is_locked  = nullptr;
nxrt::GuestFn g_orig_lock_mutex    = nullptr;
nxrt::GuestFn g_orig_unlock_mutex  = nullptr;
nxrt::GuestFn g_orig_rec_lock      = nullptr;
nxrt::GuestFn g_orig_rec_unlock    = nullptr;

inline uint64_t current_thread(const ::Ctx* c) noexcept {
    return *reinterpret_cast<const uint64_t*>(c->tpidrro + kTlsCurrentThreadOff);
}

inline uint32_t thread_lock_tag(uint64_t thread) noexcept {
    return *reinterpret_cast<const uint32_t*>(thread + kThreadTagOff);
}

void hle_cs_enter(::Ctx* __restrict c) {
    const uint32_t tag = thread_lock_tag(current_thread(c));
    auto* cs = reinterpret_cast<uint32_t*>(c->x[0]);
    uint32_t expected = 0;
    if (__atomic_compare_exchange_n(cs, &expected, tag, false, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED) ||
        (expected & kWaitersMask) == tag) [[likely]] {
        return;
    }
    g_orig_cs_enter(c);
}

void hle_cs_leave(::Ctx* __restrict c) {
    const uint32_t tag = thread_lock_tag(current_thread(c));
    auto* cs = reinterpret_cast<uint32_t*>(c->x[0]);
    uint32_t expected = tag;
    if (__atomic_compare_exchange_n(cs, &expected, 0u, false, __ATOMIC_RELEASE, __ATOMIC_RELAXED)) [[likely]] {
        return;
    }
    g_orig_cs_leave(c);
}

void hle_cs_is_locked(::Ctx* __restrict c) {
    const uint32_t tag = thread_lock_tag(current_thread(c));
    const uint32_t val = __atomic_load_n(reinterpret_cast<const uint32_t*>(c->x[0]), __ATOMIC_RELAXED);
    c->x[0] = ((val & kWaitersMask) == tag) ? 1ULL : 0ULL;
}

void hle_lock_mutex(::Ctx* __restrict c) {
    const uint64_t m = c->x[0];
    const uint64_t thread = current_thread(c);
    if (*reinterpret_cast<const uint8_t*>(m + 1) == 1 &&
        *reinterpret_cast<const uint64_t*>(m + 16) == thread) {
        *reinterpret_cast<uint32_t*>(m + 8) += 1u;
        return;
    }
    const uint32_t tag = thread_lock_tag(thread);
    auto* cs = reinterpret_cast<uint32_t*>(m + 24);
    uint32_t expected = 0;
    if (__atomic_compare_exchange_n(cs, &expected, tag, false, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED) ||
        (expected & kWaitersMask) == tag) [[likely]] {
        *reinterpret_cast<uint64_t*>(m + 16) = thread;
        *reinterpret_cast<uint32_t*>(m + 8) += 1u;
        return;
    }
    g_orig_lock_mutex(c);
}

void hle_unlock_mutex(::Ctx* __restrict c) {
    const uint64_t m = c->x[0];
    const uint32_t cnt = *reinterpret_cast<const uint32_t*>(m + 8) - 1u;
    *reinterpret_cast<uint32_t*>(m + 8) = cnt;
    if (cnt != 0) return;
    *reinterpret_cast<uint64_t*>(m + 16) = 0;
    const uint32_t tag = thread_lock_tag(current_thread(c));
    auto* cs = reinterpret_cast<uint32_t*>(m + 24);
    uint32_t expected = tag;
    if (__atomic_compare_exchange_n(cs, &expected, 0u, false, __ATOMIC_RELEASE, __ATOMIC_RELAXED)) [[likely]] {
        return;
    }
    c->x[0] = m + 24;
    g_orig_cs_leave(c);
}

void hle_rec_lock(::Ctx* __restrict c) {
    const uint64_t m = c->x[0];
    const uint32_t tag = thread_lock_tag(current_thread(c));
    auto* cs = reinterpret_cast<uint32_t*>(m);
    const uint32_t cur = __atomic_load_n(cs, __ATOMIC_RELAXED);
    if ((cur & kWaitersMask) == tag) {
        const uint32_t cnt = *reinterpret_cast<const uint32_t*>(m + 4);
        if (cnt != 0xFFFFFFFFu) [[likely]] {
            *reinterpret_cast<uint32_t*>(m + 4) = cnt + 1u;
            return;
        }
        g_orig_rec_lock(c);
        return;
    }
    uint32_t expected = 0;
    if (__atomic_compare_exchange_n(cs, &expected, tag, false, __ATOMIC_ACQUIRE, __ATOMIC_RELAXED) ||
        (expected & kWaitersMask) == tag) [[likely]] {
        const uint32_t cnt = *reinterpret_cast<const uint32_t*>(m + 4);
        if (cnt != 0xFFFFFFFFu) [[likely]] {
            *reinterpret_cast<uint32_t*>(m + 4) = cnt + 1u;
            return;
        }
        g_orig_rec_lock(c);
        return;
    }
    g_orig_rec_lock(c);
}

void hle_rec_unlock(::Ctx* __restrict c) {
    const uint64_t m = c->x[0];
    const uint32_t tag = thread_lock_tag(current_thread(c));
    auto* cs = reinterpret_cast<uint32_t*>(m);
    if ((__atomic_load_n(cs, __ATOMIC_RELAXED) & kWaitersMask) != tag) [[unlikely]] {
        g_orig_rec_unlock(c);
        return;
    }
    const uint32_t cnt = *reinterpret_cast<const uint32_t*>(m + 4) - 1u;
    *reinterpret_cast<uint32_t*>(m + 4) = cnt;
    if (cnt != 0) return;
    uint32_t expected = tag;
    if (__atomic_compare_exchange_n(cs, &expected, 0u, false, __ATOMIC_RELEASE, __ATOMIC_RELAXED)) [[likely]] {
        return;
    }
    c->x[0] = m;
    g_orig_cs_leave(c);
}

}  // namespace

void install_sdk_mutex_hle() {
    if (!nxrt::config_get_bool("ouroboros", "sdk_mutex_hle", true)) {
        NXLOG_I(kTag, "sdk_mutex_hle disabled via config");
        return;
    }
    const auto* sdk = nxrt::module_by_name("sdk");
    if (!sdk) {
        NXLOG_W(kTag, "sdk module not loaded; skipping sdk_mutex_hle");
        return;
    }

    struct HookSpec {
        const char* sym;
        uint64_t expected_off;
        nxrt::GuestFn replacement;
        nxrt::GuestFn* orig_out;
    };
    const HookSpec specs[] = {
        {"_ZN2nn2os6detail36InternalCriticalSectionImplByHorizon5EnterEv",
         kOffCsEnter, hle_cs_enter, &g_orig_cs_enter},
        {"_ZN2nn2os6detail36InternalCriticalSectionImplByHorizon5LeaveEv",
         kOffCsLeave, hle_cs_leave, &g_orig_cs_leave},
        {"_ZNK2nn2os6detail36InternalCriticalSectionImplByHorizon23IsLockedByCurrentThreadEv",
         kOffCsIsLocked, hle_cs_is_locked, &g_orig_cs_is_locked},
        {"_ZN2nn2os9LockMutexEPNS0_9MutexTypeE",
         kOffLockMutex, hle_lock_mutex, &g_orig_lock_mutex},
        {"_ZN2nn2os11UnlockMutexEPNS0_9MutexTypeE",
         kOffUnlockMutex, hle_unlock_mutex, &g_orig_unlock_mutex},
        {"_ZN2nn2os21SdkRecursiveMutexType4LockEv",
         kOffRecLock, hle_rec_lock, &g_orig_rec_lock},
        {"_ZN2nn2os21SdkRecursiveMutexType6UnlockEv",
         kOffRecUnlock, hle_rec_unlock, &g_orig_rec_unlock},
    };

    // First verify ALL 7 symbols match expected exact XC3 3.0.0 offsets before hooking any.
    uint64_t addrs[7] = {};
    for (size_t i = 0; i < 7; ++i) {
        const uint64_t addr = sdk->find_symbol(specs[i].sym);
        const uint64_t expected = sdk->base() + specs[i].expected_off;
        if (addr != expected) {
            NXLOG_W(kTag, "sdk_mutex_hle aborted: %s resolved to 0x%llx != expected 0x%llx",
                    specs[i].sym, static_cast<unsigned long long>(addr),
                    static_cast<unsigned long long>(expected));
            return;
        }
        nxrt::GuestFn orig = nxrt::fn_lookup(addr);
        if (!orig) {
            NXLOG_W(kTag, "sdk_mutex_hle aborted: no lifted function registered at 0x%llx",
                    static_cast<unsigned long long>(addr));
            return;
        }
        addrs[i] = addr;
        *specs[i].orig_out = orig;
    }

    for (size_t i = 0; i < 7; ++i) {
        nxrt::fn_register(addrs[i], specs[i].replacement);
    }
    nxrt::import_cache_invalidate();
    NXLOG_I(kTag, "sdk_mutex_hle active: 7 verified XC3 3.0.0 mutex/CS routines accelerated");
}

}  // namespace ouroboros
