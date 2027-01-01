"""Deferred offline regression coverage for platform-explicit beginner starters."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import batoon as bt
from batoon import __main__ as cli


class TelegramStarterTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def invoke(self, *args):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return cli.main(args)

    def test_explicit_bale_matches_default_and_telegram_is_inert(self):
        flags = ("--with-test", "--with-sqlite", "--with-webhook-example")
        default, bale, telegram = (self.root / name for name in ("default", "bale", "telegram"))
        with patch.object(bt.App, "from_env", side_effect=AssertionError("no token read")), \
                patch.object(bt.Bot, "__init__", side_effect=AssertionError("no client")):
            self.assertEqual(self.invoke("init", str(default), *flags), 0)
            self.assertEqual(self.invoke("init", str(bale), "--platform", "bale", *flags), 0)
            self.assertEqual(self.invoke("init", str(telegram), "--platform", "telegram", *flags), 0)
        code = (telegram / "bot.py").read_text(encoding="utf-8")
        self.assertIn('bt.App.from_env(platform="telegram", state_store=stores.state)', code)
        readme = (telegram / "README.md").read_text(encoding="utf-8")
        self.assertIn("TELEGRAM_BOT_TOKEN", readme)
        self.assertNotIn("BALE_BOT_TOKEN", readme)
        self.assertIn("X-Telegram-Bot-Api-Secret-Token", readme)
        self.assertIn("bt.verify_telegram_webhook_secret(expected, supplied)", readme)
        self.assertIn("https://docs.mintra.ir/telegram/", readme)
        self.assertNotIn("https://docs.mintra.ir/quickstart/", readme)
        self.assertIn("Telegram bot token", readme)
        self.assertIn("آزمایشی", readme)
        expected = {"bot.py", ".gitignore", "README.md", "test_bot.py",
                    "webhook_example.py", "test_webhook_example.py"}
        self.assertEqual({p.name for p in telegram.iterdir()}, expected)
        self.assertEqual({p.name: p.read_bytes() for p in default.iterdir()},
                         {p.name: p.read_bytes() for p in bale.iterdir()})
        self.assertEqual((default / "webhook_example.py").read_bytes(),
                         (telegram / "webhook_example.py").read_bytes())
        self.assertEqual(self.invoke("project-check", str(telegram), "--with-test", "--with-webhook-example"), 0)

    def test_custom_telegram_token_variable_and_default_non_sqlite(self):
        for name, flags, expected in (
            ("default", (), 'bt.App.from_env(platform="telegram")'),
            ("custom", ("--env", "SUPPORT_BOT_TOKEN"),
             'bt.App.from_env(\'SUPPORT_BOT_TOKEN\', platform="telegram")'),
        ):
            project = self.root / name
            self.assertEqual(self.invoke("init", str(project), "--platform", "telegram", *flags), 0)
            self.assertIn(expected, (project / "bot.py").read_text(encoding="utf-8"))
            readme = (project / "README.md").read_text(encoding="utf-8")
            self.assertIn("SUPPORT_BOT_TOKEN" if flags else "TELEGRAM_BOT_TOKEN", readme)
            self.assertNotIn("BALE_BOT_TOKEN", readme)
            self.assertFalse((project / ".env").exists())

    def test_bad_platform_or_opposite_token_name_fails_before_files_without_echo(self):
        secret = "synthetic-private-input"
        for flags in (("--platform", secret), ("--platform", "telegram", "--platform", "bale"),
                      ("--platform", "telegram", "--env", "BALE_BOT_TOKEN"),
                      ("--env", "TELEGRAM_BOT_TOKEN"),
                      ("--platform", "bale", "--env", "TELEGRAM_BOT_TOKEN"),
                      ("--platform",)):
            project = self.root / "must-not-exist"
            errors = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(errors), \
                    self.assertRaises(SystemExit) as stopped:
                cli.main(("init", str(project), *flags))
            self.assertEqual(stopped.exception.code, 2)
            self.assertFalse(project.exists())
            self.assertNotIn(secret, errors.getvalue())
        # The internal generator's own invariant also precedes directory creation.
        for platform, variable in (("bale", "TELEGRAM_BOT_TOKEN"), ("telegram", "BALE_BOT_TOKEN")):
            project = self.root / "must-not-exist"
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli._init_project(project, platform=platform, variable=variable), 2)
            self.assertFalse(project.exists())

    def test_generated_telegram_local_examples_run_without_tokens(self):
        project = self.root / "telegram-tests"
        self.assertEqual(self.invoke("init", str(project), "--platform", "telegram",
                                     "--with-test", "--with-webhook-example"), 0)
        env = {**os.environ, "PYTHONPATH": str(Path(bt.__file__).resolve().parents[1]),
               "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        for name in ("BALE_BOT_TOKEN", "TELEGRAM_BOT_TOKEN", "VIRTUAL_ENV", "PYTHONHOME"):
            env.pop(name, None)
        result = subprocess.run([sys.executable, "-m", "unittest", "-v", "test_bot", "test_webhook_example"],
                                cwd=project, env=env, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Ran 3 tests", result.stderr)
        self.assertIn("test_uncertain_receipt_is_not_replayed_after_reopen", result.stderr)
        self.assertIn("OK", result.stderr)
