// Native Win32 UTF-16LE Unicode-safe NASM shim for Project Ouroboros (Issue #9 / BUG-007).
// Allows legacy ANSI NASM 2.16.x on Windows to assemble dav1d x86-64 files cleanly when
// source, include, launcher, or build output paths contain non-ASCII Unicode characters
// (such as U+2013 EN DASH) or spaces/long paths, while preserving full x86-64 AVX2/AVX-512/SSE
// assembly optimizations and Ninja depfile tracking.
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

namespace {

std::wstring utf8_to_wide(const std::string& s) {
    if (s.empty()) return L"";
    int n = MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), nullptr, 0);
    if (n <= 0) return L"";
    std::wstring out(static_cast<size_t>(n), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, s.data(), static_cast<int>(s.size()), out.data(), n);
    return out;
}

std::string wide_to_utf8(const std::wstring& w) {
    if (w.empty()) return "";
    int n = WideCharToMultiByte(CP_UTF8, 0, w.data(), static_cast<int>(w.size()), nullptr, 0, nullptr, nullptr);
    if (n <= 0) return "";
    std::string out(static_cast<size_t>(n), '\0');
    WideCharToMultiByte(CP_UTF8, 0, w.data(), static_cast<int>(w.size()), out.data(), n, nullptr, nullptr);
    return out;
}

bool is_pure_ascii_short(const std::wstring& s, size_t max_len = 180) {
    if (s.size() > max_len) return false;
    for (wchar_t ch : s) {
        if (ch < 32 || ch >= 127) return false;
    }
    return true;
}

std::wstring normalize_slashes(std::wstring s, wchar_t sep = L'\\') {
    for (auto& ch : s) {
        if (ch == L'/' || ch == L'\\') ch = sep;
    }
    while (s.size() > 3 && s.back() == sep) s.pop_back();
    return s;
}

std::wstring lowercase_ascii_fold(const std::wstring& s) {
    std::wstring out = normalize_slashes(s, L'\\');
    if (!out.empty()) {
        CharLowerBuffW(out.data(), static_cast<DWORD>(out.size()));
    }
    return out;
}

std::wstring win_long_path(const std::wstring& raw) {
    std::wstring p = normalize_slashes(raw, L'\\');
    if (p.rfind(L"\\\\?\\", 0) == 0) return p;
    if (p.size() < 240) return p;
    if (p.rfind(L"\\\\", 0) == 0) return L"\\\\?\\UNC\\" + p.substr(2);
    if (p.size() >= 2 && p[1] == L':') return L"\\\\?\\" + p;
    return p;
}

bool ensure_parent_dirs(const std::wstring& file_path) {
    std::wstring p = normalize_slashes(file_path, L'\\');
    size_t pos = p.find_last_of(L'\\');
    if (pos == std::wstring::npos || pos <= 2) return true;
    std::wstring dir = p.substr(0, pos);
    for (size_t i = 3; i <= dir.size(); ++i) {
        if (i == dir.size() || dir[i] == L'\\') {
            std::wstring sub = dir.substr(0, i);
            if (sub.size() >= 2 && sub.back() == L':') continue;
            std::wstring lp = win_long_path(sub);
            if (!CreateDirectoryW(lp.c_str(), nullptr)) {
                DWORD err = GetLastError();
                if (err != ERROR_ALREADY_EXISTS) return false;
            }
        }
    }
    return true;
}

bool remove_dir_recursive(const std::wstring& dir) {
    std::wstring lp = win_long_path(dir);
    WIN32_FIND_DATAW fd{};
    HANDLE h = FindFirstFileW((lp + L"\\*").c_str(), &fd);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (wcscmp(fd.cFileName, L".") == 0 || wcscmp(fd.cFileName, L"..") == 0) continue;
            std::wstring child = dir + L"\\" + fd.cFileName;
            if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
                if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT)) {
                    remove_dir_recursive(child);
                } else {
                    RemoveDirectoryW(win_long_path(child).c_str());
                }
            } else {
                SetFileAttributesW(win_long_path(child).c_str(), FILE_ATTRIBUTE_NORMAL);
                DeleteFileW(win_long_path(child).c_str());
            }
        } while (FindNextFileW(h, &fd));
        FindClose(h);
    }
    return RemoveDirectoryW(lp.c_str()) != 0;
}

