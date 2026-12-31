"""Offline smoke safety checks, without fetching or installing test packages."""
from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import BadZipFile, ZipFile, ZipInfo

from build_offline_bundle import LockedWheel, main as build_main, zip_bundle
from offline_bundle_smoke import (canonical_temp_environment, main as smoke_main, retain_verified_zip,
                                  smoke, smoke_retained_zip, verify_bundle)
from test_build_offline_bundle import data_for, wheel
from wheel_smoke import (INSTALL_WITHOUT_NETWORK, NETWORK_GUARD, clean_environment, main as wheel_main,
                         offline_install_args, verify_environment_doctor, verify_generated_project_layout)


class OfflineBundleSmokeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.batoon = wheel("batoon", requirements=("sample==1.0",))
        self.sample = wheel("sample")
        self.wheel_path = self.root / self.batoon.filename
        self.wheel_path.write_bytes(self.batoon.data)
        self.locks = [LockedWheel(self.sample.filename, self.sample.digest, "unused")]
        self.archive = self.root / "batoon.zip"
        with ZipFile(BytesIO(zip_bundle([self.batoon, self.sample]))) as original:
            self.bundle = {path: original.read(path) for path in original.namelist()}

    def check(self, files, *, extra=None, digest=None, expected_wheel_sha256=None):
        with ZipFile(self.archive, "w") as archive:
            for name, content in files.items():
                if isinstance(extra, ZipInfo) and extra.filename == name:
                    archive.writestr(extra, content)
                else:
                    archive.writestr(name, content)
            if isinstance(extra, str):
                archive.writestr(extra, b"not expected")
        outer = sha256(self.archive.read_bytes()).hexdigest() if digest is None else digest
        return verify_bundle(self.archive, outer, self.wheel_path, self.locks,
                             expected_wheel_sha256=expected_wheel_sha256)

    @staticmethod
    def recalculate_manifest(files):
        hashes = "".join(
            f"{sha256(contents).hexdigest()}  {name}\n"
            for name, contents in sorted(files.items()) if name != "SHA256SUMS"
        )
        return {**files, "SHA256SUMS": hashes.encode("ascii")}

    def test_canonical_smoke_uses_exact_archived_license_and_lock_not_checkout(self):
        archived = self.root / "exact tracked source"
        (archived / ".github" / "scripts").mkdir(parents=True)
        license_bytes = b"exact LICENSE\nsecond line\n"
        lock_bytes = b"exact archived lock\n"
        (archived / "LICENSE").write_bytes(license_bytes)
        (archived / ".github" / "scripts" / "offline-runtime.lock").write_bytes(lock_bytes)
        checkout = self.root / "checkout"
        checkout.mkdir()
        (checkout / "LICENSE").write_bytes(license_bytes.replace(b"\n", b"\r\n"))
        checkout_lock = checkout / "offline-runtime.lock"
        checkout_lock.write_bytes(b"different checkout lock")
        with (
            patch("offline_bundle_smoke.builder.ROOT", checkout),
            patch("offline_bundle_smoke.builder.LOCK", checkout_lock),
            patch("offline_bundle_smoke.builder.parse_lock", return_value=self.locks) as parse,
            patch("offline_bundle_smoke.verify_bundle", side_effect=ValueError("stop before install")) as verify,
            patch("offline_bundle_smoke.subprocess.run", side_effect=AssertionError("no install")),
            self.assertRaisesRegex(ValueError, "stop before install"),
        ):
            smoke_retained_zip(self.root, self.archive, "a"*64, self.wheel_path,
                               expected_wheel_sha256=self.batoon.digest,
                               expected_source_root=archived, canonical_temp_root=self.root)
        parse.assert_called_once_with(lock_bytes.decode("utf-8"))
        verify.assert_called_once_with(self.archive, "a"*64, self.wheel_path, self.locks,
                                       license_bytes, expected_wheel_sha256=self.batoon.digest)
        with patch("offline_bundle_smoke.verify_bundle") as verify:
            with self.assertRaisesRegex(ValueError, "regular archived license"):
                smoke_retained_zip(self.root, self.archive, "a"*64, self.wheel_path,
                                   expected_source_root=checkout)
        verify.assert_not_called()

    def test_canonical_temp_environment_resolves_existing_alias_and_cleans_all_case_variants(self):
        component = self.root / "alias component"
        component.mkdir()
        alias = component / ".."
        with patch("offline_bundle_smoke.clean_environment",
                   return_value={"TMP": "old", "temp":"alias", "tmpdir":"old", "OTHER": "keep"}):
            env = canonical_temp_environment(alias)
        exact = str(alias.resolve(strict=True))
        self.assertEqual(env, {"TEMP": exact, "TMP": exact, "TMPDIR": exact, "OTHER": "keep"})

    def test_accepts_clean_zip_but_rejects_outer_digest_and_inventory_changes(self):
        self.assertEqual(self.check(self.bundle), {k: v for k, v in self.bundle.items() if k != "SHA256SUMS"})
        with self.assertRaisesRegex(ValueError, "ZIP SHA-256"):
            self.check(self.bundle, digest="0" * 64)
        with self.assertRaisesRegex(ValueError, "permitted regular"):
            self.check(self.bundle, extra="../outside.txt")
        link = ZipInfo("README-offline.txt")
        link.create_system = 3
        link.external_attr = stat.S_IFLNK << 16
        with self.assertRaisesRegex(ValueError, "permitted regular"):
            self.check(self.bundle, extra=link)

    def test_invalid_expected_wheel_digest_rejected_before_path_or_scratch(self):
        for invalid in ("", "synthetic-private-digest", "A" * 64, "a" * 63, "a" * 65):
            with (
                self.subTest(length=len(invalid)),
                redirect_stderr(StringIO()) as errors,
                patch("offline_bundle_smoke.builder.require_regular_wheel",
                      side_effect=AssertionError("no path check")),
                patch.object(Path, "read_bytes", side_effect=AssertionError("no wheel read")),
                patch("offline_bundle_smoke.tempfile.TemporaryDirectory",
                      side_effect=AssertionError("no temp writes")),
                patch("offline_bundle_smoke.smoke", side_effect=AssertionError("no smoke")),
            ):
                self.assertEqual(smoke_main([str(self.wheel_path), "--expected-wheel-sha256", invalid]), 1)
            self.assertIn("64 lowercase hexadecimal characters", errors.getvalue())
            self.assertNotIn("synthetic-private", errors.getvalue())

    def test_wrong_expected_wheel_or_nonregular_path_stops_before_temp_and_build(self):
        destination = self.root / "must-not-be-created.zip"
        invalid_path = self.root / "synthetic-private-dir.whl"
        invalid_path.mkdir()
        for wheel_path, expected, message in (
            (self.wheel_path, "0" * 64, "does not match the accepted SHA-256"),
            (invalid_path, self.batoon.digest, "regular, non-symlink input wheel file"),
        ):
            with (
                self.subTest(message=message),
                redirect_stderr(StringIO()) as errors,
                patch("offline_bundle_smoke.tempfile.TemporaryDirectory",
                      side_effect=AssertionError("no temp writes")),
                patch("offline_bundle_smoke.smoke", side_effect=AssertionError("no smoke")),
                patch("offline_bundle_smoke.retain_verified_zip", side_effect=AssertionError("no retention")),
            ):
                self.assertEqual(smoke_main([str(wheel_path), "--expected-wheel-sha256", expected,
                                             "--keep-zip", str(destination)]), 1)
            self.assertIn(message, errors.getvalue())
            self.assertNotIn("synthetic-private", errors.getvalue())
            self.assertFalse(destination.exists())

    def test_pinned_embedded_wheel_and_current_input_must_both_match(self):
        expected = self.batoon.digest
        wanted = {k: v for k, v in self.bundle.items() if k != "SHA256SUMS"}
        self.assertEqual(self.check(self.bundle, expected_wheel_sha256=expected), wanted)
        replacement = wheel("batoon", requirements=("sample>=1.0",))
        self.assertEqual(replacement.filename, self.batoon.filename)
        self.assertNotEqual(replacement.digest, expected)
        with ZipFile(BytesIO(zip_bundle([replacement, self.sample]))) as archive:
            replaced_bundle = {name: archive.read(name) for name in archive.namelist()}
        # A self-consistent ZIP with a different embedded wheel fails even
        # when the original path still matches the previously accepted hash.
        with self.assertRaisesRegex(ValueError, "original Batoon wheel or runtime lock"):
            self.check(replaced_bundle, expected_wheel_sha256=expected)
        # If both the path and ZIP now contain the same replacement wheel,
        # the historical unpinned check accepts this different valid artifact.
        self.wheel_path.write_bytes(replacement.data)
        self.assertEqual(self.check(replaced_bundle),
                         {k: v for k, v in replaced_bundle.items() if k != "SHA256SUMS"})
        with self.assertRaisesRegex(ValueError, "does not match the accepted SHA-256"):
            self.check(replaced_bundle, expected_wheel_sha256=expected)

    def test_pin_detects_input_replacement_after_builder_before_install(self):
        scratch = self.root / "smoke-scratch"
        scratch.mkdir()
        replacement = wheel("batoon", requirements=("sample>=1.0",))
        payload = zip_bundle([replacement, self.sample])

        def simulated_builder(*args, **kwargs):
            self.wheel_path.write_bytes(replacement.data)
            (scratch / "batoon-offline.zip").write_bytes(payload)
            return subprocess.CompletedProcess([], 0,
                stdout=f"Offline ZIP SHA-256: {sha256(payload).hexdigest()}\n")

        with (
            patch("offline_bundle_smoke.subprocess.run", side_effect=simulated_builder) as run,
            patch("offline_bundle_smoke.builder.parse_lock", return_value=self.locks),
            self.assertRaisesRegex(ValueError, "does not match the accepted SHA-256"),
        ):
            smoke(scratch, self.wheel_path, None, expected_wheel_sha256=self.batoon.digest)
        run.assert_called_once()
        self.assertFalse((scratch / "extracted ZIP with spaces").exists())

    def test_cli_passes_only_explicit_expected_wheel_digest(self):
        with patch("offline_bundle_smoke.smoke", return_value=(self.archive, "a" * 64)) as fake:
            self.assertEqual(smoke_main([str(self.wheel_path)]), 0)
            self.assertEqual(len(fake.call_args.args), 3)
            self.assertEqual(fake.call_args.kwargs, {})
            self.assertEqual(smoke_main([str(self.wheel_path), "--expected-wheel-sha256", self.batoon.digest]), 0)
            self.assertEqual(len(fake.call_args.args), 3)
            self.assertEqual(fake.call_args.kwargs, {"expected_wheel_sha256": self.batoon.digest})

    def test_builder_and_smoke_admit_only_regular_input_wheels(self):
        invalid = self.root / "directory-1.0-py3-none-any.whl"
        invalid.mkdir()
        candidates = [invalid]
        if os.name != "nt":
            link = self.root / "link-1.0-py3-none-any.whl"
            link.symlink_to(self.wheel_path)
            candidates.append(link)
        if hasattr(os, "mkfifo"):
            fifo = self.root / "fifo-1.0-py3-none-any.whl"
            os.mkfifo(fifo)
            candidates.append(fifo)
        target = self.root / "must-not-be-created.zip"
        for candidate in candidates:
            with (
                self.subTest(candidate=candidate.name),
                redirect_stderr(StringIO()) as errors,
                patch.object(Path, "read_bytes", side_effect=AssertionError("invalid input must not be read")),
                patch("offline_bundle_smoke.smoke", side_effect=AssertionError("must reject before launching smoke")),
            ):
                self.assertEqual(build_main([str(candidate), "--output", str(target)]), 1)
                self.assertEqual(smoke_main([str(candidate), "--keep-zip", str(target)]), 1)
                self.assertIn("regular, non-symlink input wheel file", errors.getvalue())
                self.assertFalse(target.exists())

    def test_invalid_retention_folder_stops_before_starting_smoke(self):
        missing = self.root / "synthetic-private-missing"
        not_directory = self.root / "synthetic-private-file"
        not_directory.write_bytes(b"keep")
        for parent in (missing, not_directory):
            with (
                self.subTest(parent=parent.name),
                redirect_stderr(StringIO()) as errors,
                patch("offline_bundle_smoke.builder.require_regular_wheel",
                      side_effect=AssertionError("must reject before inspecting wheel")),
                patch("offline_bundle_smoke.tempfile.TemporaryDirectory",
                      side_effect=AssertionError("must reject before allocating scratch")),
                patch("offline_bundle_smoke.smoke", side_effect=AssertionError("must reject before smoke")),
            ):
                target = str(parent / "finished.zip")
                self.assertEqual(smoke_main([str(self.wheel_path), "--keep-zip", target]), 1)
                self.assertIn("Choose an existing directory for --keep-zip.", errors.getvalue())
                self.assertNotIn("synthetic-private", errors.getvalue())
        self.assertFalse(missing.exists())
        self.assertEqual(not_directory.read_bytes(), b"keep")

    def test_interrupted_smoke_or_retention_exits_130_without_a_retention_receipt(self):
        destination = self.root / "private-retention.zip"
        verified = (self.archive, "a" * 64)
        note = "Could not remove the temporary offline ZIP file."
        for phase in ("smoke", "retention"):
            error = KeyboardInterrupt("internal detail")
            if phase == "retention":
                error.add_note(note)
            with (
                self.subTest(phase=phase),
                redirect_stderr(StringIO()) as errors,
                redirect_stdout(StringIO()) as output,
                patch("offline_bundle_smoke.smoke") as smoke,
                patch("offline_bundle_smoke.retain_verified_zip") as retain,
            ):
                if phase == "smoke":
                    smoke.side_effect = error
                else:
                    smoke.return_value = verified
                    retain.side_effect = error
                self.assertEqual(smoke_main([str(self.wheel_path), "--keep-zip", str(destination)]), 130)
                self.assertEqual(output.getvalue(), "")
                self.assertIn("interrupted before completion was confirmed", errors.getvalue())
                self.assertEqual(note in errors.getvalue(), phase == "retention")
                self.assertNotIn("internal detail", errors.getvalue())
                self.assertFalse(destination.exists())
                if phase == "smoke":
                    retain.assert_not_called()
                else:
                    retain.assert_called_once_with(verified[0], destination, verified[1])

    def test_invalid_wheelhouse_stops_before_reading_input_or_allocating_smoke_scratch(self):
        missing = self.root / "synthetic-private-missing-wheelhouse"
        not_directory = self.root / "synthetic-private-file-wheelhouse"
        not_directory.write_bytes(b"keep")
        output = self.root / "finished.zip"
        for wheelhouse in (missing, not_directory):
            with (
                self.subTest(wheelhouse=wheelhouse.name),
                redirect_stderr(StringIO()) as errors,
                patch.object(Path, "read_bytes", side_effect=AssertionError("must not read any input")),
                patch("offline_bundle_smoke.tempfile.TemporaryDirectory",
                      side_effect=AssertionError("must reject before allocating scratch")),
                patch("offline_bundle_smoke.smoke", side_effect=AssertionError("must reject before smoke")),
            ):
                options = [str(self.wheel_path), "--wheelhouse", str(wheelhouse)]
                self.assertEqual(build_main(options + ["--output", str(output)]), 1)
                self.assertEqual(smoke_main(options + ["--keep-zip", str(output)]), 1)
                self.assertEqual(errors.getvalue().count(
                    "Choose an existing, accessible directory for --wheelhouse.",
                ), 2)
                self.assertNotIn("synthetic-private", errors.getvalue())
        self.assertFalse(output.exists())
        self.assertFalse(missing.exists())
        self.assertEqual(not_directory.read_bytes(), b"keep")

    def test_wheel_smoke_rejects_bad_local_wheelhouse_before_allocating_scratch(self):
        missing = self.root / "synthetic-private-missing-wheelhouse"
        not_directory = self.root / "synthetic-private-file-wheelhouse"
        not_directory.write_bytes(b"keep")
        paths = [missing, not_directory]
        if os.name != "nt":
            loop = self.root / "synthetic-private-wheelhouse-loop"
            loop.symlink_to(loop.name)
            paths.append(loop)
        for wheelhouse in paths:
            with (
                self.subTest(wheelhouse=wheelhouse.name),
                redirect_stderr(StringIO()) as errors,
                patch("wheel_smoke.tempfile.TemporaryDirectory",
                      side_effect=AssertionError("must not allocate scratch")),
                patch("wheel_smoke.smoke", side_effect=AssertionError("must not start smoke")),
            ):
                self.assertEqual(wheel_main(["--wheelhouse", str(wheelhouse)]), 1)
                self.assertIn("Choose an existing, accessible directory for --wheelhouse.", errors.getvalue())
                self.assertNotIn("synthetic-private", errors.getvalue())
        self.assertEqual(not_directory.read_bytes(), b"keep")

    def test_failed_builder_keeps_stderr_visible_without_echoing_command_paths(self):
        private_wheelhouse = self.root / "synthetic-private-wheelhouse"
        private_wheelhouse.mkdir()
        # Even a plausible receipt cannot start verification on a failed build.
        failed = subprocess.CompletedProcess([], 1, stdout="Offline ZIP SHA-256: " + "0" * 64 + "\n")
        with (
            redirect_stderr(StringIO()) as errors,
            patch("offline_bundle_smoke.subprocess.run", return_value=failed) as run,
            patch("offline_bundle_smoke.verify_bundle",
                  side_effect=AssertionError("failed build must not be verified")),
        ):
            self.assertEqual(smoke_main([str(self.wheel_path), "--wheelhouse", str(private_wheelhouse)]), 1)
        run.assert_called_once()
        self.assertEqual(run.call_args.kwargs["stdout"], subprocess.PIPE)
        self.assertIsNone(run.call_args.kwargs.get("stderr"))
        self.assertFalse(run.call_args.kwargs.get("capture_output", False))
        self.assertIn("Offline ZIP builder stopped with exit status 1.", errors.getvalue())
        self.assertNotIn("synthetic-private", errors.getvalue())

    def test_rejects_changed_internal_hash_exact_runtime_wheel_or_requirements(self):
        changed = {**self.bundle, f"wheelhouse/{self.sample.filename}": b"tampered"}
        with self.assertRaisesRegex(ValueError, "internal SHA256SUMS"):
            self.check(changed)
        with self.assertRaisesRegex(ValueError, "runtime lock"):
            self.check(self.recalculate_manifest(changed))
        wrong_requirements = {**self.bundle, "requirements-offline.txt": b"--index-url https://example.invalid/"}
        with self.assertRaisesRegex(ValueError, "exact expected wheel pins"):
            self.check(self.recalculate_manifest(wrong_requirements))
        wrong_license = {**self.bundle, "LICENSE": b"wrong license"}
        with self.assertRaisesRegex(ValueError, "LICENSE does not match"):
            self.check(self.recalculate_manifest(wrong_license))

    def test_matching_hashes_cannot_hide_a_dependency_without_install_record(self):
        filename, broken = data_for("sample", record="missing")
        self.assertEqual(filename, self.sample.filename)
        digest = sha256(broken).hexdigest()
        old_digest = self.sample.digest.encode("ascii")
        self.locks = [LockedWheel(filename, digest, "unused")]
        requirements = self.bundle["requirements-offline.txt"]
        self.assertEqual(requirements.count(old_digest), 1)
        files = {
            **self.bundle, f"wheelhouse/{filename}": broken,
            "requirements-offline.txt": requirements.replace(old_digest, digest.encode("ascii")),
        }
        # Pass the outer digest, inner manifest and pinned-wheel checks. The
        # dependency is still not installable and must fail before extraction.
        with self.assertRaisesRegex(ValueError, "regular RECORD"):
            self.check(self.recalculate_manifest(files))

    def test_rejects_replaced_readme_even_when_inner_hashes_are_recalculated(self):
        changed = {**self.bundle, "README-offline.txt": b"Modified install instructions.\n"}
        with self.assertRaisesRegex(ValueError, "approved install instructions"):
            self.check(self.recalculate_manifest(changed))

    def test_retains_exact_verified_bytes_without_replacement_or_partial_files(self):
        self.check(self.bundle)
        exact = self.archive.read_bytes()
        digest = sha256(exact).hexdigest()
        target = self.root / "retained.zip"
        changed_target = self.root / "not-retained.zip"
        with self.assertRaisesRegex(ValueError, "Source ZIP changed"):
            retain_verified_zip(self.archive, changed_target, "0" * 64)
        self.assertFalse(changed_target.exists())
        retain_verified_zip(self.archive, target, digest)
        self.assertEqual(target.read_bytes(), exact)
        with self.assertRaises(FileExistsError):
            retain_verified_zip(self.archive, target, digest)
        self.assertEqual(target.read_bytes(), exact)
        self.assertEqual(list(self.root.glob("*.part")), [])

    def test_retention_keeps_existing_file_error_if_temp_cleanup_fails(self):
        self.check(self.bundle)
        exact = self.archive.read_bytes()
        digest = sha256(exact).hexdigest()
        target = self.root / "retained.zip"
        target.write_bytes(b"existing content")
        real_unlink = Path.unlink

        def fail_temporary_cleanup(path, *, missing_ok=False):
            if path.suffix == ".part":
                raise PermissionError("synthetic-private-cleanup-path")
            return real_unlink(path, missing_ok=missing_ok)

        with patch.object(Path, "unlink", new=fail_temporary_cleanup):
            with self.assertRaises(FileExistsError) as caught:
                retain_verified_zip(self.archive, target, digest)
        self.assertEqual(target.read_bytes(), b"existing content")
        self.assertEqual(caught.exception.__notes__, ["Could not remove the temporary offline ZIP file."])
        self.assertIsNone(caught.exception.__context__)
        self.assertNotIn("synthetic-private-cleanup-path", str(caught.exception))

    def test_installed_environment_doctor_requires_metadata_only_report(self):
        command = ("-m", "batoon", "doctor", "--environment-only", "--json")
        expected = {
            "schema_version": 1,
            "mode": "environment_only",
            "python_version": ".".join(str(part) for part in sys.version_info[:3]),
            "python_minimum": "3.11",
            "python_meets_minimum": True,
            "virtual_environment": True,
            "packages": {
                "batoon": {"status": "present", "version": "1.0.0b1"},
                "httpx": {"status": "present", "version": "0.28.1"},
            },
            "metadata_ok": True,
            "token_checked": False,
            "online_validation_performed": False,
        }
        run = Mock(return_value=subprocess.CompletedProcess(command, 0, json.dumps(expected), ""))
        with redirect_stdout(StringIO()):
            verify_environment_doctor(run, "1.0.0b1")
        run.assert_called_once_with(*command, capture=True)

        wrong_package = {**expected["packages"], "batoon": {"status": "present", "version": "1.0.0"}}
        malformed_dependency = {**expected["packages"], "httpx": {"status": "present", "version": None}}
        for report, rc, stderr in (
            ({**expected, "packages": wrong_package}, 0, ""),
            ({**expected, "packages": malformed_dependency}, 0, ""),
            ({**expected, "token_checked": 0}, 0, ""),
            ({**expected, "token_configured": True}, 0, ""),
            ({**expected, "online_validation_performed": True}, 0, ""),
            (expected, 1, ""),
            (expected, 0, "unexpected stderr"),
            ([], 0, ""),
        ):
            with self.subTest(report=report, rc=rc, stderr=stderr):
                run.return_value = subprocess.CompletedProcess(command, rc, json.dumps(report), stderr)
                with self.assertRaisesRegex(ValueError, "environment doctor.*local package metadata"):
                    verify_environment_doctor(run, "1.0.0b1")

    def test_installed_project_check_requires_exact_generated_layout(self):
        project = self.root / "starter with spaces"
        command = ("-m", "batoon", "project-check", "--with-test", "--json")
        expected = {
            "schema_version": 1,
            "directory": "present",
            "files": {name: "present" for name in ("bot.py", "README.md", ".gitignore", "test_bot.py")},
            "layout_ok": True,
            "project_code_executed": False,
        }
        run = Mock(return_value=subprocess.CompletedProcess(command, 0, json.dumps(expected), ""))
        with redirect_stdout(StringIO()):
            verify_generated_project_layout(run, project)
        run.assert_called_once_with(*command, cwd=project, capture=True)

        for report, stderr in (
            ({**expected, "files": {**expected["files"], "test_bot.py": "missing"}}, ""),
            ({**expected, "schema_version": True}, ""),
            ({**expected, "layout_ok": 1}, ""),
            ({**expected, "project_code_executed": 0}, ""),
            (expected, "unexpected stderr"),
            ([], ""),
        ):
            with self.subTest(report=report, stderr=stderr):
                run.return_value = subprocess.CompletedProcess(command, 0, json.dumps(report), stderr)
                with self.assertRaisesRegex(ValueError, "generated starter layout"):
                    verify_generated_project_layout(run, project)

    def test_exact_offline_install_arguments_preserve_paths_and_hash_policy(self):
        trailing = ("--find-links", "wheel house", "--require-hashes", "-r", "requirements offline.txt")
        args = offline_install_args(*trailing)
        self.assertEqual(args[:4], ("-c", INSTALL_WITHOUT_NETWORK, "--isolated", "install"))
        self.assertIn("sys.addaudithook", args[1])
        self.assertIn("--no-index", args)
        self.assertIn("--no-cache-dir", args)
        self.assertIn("--only-binary=:all:", args)
        self.assertEqual(args[-len(trailing):], trailing)

    @staticmethod
    def run_guard_probe(probe):
        # Preserve platform bootstrap variables (notably SystemRoot on Windows),
        # but use a fixed text encoding in both the child and its captured logs.
        return subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", NETWORK_GUARD + probe],
                              env=clean_environment(), capture_output=True, text=True,
                              encoding="utf-8", timeout=10)

    def test_clean_child_environment_retains_windows_bootstrap_without_credentials(self):
        fixture = {
            "SystemRoot": r"C:\Windows",
            "TEMP": r"C:\Test Directory\Temp",
            "BALE_BOT_TOKEN": "synthetic-default-token",
            "SUPPORT_BOT_TOKEN": "synthetic-project-token",
            "PIP_INDEX_URL": "https://example.invalid/synthetic-index",
            "PYTHONPATH": "synthetic-project-path",
        }
        # Inspect a mocked mapping; leave the real OS bootstrap environment untouched.
        with patch("wheel_smoke.os.environ", fixture):
            clean = {name.casefold(): value for name, value in clean_environment().items()}
        self.assertEqual(clean["systemroot"], fixture["SystemRoot"])
        self.assertEqual(clean["temp"], fixture["TEMP"])
        self.assertTrue({"bale_bot_token", "support_bot_token", "pip_index_url", "pythonpath"}.isdisjoint(clean))
        self.assertEqual(clean["pip_config_file"], os.devnull)

    def test_audit_guard_allows_local_hostname_without_exposing_it(self):
        result = self.run_guard_probe("import socket; assert socket.gethostname()")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")

    def test_audit_guard_rejects_socket_dns_and_child_before_any_operation(self):
        for probe in (
            "import socket; socket.socket()",
            "import socket; socket.getaddrinfo('offline.example', 443)",
            "import subprocess, sys; subprocess.run([sys.executable, '-V'])",
        ):
            with self.subTest(probe=probe):
                result = self.run_guard_probe(probe)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Network and child processes are disabled", result.stderr)


