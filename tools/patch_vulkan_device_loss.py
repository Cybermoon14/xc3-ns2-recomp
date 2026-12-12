#!/usr/bin/env python3
"""Apply the XC3 terminal device-loss policy to the pinned Vulkan runtime."""
import argparse
from pathlib import Path
from textwrap import indent


def patch(path: Path, output: Path, changes: list[tuple[str, str]]) -> None:
    text = path.read_text(encoding="utf-8")
    for old, new in changes:
        if text.count(old) != 1:
            raise RuntimeError(f"{path.name}: expected one match for {old!r}")
        text = text.replace(old, new, 1)
    data = text.encode("utf-8")
    if not output.exists() or output.read_bytes() != data:
        output.write_bytes(data)


def address_binding_changes() -> list[tuple[str, str]]:
    return [
        ("#include <algorithm>",
         '''#include <algorithm>
#include <array>
#include "xc3_fault_trace.h"'''),
        ("    std::mutex fault_mu;",
         '''    // Optional, bounded driver-reported mappings, including unbinds.
    struct AddressEvent {
        VkDeviceAddress base;
        VkDeviceSize size;
        uint64_t handle;
        VkObjectType object_type;
        VkDeviceAddressBindingTypeEXT event;
        VkDeviceAddressBindingFlagsEXT flags;
    };
    using AddressHistory = std::array<AddressEvent, 8192>;
    std::unique_ptr<AddressHistory> address_history;
    std::mutex address_mu;
    uint64_t address_events = 0;
    std::mutex fault_mu;'''),
        ("    const char* id = data && data->pMessageIdName ? data->pMessageIdName : \"\";",
         '''    if (type & VK_DEBUG_UTILS_MESSAGE_TYPE_DEVICE_ADDRESS_BINDING_BIT_EXT) {
        if (impl->address_history && data) {
            for (auto* ext = static_cast<const VkBaseInStructure*>(data->pNext); ext; ext = ext->pNext) {
                if (ext->sType != VK_STRUCTURE_TYPE_DEVICE_ADDRESS_BINDING_CALLBACK_DATA_EXT) continue;
                const auto& binding = *reinterpret_cast<const VkDeviceAddressBindingCallbackDataEXT*>(ext);
                std::lock_guard<std::mutex> lock(impl->address_mu);
                for (uint32_t i = 0; i < data->objectCount; ++i) {
                    const auto& object = data->pObjects[i];
                    auto& history = *impl->address_history;
                    history[impl->address_events++ % history.size()] = {
                        binding.baseAddress, binding.size, object.objectHandle, object.objectType,
                        binding.bindingType, binding.flags};
                    xc3_fault::state->event(impl->address_events, object.objectHandle, binding.baseAddress,
                        binding.size, object.objectType, binding.bindingType == VK_DEVICE_ADDRESS_BINDING_TYPE_BIND_EXT);
                }
                break;
            }
        }
        return VK_FALSE;
    }
    const char* id = data && data->pMessageIdName ? data->pMessageIdName : "";'''),
        ("    if (debug_utils_) vkCreateDebugUtilsMessengerEXT(instance_, &dbg, nullptr, &messenger_);",
         '''    const bool want_address_report = config_get_bool("gfx", "fault_address_bindings", false);
    if (want_address_report && features_.debug_labels) {
        if (!debug_utils_) {
            dbg.messageSeverity = VK_DEBUG_UTILS_MESSAGE_SEVERITY_INFO_BIT_EXT;
            dbg.messageType = 0;
        }
        dbg.messageType |= VK_DEBUG_UTILS_MESSAGE_TYPE_DEVICE_ADDRESS_BINDING_BIT_EXT;
    }
    if (debug_utils_ || (dbg.messageType & VK_DEBUG_UTILS_MESSAGE_TYPE_DEVICE_ADDRESS_BINDING_BIT_EXT))
        vkCreateDebugUtilsMessengerEXT(instance_, &dbg, nullptr, &messenger_);'''),
        ("    // VK_EXT_device_fault: when the GPU drops the device,",
         '''    VkPhysicalDeviceAddressBindingReportFeaturesEXT address_report = {
        VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_ADDRESS_BINDING_REPORT_FEATURES_EXT};
    if (want_address_report && messenger_)
        add_ext(VK_EXT_DEVICE_ADDRESS_BINDING_REPORT_EXTENSION_NAME, &address_report);
    // VK_EXT_device_fault: when the GPU drops the device,'''),
        ("    vkGetPhysicalDeviceFeatures2(physical_, &avail);",
         '''    vkGetPhysicalDeviceFeatures2(physical_, &avail);
    if (address_report.reportAddressBinding) {
        xc3_fault::init();
        impl_->address_history = std::make_unique<Impl::AddressHistory>();
    }
    if (want_address_report)
        NXLOG_I(kTag, "fault address binding history: %s", impl_->address_history ? "on" : "unavailable");'''),
        ('''        out += buf;
    }
    for (size_t i = 0; i < counts.vendorInfoCount''',
         '''        out += buf;
        if (!impl_->address_history) continue;
        std::lock_guard<std::mutex> lock(impl_->address_mu);
        const auto& history = *impl_->address_history;
        const uint64_t count = std::min<uint64_t>(history.size(), impl_->address_events);
        const uint64_t mask = a.addressPrecision ? a.addressPrecision - 1 : 0;
        const uint64_t first = a.reportedAddress & ~mask;
        const uint64_t last = a.reportedAddress | mask;
        out += xc3_fault::state->overlaps(first, last);
        unsigned matches = 0;
        for (uint64_t event = impl_->address_events; event > impl_->address_events - count && matches < 8; --event) {
            const auto& e = history[(event - 1) % history.size()];
            if (!e.size || e.base > last || (first >= e.base && first - e.base >= e.size)) continue;
            ++matches;
            std::snprintf(buf, sizeof buf,
                          "; candidate address event %llu %s type %d handle 0x%llx base 0x%llx size 0x%llx flags 0x%x",
                          static_cast<unsigned long long>(event),
                          e.event == VK_DEVICE_ADDRESS_BINDING_TYPE_BIND_EXT ? "bind" : "unbind",
                          static_cast<int>(e.object_type), static_cast<unsigned long long>(e.handle),
                          static_cast<unsigned long long>(e.base), static_cast<unsigned long long>(e.size), e.flags);
            out += buf;
        }
        if (!matches) out += "; no match in bounded address binding history";
    }
    for (size_t i = 0; i < counts.vendorInfoCount'''),
    ]


