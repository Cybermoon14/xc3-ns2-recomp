"""BUG-001 compatibility and interrupted retry regressions."""
import io
from contextlib import redirect_stdout
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / name) for name in ("launcher", "scripts", "tools")]
import build_lifted_r3 as builder
import clean_install
import installation_diagnostics


class ToolchainRegression(unittest.TestCase):
    def test_reported_descriptor_is_rejected_before_build_or_network(self):
        msvc = Path("test/14.52.37025/include")
        with mock.patch.object(clean_install, "read_toolchain", return_value={"VcInclude": msvc}):
            with self.assertRaisesRegex(ValueError, r"14\.52\.37025.*14\.44.*Clang"):
                clean_install.verify_toolchain(Path("unused"))

    @unittest.skipUnless(shutil.which("pwsh") or shutil.which("powershell"), "PowerShell not available")
    def test_supported_toolset_in_second_installation(self):
        with tempfile.TemporaryDirectory(prefix="toolsets ") as directory:
            root = Path(directory)
            for name in ("VS 18/14.52.37025", "VS 17/14.44.35207", "VS 17/14.44.35000"):
                (root / name).mkdir(parents=True)
            shell = shutil.which("pwsh") or shutil.which("powershell")
            ps = (". './launcher/msvc_toolset.ps1'; "
                  "$names = @(Get-SupportedMsvcToolsets -Roots @((Join-Path $env:OUROBOROS_FIXTURE 'VS 18'),"
                  "(Join-Path $env:OUROBOROS_FIXTURE 'VS 17')) | ForEach-Object Name); $names")
            result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                                     "-Command", ps], cwd=ROOT, env={**os.environ, "OUROBOROS_FIXTURE": directory},
                                    check=True, capture_output=True, text=True)
            self.assertEqual(result.stdout.split(), ["14.44.35207", "14.44.35000"])

    def test_repeated_real_fatal_message_is_independent_of_include_trace(self):
        message = 'error: STL1000: Unexpected compiler version, expected Clang 22 or newer.'
        for filename in ("a.cpp", "b.cpp", "c.cpp"):
            output = f"In file included from {filename}:2:\nyvals_core.h(923,1): {message}\n    proprietary test line"
            self.assertEqual(builder.compiler_errors(output), (message.removeprefix("error: "),))

    def test_scheduler_stops_after_three_matching_fatal_diagnostics(self):
        from test_object_cache_and_pipeline import create_153_shards
        with tempfile.TemporaryDirectory(prefix="systemic failure ") as temp:
            root = Path(temp)
            lift = create_153_shards(root / "sources")
            clang = root / "clang-cl.exe"
            clang.write_bytes(b"synthetic compiler")
            args = ["build_lifted_r3", "--all", "--jobs", "1", "--clang-cl", str(clang),
                    "--recomp-include", str(root), "--lift-root", str(lift), "--out", str(root / "objects")]

            def fake_run(command, **kwargs):
                filename = Path(command[-1]).name
                output = f"In file included from {filename}:2:\nyvals_core.h(923,1): error: STL1000\n"
                return subprocess.CompletedProcess(command, 1, b"", output.encode())

            with mock.patch.object(sys, "argv", args), mock.patch.object(builder, "compiler_version", return_value="19"), \
                 mock.patch.object(builder, "memory_status_gib", return_value=(32.0, 0.5)), \
                 mock.patch.object(builder.subprocess, "run", side_effect=fake_run), redirect_stdout(io.StringIO()):
                self.assertEqual(builder.main(), 1)
            report = json.loads((root / "objects/build_failures.json").read_bytes())
            self.assertEqual(report["failed_count"], 3)
            self.assertEqual(report["unscheduled"], 150)
            self.assertFalse(any(shard["oom_suspected"] for shard in report["failures"]))

    def test_unsupported_cpu_fails_before_build(self):
        results = [
            subprocess.CompletedProcess([], 0, "resource", ""),
            subprocess.CompletedProcess([], 0, "", '"-target-feature" "+avx"'),
        ]
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(builder, "compiler_version", return_value="19"), \
             mock.patch.object(builder.subprocess, "run", side_effect=results) as process:
            with self.assertRaisesRegex(ValueError, "Unsupported instruction set"):
                builder.compiler_preflight(Path("clang-cl.exe"), Path(temp), Path(temp), "/O1", "x86-64-v3")
            self.assertEqual(process.call_count, 2)

    def test_incompatible_retry_preserves_prepared_data_and_valid_retry_reuses_it(self):
        with tempfile.TemporaryDirectory(prefix="interrupted retry ") as temp:
            root = Path(temp)
            source = root / "existing input.nup"
            source.touch()
            destination = root / "Game directory"
            prepared = destination / "game-input/prepared"
            prepared.mkdir(parents=True)
            receipt = prepared / "preparation.json"
            receipt.write_bytes(b'{"verified": true}')
            owner = destination / "source-install.json"
            owner.write_text(json.dumps({"source": str(source.resolve()), "kind": "nup",
                                         "source_toc_sha256": "test", "descriptor_sha256": "old"}), encoding="utf-8")
            original_owner = owner.read_bytes()
            backend = mock.Mock(MARKER="ouroboros-install.json")
            backend.validate.return_value = {"kind": "nup", "source_toc_sha256": "test"}
            backend.digest.return_value = "compat"
            backend.prepare.side_effect = InterruptedError("fixture stopped at resume boundary")
            with mock.patch.object(clean_install, "native_environment", return_value={}), \
                 mock.patch.object(clean_install, "link_toolchain_identity", return_value="abi"), \
                 mock.patch.object(clean_install, "verify_lifted_toolchain") as verify:
                verify.side_effect = ValueError("STL1000")
                with self.assertRaisesRegex(ValueError, "STL1000"):
                    clean_install.prepare_installation(source, destination, root / "new.json", {}, backend, False)
                backend.prepare.assert_not_called()
                self.assertEqual(owner.read_bytes(), original_owner)
                verify.side_effect = None
                with self.assertRaisesRegex(InterruptedError, "resume boundary"):
                    clean_install.prepare_installation(source, destination, root / "new.json", {}, backend, False)
            backend.prepare.assert_called_once_with(source, destination / "game-input")
            self.assertEqual(json.loads(owner.read_bytes())["descriptor_sha256"], "compat")
            self.assertEqual(receipt.read_bytes(), b'{"verified": true}')

    def test_diagnostics_excludes_source_snippets_and_private_fields(self):
        with tempfile.TemporaryDirectory(prefix="diagnosis ") as temp:
            root = Path(temp)
            objects = root / "cpu/objects"
            objects.mkdir(parents=True)
            (objects / "build_failures.json").write_text(json.dumps({"failed_count": 1, "failures": [{
                "command": ["clang-cl.exe", "/O1", "token=private-secret", r"C:\Users\Someone\input.cpp"],
                "output": "yvals_core.h: error: STL1000 expected Clang 22\n    secret_source_line();\n",
            }]}), encoding="utf-8")
            with mock.patch.object(installation_diagnostics, "hardware", return_value={}):
                report = json.dumps(installation_diagnostics.diagnostics(root, root, "Native preflight"))
            self.assertIn("STL1000", report)
            for private in ("Someone", "private-secret", "secret_source_line"):
                self.assertNotIn(private, report)


