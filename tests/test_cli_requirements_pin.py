"""Safe opt-in installed-public-version pin and metadata-only project layout."""
import contextlib
from importlib.metadata import PackageNotFoundError
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from batoon import __main__ as cli
from test_offline_network import block_external_network


class RequirementsPinTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(args)
        return code, out.getvalue(), err.getvalue()

    def check(self, path, *flags):
        code, out, err = self.call("project-check", str(path), *flags, "--json")
        self.assertFalse(err)
        return code, json.loads(out)

    def test_opt_in_exact_public_metadata_for_both_provider_starters(self):
        for platform in ("bale", "telegram"):
            for version in ("1.0.0b2", "1.0.0", "2!1.5.0.post1.dev2"):
                path = self.root / f"{platform}-{version}"
                with patch.object(cli, "version", return_value=version) as metadata:
                    result, out, err = self.call("init", str(path), "--platform", platform,
                        "--with-requirements", "--with-test", "--with-webhook-example", "--with-sqlite")
                self.assertEqual((result, err), (0, ""))
                metadata.assert_called_once_with("batoon")
                self.assertEqual((path / "requirements.txt").read_bytes(), f"batoon=={version}\n".encode())
                self.assertIn("No packages were installed", out)
                guide = (path / "README.md").read_text(encoding="utf-8")
                self.assertIn("python -m pip install -r requirements.txt", guide)
                self.assertIn("project-check --with-test --with-webhook-example --with-requirements", guide)
                self.assertIn("نه قفل وابستگی‌های غیرمستقیم", guide)
                self.assertFalse(any(path.glob("*.sqlite*")))
                before = {p.name: p.read_bytes() for p in path.iterdir()}
                with patch.object(cli, "version", return_value="9.9.9"):
                    self.assertEqual(self.call("init", str(path), "--with-requirements")[0], 1)
                self.assertEqual({p.name: p.read_bytes() for p in path.iterdir()}, before)

    def test_bad_metadata_no_directory_no_disclosure(self):
        class Strange(str):
            def partition(self, *args):
                raise AssertionError("Non-native metadata adapter must not be consulted")

        values = (None, 1, Strange("1.0.0"), "", "1.0.0+PRIVATE-customer",
                  "1.0.0\nPRIVATE-evil", "1.0.0;PRIVATE", "1.0.0 --index-url PRIVATE",
                  "1.0.0\u0000", " 1.0.0", "9"*129, "v1.0.0", "1.0.0.*")
        for index, value in enumerate(values):
            path = self.root / f"invalid-{index}"
            with patch.object(cli, "version", return_value=value), \
                    patch.object(Path, "mkdir", side_effect=AssertionError("no directory creation")):
                rc, out, err = self.call("init", str(path), "--with-requirements")
            self.assertEqual(rc, 1)
            self.assertEqual(out, "")
            self.assertIn("No directory was created.", err)
            self.assertNotIn("PRIVATE", err)
            self.assertFalse(path.exists())
        for index, error in enumerate((PackageNotFoundError("PRIVATE"), ValueError("PRIVATE"),
                                      OSError("PRIVATE"), RuntimeError("PRIVATE"))):
            path = self.root / f"missing-{index}"
            with patch.object(cli, "version", side_effect=error), \
                    patch.object(Path, "mkdir", side_effect=AssertionError("no directory creation")):
                rc, out, err = self.call("init", str(path), "--with-requirements")
            self.assertEqual((rc, out), (1, ""))
            self.assertNotIn("PRIVATE", err)
            self.assertFalse(path.exists())

    def test_unrequested_pin_never_reads_metadata_or_inspects_requirement(self):
        path = self.root / "old"
        with patch.object(cli, "version", side_effect=AssertionError("no metadata lookup")):
            self.assertEqual(self.call("init", str(path), "--with-test")[0], 0)
        self.assertFalse((path / "requirements.txt").exists())
        code, baseline = self.check(path, "--with-test")
        self.assertEqual(code, 0)
        lstat = Path.lstat
        def inspect(entry):
            if entry.name == "requirements.txt":
                self.fail("Unrequested path was inspected")
            return lstat(entry)
        (path / "requirements.txt").write_text("PRIVATE-invalid", encoding="utf-8")
        with patch.object(Path, "lstat", inspect):
            code, report = self.check(path, "--with-test")
        self.assertEqual((code, report), (0, baseline))

    def test_layout_only_missing_empty_nonregular_and_uncertainty(self):
        path = self.root / "layout"
        self.assertEqual(self.call("init", str(path))[0], 0)
        code, report = self.check(path, "--with-requirements")
        self.assertEqual((code, report["files"]["requirements.txt"]), (1, "missing"))
        requirement = path / "requirements.txt"
        requirement.touch()
        code, report = self.check(path, "--with-requirements")
        self.assertEqual((code, report["files"]["requirements.txt"]), (1, "empty"))
        requirement.write_text("PRIVATE-this-is-not-a-pin\n", encoding="utf-8")
        with (patch("gettext.find", return_value=[]),
              patch.object(Path, "open", side_effect=AssertionError("no content reads")),
              patch.object(cli, "version", side_effect=AssertionError("no metadata lookup"))):
            code, report = self.check(path, "--with-requirements")
        self.assertEqual((code, report["files"]["requirements.txt"]), (0, "present"))
        self.assertFalse(report["project_code_executed"])
        code, out, err = self.call("project-check", str(path), "--with-requirements")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("pin or file contents were not validated", out)
        self.assertNotIn("PRIVATE", out)
        lstat = Path.lstat
        def unavailable(entry):
            if entry == requirement:
                raise PermissionError("PRIVATE")
            return lstat(entry)
        with patch.object(Path, "lstat", unavailable):
            code, report = self.check(path, "--with-requirements")
        self.assertEqual((code, report["files"]["requirements.txt"]), (1, "unavailable"))
        requirement.unlink()
        requirement.mkdir()
        code, report = self.check(path, "--with-requirements")
        self.assertEqual((code, report["files"]["requirements.txt"]), (1, "not_regular"))
        requirement.rmdir()
        outside = self.root / "outside.txt"
        outside.write_text("PRIVATE", encoding="utf-8")
        try:
            requirement.symlink_to(outside)
        except (OSError, NotImplementedError):
            return
        code, report = self.check(path, "--with-requirements")
        self.assertEqual((code, report["files"]["requirements.txt"]), (1, "not_regular"))

    def test_combines_layout_and_existing_optional_checks(self):
        path = self.root / "combined"
        with patch.object(cli, "version", return_value="1.0.0b2"):
            self.assertEqual(self.call("init", str(path), "--with-test", "--with-webhook-example", "--with-requirements")[0], 0)
        flags = ("--with-test", "--with-webhook-example", "--with-requirements", "--check-syntax",
                 "--check-import-shadowing", "--check-httpx-shadowing", "--check-stdlib-shadowing")
        code, report = self.check(path, *flags)
        self.assertEqual(code, 0)
        self.assertEqual(report["files"]["requirements.txt"], "present")
        self.assertNotIn("requirements.txt", report["syntax_check"]["files"])
        for key in ("syntax_check", "import_shadowing", "httpx_shadowing", "stdlib_shadowing"):
            self.assertTrue(report[key]["ok"])
        (path / "requirements.txt").unlink()
        code, report = self.check(path, *flags)
        self.assertEqual(code, 1)
        self.assertFalse(report["layout_ok"])
        self.assertTrue(report["syntax_check"]["ok"])