def terminal_loss_change(source: Path) -> tuple[str, str]:
    text = source.read_text(encoding="utf-8")
    start = "    if (!impl_->device_lost.exchange(true, std::memory_order_acq_rel)) {\n"
    end = "    }\n    return true;\n}\n\nstd::string Device::query_device_fault() const {"
    first = text.index(start) + len(start)
    body = text[first:text.index(end, first)]
    return (
        start + body + end,
        start + "        try {\n" + indent(body, "    ") +
        "        } catch (...) {\n"
        "            // Snapshot collection can fail. The session still has a lost device.\n"
        "        }\n"
        "        ouroboros::exit_after_device_loss();\n" + end,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gfx", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    patch(args.gfx / "vk_device.cpp", args.out / "vk_device.cpp", [
        *address_binding_changes(),
        ('    if (sl_gipa) {\n        // Resolve the device loader',
         '''    if (impl_->address_history) {
        xc3_fault::enabled.store(true);
        NXLOG_I(kTag, "Issue16 address binding feature enabled after vkCreateDevice");
    }
    if (sl_gipa) {
        // Resolve the device loader'''),
        terminal_loss_change(args.gfx / "vk_device.cpp"),
        ('            snap += diag_extra_reports();',
         '''            snap += diag_extra_reports();
            if (xc3_fault::enabled.load()) snap += xc3_fault::draws().report();'''),
        ('namespace nxrt::gfx {', 'namespace ouroboros { [[noreturn]] void exit_after_device_loss(); }\n\nnamespace nxrt::gfx {'),
        ('        sr = vkQueueSubmit(queue_, 1, &si, impl_->once_fence);',
         '        sr = device_lost() ? VK_ERROR_DEVICE_LOST : vkQueueSubmit(queue_, 1, &si, impl_->once_fence);'),
    ])
    patch(args.gfx / "vk_renderer.cpp", args.out / "vk_renderer.cpp", [
        ('            submit_r = vkQueueSubmit2(s.dev->queue(), 1, &si, slot.fence);',
         '            if (!s.dev->device_lost()) submit_r = vkQueueSubmit2(s.dev->queue(), 1, &si, slot.fence);'),
        ('        if (submit_r == VK_SUCCESS && !s.headless) {',
         '        if (submit_r == VK_SUCCESS && !s.headless && !s.dev->device_lost()) {'),
        ('    s.st.frames++;\n    s.frame_number++;',
         '    if (s.dev->device_lost()) return;\n    s.st.frames++;\n    s.frame_number++;'),
    ])
    patch(args.gfx / "nvn" / "nvn_gpu.cpp", args.out / "nvn_gpu.cpp", [
        ('#include <algorithm>', '#include <algorithm>\n#include "xc3_fault_trace.h"'),
        ('        auto fn = std::move(g->deferred.front().fn);\n        g->deferred.pop_front();\n        g_gauge_deferred.sub(1);\n        fn();',
         '''        const uint64_t retirement_serial = g->deferred.front().serial;
        auto fn = std::move(g->deferred.front().fn);
        g->deferred.pop_front();
        g_gauge_deferred.sub(1);
        if (xc3_fault::enabled.load()) { xc3_fault::Retiring scope(retirement_serial); fn(); }
        else fn();'''),
        ('    if (v > g->completed.load()) g->completed.store(v);',
         '    if (v > g->completed.load()) { g->completed.store(v); if (xc3_fault::enabled.load()) xc3_fault::completed.store(v); }'),
        ('''    if (vkGetSemaphoreCounterValue(g->dev->device(), g->present_timeline, &v) == VK_SUCCESS && v > g->present_completed)
        g->present_completed = v;''',
         '''    const VkResult r = vkGetSemaphoreCounterValue(g->dev->device(), g->present_timeline, &v);
    if (r == VK_ERROR_DEVICE_LOST || (r == VK_SUCCESS && v == UINT64_MAX)) {
        g->dev->note_device_lost(VK_ERROR_DEVICE_LOST, "vkGetSemaphoreCounterValue(nvn present timeline)");
    } else if (r == VK_SUCCESS && v > g->present_completed) {
        g->present_completed = v;
    }'''),
        ('''    const bool lost = g->dev->device_lost();
    // Per the Vulkan spec, once VK_ERROR_DEVICE_LOST is observed all previously submitted commands are terminated and
    // destroying child objects of the lost device remains valid. Without draining here, defer_destroy closures (such as
    // mirror_capture CapArenas, textures, and pools) leak unboundedly after device loss (#81).
    const uint64_t done = lost ? UINT64_MAX : read_completed();''',
         '''    if (g->dev->device_lost()) return;
    const uint64_t done = read_completed();'''),
        ('        if (!lost && budget_ns > 0 && ran >= 4 &&',
         '        if (budget_ns > 0 && ran >= 4 &&'),
        ('                if (!lost && g->upload_pool.size() < kUploadPoolMax) g->upload_pool.push_back(b);',
         '                if (g->upload_pool.size() < kUploadPoolMax) g->upload_pool.push_back(b);'),
        ("""    if (lost && !g->upload_pool.empty()) {
        for (auto& b : g->upload_pool) g->dev->destroy_buffer(b);
        g->upload_pool.clear();
    }
""", ""),
        ('        nxrt::hitch_phase_add(nxrt::kHpRenderLockWait, nxrt::hitch_ticks() - tl);\n        r = vkQueueSubmit2(g->dev->queue(), 1, &si, VK_NULL_HANDLE);',
         '        nxrt::hitch_phase_add(nxrt::kHpRenderLockWait, nxrt::hitch_ticks() - tl);\n        r = g->dev->device_lost() ? VK_ERROR_DEVICE_LOST : vkQueueSubmit2(g->dev->queue(), 1, &si, VK_NULL_HANDLE);'),
        ('        r = vkQueueSubmit2(g->dev->queue(), 1, &si, VK_NULL_HANDLE);',
         '        r = g->dev->device_lost() ? VK_ERROR_DEVICE_LOST : vkQueueSubmit2(g->dev->queue(), 1, &si, VK_NULL_HANDLE);'),
        ('    if (g->dev->device_lost()) return true;\n    if (g->completed.load() >= serial) return true;',
         '    if (g->completed.load() >= serial) return true;\n    if (g->dev->device_lost()) return false;'),
        ('    if (!g || !serial || g->dev->device_lost() || serial_done(serial)) return true;',
         '    if (serial_done(serial)) return true;\n    if (g->dev->device_lost()) return false;'),
        ('    if (!g || !window) return;\n    NXFT("present.call");',
         '    if (!g || !window || g->dev->device_lost()) return;\n    NXFT("present.call");'),
        ('void present_again() {\n    if (!g) return;',
         'void present_again() {\n    if (!g || g->dev->device_lost()) return;'),
    ])


if __name__ == "__main__":
    main()
