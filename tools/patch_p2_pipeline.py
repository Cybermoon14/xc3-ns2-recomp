"""Keep expensive pipelines available after a clean shutdown without adding gameplay cache writes."""

from argparse import ArgumentParser
from pathlib import Path

import runpy

helpers = runpy.run_path(str(Path(__file__).with_name("patch_p1_performance.py")))
replace_once = helpers["replace_once"]
write_changed = helpers["write_changed"]


def patch_pipeline(text: str) -> str:
    line = "std::mutex g_cache_mu;"
    text = replace_once(text, line, "std::atomic<bool> g_expensive_draw_compile{false};\n" + line, "slow_draw_cache_flag")
    text = replace_once(
        text,
        '    NXFT("pipe.cache.save");\n    std::vector<char> data;',
        '    NXFT("pipe.cache.save");\n'
        '    std::lock_guard<std::mutex> save_lk(g_save_mu);  // order snapshots and disk publication together\n'
        '    std::vector<char> data;',
        "cache_snapshot_order",
    )
    text = replace_once(
        text,
        "        g_cache_dirty.store(false);\n        g_new_since_save.store(0);\n        if (vkGetPipelineCacheData",
        "        if (vkGetPipelineCacheData",
        "cache_snapshot_retry",
    )
    text = replace_once(
        text,
        "        path = g_cache_path;\n    }\n    std::lock_guard<std::mutex> save_lk(g_save_mu);",
        "        path = g_cache_path;\n    }",
        "cache_snapshot_publisher",
    )
    # Only discard the dirty information after a complete write. Preserve work
    # done after the snapshot; restore the countdown on disk failure.
    text = replace_once(
        text,
        "    std::string path;\n    {\n        std::unique_lock<std::shared_mutex> lk(g_cache_rw_mu);",
        "    std::string path;\n    uint32_t saved_count = 0;\n    bool expensive = false;\n"
        "    {\n        std::unique_lock<std::shared_mutex> lk(g_cache_rw_mu);",
        "cache_saved_counts_storage",
    )
    text = replace_once(
        text,
        "        path = g_cache_path;\n    }",
        "        path = g_cache_path;\n        g_cache_dirty.store(false);\n"
        "        saved_count = g_new_since_save.exchange(0);\n        expensive = g_expensive_draw_compile.exchange(false);\n    }\n"
        "    auto retry = [&] {\n        g_cache_dirty.store(true);\n"
        "        g_new_since_save.fetch_add(saved_count, std::memory_order_relaxed);\n"
        "        if (expensive) g_expensive_draw_compile.store(true);\n    };",
        "cache_restore_on_error",
    )
    text = replace_once(text, "        if (!f) return;\n        f.write(data.data(), static_cast<std::streamsize>(n));\n        if (!f) return;",
        "        if (!f) { retry(); return; }\n        f.write(data.data(), static_cast<std::streamsize>(n));\n"
        "        f.close();\n        if (!f) { retry(); return; }", "cache_complete_file")
    text = replace_once(
        text,
        """    if (ec) {
        std::filesystem::remove(path, ec);
        std::filesystem::rename(tmp, path, ec);
    }""",
        """    if (ec) retry();  // retain the last good cache when publication fails""",
        "cache_never_delete_previous",
    )
    text = replace_once(
        text,
        "    if (!g_cache_big || g_new_since_save.load(std::memory_order_relaxed) >= 300) save_cache();",
        """    if (!g_cache_big || g_new_since_save.load(std::memory_order_relaxed) >= 300 ||
        g_expensive_draw_compile.load(std::memory_order_relaxed)) save_cache();""",
        "persist_expensive_compiles_on_exit",
    )
    text = replace_once(text, "    if (!g_cache_big || g_new_since_save.load() >= 300) save_cache();",
                        "    pipeline_cache_flush();", "flush_expensive_pipeline_on_shutdown")
    text = replace_once(text, "        g_new_since_save.store(0);\n        g_cache_path.clear();",
                        "        g_new_since_save.store(0);\n        g_expensive_draw_compile.store(false);\n        g_cache_path.clear();",
                        "reset_expensive_compile_on_shutdown")
    # The driver cache and prewarm are hints. Only ask for an asynchronous
    # miss when this run permits omission. A null pending pointer uses the
    # backend's exact-key path (join the part owner or build the missing part).
    text = replace_once(
        text,
        "    pipe = gpl_link(key, layout, later ? nullptr : &up, &pending); // linked from shader parts compiled ahead (null: not eligible or a part failed)",
        """    static const bool allow_defer = nxrt::config_get_bool("nvn", "gpl_async", true);
    const auto link_start = std::chrono::steady_clock::now();
    pipe = gpl_link(key, layout, later ? nullptr : &up, allow_defer ? &pending : nullptr);
    if (!allow_defer) {
        const auto elapsed = std::chrono::steady_clock::now() - link_start;
        if (pipe && elapsed >= std::chrono::milliseconds(50))
            g_expensive_draw_compile.store(true, std::memory_order_relaxed);
        // Only on prewarm misses. Include target formats and stage identities
        // for attribution without tracking every descriptor or every draw.
        static unsigned misses = 0;
        ++misses;
        if (misses == 1 || elapsed >= std::chrono::milliseconds(8))
            NXLOG_I(kTag, "required draw #%u %s %.2f ms vs=%s fs=%s colors=%u fmt=%u depth=%u mask0=%u",
                    misses, pipe ? "linked" : "whole fallback",
                    std::chrono::duration<double, std::milli>(elapsed).count(),
                    key.stage[0] ? key.stage[0]->hash.c_str() : "-", key.stage[1] ? key.stage[1]->hash.c_str() : "-",
                    key.color_count, key.color_format[0], key.depth_format, unsigned(key.write_mask[0]));
    }""",
        "require_current_draw",
    )
    # Do not permanently poison a key after a failed whole-pipeline fallback.
    # A real driver failure remains visible. Preserve a pending prewarm upgrade.
    text = replace_once(
        text,
        "    g_gfx_keys.add(1);                           // every path below adds one entry to the bucket",
        "    if (pipe || pending) g_gfx_keys.add(1);",
        "count_linked_entries",
    )
    text = replace_once(
        text,
        "    bucket.push_back({key, pipe, VK_NULL_HANDLE, up});   // up: the key file's build, when one is under way, replaces this one (same pipeline)",
        """    if (!pipe && !allow_defer) {
        NXLOG_E(kTag, "required graphics pipeline unavailable: key=%llx vs=%s fs=%s",
                static_cast<unsigned long long>(h), key.stage[0] ? key.stage[0]->hash.c_str() : "-",
                key.stage[1] ? key.stage[1]->hash.c_str() : "-");
        if (!up) return VK_NULL_HANDLE;
    }
    g_gfx_keys.add(1);
    bucket.push_back({key, pipe, VK_NULL_HANDLE, up});""",
        "retry_failed_required_draw",
    )
    return replace_once(text, """    NXFT("pipe.create");
    pipe = build_graphics_pipeline(key, layout);
    if (pipe) {
        ++g_pipeline_count;""", """    NXFT("pipe.create");
    const auto start = std::chrono::steady_clock::now();
    pipe = build_graphics_pipeline(key, layout);
    if (pipe) {
        if (std::chrono::steady_clock::now() - start >= std::chrono::milliseconds(50))
            g_expensive_draw_compile.store(true, std::memory_order_relaxed);
        ++g_pipeline_count;""", "track_only_blocking_draw_compile")


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    write_changed(args.output, patch_pipeline(args.source.read_text(encoding="utf-8")))