_MARKER = "synthetic-private-path-or-command"
_FILE_NOTE = "Could not remove the temporary offline ZIP file."
_DIR_NOTE = "Could not remove the incomplete local retention directory."


class WheelAndOfflineSmokeErrorPrivacyTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.wheel = root / "batoon-0.0.0-py3-none-any.whl"
        self.wheel.write_bytes(b"synthetic path preflight only")
        self.wrappers = (
            ("wheel_smoke", wheel_main, []),
            ("offline_bundle_smoke", smoke_main, [str(self.wheel)]),
        )

    def failure_summary(self, module, main, args, failure):
        stderr, stdout = StringIO(), StringIO()
        with (redirect_stderr(stderr), redirect_stdout(stdout),
              patch(f"{module}.smoke", side_effect=failure)):
            self.assertEqual(main(args), 1)
            summary = stderr.getvalue()
        self.assertEqual(stdout.getvalue(), "")
        self.assertNotIn(_MARKER, summary)
        return summary

    def test_external_os_subprocess_and_archive_errors_are_neutral(self):
        factories = (
            (lambda: PermissionError(13, _MARKER, _MARKER), "Could not access the expected local files"),
            (lambda: FileNotFoundError(2, _MARKER, _MARKER), "Could not access the expected local files"),
            (lambda: subprocess.CalledProcessError(7, [_MARKER, "private"], output=_MARKER, stderr=_MARKER),
             "A smoke subprocess exited with status 7."),
            (lambda: subprocess.CalledProcessError(-9, [_MARKER]), "A smoke subprocess exited with status -9."),
            (lambda: subprocess.CalledProcessError(_MARKER, [_MARKER]), "A smoke subprocess failed."),
            (lambda: subprocess.CalledProcessError(2**40, [_MARKER]), "A smoke subprocess failed."),
            (lambda: subprocess.CalledProcessError(True, [_MARKER]), "A smoke subprocess failed."),
            (lambda: subprocess.TimeoutExpired([_MARKER], 7, output=_MARKER, stderr=_MARKER),
             "A smoke subprocess timed out."),
            (lambda: subprocess.SubprocessError(_MARKER), "A smoke subprocess failed."),
        )
        for module, main, args in self.wrappers:
            for make, expected in factories:
                with self.subTest(module=module, expected=expected):
                    self.assertIn(expected, self.failure_summary(module, main, args, make()))
            archive_failure = BadZipFile(_MARKER)
            message = self.failure_summary(module, main, args, archive_failure)
            self.assertIn("Could not read the expected", message)
            self.assertIn("archive", message)

    def test_unknown_value_errors_and_subclasses_are_not_formatted(self):
        class HostileValueError(ValueError):
            def __str__(self):
                raise AssertionError("External error string must not be evaluated")

            def __repr__(self):
                raise AssertionError("External error repr must not be evaluated")

        for module, main, args in self.wrappers:
            for make in (
                lambda: ValueError(_MARKER),
                lambda: ValueError("Choose an existing, accessible directory for --wheelhouse. " + _MARKER),
                lambda: ValueError("Expected one Batoon wheel in the wheelhouse; found " + _MARKER + "."),
                lambda: ValueError(("private", _MARKER)),
                lambda: HostileValueError(_MARKER),
                lambda: json.JSONDecodeError(_MARKER, _MARKER, 0),
                lambda: UnicodeDecodeError("utf-8", _MARKER.encode("ascii") + b"\xff", 0, 1, _MARKER),
            ):
                with self.subTest(module=module, factory=make):
                    self.assertIn("Package verification could not be completed safely.",
                                  self.failure_summary(module, main, args, make()))

    def test_authored_neutral_and_bounded_fixed_pattern_messages_remain_actionable(self):
        examples = (
            ("Choose an existing, accessible directory for --wheelhouse.",
             "Expected one Batoon wheel in the wheelhouse; found 2.",
             "Could not find bash to verify the generated command."),
            ("Choose an existing directory for --keep-zip.",
             "Choose a regular, non-symlink input wheel file.",
             "Offline ZIP builder stopped with exit status -9."),
        )
        for (module, main, args), messages in zip(self.wrappers, examples):
            for message in messages:
                self.assertIn(message, self.failure_summary(module, main, args, ValueError(message)))

    def test_only_known_cleanup_notes_and_no_original_private_context(self):
        for module, main, args in self.wrappers:
            failure = PermissionError(13, _MARKER, _MARKER)
            failure.add_note("untrusted detail " + _MARKER)
            failure.add_note(_FILE_NOTE)
            failure.add_note(_DIR_NOTE)
            summary = self.failure_summary(module, main, args, failure)
            self.assertEqual(_FILE_NOTE in summary, module == "offline_bundle_smoke")
            self.assertNotIn(_DIR_NOTE, summary)

    def test_interruption_semantics_preserved_without_private_details(self):
        for module, main, args in self.wrappers:
            failure = KeyboardInterrupt(_MARKER)
            failure.add_note(_FILE_NOTE)
            failure.add_note(_DIR_NOTE)
            with (redirect_stderr(StringIO()) as stderr, redirect_stdout(StringIO()) as stdout,
                  patch(f"{module}.smoke", side_effect=failure)):
                if module == "wheel_smoke":
                    # This wrapper continues to let the caller handle the interrupt.
                    with self.assertRaises(KeyboardInterrupt):
                        main(args)
                else:
                    self.assertEqual(main(args), 130)
            self.assertEqual(stdout.getvalue(), "")
            self.assertNotIn(_MARKER, stderr.getvalue())
            self.assertEqual(_FILE_NOTE in stderr.getvalue(), module == "offline_bundle_smoke")
            self.assertNotIn(_DIR_NOTE, stderr.getvalue())
