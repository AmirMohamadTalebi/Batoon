"""Opt-in checks of the generated direct Batoon pin, not general pip syntax."""
import contextlib
from importlib.metadata import PackageNotFoundError
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from batoon import __main__ as cli
from test_offline_network import block_external_network


class RequirementsPinCheckTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.project = self.root / "SYNTHETIC_PRIVATE_PROJECT"
        self.requirement = self.project / "requirements.txt"
        with patch.object(cli, "version", return_value="1.0.2"):
            self.assertEqual(self.invoke("init", str(self.project), "--with-requirements",
                                         "--with-test", "--with-webhook-example")[0], 0)

    def invoke(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(args)
        return rc, out.getvalue(), err.getvalue()

    def check(self, *flags, root=None, as_json=True):
        return self.invoke("project-check", str(root or self.project),
                           "--check-requirements-pin", *flags,
                           *(("--json",) if as_json else ()))

    def report(self, status, *flags, root=None, success=None):
        rc, out, err = self.check(*flags, root=root)
        self.assertEqual(err, "")
        self.assertNotIn("SYNTHETIC_PRIVATE", out)
        report = json.loads(out)
        self.assertEqual(report["requirements_pin"], {"ok": status == "match", "status": status})
        self.assertEqual(rc, (0 if status == "match" else 1) if success is None else success)
        self.assertFalse(report["project_code_executed"])
        return report

    def test_generated_pin_match_stale_and_restore_both_providers(self):
        for platform in ("bale", "telegram"):
            path = self.root / platform
            with patch.object(cli, "version", return_value="1.0.2"):
                self.assertEqual(self.invoke("init", str(path), "--platform", platform,
                                             "--with-requirements")[0], 0)
            before = {file.name: file.read_bytes() for file in path.iterdir()}
            with patch.object(cli, "version", return_value="1.0.2") as metadata:
                self.report("match", root=path)
                metadata.assert_called_once_with("batoon")
            with patch.object(cli, "version", return_value="1.0.3"):
                self.report("mismatch", root=path)
                code, out, err = self.check(root=path, as_json=False)
            self.assertEqual((code, err), (1, ""))
            self.assertIn("Starter Batoon pin: mismatch", out)
            self.assertIn("python -I -m batoon --version", out)
            self.assertNotIn("No file contents", out)
            self.assertEqual({file.name: file.read_bytes() for file in path.iterdir()}, before)
            # Explicitly restore pin only after the maintainer chooses the installed version.
            (path / "requirements.txt").write_bytes(b"batoon==1.0.3\n")
            with patch.object(cli, "version", return_value="1.0.3"):
                self.report("match", root=path)

    def test_single_exact_public_pin_newline_and_version_variants(self):
        for version in ("1.0.2", "1.0.0b2", "2!1.0.0.post2.dev3"):
            for ending in (b"", b"\n", b"\r\n"):
                with self.subTest(version=version, ending=ending):
                    self.requirement.write_bytes(f"batoon=={version}".encode("ascii") + ending)
                    with patch.object(cli, "version", return_value=version):
                        self.report("match")
        self.requirement.write_bytes(b"batoon==1.0.2\n")
        with patch.object(cli, "version", return_value="1.0.2.0"):
            self.report("mismatch")  # exact metadata text, not a resolver

    def test_other_requirements_formats_rejected_without_metadata_or_disclosure(self):
        cases = (b"SYNTHETIC_PRIVATE_URL", b"batoon>=1.0.2", b"batoon===1.0.2",
                 b"Batoon==1.0.2", b"batoon==1.0.2\nhttpx==0.29.0\n",
                 b"batoon==1.0.2\n\n", b"batoon==1.0.2 # SYNTHETIC_PRIVATE",
                 b"batoon==1.0.2+SYNTHETIC_PRIVATE", b"batoon==1.0.2\r",
                 b"batoon==1.0.2\x00", b"batoon==\xff", b"batoon==",
                 b"batoon==1.0.2.*", b"batoon==1.0.2;python_version>'3'",
                 b"batoon==1.0.2 --index-url SYNTHETIC_PRIVATE", b"batoon=="+b"1"*129,
                 b"-r SYNTHETIC_PRIVATE_FILE\n", b"batoon @ SYNTHETIC_PRIVATE\n")
        with patch.object(cli, "version", side_effect=AssertionError("no metadata lookup")):
            for value in cases:
                self.requirement.write_bytes(value)
                self.report("unsupported_format")
                rc, out, err = self.check(as_json=False)
                self.assertEqual((rc, err), (1, ""))
                self.assertNotIn("SYNTHETIC_PRIVATE", out)
                self.assertNotIn("No file contents", out)
                self.assertIn("review other requirements formats separately", out)

    def test_missing_unsupported_metadata_is_not_a_match(self):
        for value in (None, 12, "", "1.0.2+SYNTHETIC_PRIVATE", "1.0.2\nSYNTHETIC_PRIVATE"):
            with patch.object(cli, "version", return_value=value):
                self.report("metadata_unavailable")
        for error in (PackageNotFoundError("SYNTHETIC_PRIVATE"), OSError("SYNTHETIC_PRIVATE")):
            with patch.object(cli, "version", side_effect=error):
                self.report("metadata_unavailable")
                rc, out, err = self.check(as_json=False)
            self.assertEqual((rc, err), (1, ""))
            self.assertNotIn("SYNTHETIC_PRIVATE", out)
            self.assertIn("Check the selected Python environment", out)

    def test_default_and_layout_only_remain_metadata_only_and_exact(self):
        self.requirement.write_bytes(b"not a version")
        with patch("gettext.find", return_value=[]), \
             patch.object(os, "open", side_effect=AssertionError("no content read")), \
             patch.object(cli, "version", side_effect=AssertionError("no metadata lookup")):
            code, out, err = self.invoke("project-check", str(self.project), "--with-requirements", "--json")
            self.assertEqual((code, err), (0, ""))
            report = json.loads(out)
            self.assertEqual(report["files"]["requirements.txt"], "present")
            self.assertNotIn("requirements_pin", report)
            code, out, err = self.invoke("project-check", str(self.project), "--json")
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("requirements.txt", json.loads(out)["files"])

    def test_composes_with_existing_checks_but_layout_is_not_pin_validation(self):
        flags = ("--with-test", "--with-webhook-example", "--with-requirements", "--check-syntax",
                 "--check-stdlib-shadowing", "--check-import-shadowing", "--check-httpx-shadowing")
        with patch.object(cli, "version", return_value="1.0.2"):
            report = self.report("match", *flags)
        self.assertTrue(report["layout_ok"])
        for key in ("syntax_check", "import_shadowing", "httpx_shadowing", "stdlib_shadowing"):
            self.assertTrue(report[key]["ok"])
        self.assertNotIn("requirements.txt", report["syntax_check"]["files"])
        with patch.object(cli, "version", return_value="1.0.3"):
            report = self.report("mismatch", *flags)
            self.assertTrue(report["layout_ok"])
            self.assertTrue(report["syntax_check"]["ok"])
        (self.project / "bot.py").write_bytes(b"not a valid program!\n")
        with patch.object(cli, "version", return_value="1.0.2"):
            report = self.report("match", *flags, success=1)
        self.assertFalse(report["syntax_check"]["ok"])

    def test_missing_empty_oversized_and_nonregular_no_read_or_metadata(self):
        with patch("gettext.find", return_value=[]), \
             patch.object(os, "read", side_effect=AssertionError("no read")), \
             patch.object(cli, "version", side_effect=AssertionError("no metadata lookup")):
            self.requirement.unlink()
            self.report("missing")
            self.requirement.touch()
            self.report("empty")
            self.requirement.write_bytes(b"x" * (cli._STARTER_REQUIREMENT_MAX_BYTES+1))
            self.report("too_large")
            self.requirement.unlink()
            self.requirement.mkdir()
            self.report("not_regular")
            self.report("not_checked", root=self.root / "missing")

    def test_symlink_is_not_read(self):
        target = self.root / "SYNTHETIC_PRIVATE_TARGET"
        target.write_bytes(b"batoon==1.0.2\n")
        self.requirement.unlink()
        try:
            self.requirement.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symlink unavailable")
        with patch.object(os, "read", side_effect=AssertionError("no link read")), \
             patch.object(cli, "version", side_effect=AssertionError("no metadata lookup")):
            self.report("not_regular")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX FIFO")
    def test_nonregular_fifo_no_read(self):
        self.requirement.unlink()
        os.mkfifo(self.requirement)
        with patch.object(os, "read", side_effect=AssertionError("no FIFO read")), \
             patch.object(cli, "version", side_effect=AssertionError("no metadata lookup")):
            self.report("not_regular")

    def test_changed_open_before_read_and_growth_cap(self):
        replacement = self.root / "replacement"
        replacement.write_bytes(b"batoon==1.0.2\n")
        native_open = os.open
        def replacing(path, flags, *args, **kwargs):
            if Path(path).name == "requirements.txt":
                os.replace(replacement, self.requirement)
            return native_open(path, flags, *args, **kwargs)
        with patch.object(os, "open", side_effect=replacing), \
             patch.object(os, "read", side_effect=AssertionError("no changed file read")), \
             patch.object(cli, "version", side_effect=AssertionError("no metadata lookup")):
            self.report("changed")
        self.requirement.write_bytes(b"batoon==1.0.2\n")
        native_read = os.read
        sizes = []
        def growing(fd, size):
            sizes.append(size)
            if len(sizes) == 1:
                with self.requirement.open("ab") as output:
                    output.write(b"x" * cli._STARTER_REQUIREMENT_MAX_BYTES)
            return native_read(fd, size)
        with patch.object(os, "read", side_effect=growing), \
             patch.object(cli, "version", side_effect=AssertionError("no metadata lookup")):
            self.report("too_large")
        self.assertLessEqual(sum(sizes), cli._STARTER_REQUIREMENT_MAX_BYTES+1)

    def test_pin_check_never_runs_bot_or_reads_unrelated_files(self):
        (self.project/"bot.py").write_text("raise RuntimeError('SYNTHETIC_PRIVATE')\n", encoding="utf-8")
        (self.project/".env").write_text("SYNTHETIC_PRIVATE", encoding="utf-8")
        native_open = os.open
        opened = []
        def record(path, flags, *args, **kwargs):
            opened.append(Path(path).name)
            return native_open(path, flags, *args, **kwargs)
        with patch("gettext.find", return_value=[]), patch.object(os, "open", side_effect=record), \
             patch.object(cli, "version", return_value="1.0.2"):
            self.report("match")
        self.assertIn("requirements.txt", opened)
        self.assertTrue(set(opened) <= {"requirements.txt", self.project.name})
        self.assertFalse((self.project/"__pycache__").exists())
