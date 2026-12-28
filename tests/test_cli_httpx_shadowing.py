"""Opt-in, metadata-only inspection of two direct dependency shadowing candidates."""
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from batoon import __main__ as cli


class HttpxShadowingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.parent = Path(temporary.name)
        self.root = self.parent / "PRIVATE-project-name"
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli._init_project(self.root), 0)

    def check(self, *args, root=None, as_json=True):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli.main(("project-check", str(root or self.root), *args,
                           *(("--json",) if as_json else ())))
        self.assertEqual(err.getvalue(), "")
        self.assertNotIn("PRIVATE", out.getvalue())
        return rc, json.loads(out.getvalue()) if as_json else out.getvalue()

    def test_explicit_report_is_separate_and_only_fixed_entries_are_inspected(self):
        code, baseline = self.check()
        self.assertEqual(code, 0)
        self.assertNotIn("httpx_shadowing", baseline)
        self.assertNotIn("import_shadowing", baseline)
        # Unrelated source, credentials and Batoon's names must not be read
        # or inspected by the dependency-only option.
        for name in ("unrelated.py", ".env", "batoon.py"):
            (self.root / name).write_text('raise RuntimeError("PRIVATE-content")', encoding="utf-8")
        lstat = Path.lstat
        checked = []

        def inspect(path):
            checked.append(path)
            if path.name in ("unrelated.py", ".env", "batoon.py", "batoon"):
                self.fail("Unrequested entry inspected.")
            return lstat(path)

        with (patch("gettext.find", return_value=[]),
              patch.object(Path, "open", side_effect=AssertionError("no file content reads")),
              patch.object(Path, "iterdir", side_effect=AssertionError("no directory scans")),
              patch.object(cli.os.environ, "get", side_effect=AssertionError("no token lookup")),
              patch.object(Path, "lstat", inspect)):
            code, report = self.check("--check-httpx-shadowing")
        self.assertEqual(code, 0)
        self.assertEqual(report.pop("httpx_shadowing"), {
            "ok": True, "package_directory": "missing",
            "candidates": {"httpx.py": "missing", "httpx/__init__.py": "missing"},
        })
        self.assertEqual(report, baseline)
        self.assertIn(self.root / "httpx.py", checked)
        self.assertIn(self.root / "httpx", checked)
        self.assertNotIn(self.root / "httpx" / "__init__.py", checked)

    def test_empty_or_populated_module_and_package_are_only_potential_collisions(self):
        module = self.root / "httpx.py"
        for content in ("", 'raise RuntimeError("PRIVATE-content")'):
            module.write_text(content, encoding="utf-8")
            code, report = self.check("--check-httpx-shadowing")
            self.assertEqual(code, 1)
            self.assertTrue(report["layout_ok"])
            self.assertFalse(report["project_code_executed"])
            self.assertEqual(report["httpx_shadowing"]["candidates"]["httpx.py"], "potential")
            # No implicit expansion of Batoon's previous check or layout.
            self.assertEqual(self.check("--check-import-shadowing")[0], 0)
        module.unlink()
        package = self.root / "httpx"
        package.mkdir()
        code, report = self.check("--check-httpx-shadowing")
        # A regular namespace-only directory is not this checked source
        # package candidate: the report must not claim import resolution.
        self.assertEqual(code, 0)
        self.assertEqual(report["httpx_shadowing"], {
            "ok": True, "package_directory": "present",
            "candidates": {"httpx.py": "missing", "httpx/__init__.py": "missing"},
        })
        (package / "__init__.py").touch()
        code, report = self.check("--check-httpx-shadowing")
        self.assertEqual(code, 1)
        self.assertEqual(report["httpx_shadowing"]["candidates"]["httpx/__init__.py"], "potential")
        self.assertEqual(self.check()[0], 0)

    def test_unavailable_module_non_directory_or_symlink_parent_is_uncertain(self):
        package = self.root / "httpx"
        package.write_text("not a directory", encoding="utf-8")
        lstat = Path.lstat
        checked = []

        def inspect(path):
            checked.append(path)
            if path == self.root / "httpx.py":
                raise PermissionError("PRIVATE-permission-path")
            if path == package / "__init__.py":
                self.fail("Must not inspect child of an observed non-directory or linked parent.")
            return lstat(path)

        with patch.object(Path, "lstat", inspect):
            code, report = self.check("--check-httpx-shadowing")
        self.assertEqual(code, 1)
        self.assertEqual(report["httpx_shadowing"], {
            "ok": False, "package_directory": "not_regular",
            "candidates": {"httpx.py": "unavailable", "httpx/__init__.py": "not_checked"},
        })
        self.assertNotIn(package / "__init__.py", checked)
        package.unlink()
        outside = self.parent / "outside"
        outside.mkdir()
        (outside / "__init__.py").touch()
        try:
            package.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            return  # Some Windows test environments cannot create links.
        checked.clear()
        with patch.object(Path, "lstat", inspect):
            code, report = self.check("--check-httpx-shadowing")
        self.assertEqual(code, 1)
        self.assertEqual(report["httpx_shadowing"]["package_directory"], "not_regular")
        self.assertEqual(report["httpx_shadowing"]["candidates"]["httpx/__init__.py"], "not_checked")
        self.assertNotIn(package / "__init__.py", checked)

    def test_nonregular_module_and_unsafe_project_root_are_not_clean(self):
        module = self.root / "httpx.py"
        module.mkdir()
        code, text = self.check("--check-httpx-shadowing", as_json=False)
        self.assertEqual(code, 1)
        self.assertIn("HTTPX shadowing: needs attention", text)
        self.assertIn("httpx.py: not_regular", text)
        self.assertIn("Python import resolution was not tested", text)
        self.assertNotIn("Import shadowing:", text)
        self.assertNotIn("no checked candidate found", text)
        code, report = self.check("--check-httpx-shadowing", root=self.parent / "PRIVATE-missing-root")
        self.assertEqual(code, 1)
        self.assertFalse(report["layout_ok"])
        self.assertEqual(report["httpx_shadowing"], {
            "ok": False, "package_directory": "not_checked",
            "candidates": {"httpx.py": "not_checked", "httpx/__init__.py": "not_checked"},
        })

    def test_linked_project_root_never_traverses_httpx_candidates(self):
        alias = self.parent / "PRIVATE-linked-project"
        try:
            alias.symlink_to(self.root, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("directory symlinks are unavailable")
        lstat = Path.lstat
        checked = []

        def inspect(path):
            checked.append(path)
            if path != alias and alias in path.parents:
                self.fail("Must not inspect children of an observed linked project root.")
            return lstat(path)

        with patch.object(Path, "lstat", inspect):
            code, report = self.check("--check-httpx-shadowing", root=alias)
        self.assertEqual(code, 1)
        self.assertEqual(report["directory"], "not_regular")
        self.assertEqual(report["httpx_shadowing"], {
            "ok": False, "package_directory": "not_checked",
            "candidates": {"httpx.py": "not_checked", "httpx/__init__.py": "not_checked"},
        })
        self.assertIn(alias, checked)

    def test_both_shadow_checks_and_syntax_have_independent_results(self):
        (self.root / "batoon.py").touch()
        (self.root / "httpx.py").touch()
        code, report = self.check("--check-import-shadowing", "--check-httpx-shadowing", "--check-syntax")
        self.assertEqual(code, 1)
        self.assertTrue(report["layout_ok"])
        self.assertTrue(report["syntax_check"]["ok"])
        self.assertFalse(report["import_shadowing"]["ok"])
        self.assertFalse(report["httpx_shadowing"]["ok"])
        (self.root / "httpx.py").unlink()
        code, report = self.check("--check-import-shadowing", "--check-httpx-shadowing")
        self.assertEqual(code, 1)
        self.assertTrue(report["httpx_shadowing"]["ok"])
        (self.root / "batoon.py").unlink()
        code, report = self.check("--check-import-shadowing", "--check-httpx-shadowing")
        self.assertEqual(code, 0)
        self.assertTrue(report["import_shadowing"]["ok"])
        self.assertTrue(report["httpx_shadowing"]["ok"])
        self.assertNotIn("syntax_check", report)

    def test_generated_guide_identifies_explicit_candidate_scope(self):
        guide = (self.root / "README.md").read_text(encoding="utf-8")
        self.assertIn("-I -m batoon project-check", guide)
        self.assertIn("--check-import-shadowing --check-httpx-shadowing", guide)
        self.assertIn("httpx.py", guide)
        self.assertIn("httpx/__init__.py", guide)