bool copy_asm_tree(const std::wstring& src_dir, const std::wstring& dst_dir) {
    if (!CreateDirectoryW(win_long_path(dst_dir).c_str(), nullptr)) {
        if (GetLastError() != ERROR_ALREADY_EXISTS) return false;
    }
    WIN32_FIND_DATAW fd{};
    HANDLE h = FindFirstFileW((win_long_path(src_dir) + L"\\*").c_str(), &fd);
    if (h == INVALID_HANDLE_VALUE) return false;
    bool ok = true;
    do {
        if (wcscmp(fd.cFileName, L".") == 0 || wcscmp(fd.cFileName, L"..") == 0) continue;
        std::wstring s_child = src_dir + L"\\" + fd.cFileName;
        std::wstring d_child = dst_dir + L"\\" + fd.cFileName;
        if (fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) {
            if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT)) {
                if (!copy_asm_tree(s_child, d_child)) ok = false;
            }
        } else {
            std::wstring name = fd.cFileName;
            std::wstring low = lowercase_ascii_fold(name);
            if (low.size() >= 4 && (low.ends_with(L".asm") || low.ends_with(L".inc") || low.ends_with(L".mac"))) {
                if (!CopyFileW(win_long_path(s_child).c_str(), win_long_path(d_child).c_str(), FALSE)) {
                    ok = false;
                }
            }
        }
    } while (FindNextFileW(h, &fd));
    FindClose(h);
    return ok;
}

bool read_file_bytes(const std::wstring& path, std::string& out) {
    HANDLE h = CreateFileW(win_long_path(path).c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr,
                           OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) return false;
    LARGE_INTEGER sz{};
    if (!GetFileSizeEx(h, &sz) || sz.QuadPart < 0 || sz.QuadPart > 64 * 1024 * 1024) {
        CloseHandle(h);
        return false;
    }
    out.resize(static_cast<size_t>(sz.QuadPart));
    DWORD total = 0;
    while (total < out.size()) {
        DWORD chunk = 0;
        if (!ReadFile(h, out.data() + total, static_cast<DWORD>(out.size() - total), &chunk, nullptr) || chunk == 0) {
            CloseHandle(h);
            return false;
        }
        total += chunk;
    }
    CloseHandle(h);
    return true;
}

