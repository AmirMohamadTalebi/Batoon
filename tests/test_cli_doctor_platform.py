"""Deferred, offline-only platform-aware token setup checks."""
import contextlib
import io
import json
from pathlib import Path
import socket
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import httpx
import batoon as bt
from batoon import __main__ as cli


class DoctorPlatformTests(unittest.TestCase):
    def run_local(self, *args):
        output, error = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(error):
            code = cli.main(("doctor", *args))
        return code, output.getvalue(), error.getvalue()

    def test_explicit_platform_checks_only_one_selected_variable(self):
        def unexpected(*args, **kwargs):
            raise AssertionError("Doctor must not construct a client, read project files or connect.")

        for platform, implicit in (("telegram", "TELEGRAM_BOT_TOKEN"), ("bale", "BALE_BOT_TOKEN")):
            for variable in (None, "PRIVATE_SUPPORT_BOT_TOKEN"):
                selected = variable or implicit
                options = ("--platform", platform) + (() if variable is None else ("--env", variable))
                for token, status, code in ((None, "missing_or_blank", 1), (" \t", "missing_or_blank", 1),
                                            ("  123:PRIVATE-TOKEN-1  ", "locally_valid", 0),
                                            ("PRIVATE-OPAQUE-TOKEN", "locally_valid", 0),
                                            ("https://example.invalid/PRIVATE-TOKEN-3", "malformed", 1)):
                    class SelectedOnly:
                        def get(self, name):
                            self_test.assertEqual(name, selected)
                            calls.append(name)
                            return token

                    self_test = self
                    calls = []
                    with (
                        patch.object(cli, "os", SimpleNamespace(environ=SelectedOnly())),
                        patch.object(cli, "version", return_value="1.0"),
                        patch.object(Path, "open", side_effect=unexpected),
                        patch.object(bt.Bot, "__init__", side_effect=unexpected),
                        patch.object(bt.Bot, "from_env", side_effect=unexpected),
                        patch.object(httpx.AsyncClient, "__init__", side_effect=unexpected),
                        patch.object(socket, "getaddrinfo", side_effect=unexpected),
                        patch.object(socket.socket, "connect", side_effect=unexpected),
                    ):
                        rc, out, err = self.run_local(*options, "--json", "--check-token-format")
                    self.assertEqual((rc, err), (code, ""))
                    self.assertEqual(calls, [selected])
                    report = json.loads(out)
                    self.assertEqual(set(report), {"schema_version", "python_version", "batoon_version",
                        "virtual_environment", "token_configured", "online_validation_performed",
                        "platform", "token_format_status"})
                    self.assertEqual(report["schema_version"], 1)
                    self.assertEqual(report["platform"], platform)
                    self.assertEqual(report["token_format_status"], status)
                    self.assertIs(report["token_configured"], status != "missing_or_blank")
                    self.assertIs(report["online_validation_performed"], False)
                    self.assertNotIn("PRIVATE", out + err)
                    self.assertNotIn(selected, out + err)

    def test_platform_only_missing_token_does_not_fall_back_to_other_platform(self):
        values = {"BALE_BOT_TOKEN": "PRIVATE-BALE-TOKEN"}
        lookup = Mock(side_effect=values.get)
        with (patch.object(cli, "version", return_value="1.0"),
              patch.object(cli, "os", SimpleNamespace(environ=SimpleNamespace(get=lookup)))):
            code, out, err = self.run_local("--platform", "telegram", "--json")
        self.assertEqual((code, err), (1, ""))
        lookup.assert_called_once_with("TELEGRAM_BOT_TOKEN")
        report = json.loads(out)
        self.assertEqual(report["platform"], "telegram")
        self.assertIs(report["token_configured"], False)
        self.assertNotIn("token_format_status", report)
        self.assertNotIn("PRIVATE-BALE-TOKEN", out + err)

    def test_human_telegram_report_names_correct_service_and_limits(self):
        lookup = Mock(return_value="123:PRIVATE-TOKEN")
        with (patch.object(cli, "version", return_value="1.0"),
              patch.object(cli, "os", SimpleNamespace(environ=SimpleNamespace(get=lookup)))):
            code, out, err = self.run_local("--platform", "telegram", "--check-token-format")
        self.assertEqual((code, err), (0, ""))
        lookup.assert_called_once_with("TELEGRAM_BOT_TOKEN")
        self.assertIn("Selected platform: Telegram", out)
        self.assertIn("TELEGRAM_BOT_TOKEN: present and nonblank", out)
        self.assertIn("Local token format: locally_valid", out)
        self.assertIn("does not establish a token's platform or authenticity", out)
        self.assertIn("no Telegram request was made", out)
        self.assertIn("connect to Telegram", out)
        self.assertNotIn("connect to Bale", out)
        self.assertNotIn("PRIVATE-TOKEN", out)

    def test_invalid_or_contradictory_explicit_platform_has_neutral_error_without_lookup(self):
        marker = "PRIVATE-PLATFORM-INPUT"
        errors = (("--platform", marker), ("--platform", "bale", "--platform", marker),
                  ("--platform", "telegram", "--platform", "telegram"), ("--platform",),
                  ("--platform", "telegram", "--env", "BALE_BOT_TOKEN"),
                  ("--platform", "telegram", "--env", "bale_bot_token"),
                  ("--platform", "bale", "--env", "TELEGRAM_BOT_TOKEN"),
                  ("--platform", "bale", "--env", "telegram_bot_token"),
                  ("--platform", "telegram", "--environment-only"),
                  ("--platform", "bale", "--env", marker + "=TOKEN"))
        with (patch.object(cli, "_doctor", side_effect=AssertionError("token lookup")),
              patch.object(cli, "_environment_doctor", side_effect=AssertionError("environment check")),
              patch.object(cli, "version", side_effect=AssertionError("metadata lookup"))):
            for args in errors:
                out, err = io.StringIO(), io.StringIO()
                with (contextlib.redirect_stdout(out), contextlib.redirect_stderr(err),
                      self.assertRaises(SystemExit) as stopped):
                    cli.main(("doctor", *args))
                self.assertEqual(stopped.exception.code, 2)
                self.assertEqual(out.getvalue(), "")
                self.assertIn("Invalid doctor arguments.", err.getvalue())
                self.assertNotIn(marker, err.getvalue())

    def test_environment_only_keeps_legacy_error_reason_and_separate_platform_reason(self):
        # The public parser redacts details, while this internal reason stays
        # unchanged for existing callers and diagnostics that spy on error().
        def raise_reason(reason):
            raise ValueError(reason)

        with (patch.object(cli._CLIParser, "error", side_effect=raise_reason) as error,
              patch.object(cli, "_doctor", side_effect=AssertionError("token lookup")),
              patch.object(cli, "_environment_doctor", side_effect=AssertionError("environment check"))):
            for args, reason in ((("--check-token-format",), "token format checking requires token lookup"),
                                 (("--platform", "telegram"), "platform selection requires token lookup")):
                with self.assertRaises(ValueError) as stopped:
                    cli.main(("doctor", "--environment-only", *args))
                self.assertEqual(str(stopped.exception), reason)
                error.assert_called_once_with(reason)
                error.reset_mock()

    def test_legacy_defaults_and_env_override_preserve_schema_and_lookup(self):
        lookup = Mock(return_value="PRIVATE-TOKEN")
        with (patch.object(cli, "version", return_value="1.0"),
              patch.object(cli, "os", SimpleNamespace(environ=SimpleNamespace(get=lookup)))):
            for args, selected in (((), "BALE_BOT_TOKEN"),
                                   (("--env", "TELEGRAM_BOT_TOKEN"), "TELEGRAM_BOT_TOKEN")):
                code, out, err = self.run_local(*args, "--json")
                self.assertEqual((code, err), (0, ""))
                lookup.assert_called_once_with(selected)
                lookup.reset_mock()
                self.assertEqual(set(json.loads(out)), {"schema_version", "python_version", "batoon_version",
                    "virtual_environment", "token_configured", "online_validation_performed"})
                self.assertNotIn("PRIVATE-TOKEN", out)
            code, out, err = self.run_local()
            self.assertEqual((code, err), (0, ""))
            self.assertIn("BALE_BOT_TOKEN: present and nonblank", out)
            self.assertIn("Token not validated online; no Bale request was made.", out)
            self.assertNotIn("Selected platform", out)

    def test_telegram_starter_readme_has_exact_matching_doctor_command(self):
        with tempfile.TemporaryDirectory() as root:
            for name, variable in (("telegram", None), ("custom", "SUPPORT_BOT_TOKEN")):
                directory = Path(root) / name
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    self.assertEqual(cli._init_project(directory, variable=variable, platform="telegram"), 0)
                readme = (directory / "README.md").read_text(encoding="utf-8")
                env = " --env SUPPORT_BOT_TOKEN" if variable else ""
                self.assertIn(f"`python -I -m batoon doctor --platform telegram{env} --check-token-format`", readme)
            directory = Path(root) / "bale"
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli._init_project(directory), 0)
            self.assertNotIn("doctor --platform telegram", (directory / "README.md").read_text(encoding="utf-8"))
