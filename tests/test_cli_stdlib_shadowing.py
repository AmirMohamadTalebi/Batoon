"""Bounded metadata-only detection of common starter stdlib name collisions."""
import contextlib
import io
import json
from pathlib import Path
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from batoon import __main__ as cli
from test_offline_network import block_external_network


NAMES = ("asyncio", "json", "typing", "logging", "unittest", "pathlib")


class StdlibShadowingTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "PRIVATE-project-name"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli._init_project(self.root), 0)

    def check(self, *flags, root=None, as_json=True):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(("project-check", str(root or self.root), *flags,
                             *(("--json",) if as_json else ())))
        self.assertEqual(err.getvalue(), "")
        self.assertNotIn("PRIVATE", out.getvalue())
        return code, json.loads(out.getvalue()) if as_json else out.getvalue()

    def test_fixed_metadata_only_scope_and_legacy_report_unchanged(self):
        code, baseline = self.check()
        self.assertEqual(code, 0)
        self.assertNotIn("stdlib_shadowing", baseline)
        for name in ("unrelated.py", ".env", "batoon.py", "httpx.py"):
            (self.root / name).write_text('raise RuntimeError("PRIVATE-content")', encoding="utf-8")
        allowed = {self.root, *(self.root / n for n in ("bot.py", "README.md", ".gitignore", "test_bot.py")),
                   *(self.root / n for n in NAMES), *(self.root / f"{n}.py" for n in NAMES)}
        checked = []
        lstat = Path.lstat

        def inspect(path):
            self.assertIn(path, allowed)
            checked.append(path)
            return lstat(path)

        with (patch("gettext.find", return_value=[]),
              patch.object(Path, "open", side_effect=AssertionError("no contents")),
              patch.object(Path, "iterdir", side_effect=AssertionError("no directory scan")),
              patch.object(cli.os.environ, "get", side_effect=AssertionError("no token lookup")),
              patch.object(Path, "lstat", inspect)):
            code, report = self.check("--check-stdlib-shadowing")
        self.assertEqual(code, 0)
        shadow = report.pop("stdlib_shadowing")
        self.assertEqual(report, baseline)
        self.assertTrue(shadow["ok"])
        self.assertEqual(tuple(shadow["modules"]), NAMES)
        self.assertEqual(set(checked), allowed)
        for name, item in shadow["modules"].items():
            self.assertEqual(item, {"ok": True, "package_directory": "missing",
                                    "candidates": {f"{name}.py": "missing", f"{name}/__init__.py": "missing"}})

    def test_all_fixed_modules_and_source_packages_empty_or_nonempty(self):
        for name in NAMES:
            with self.subTest(module=name):
                module = self.root / f"{name}.py"
                package = self.root / name
                module.touch()
                code, report = self.check("--check-stdlib-shadowing")
                self.assertEqual(code, 1)
                self.assertEqual(report["stdlib_shadowing"]["modules"][name]["candidates"][f"{name}.py"], "potential")
                self.assertTrue(report["layout_ok"])
                self.assertFalse(report["project_code_executed"])
                self.assertEqual(self.check()[0], 0)
                module.unlink()
                package.mkdir()
                self.assertEqual(self.check("--check-stdlib-shadowing")[0], 0)
                init = package / "__init__.py"
                init.write_text('raise RuntimeError("PRIVATE-content")', encoding="utf-8")
                code, report = self.check("--check-stdlib-shadowing")
                self.assertEqual(code, 1)
                self.assertEqual(report["stdlib_shadowing"]["modules"][name]["candidates"][f"{name}/__init__.py"], "potential")
                init.unlink()
                package.rmdir()
        self.assertEqual(self.check("--check-stdlib-shadowing")[0], 0)

    def test_uncertain_nonregular_or_reparse_parent_never_traversed(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        (outside / "__init__.py").touch()
        (self.root / "asyncio").write_text("not directory")
        lstat = Path.lstat
        checked = []

        def inspect(path):
            checked.append(path)
            if path == self.root / "json.py":
                raise PermissionError("PRIVATE-permission")
            if path == self.root / "typing":
                return SimpleNamespace(st_mode=stat.S_IFDIR, st_size=0,
                                       st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
            if path in (self.root / "typing" / "__init__.py", self.root / "asyncio" / "__init__.py"):
                self.fail("Must not inspect unsafe parent child")
            return lstat(path)

        with patch.object(Path, "lstat", inspect):
            code, report = self.check("--check-stdlib-shadowing")
        self.assertEqual(code, 1)
        modules = report["stdlib_shadowing"]["modules"]
        self.assertEqual(modules["json"]["candidates"]["json.py"], "unavailable")
        for name in ("asyncio", "typing"):
            self.assertEqual(modules[name]["package_directory"], "not_regular")
            self.assertEqual(modules[name]["candidates"][f"{name}/__init__.py"], "not_checked")
        (self.root / "asyncio").unlink()
        try:
            (self.root / "logging").symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            return
        checked.clear()

        def link_check(path):
            checked.append(path)
            if path == self.root / "logging" / "__init__.py":
                self.fail("Linked parent must not be traversed")
            return lstat(path)

        with patch.object(Path, "lstat", link_check):
            code, report = self.check("--check-stdlib-shadowing")
        self.assertEqual(code, 1)
        detail = report["stdlib_shadowing"]["modules"]["logging"]
        self.assertEqual((detail["package_directory"], detail["candidates"]["logging/__init__.py"]),
                         ("not_regular", "not_checked"))

    def test_no_candidate_traversal_when_root_missing_or_reparse(self):
        missing = self.root.parent / "PRIVATE-missing"
        lstat = Path.lstat
        for root, status in ((missing, "missing"), (self.root, "not_regular")):
            def inspect(path):
                if path != root:
                    self.fail("Must not inspect children of unsafe root")
                if root == self.root:
                    return SimpleNamespace(st_mode=stat.S_IFDIR, st_size=0,
                                           st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
                return lstat(path)

            with patch.object(Path, "lstat", inspect):
                code, report = self.check("--check-stdlib-shadowing", root=root)
            self.assertEqual(code, 1)
            self.assertEqual(report["directory"], status)
            self.assertFalse(report["stdlib_shadowing"]["ok"])
            for item in report["stdlib_shadowing"]["modules"].values():
                self.assertEqual(item["package_directory"], "not_checked")
                self.assertEqual(set(item["candidates"].values()), {"not_checked"})

    def test_orthogonal_optional_checks_and_text_case_caveat(self):
        for name in ("asyncio.py", "httpx.py", "batoon.py"):
            (self.root / name).touch()
        flags = ("--check-stdlib-shadowing", "--check-import-shadowing",
                 "--check-httpx-shadowing", "--check-syntax")
        code, report = self.check(*flags)
        self.assertEqual(code, 1)
        self.assertTrue(report["layout_ok"])
        self.assertTrue(report["syntax_check"]["ok"])
        for key in ("stdlib_shadowing", "import_shadowing", "httpx_shadowing"):
            self.assertFalse(report[key]["ok"])
        code, text = self.check("--check-stdlib-shadowing", as_json=False)
        self.assertEqual(code, 1)
        self.assertIn("Standard library shadowing: needs attention", text)
        self.assertIn("asyncio.py: potential", text)
        self.assertIn("Filesystem case behavior may vary", text)
        self.assertIn("Python import resolution was not tested", text)
        self.assertNotIn("HTTPX shadowing:", text)
        self.assertNotIn("Import shadowing:", text)
        for name in ("asyncio.py", "httpx.py", "batoon.py"):
            (self.root / name).unlink()
        self.assertEqual(self.check(*flags)[0], 0)
        guide = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertIn("--check-stdlib-shadowing", guide)
        self.assertIn("-I -m batoon project-check", guide)
        for name in NAMES:
            self.assertIn(name, guide)