bool write_file_atomic(const std::wstring& dest_path, const char* data, size_t size) {
    if (!ensure_parent_dirs(dest_path)) return false;
    std::wstring tmp = dest_path + L".tmp." + std::to_wstring(GetCurrentProcessId());
    HANDLE h = CreateFileW(win_long_path(tmp).c_str(), GENERIC_WRITE, 0, nullptr,
                           CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (h == INVALID_HANDLE_VALUE) return false;
    size_t written_total = 0;
    while (written_total < size) {
        DWORD chunk = 0;
        DWORD to_write = static_cast<DWORD>(size - written_total);
        if (!WriteFile(h, data + written_total, to_write, &chunk, nullptr)) {
            CloseHandle(h);
            DeleteFileW(win_long_path(tmp).c_str());
            return false;
        }
        written_total += chunk;
    }
    CloseHandle(h);
    if (!MoveFileExW(win_long_path(tmp).c_str(), win_long_path(dest_path).c_str(),
                     MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        DeleteFileW(win_long_path(tmp).c_str());
        return false;
    }
    return true;
}

bool copy_file_atomic(const std::wstring& src_path, const std::wstring& dest_path) {
    if (!ensure_parent_dirs(dest_path)) return false;
    std::wstring tmp = dest_path + L".tmp." + std::to_wstring(GetCurrentProcessId());
    if (!CopyFileW(win_long_path(src_path).c_str(), win_long_path(tmp).c_str(), FALSE)) {
        return false;
    }
    if (!MoveFileExW(win_long_path(tmp).c_str(), win_long_path(dest_path).c_str(),
                     MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
        DeleteFileW(win_long_path(tmp).c_str());
        return false;
    }
    return true;
}

std::wstring quote_arg(const std::wstring& arg) {
    if (arg.empty()) return L"\"\"";
    if (arg.find_first_of(L" \t\n\v\"") == std::wstring::npos) return arg;
    std::wstring out = L"\"";
    size_t bs = 0;
    for (wchar_t ch : arg) {
        if (ch == L'\\') {
            ++bs;
        } else if (ch == L'"') {
            out.append(bs * 2 + 1, L'\\');
            out.push_back(L'"');
            bs = 0;
        } else {
            out.append(bs, L'\\');
            out.push_back(ch);
            bs = 0;
        }
    }
    out.append(bs * 2, L'\\');
    out.push_back(L'"');
    return out;
}

int run_process_w(const std::wstring& exe, const std::vector<std::wstring>& args, const std::wstring& cwd) {
    std::wstring cmd = quote_arg(exe);
    for (const auto& a : args) {
        cmd.push_back(L' ');
        cmd += quote_arg(a);
    }
    STARTUPINFOW si{};
    si.cb = sizeof(si);
    PROCESS_INFORMATION pi{};
    std::vector<wchar_t> mutable_cmd(cmd.begin(), cmd.end());
    mutable_cmd.push_back(L'\0');
    BOOL ok = CreateProcessW(
        exe.c_str(),
        mutable_cmd.data(),
        nullptr,
        nullptr,
        TRUE,
        0,
        nullptr,
        cwd.empty() ? nullptr : cwd.c_str(),
        &si,
        &pi
    );
    if (!ok) {
        std::fwprintf(stderr, L"nasm_unicode_shim: failed to launch NASM (Win32 error %lu)\n", GetLastError());
        return 1;
    }
    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD exit_code = 1;
    GetExitCodeProcess(pi.hProcess, &exit_code);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return static_cast<int>(exit_code);
}

std::string escape_depfile_path(const std::string& p) {
    std::string out;
    out.reserve(p.size() + 8);
    for (char c : p) {
        if (c == ' ') {
            out += "\\ ";
        } else if (c == '$') {
            out += "$$";
        } else {
            out.push_back(c);
        }
    }
    return out;
}

void replace_all(std::string& text, const std::string& from, const std::string& to) {
    if (from.empty()) return;
    size_t pos = 0;
    while ((pos = text.find(from, pos)) != std::string::npos) {
        text.replace(pos, from.size(), to);
        pos += to.size();
    }
}

struct ShimConfig {
    std::wstring real_nasm;
    std::wstring work_root;
    // (ascii_staged_dir, original_unicode_dir)
    std::vector<std::pair<std::wstring, std::wstring>> dir_maps;
};

bool load_config(const std::wstring& exe_path, ShimConfig& cfg) {
    size_t slash = exe_path.find_last_of(L"\\/");
    std::wstring dir = (slash == std::wstring::npos) ? L"." : exe_path.substr(0, slash);
    std::wstring cfg_path = dir + L"\\nasm_shim.cfg";
    std::string raw;
    if (!read_file_bytes(cfg_path, raw)) return false;
    size_t start = 0;
    while (start < raw.size()) {
        size_t end = raw.find('\n', start);
        if (end == std::string::npos) end = raw.size();
        std::string line = raw.substr(start, end - start);
        if (!line.empty() && line.back() == '\r') line.pop_back();
        start = end + 1;
        if (line.rfind("nasm=", 0) == 0) {
            cfg.real_nasm = utf8_to_wide(line.substr(5));
        } else if (line.rfind("work=", 0) == 0) {
            cfg.work_root = utf8_to_wide(line.substr(5));
        } else if (line.rfind("map=", 0) == 0) {
            std::string body = line.substr(4);
            size_t bar = body.find('|');
            if (bar != std::string::npos) {
                cfg.dir_maps.emplace_back(utf8_to_wide(body.substr(0, bar)), utf8_to_wide(body.substr(bar + 1)));
            }
        }
    }
    return !cfg.real_nasm.empty() && !cfg.work_root.empty();
}

bool validate_x64_coff(const std::wstring& obj_path) {
    std::string bytes;
    if (!read_file_bytes(obj_path, bytes)) return false;
    if (bytes.size() < 20) return false;
    unsigned char b0 = static_cast<unsigned char>(bytes[0]);
    unsigned char b1 = static_cast<unsigned char>(bytes[1]);
    return (b0 == 0x64 && b1 == 0x86);
}

}  // namespace

int wmain(int argc, wchar_t** argv) {
    wchar_t self_buf[32768];
    DWORD self_len = GetModuleFileNameW(nullptr, self_buf, 32768);
    if (self_len == 0 || self_len >= 32768) {
        std::fwprintf(stderr, L"nasm_unicode_shim: unable to determine shim path\n");
        return 1;
    }
    ShimConfig cfg;
    if (!load_config(std::wstring(self_buf, self_len), cfg)) {
        std::fwprintf(stderr, L"nasm_unicode_shim: missing or invalid nasm_shim.cfg\n");
        return 1;
    }

    // Simple passthrough for -v / --version / -h / --help
    if (argc == 2 && (wcscmp(argv[1], L"-v") == 0 || wcscmp(argv[1], L"--version") == 0 ||
                      wcscmp(argv[1], L"-h") == 0 || wcscmp(argv[1], L"--help") == 0)) {
        return run_process_w(cfg.real_nasm, {argv[1]}, L"");
    }

    // Create unique per-invocation ASCII-safe scratch dir for concurrent Ninja safety.
    std::wstring job_dir = normalize_slashes(cfg.work_root, L'\\') + L"\\job_" +
                           std::to_wstring(GetCurrentProcessId()) + L"_" +
                           std::to_wstring(GetTickCount64());
    if (!ensure_parent_dirs(job_dir + L"\\sentinel")) {
        std::fwprintf(stderr, L"nasm_unicode_shim: failed to create ASCII-safe job directory\n");
        return 1;
    }

    std::vector<std::wstring> nasm_args;
    std::wstring real_out_obj;
    std::wstring real_dep_file;
    std::wstring real_mq_target;
    std::wstring real_input_asm;
    std::wstring staged_out_obj = job_dir + L"\\out.obj";
    std::wstring staged_dep_file = job_dir + L"\\out.d";
    std::wstring staged_input_asm;
    std::vector<std::pair<std::wstring, std::wstring>> active_inc_maps = cfg.dir_maps;
    int inc_counter = 0;

    auto resolve_include_dir = [&](const std::wstring& raw_dir) -> std::wstring {
        if (is_pure_ascii_short(raw_dir)) return raw_dir;
        std::wstring folded = lowercase_ascii_fold(raw_dir);
        for (const auto& kv : active_inc_maps) {
            if (lowercase_ascii_fold(kv.second) == folded) {
                return kv.first + L"\\";
            }
        }
        std::wstring staged_inc = job_dir + L"\\inc_" + std::to_wstring(inc_counter++);
        if (!copy_asm_tree(raw_dir, staged_inc)) {
            return L"";
        }
        active_inc_maps.emplace_back(staged_inc, normalize_slashes(raw_dir, L'\\'));
        return staged_inc + L"\\";
    };

    for (int i = 1; i < argc; ++i) {
        std::wstring a = argv[i];
        if (a == L"-o" && i + 1 < argc) {
            real_out_obj = argv[++i];
            nasm_args.push_back(L"-o");
            nasm_args.push_back(staged_out_obj);
        } else if ((a == L"-MF" || a == L"-MD") && i + 1 < argc) {
            real_dep_file = argv[++i];
            nasm_args.push_back(a);
            nasm_args.push_back(staged_dep_file);
        } else if (a == L"-MQ" && i + 1 < argc) {
            real_mq_target = argv[++i];
            nasm_args.push_back(L"-MQ");
            nasm_args.push_back(L"__OUROBOROS_DEP_TARGET__");
        } else if (a == L"-I" && i + 1 < argc) {
            std::wstring inc = argv[++i];
            std::wstring mapped = resolve_include_dir(inc);
            if (mapped.empty()) {
                std::fwprintf(stderr, L"nasm_unicode_shim: unable to stage include directory\n");
                remove_dir_recursive(job_dir);
                return 1;
            }
            nasm_args.push_back(L"-I");
            nasm_args.push_back(mapped);
        } else if (a.size() > 2 && a.rfind(L"-I", 0) == 0) {
            std::wstring inc = a.substr(2);
            std::wstring mapped = resolve_include_dir(inc);
            if (mapped.empty()) {
                std::fwprintf(stderr, L"nasm_unicode_shim: unable to stage include directory\n");
                remove_dir_recursive(job_dir);
                return 1;
            }
            nasm_args.push_back(L"-I" + mapped);
        } else if (a == L"-f" || a == L"-D" || a == L"-U" || a == L"-P" || a == L"-p" || a == L"-MT") {
            nasm_args.push_back(a);
            if (i + 1 < argc) nasm_args.push_back(argv[++i]);
        } else if (!a.empty() && a[0] != L'-' && real_input_asm.empty()) {
            real_input_asm = a;
            if (is_pure_ascii_short(a)) {
                staged_input_asm = a;
            } else {
                size_t slash = a.find_last_of(L"\\/");
                std::wstring base = (slash == std::wstring::npos) ? L"in.asm" : a.substr(slash + 1);
                if (!is_pure_ascii_short(base, 80)) base = L"in.asm";
                staged_input_asm = job_dir + L"\\" + base;
                if (!CopyFileW(win_long_path(a).c_str(), win_long_path(staged_input_asm).c_str(), FALSE)) {
                    std::fwprintf(stderr, L"nasm_unicode_shim: unable to stage input assembly file\n");
                    remove_dir_recursive(job_dir);
                    return 1;
                }
            }
            nasm_args.push_back(staged_input_asm);
        } else {
            nasm_args.push_back(a);
        }
    }

    int rc = run_process_w(cfg.real_nasm, nasm_args, job_dir);
    if (rc != 0) {
        remove_dir_recursive(job_dir);
        return rc;
    }

    if (!real_out_obj.empty()) {
        if (!validate_x64_coff(staged_out_obj)) {
            std::fwprintf(stderr, L"nasm_unicode_shim: NASM exited 0 but did not produce a valid x86-64 COFF object\n");
            remove_dir_recursive(job_dir);
            return 1;
        }
        if (!copy_file_atomic(staged_out_obj, real_out_obj)) {
            std::fwprintf(stderr, L"nasm_unicode_shim: unable to publish assembled object to target path (Win32 error %lu)\n", GetLastError());
            remove_dir_recursive(job_dir);
            return 1;
        }
    }

    if (!real_dep_file.empty()) {
        std::string dep_text;
        if (read_file_bytes(staged_dep_file, dep_text)) {
            if (!real_mq_target.empty()) {
                std::string mq_utf8 = escape_depfile_path(wide_to_utf8(normalize_slashes(real_mq_target, L'/')));
                replace_all(dep_text, "__OUROBOROS_DEP_TARGET__", mq_utf8);
            }
            if (!staged_input_asm.empty() && staged_input_asm != real_input_asm) {
                std::string real_in_u8 = escape_depfile_path(wide_to_utf8(normalize_slashes(real_input_asm, L'/')));
                replace_all(dep_text, wide_to_utf8(normalize_slashes(staged_input_asm, L'\\')), real_in_u8);
                replace_all(dep_text, wide_to_utf8(normalize_slashes(staged_input_asm, L'/')), real_in_u8);
            }
            for (const auto& kv : active_inc_maps) {
                std::string real_dir_u8 = escape_depfile_path(wide_to_utf8(normalize_slashes(kv.second, L'/')));
                replace_all(dep_text, wide_to_utf8(normalize_slashes(kv.first, L'\\')), real_dir_u8);
                replace_all(dep_text, wide_to_utf8(normalize_slashes(kv.first, L'/')), real_dir_u8);
            }
            if (!write_file_atomic(real_dep_file, dep_text.data(), dep_text.size())) {
                std::fwprintf(stderr, L"nasm_unicode_shim: unable to publish depfile (Win32 error %lu)\n", GetLastError());
                remove_dir_recursive(job_dir);
                return 1;
            }
        }
    }

    remove_dir_recursive(job_dir);
    return 0;
}