@unittest.skipUnless(os.environ.get("OUROBOROS_TEST_TOOLCHAIN"), "Portable Windows toolchain fixture not configured")
class RealPortableCompilerRegression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tools = clean_install.read_toolchain(Path(os.environ["OUROBOROS_TEST_TOOLCHAIN"]))

    def test_cpp20_compile_and_link_in_unicode_path_with_contaminated_parent(self):
        bad = {"INCLUDE": "bad", "LIB": "bad", "LIBPATH": "bad", "CL": "/DINVALID", "_CL_": "/DINVALID",
               "LINK": "/bad", "_LINK_": "/bad", "WindowsSdkDir": "bad", "CMAKE_TOOLCHAIN_FILE": "bad"}
        with tempfile.TemporaryDirectory(prefix="compilation 日本語 with spaces ") as temp, \
             mock.patch.dict(os.environ, bad):
            output = Path(temp)
            env = clean_install.native_environment(self.tools, output / "temp")
            for key in ("INCLUDE", "LIB", "LIBPATH"):
                self.assertNotEqual(env[key], "bad")
            for key in ("CL", "_CL_", "LINK", "_LINK_", "WindowsSdkDir", "CMAKE_TOOLCHAIN_FILE"):
                self.assertNotIn(key, env)
            clean_install.verify_lifted_toolchain(self.tools, env, output)
            record = json.loads((output / "compiler-preflight.json").read_bytes())
            self.assertEqual(record["exit_code"], 0)
            self.assertEqual(record["link_exit_code"], 0)
            self.assertIn("/O1", record["command"])
            self.assertIn("/clang:-march=x86-64-v3", record["command"])

    def test_real_clang_surfaces_sdk_stl_and_linker_failures(self):
        with tempfile.TemporaryDirectory(prefix="incompatible toolset ") as temp:
            root = Path(temp)
            for name, content, expected in (
                ("bit", '#error STL1000: Unexpected compiler version, expected Clang 22 or newer.\n', "STL1000"),
                ("Windows.h", "#error Incorrect Windows SDK fixture.\n", "Incorrect Windows SDK fixture"),
            ):
                with self.subTest(header=name):
                    stub = root / name
                    stub.write_text(content, encoding="utf-8")
                    env = clean_install.native_environment(self.tools)
                    env["INCLUDE"] = str(root) + os.pathsep + env["INCLUDE"]
                    try:
                        with self.assertRaisesRegex(ValueError, expected):
                            clean_install.verify_lifted_toolchain(self.tools, env, root / "logs")
                    finally:
                        stub.unlink()
            env = clean_install.native_environment(self.tools)
            missing_headers = dict(self.tools, Lifter=root)
            with self.assertRaisesRegex(ValueError, r"nxrecomp/cxx\.h.*not found"):
                clean_install.verify_lifted_toolchain(missing_headers, env, root / "logs")
            env["LIB"] = str(root)
            env["LIBPATH"] = str(root)
            with self.assertRaisesRegex(ValueError, r"kernel32\.lib|libcmt"):
                clean_install.verify_lifted_toolchain(self.tools, env, root / "logs")
