"""Deferred, offline-only checks for the token-free CLI environment report."""
import contextlib
from importlib.metadata import PackageNotFoundError
import io
import json
from pathlib import Path
import tomllib
import unittest
from unittest.mock import patch

from batoon import __main__ as cli


class EnvironmentDoctorTests(unittest.TestCase):
    def run_local(self, *args):
        output = io.StringIO()
        error = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
            status = cli.main(("doctor", "--environment-only", *args))
        return status, output.getvalue(), error.getvalue()

    def test_environment_report_does_not_read_environment_or_project_sources(self):
        versions = {"batoon": "1.0.0b1+synthetic-private.local", "httpx": "0.28.1"}
        output = io.StringIO()
        errors = io.StringIO()
        with (
            patch.object(cli, "version", side_effect=versions.__getitem__) as lookup,
            patch.object(cli.os.environ, "get", side_effect=AssertionError("environment accessed")),
            patch.object(Path, "open", side_effect=AssertionError("project content read")),
            patch.object(cli.sys, "prefix", "synthetic-private-venv"),
            patch.object(cli.sys, "base_prefix", "synthetic-private-system"),
            patch.object(cli.sys, "version_info", (3, 12, 4)),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(errors),
        ):
            status = cli._environment_doctor(as_json=True)
        out, err = output.getvalue(), errors.getvalue()
        self.assertEqual((status, err), (0, ""))
        self.assertEqual([call.args for call in lookup.call_args_list], [("batoon",), ("httpx",)])
        self.assertNotIn("synthetic-private", out)
        self.assertEqual(json.loads(out), {
            "schema_version": 1,
            "mode": "environment_only",
            "python_version": "3.12.4",
            "python_minimum": "3.11",
            "python_meets_minimum": True,
            "virtual_environment": True,
            "packages": {"batoon": {"status": "present", "version": "1.0.0b1"},
                         "httpx": {"status": "present", "version": "0.28.1"}},
            "metadata_ok": True,
            "token_checked": False,
            "online_validation_performed": False,
        })

    def test_missing_unreadable_or_unrecognized_package_metadata_reports_no_private_values(self):
        statuses = {
            "missing": PackageNotFoundError("httpx"),
            "unreadable": PermissionError("/synthetic-private-directory/METADATA"),
            "invalid": "synthetic-private-raw-metadata-version",
        }
        for expected, status_value in statuses.items():
            def version_lookup(name):
                if name == "batoon":
                    return "0.2.0.6"
                if isinstance(status_value, Exception):
                    raise status_value
                return status_value

            with self.subTest(expected=expected), patch.object(cli, "version", side_effect=version_lookup):
                code, out, err = self.run_local("--json")
            self.assertEqual((code, err), (1, ""))
            self.assertNotIn("synthetic-private", out)
            report = json.loads(out)
            self.assertFalse(report["metadata_ok"])
            self.assertEqual(report["packages"]["httpx"], {"status": expected, "version": None})

    def test_human_report_explains_python_minimum_without_checking_a_token(self):
        with (
            patch.object(cli, "version", return_value="1.0"),
            patch.object(cli.sys, "version_info", (3, 10, 9)),
            patch.object(cli, "_doctor", side_effect=AssertionError("token doctor invoked")),
        ):
            status, out, err = self.run_local()
        self.assertEqual((status, err), (1, ""))
        self.assertIn("minimum 3.11: not met", out)
        self.assertIn("No token lookup", out)
        self.assertIn("batoon (installed metadata): 1.0", out)

    def test_environment_only_cannot_be_combined_with_token_lookup(self):
        out, err = io.StringIO(), io.StringIO()
        with (
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err),
            patch.object(cli, "_environment_doctor", side_effect=AssertionError("unexpected report")),
            patch.object(cli, "_doctor", side_effect=AssertionError("unexpected token lookup")),
            self.assertRaises(SystemExit) as stopped,
        ):
            cli.main(("doctor", "--environment-only", "--env", "synthetic-private-argument"))
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("Invalid doctor arguments.", err.getvalue())
        self.assertNotIn("synthetic-private", err.getvalue())

    def test_reported_minimum_matches_project_metadata(self):
        root = Path(__file__).resolve().parents[1]
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        minimum = ".".join(str(part) for part in cli._MINIMUM_PYTHON)
        self.assertEqual(project["requires-python"], f">={minimum}")

    def test_environment_only_rejects_token_format_check_before_lookup(self):
        output, error = io.StringIO(), io.StringIO()
        def lookup(name, *args):
            if name == "BALE_BOT_TOKEN":
                raise AssertionError("token lookup")
            return None
        with (contextlib.redirect_stdout(output), contextlib.redirect_stderr(error),
              patch.object(cli.os.environ, "get", side_effect=lookup),
              patch.object(cli, "_environment_doctor", side_effect=AssertionError("report")),
              patch.object(cli, "_doctor", side_effect=AssertionError("token report")),
              self.assertRaises(SystemExit) as stopped):
            cli.main(("doctor", "--environment-only", "--check-token-format", "--json"))
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(output.getvalue(), "")
        self.assertIn("Invalid doctor arguments.", error.getvalue())
