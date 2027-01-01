"""Offline module CLI and starter smoke tests in fresh temporary directories."""
from guide_fixture import read_guide

import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
import sysconfig
import tempfile
import types
import unittest
import venv
from unittest.mock import patch

import httpx

import batoon as bt
from batoon import __main__ as cli


ROOT = Path(__file__).resolve().parents[1]
# Keep child processes on the same package as this suite: the checkout for
# source runs or site-packages for an installed-wheel gate.
PACKAGE_PARENT = Path(bt.__file__).resolve().parents[1]


class StopPolling(Exception):
    pass


class CLITests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def cli(self, *args, env_overrides=None):
        env = {**os.environ, "PYTHONPATH": str(PACKAGE_PARENT), "PYTHONUTF8": "1",
               "PYTHONDONTWRITEBYTECODE": "1", "BALE_BOT_TOKEN": "synthetic-env-must-not-be-exposed"}
        for name, value in (env_overrides or {}).items():
            if value is None:
                env.pop(name, None)
            else:
                env[name] = value
        return subprocess.run(
            [sys.executable, "-m", "batoon", *args], cwd=self.root, check=False,
            capture_output=True, text=True, encoding="utf-8", timeout=15, env=env,
        )

    def call_local(self, *args):
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = cli.main(args)
        return code, output.getvalue(), errors.getvalue()

    def test_module_help_no_arguments_and_version(self):
        for args in ((), ("--help",)):
            with self.subTest(args=args):
                result = self.cli(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("python -m batoon", result.stdout)
                self.assertIn("init", result.stdout)
                self.assertNotIn("synthetic-env", result.stdout)
        result = self.cli("init", "--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("DIRECTORY", result.stdout)
        self.assertIn("--with-test", result.stdout)
        result = self.cli("--version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith("Batoon "))
        self.assertNotIn("synthetic-env", result.stdout)

    def test_doctor_subprocess_reports_only_setup_status_and_never_exposes_values(self):
        default = "BALE_BOT_TOKEN"
        custom = "BATOON-SYNTHETIC-PRIVATE-KEY"
        unrelated = "synthetic-unrelated-private-value"
        (self.root / ".env").write_text("BALE_BOT_TOKEN=synthetic-dotenv-secret\n", encoding="utf-8")
        (self.root / "bot.py").write_text('raise RuntimeError("project file was imported")\n', encoding="utf-8")

        for name in (default, custom):
            options = () if name == default else ("--env", name)
            for value, code in ((None, 1), ("", 1), ("  \t\u2003", 1), ("  synthetic-input-value  ", 0)):
                with self.subTest(custom=name != default, status=code, missing=value is None):
                    env = {name: value, "UNRELATED_VAR": unrelated}
                    result = self.cli("doctor", "--json", *options, env_overrides=env)
                    self.assertEqual(result.returncode, code, result.stderr)
                    self.assertEqual(result.stderr, "")
                    report = json.loads(result.stdout)
                    self.assertEqual(set(report), {
                        "schema_version", "python_version", "batoon_version", "virtual_environment",
                        "token_configured", "online_validation_performed",
                    })
                    self.assertEqual(report["schema_version"], 1)
                    self.assertEqual(report["python_version"], ".".join(map(str, sys.version_info[:3])))
                    self.assertIs(report["virtual_environment"], sys.prefix != sys.base_prefix)
                    self.assertIs(report["token_configured"], code == 0)
                    self.assertIs(report["online_validation_performed"], False)
                    self.assertTrue(report["batoon_version"] is None or isinstance(report["batoon_version"], str))
                    for secret in (custom, unrelated, "synthetic-input-value",
                                   "synthetic-env-must-not-be-exposed", "synthetic-dotenv-secret"):
                        self.assertNotIn(secret, result.stdout)

        result = self.cli("doctor", "--env", custom, env_overrides={custom: None})
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Selected token variable: missing or blank", result.stdout)
        self.assertIn("Token not validated online; no Bale request was made.", result.stdout)
        self.assertIn("Next:", result.stdout)
        self.assertNotIn(custom, result.stdout + result.stderr)
        self.assertNotIn(str(self.root), result.stdout)
        self.assertNotIn(sys.executable, result.stdout)
        result = self.cli("doctor")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BALE_BOT_TOKEN: present and nonblank", result.stdout)

    def test_doctor_checks_only_the_selected_key_and_never_builds_a_client_or_reads_project(self):
        class SelectedOnly:
            def get(self, key):
                self_key = "CUSTOM-PROBE"
                if key != self_key:
                    raise AssertionError("doctor checked a different key")
                return "synthetic-private-value"

        def unexpected(*args, **kwargs):
            raise AssertionError("doctor must not open a project file or connect to anything")

        out = io.StringIO()
        parser = cli._CLIParser(prog="python -m batoon doctor")
        parser.redact_errors = True
        with (
            contextlib.redirect_stdout(out),
            patch.object(cli.os, "environ", SelectedOnly()),
            patch.object(cli.sys, "prefix", "/private/venv"),
            patch.object(cli.sys, "base_prefix", "/private/python"),
            patch.object(cli, "version", side_effect=cli.PackageNotFoundError("batoon")),
            patch("builtins.open", side_effect=unexpected),
            patch.object(Path, "open", side_effect=unexpected),
            patch.object(bt.Bot, "__init__", side_effect=unexpected),
            patch.object(bt.Bot, "from_env", side_effect=unexpected),
            patch.object(httpx.AsyncClient, "__init__", side_effect=unexpected),
            patch.object(socket, "getaddrinfo", side_effect=unexpected),
            patch.object(socket.socket, "connect", side_effect=unexpected),
        ):
            self.assertEqual(cli._doctor("CUSTOM-PROBE", as_json=True, parser=parser), 0)
        report = json.loads(out.getvalue())
        self.assertIsNone(report["batoon_version"])
        self.assertIs(report["virtual_environment"], True)
        self.assertIs(report["token_configured"], True)
        self.assertNotIn("/private", out.getvalue())
        self.assertNotIn("CUSTOM-PROBE", out.getvalue())
        self.assertNotIn("synthetic-private-value", out.getvalue())

    def test_doctor_parser_errors_and_help_never_check_or_echo_user_input(self):
        secret = "synthetic-do-not-echo-argument"
        errors = [
            ("--env", ""), ("--env", "  "), ("--env", f"CUSTOM={secret}"), ("--env", f"CUSTOM\0{secret}"),
            ("--env", "SYNTHETIC_ONE", "--env", secret),
            ("--env", "SYNTHETIC_ONE", secret), (f"--json={secret}",),
            (f"--unrecognized-{secret}",), ("--js",), ("--env",),
        ]
        with patch.object(cli, "_doctor", side_effect=AssertionError("must not inspect environment")), \
             patch.object(cli, "version", side_effect=AssertionError("must not read metadata")):
            for args in errors:
                out, err = io.StringIO(), io.StringIO()
                with self.subTest(args=args), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    with self.assertRaises(SystemExit) as exited:
                        cli.main(("doctor", *args))
                    self.assertEqual(exited.exception.code, 2)
                    self.assertEqual(out.getvalue(), "")
                    self.assertIn("Invalid doctor arguments.", err.getvalue())
                    self.assertNotIn(secret, err.getvalue())
                    self.assertNotIn("SYNTHETIC_ONE", err.getvalue())
            with contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as helped:
                cli.main(("doctor", "--help"))
            self.assertEqual(helped.exception.code, 0)

        for args in (("--env", f"NAME={secret}"), (f"--json={secret}",), (secret,)):
            result = self.cli("doctor", *args)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertEqual(result.stdout, "")
            self.assertNotIn(secret, result.stderr)

    def test_root_cli_errors_never_repeat_unrecognized_input(self):
        secret = "synthetic-private-root-value"
        with patch.object(cli, "version", side_effect=AssertionError("must not read metadata")):
            for args in ((secret,), (f"--version={secret}",), (f"--unknown-{secret}",),
                         ("--version", secret)):
                out, err = io.StringIO(), io.StringIO()
                with self.subTest(args=args), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    with self.assertRaises(SystemExit) as exited:
                        cli.main(args)
                    self.assertEqual(exited.exception.code, 2)
                self.assertEqual(out.getvalue(), "")
                self.assertIn("Invalid arguments.", err.getvalue())
                self.assertNotIn(secret, err.getvalue())

    def test_doctor_redacts_root_parser_errors_before_the_command_is_reached(self):
        secret = "synthetic-do-not-echo-root-argument"
        result = self.cli(f"--version={secret}", "doctor")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn("Invalid doctor arguments.", result.stderr)
        self.assertNotIn(secret, result.stderr)
        with contextlib.chdir(self.root):
            self.assertEqual(self.call_local("init", "doctor")[0], 0)
        self.assertTrue((self.root / "doctor" / "bot.py").is_file())

    def test_doctor_lookup_encoding_failure_reports_neutral_usage_without_metadata(self):
        name = "synthetic-private-unencodable-" + chr(0xD800)
        getenv = os.environ.get
        looked_up = []

        def get(key, default=None):
            if key == name:
                looked_up.append(key)
                raise UnicodeEncodeError("utf-8", key, len(key) - 1, len(key), "surrogate")
            return getenv(key, default)

        out, err = io.StringIO(), io.StringIO()
        with (
            contextlib.redirect_stdout(out), contextlib.redirect_stderr(err),
            patch.object(os.environ, "get", side_effect=get),
            patch.object(cli, "version", side_effect=AssertionError("no metadata lookup on bad name")),
            self.assertRaises(SystemExit) as exited,
        ):
            cli.main(("doctor", "--env", name))
        self.assertEqual(exited.exception.code, 2)
        self.assertIsNone(exited.exception.__context__)
        self.assertEqual(looked_up, [name])
        self.assertEqual(out.getvalue(), "")
        self.assertIn("Invalid doctor arguments.", err.getvalue())
        self.assertNotIn("synthetic-private-unencodable", err.getvalue())

    @unittest.skipUnless(os.supports_bytes_environ, "POSIX environment round-trip")
    def test_doctor_preserves_a_valid_posix_surrogateescape_variable_name(self):
        name = os.fsdecode(b"BATOON-SYNTHETIC-POSIX-\xff")
        result = self.cli("doctor", "--env", name, "--json",
                          env_overrides={name: "synthetic-posix-private-value"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIs(json.loads(result.stdout)["token_configured"], True)
        self.assertNotIn("BATOON-SYNTHETIC-POSIX", result.stdout + result.stderr)
        self.assertNotIn("synthetic-posix-private-value", result.stdout + result.stderr)

    def test_version_reads_metadata_only_when_asked_and_source_fallback_is_truthful(self):
        with patch.object(cli, "version", return_value="99.1.2") as metadata:
            self.assertEqual(self.call_local()[0], 0)
            metadata.assert_not_called()
            self.assertEqual(self.call_local("--version"), (0, "Batoon 99.1.2\n", ""))
            metadata.assert_called_once_with("batoon")

        with patch.object(cli, "version", side_effect=cli.PackageNotFoundError("batoon")):
            result = self.call_local("--version")
            self.assertEqual(result, (0, "Batoon unknown (package metadata not installed)\n", ""))

    def test_version_and_standard_doctor_redact_untrusted_package_metadata(self):
        choices = (
            ("1.0.0b1+synthetic-private.local", "1.0.0b1"),
            ("1.0.0b1\nsynthetic-private", None),
            (PermissionError("/synthetic-private/METADATA"), None),
        )
        for metadata, public in choices:
            def lookup(name):
                self.assertEqual(name, "batoon")
                if isinstance(metadata, Exception):
                    raise metadata
                return metadata

            with self.subTest(public=public), patch.object(cli, "version", side_effect=lookup), \
                    patch.object(cli.os.environ, "get", return_value="synthetic-token"):
                code, out, err = self.call_local("--version")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(out, f"Batoon {public}\n" if public else
                                 "Batoon unknown (package metadata unavailable or invalid)\n")
                code, out, err = self.call_local("doctor", "--json")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(json.loads(out)["batoon_version"], public)
                self.assertTrue(json.loads(out)["token_configured"])
                self.assertNotIn("synthetic-private", out)
                self.assertNotIn("synthetic-token", out)

    def test_opt_in_webhook_example_does_not_change_default_starter_or_start_services(self):
        for with_test in (False, True):
            base, opted = self.root / f"base-{with_test}", self.root / f"webhook-{with_test}"
            flags = ("--with-test",) if with_test else ()
            with (
                patch.object(bt.App, "from_env", side_effect=AssertionError("no token read")),
                patch.object(bt.App, "__init__", side_effect=AssertionError("no App")),
                patch.object(bt.Bot, "__init__", side_effect=AssertionError("no Bot")),
                patch.object(bt.SQLiteWebhookReceiptStore, "__init__", side_effect=AssertionError("no store")),
                patch.object(httpx.AsyncClient, "__init__", side_effect=AssertionError("no client")),
            ):
                self.assertEqual(self.call_local("init", str(base), *flags)[0], 0)
                self.assertEqual(self.call_local("init", str(opted), *flags, "--with-webhook-example")[0], 0)
                namespace = runpy.run_path(str(opted / "webhook_example.py"), run_name="__main__")
                self.assertTrue(callable(namespace["handle_authenticated_body"]))
            extra = {"webhook_example.py", "test_webhook_example.py"} if with_test else {"webhook_example.py"}
            self.assertEqual({p.name for p in opted.iterdir()}, {p.name for p in base.iterdir()} | extra)
            for name in ("bot.py", ".gitignore"):
                self.assertEqual((base/name).read_bytes(), (opted/name).read_bytes())
            readme = (opted/"README.md").read_text(encoding="utf-8")
            self.assertIn("handle_authenticated_body", readme)
            self.assertIn("احراز اصالت", readme)
            (opted/"webhook_example.py").write_bytes(b"keep")
            before = {p.name: p.read_bytes() for p in opted.iterdir()}
            self.assertEqual(self.call_local("init", str(opted), "--with-webhook-example")[0], 1)
            self.assertEqual({p.name: p.read_bytes() for p in opted.iterdir()}, before)

    def test_generated_webhook_fixture_offline(self):
        project = self.root / "webhook-fixture"
        self.assertEqual(self.call_local("init", str(project), "--with-test", "--with-webhook-example")[0], 0)
        env = {**os.environ, "PYTHONPATH": str(PACKAGE_PARENT), "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        for name in ("BALE_BOT_TOKEN", "VIRTUAL_ENV", "PYTHONHOME"):
            env.pop(name, None)
        result = subprocess.run([sys.executable, "-m", "unittest", "-v", "test_webhook_example"],
                                cwd=project, env=env, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Ran 2 tests", result.stderr)
        self.assertIn("test_uncertain_receipt_is_not_replayed_after_reopen", result.stderr)
        self.assertIn("OK", result.stderr)

    def test_init_rejects_malformed_directory_without_touching_filesystem(self):
        for invalid in ("", "  ", "synthetic-private\0path"):
            out, errors = io.StringIO(), io.StringIO()
            with self.subTest(invalid=invalid), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(errors), patch.object(cli, "_init_project", \
                    side_effect=AssertionError("must not create project")), self.assertRaises(SystemExit) as stopped:
                cli.main(("init", invalid))
            self.assertEqual(stopped.exception.code, 2)
            self.assertEqual(out.getvalue(), "")
            self.assertIn("Invalid init arguments", errors.getvalue())
            self.assertNotIn("synthetic-private", errors.getvalue())

    def test_cli_path_with_spaces_generates_only_expected_utf8_files(self):
        parent = self.root / "existing parent"
        parent.mkdir()
        relative = Path("existing parent") / "my first bot"
        result = self.cli("init", str(relative))
        self.assertEqual(result.returncode, 0, result.stderr)
        project = self.root / relative
        self.assertEqual(sorted(path.name for path in project.iterdir()), [".gitignore", "README.md", "bot.py"])
        starter = (project / "bot.py").read_text(encoding="utf-8")
        self.assertIn("App.from_env()", starter)
        self.assertIn("سلام!", starter)
        guide = (project / "README.md").read_text(encoding="utf-8")
        self.assertIn("BALE_BOT_TOKEN", guide)
        self.assertIn("PowerShell", guide)
        self.assertIn("Bash", guide)
        self.assertIn("-m batoon --version", guide)
        self.assertIn("پیش‌نمایش نسخه‌ای تازه‌تر", guide)
        self.assertIn("https://docs.mintra.ir/quickstart/", guide)
        self.assertIn("https://docs.mintra.ir/testing/", guide)
        self.assertNotIn("github.com/AmirMohamadTalebi/Batoon/blob/main/docs/", guide)
        self.assertIn(r"& '..\.venv\Scripts\python.exe' -E 'bot.py'", guide.splitlines())
        self.assertIn("'../.venv/bin/python' -E 'bot.py'", guide.splitlines())
        self.assertNotRegex(guide, r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
        ignored = (project / ".gitignore").read_text(encoding="utf-8").splitlines()
        self.assertIn(".env", ignored)
        self.assertIn(".venv/", ignored)
        self.assertIn("*.sqlite3", ignored)
        for text in (starter, guide, result.stdout, result.stderr):
            self.assertNotIn("synthetic-env-must-not-be-exposed", text)

    def test_readme_bash_run_line_uses_parent_venv_without_activation(self):
        bash = shutil.which("bash")
        if os.name == "nt" or bash is None:
            self.skipTest("This fixture exercises the Bash/POSIX virtual environment layout.")
        checkout = self.root / "checkout with spaces"
        checkout.mkdir()
        environment = checkout / ".venv"
        venv.EnvBuilder(with_pip=False).create(environment)
        project = checkout / "my first bot"
        result = self.cli("init", str(project))
        self.assertEqual(result.returncode, 0, result.stderr)
        readme = (project / "README.md").read_text(encoding="utf-8")
        bash_block = readme.split("```bash\n", 1)[1].split("```", 1)[0]
        run_line = bash_block.strip().splitlines()[-1]

        # Exercise the exact command without executing bot handlers or reading a token.
        (project / "bot.py").write_text(
            "import os, sys\nassert sys.flags.ignore_environment\n"
            "assert os.environ['BATOON_STARTER_FIXTURE'] == 'visible'\nprint(sys.prefix)\n",
            encoding="utf-8",
        )
        empty_path = self.root / "no default python"
        empty_path.mkdir()
        env = {**os.environ, "PATH": str(empty_path)}
        for name in ("VIRTUAL_ENV", "BALE_BOT_TOKEN", "PYTHONPATH", "PYTHONHOME"):
            env.pop(name, None)
        env.update(PYTHONHOME=str(self.root / "nonexistent Python home"), BATOON_STARTER_FIXTURE="visible")
        run = subprocess.run(
            [bash, "--noprofile", "--norc", "-c", run_line], cwd=project, env=env,
            capture_output=True, text=True, encoding="utf-8", timeout=15, check=False,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(Path(run.stdout.strip()).resolve(), environment.resolve())

    def test_readme_powershell_run_line_uses_windows_parent_venv_without_activation(self):
        if os.name != "nt":
            self.skipTest("This fixture exercises the native Windows virtual environment layout.")
        powershell = shutil.which("pwsh") or shutil.which("powershell")
        if powershell is None:
            self.skipTest("PowerShell is not installed.")

        checkout = self.root / "checkout with spaces"
        checkout.mkdir()
        environment = checkout / ".venv"
        venv.EnvBuilder(with_pip=False).create(environment)
        project = checkout / "my first bot"
        result = self.cli("init", str(project))
        self.assertEqual(result.returncode, 0, result.stderr)
        readme = (project / "README.md").read_text(encoding="utf-8")
        powershell_block = readme.split("```powershell\n", 1)[1].split("```", 1)[0]
        run_line = powershell_block.strip().splitlines()[-1]

        # A local probe replaces the starter; no token is read and no Bot is run.
        # Hex keeps the prefix round-trip independent of the Windows console code page.
        (project / "bot.py").write_text(
            "import os, sys\nassert sys.flags.ignore_environment\n"
            "assert os.environ['BATOON_STARTER_FIXTURE'] == 'visible'\n"
            "print(os.fsencode(sys.prefix).hex())\n", encoding="utf-8",
        )
        empty_path = self.root / "no default python"
        empty_path.mkdir()
        env = {**os.environ, "PATH": str(empty_path)}
        for name in ("VIRTUAL_ENV", "BALE_BOT_TOKEN", "PYTHONPATH", "PYTHONHOME"):
            env.pop(name, None)
        env.update(PYTHONHOME=str(self.root / "nonexistent Python home"), BATOON_STARTER_FIXTURE="visible")
        run = subprocess.run(
            [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
             "$ErrorActionPreference = 'Stop'; " + run_line + "; exit $LASTEXITCODE"],
            cwd=project, env=env, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=30, check=False,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        prefix = os.fsdecode(bytes.fromhex(run.stdout.strip()))
        self.assertEqual(Path(prefix).resolve(), environment.resolve())

    def test_with_test_readme_powershell_runs_real_offline_test_without_activation(self):
        if os.name != "nt":
            self.skipTest("This fixture exercises the native Windows virtual environment layout.")
        powershell = shutil.which("pwsh") or shutil.which("powershell")
        if powershell is None:
            self.skipTest("PowerShell is not installed.")

        checkout = self.root / "checkout with spaces"
        checkout.mkdir()
        venv.EnvBuilder(with_pip=False).create(checkout / ".venv")
        project = checkout / "my first tested bot"
        result = self.cli("init", str(project), "--with-test")
        self.assertEqual(result.returncode, 0, result.stderr)
        readme = (project / "README.md").read_text(encoding="utf-8")
        powershell_block = readme.split("```powershell\n", 1)[1].split("```", 1)[0]
        run_line = powershell_block.strip()
        self.assertEqual(run_line, r"& '..\.venv\Scripts\python.exe' -E -m unittest -v test_bot")

        # Reuse local packages already available to this test runner in a fresh
        # unactivated venv. This is not a dependency installation or network test.
        package_paths = dict.fromkeys((
            str(PACKAGE_PARENT),
            str(Path(httpx.__file__).resolve().parents[1]),
            sysconfig.get_path("purelib"),
            sysconfig.get_path("platlib"),
        ))
        # Make the runner's packages available via the venv, not PYTHONPATH:
        # the generated command must ignore even a conflicting inherited path.
        site_packages = checkout / ".venv" / "Lib" / "site-packages"
        (site_packages / "synthetic-runner-packages.pth").write_text(
            "import sys; sys.path.extend(" + ascii(list(package_paths)) + ")\n", encoding="ascii",
        )
        wrong_packages = self.root / "wrong Python packages"
        wrong_packages.mkdir()
        (wrong_packages / "batoon.py").write_text(
            'raise AssertionError("PYTHONPATH package must not be used")\n', encoding="utf-8",
        )
        empty_path = self.root / "no default python"
        empty_path.mkdir()
        env = {**os.environ, "PATH": str(empty_path), "PYTHONPATH": str(wrong_packages)}
        for name in ("BALE_BOT_TOKEN", "VIRTUAL_ENV", "PYTHONHOME"):
            env.pop(name, None)
        tested = subprocess.run(
            [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
             run_line + "; exit $LASTEXITCODE"],
            cwd=project, env=env, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=30, check=False,
        )
        report = tested.stdout + tested.stderr
        self.assertEqual(tested.returncode, 0, report)
        self.assertIn("test_start_replies_but_unknown_text_does_not", report)
        self.assertIn("Ran 1 test", report)
        self.assertIn("OK", report)

    def test_quickstart_windows_command_has_a_portable_literal_script_path(self):
        guide = read_guide(ROOT / "docs" / "quickstart.md")
        self.assertNotRegex(guide, r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
        self.assertIn(
            r'.\.venv\Scripts\python.exe "./my first bot/bot.py"',
            guide.splitlines(),
        )

    def test_existing_empty_directory_file_and_missing_parent_are_untouched(self):
        empty = self.root / "already empty"
        empty.mkdir()
        project = self.root / "existing"
        project.mkdir()
        original = project / "bot.py"
        original.write_bytes(b"do not overwrite")
        file = self.root / "not a directory"
        file.write_bytes(b"leave file")
        for destination in (empty, project, file):
            with self.subTest(destination=destination):
                result = self.cli("init", destination.name)
                self.assertEqual(result.returncode, 1)
                self.assertIn("already exists", result.stderr)
        self.assertEqual(list(empty.iterdir()), [])
        self.assertEqual(original.read_bytes(), b"do not overwrite")
        self.assertEqual(file.read_bytes(), b"leave file")
        for destination in (self.root / "absent" / "child", file / "child"):
            result = self.cli("init", str(destination))
            self.assertEqual(result.returncode, 1)
            self.assertIn("parent must be an existing directory", result.stderr)
            self.assertFalse(destination.exists())
        self.assertFalse((self.root / "absent").exists())

    def test_existing_symlink_destination_is_rejected_even_if_dangling(self):
        target = self.root / "untouched target"
        target.mkdir()
        alias = self.root / "link"
        dangling = self.root / "dangling"
        try:
            alias.symlink_to(target, target_is_directory=True)
            dangling.symlink_to(self.root / "missing", target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"Symlink creation not supported in this environment: {type(error).__name__}")
        for destination in (alias, dangling):
            result = self.cli("init", destination.name)
            self.assertEqual(result.returncode, 1)
            self.assertIn("already exists", result.stderr)
            self.assertTrue(destination.is_symlink())
        self.assertEqual(list(target.iterdir()), [])
        self.assertFalse((self.root / "missing").exists())

    def test_starter_path_encoding_errors_do_not_leak_private_path(self):
        project = self.root / "private-starter"
        private = "synthetic-private-path\ud800"
        failure = UnicodeEncodeError("utf-8", private, len(private) - 1, len(private), "surrogate")
        with patch.object(Path, "mkdir", side_effect=failure):
            code, out, err = self.call_local("init", str(project))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("Could not create the project directory", err)
        self.assertNotIn("synthetic-private", err)
        self.assertFalse(project.exists())
        with patch.object(Path, "open", side_effect=failure):
            code, out, err = self.call_local("init", str(project))
        self.assertEqual((code, out), (1, ""))
        self.assertIn("Inspect the new directory", err)
        self.assertNotIn("synthetic-private", err)
        self.assertEqual(list(project.iterdir()), [])

    def test_partial_write_failure_reports_incomplete_without_removing_files(self):
        project = self.root / "new"
        real_open = Path.open

        def guarded_open(path, *args, **kwargs):
            if path.name == ".gitignore":
                raise PermissionError("synthetic private detail")
            return real_open(path, *args, **kwargs)

        with patch.object(Path, "open", guarded_open):
            code, stdout, stderr = self.call_local("init", str(project))
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("Inspect the new directory", stderr)
        self.assertNotIn("synthetic private detail", stderr)
        self.assertTrue((project / "bot.py").exists())
        self.assertFalse((project / "README.md").exists())

    def test_cli_and_imported_template_do_not_invoke_env_or_network(self):
        project = self.root / "new"
        with (
            patch.object(bt.App, "from_env", side_effect=AssertionError("no credential reads")),
            patch.object(httpx.AsyncClient, "__init__", side_effect=AssertionError("no HTTP client")),
            patch.object(socket, "getaddrinfo", side_effect=AssertionError("no network")),
        ):
            self.assertEqual(self.call_local("init", str(project))[0], 0)
            runpy.run_path(str(project / "bot.py"), run_name="not_main")

    def test_init_custom_env_changes_only_generated_lookup_and_instructions(self):
        name = "SUPPORT_BOT_TOKEN"
        for with_test in (False, True):
            project = self.root / str(with_test)
            checks = ("--with-test",) if with_test else ()
            with (
                patch("gettext.find", return_value=[]),  # Ignore locale discovery by argparse.
                patch.object(os.environ, "get", side_effect=AssertionError("no token read")),
            ):
                self.assertEqual(self.call_local("init", str(project), *checks, "--env", name)[0], 0)
            installed = (project / "bot.py").read_text(encoding="utf-8")
            readme = (project / "README.md").read_text(encoding="utf-8")
            self.assertIn(f"bt.App.from_env({name!r})", installed)
            self.assertNotIn("BALE_BOT_TOKEN", readme)
            self.assertIn(f"$env:{name} =", readme)
            self.assertIn(f"export {name}", readme)
            self.assertEqual((project / "test_bot.py").exists(), with_test)

    def test_init_rejects_invalid_env_without_printing_supplied_values_or_creating_files(self):
        project = self.root / "not created"
        secret = "synthetic-private-unsafe-value"
        for args in (("--env", "PATH"), ("--env", f"BALE_BOT_TOKEN={secret}"),
                     ("--env", "A" * 55 + "_BOT_TOKEN"), ("--env", "X_BOT_TOKEN", "--env", secret),
                     (f"--unknown={secret}",), ("--env",)):
            result = self.cli("init", str(project), *args)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertNotIn(secret, result.stderr)
            self.assertIn("Invalid init arguments.", result.stderr)
            self.assertFalse(project.exists())

    def test_sqlite_init_is_inert_and_routes_both_stores_only_at_entry_point(self):
        project = self.root / "sqlite starter"
        with (
            patch.object(bt.ProjectStores, "sqlite", side_effect=AssertionError("no stores at scaffold or import")),
            patch.object(bt.App, "from_env", side_effect=AssertionError("no token at scaffold or import")),
        ):
            result, _, _ = self.call_local("init", str(project), "--with-sqlite", "--with-test",
                                           "--env", "SUPPORT_BOT_TOKEN")
            self.assertEqual(result, 0)
            starter = runpy.run_path(str(project / "bot.py"), run_name="starter_probe")
        self.assertFalse((project / "bot.sqlite3").exists())
        self.assertTrue((project / "test_bot.py").is_file())
        self.assertIn("bot.sqlite3", (project / "README.md").read_text(encoding="utf-8"))

        class FakeApp:
            def command(self, name):
                self.command_name = name
                return lambda fn: fn

            def run(self, **kwargs):
                self.run_kwargs = kwargs

        app = FakeApp()
        stores = types.SimpleNamespace(state=object(), offsets=object())
        with patch.object(bt.ProjectStores, "sqlite", return_value=stores) as factory, \
             patch.object(bt.App, "from_env", return_value=app) as from_env:
            starter["main"]()
        factory.assert_called_once_with(project / "bot.sqlite3", project_key="starter")
        from_env.assert_called_once_with("SUPPORT_BOT_TOKEN", state_store=stores.state)
        self.assertEqual(app.run_kwargs, {"offset_store": stores.offsets})
        self.assertEqual(app.command_name, "start")
        self.assertFalse((project / "bot.sqlite3").exists())

    def test_generated_guide_offers_layout_check_and_neutral_next_steps(self):
        for with_test in (False, True):
            with self.subTest(with_test=with_test):
                project = self.root / ("tested guide" if with_test else "guide")
                flags = ("--with-test",) if with_test else ()
                self.assertEqual(self.call_local("init", str(project), *flags)[0], 0)
                guide = (project / "README.md").read_text(encoding="utf-8")
                suffix = " --with-test" if with_test else ""
                self.assertIn(r"& '..\.venv\Scripts\python.exe' -I -m batoon project-check" + suffix + "\u0060", guide)
                self.assertIn("'../.venv/bin/python' -I -m batoon project-check" + suffix + "\u0060", guide)
                code, out, err = self.call_local("project-check", str(project), *flags)
                self.assertEqual((code, err), (0, ""))
                self.assertIn("Layout status does not validate bot code.", out)

                (project / "README.md").unlink()
                code, out, err = self.call_local("project-check", str(project), *flags)
                self.assertEqual((code, err), (1, ""))
                self.assertIn("restore missing, empty or unavailable files", out)
                self.assertIn("new directory rather than replacing", out)

        code, out, err = self.call_local("project-check", str(self.root / "unknown private project"))
        self.assertEqual((code, err), (1, ""))
        self.assertIn("select the actual starter directory", out)
        self.assertNotIn("unknown private project", out)

    def test_generated_layout_check_imports_venv_batoon_not_local_shadow(self):
        virtual_env = self.root / ".venv"
        venv.EnvBuilder(with_pip=False).create(virtual_env)
        project = self.root / "project with a local module"
        self.assertEqual(self.call_local("init", str(project), "--with-test")[0], 0)
        (project / "batoon.py").write_text(
            'raise AssertionError("project-local module must not execute")\n', encoding="utf-8",
        )
        python = virtual_env / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        site_packages = Path(sysconfig.get_path("purelib", scheme="venv", vars={"base": str(virtual_env)}))
        package_paths = list(dict.fromkeys((
            str(PACKAGE_PARENT), str(Path(httpx.__file__).resolve().parents[1]),
            sysconfig.get_path("purelib"), sysconfig.get_path("platlib"),
        )))
        (site_packages / "synthetic-runner-packages.pth").write_text(
            "import sys; sys.path.extend(" + ascii(package_paths) + ")\n", encoding="ascii",
        )
        env = {**os.environ, "PYTHONPATH": str(project)}
        for name in ("BALE_BOT_TOKEN", "PYTHONHOME"):
            env.pop(name, None)
        result = subprocess.run(
            [python, "-I", "-m", "batoon", "project-check", "--with-test", "--json"],
            cwd=project, env=env, capture_output=True, text=True, encoding="utf-8",
            timeout=30, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        self.assertTrue(report["layout_ok"])
        self.assertFalse(report["project_code_executed"])
        shadow_result = subprocess.run(
            [python, "-I", "-m", "batoon", "project-check", "--with-test",
             "--check-import-shadowing", "--json"],
            cwd=project, env=env, capture_output=True, text=True, encoding="utf-8",
            timeout=30, check=False,
        )
        self.assertEqual(shadow_result.returncode, 1, shadow_result.stderr)
        self.assertEqual(shadow_result.stderr, "")
        shadow_report = json.loads(shadow_result.stdout)
        self.assertTrue(shadow_report["layout_ok"])
        self.assertEqual(shadow_report["import_shadowing"]["candidates"]["batoon.py"], "potential")
        self.assertFalse(shadow_report["project_code_executed"])

    def test_project_check_opt_in_webhook_layout(self):
        project = self.root / "webhook"
        code, output, errors = self.call_local("init", str(project), "--with-webhook-example")
        self.assertEqual(code, 0, errors)
        self.assertIn("project-check --with-webhook-example", (project / "README.md").read_text(encoding="utf-8"))
        args = ("project-check", str(project), "--json")
        code, output, errors = self.call_local(*args)
        self.assertEqual(code, 0, errors)
        baseline = json.loads(output)
        self.assertNotIn("webhook_example.py", baseline["files"])
        code, output, errors = self.call_local(*args, "--with-webhook-example")
        self.assertEqual(code, 0, errors)
        report = json.loads(output)
        self.assertEqual(report["files"]["webhook_example.py"], "present")
        self.assertEqual(report["files"]["test_webhook_example.py"], "missing")
        self.assertFalse(report["project_code_executed"])
        test_bot = project / "test_bot.py"
        test_bot.write_text("# synthetic", encoding="utf-8")
        self.assertEqual(self.call_local(*args, "--with-webhook-example", "--with-test")[0], 1)
        test_webhook = project / "test_webhook_example.py"
        test_webhook.touch()
        self.assertEqual(self.call_local(*args, "--with-webhook-example")[0], 1)
        test_webhook.write_text("# synthetic", encoding="utf-8")
        self.assertEqual(self.call_local(*args, "--with-webhook-example", "--with-test")[0], 0)
        (project / "webhook_example.py").unlink()
        self.assertEqual(self.call_local(*args, "--with-webhook-example")[0], 1)
        test_bot.unlink()
        self.assertEqual(json.loads(self.call_local(*args)[1]), baseline)
        code, output, errors = self.call_local("project-check", str(self.root / "missing"),
                                               "--with-webhook-example", "--json")
        self.assertEqual(code, 1)
        self.assertEqual(set(json.loads(output)["files"].values()), {"not_checked"})

    def test_project_check_reports_layout_without_opening_source_or_env(self):
        project = self.root / "synthetic-private-path"
        self.assertEqual(self.call_local("init", str(project))[0], 0)
        (project / "bot.py").write_text('raise RuntimeError("never executed")\n', encoding="utf-8")
        (project / ".env").write_text("BALE_BOT_TOKEN=synthetic-secret", encoding="utf-8")
        with (
            patch("gettext.find", return_value=[]),  # Ignore locale discovery by argparse.
            patch.object(Path, "open", side_effect=AssertionError("no contents read")),
            patch.object(os.environ, "get", side_effect=AssertionError("no env reads")),
        ):
            code, out, err = self.call_local("project-check", str(project), "--json")
            required, _, _ = self.call_local("project-check", str(project), "--with-test")
        self.assertEqual((code, required, err), (0, 1, ""))
        report = json.loads(out)
        self.assertTrue(report["layout_ok"])
        self.assertFalse(report["project_code_executed"])
        self.assertEqual(report["files"]["test_bot.py"], "missing")
        self.assertNotIn("synthetic", out)

    def test_project_check_opt_in_shadowing_checks_fixed_candidates_only(self):
        project = self.root / "synthetic-private-shadow-project"
        self.assertEqual(self.call_local("init", str(project))[0], 0)
        default_code, default_out, default_err = self.call_local(
            "project-check", str(project), "--json",
        )
        self.assertEqual((default_code, default_err), (0, ""))
        baseline = json.loads(default_out)
        self.assertNotIn("import_shadowing", baseline)

        def check():
            with (
                patch("gettext.find", return_value=[]),
                patch.object(Path, "open", side_effect=AssertionError("no file contents read")),
                patch.object(Path, "iterdir", side_effect=AssertionError("no directory scans")),
                patch.object(os.environ, "get", side_effect=AssertionError("no env reads")),
            ):
                code, out, err = self.call_local(
                    "project-check", str(project), "--check-import-shadowing", "--json",
                )
            self.assertEqual(err, "")
            self.assertNotIn("synthetic-private", out)
            report = json.loads(out)
            shadow = report.pop("import_shadowing")
            self.assertEqual(report, baseline)
            return code, shadow

        code, shadow = check()
        self.assertEqual(code, 0)
        self.assertEqual(shadow, {
            "ok": True, "package_directory": "missing",
            "candidates": {"batoon.py": "missing", "batoon/__init__.py": "missing"},
        })
        file = project / "batoon.py"
        file.touch()
        code, shadow = check()
        self.assertEqual(code, 1)
        self.assertFalse(shadow["ok"])
        self.assertEqual(shadow["candidates"]["batoon.py"], "potential")
        file.unlink()
        package = project / "batoon"
        package.mkdir()
        code, shadow = check()
        self.assertEqual(code, 0)
        self.assertEqual(shadow["package_directory"], "present")
        (package / "__init__.py").write_text(
            'raise RuntimeError("synthetic-private-content-never-executed")\n', encoding="utf-8",
        )
        code, shadow = check()
        self.assertEqual(code, 1)
        self.assertEqual(shadow["candidates"]["batoon/__init__.py"], "potential")
        # Default behavior and exit remain exactly unchanged despite candidates.
        self.assertEqual(self.call_local("project-check", str(project), "--json"),
                         (default_code, default_out, default_err))

    def test_project_check_shadowing_uncertainty_never_reports_clean(self):
        project = self.root / "synthetic-private-shadow-uncertainty"
        self.assertEqual(self.call_local("init", str(project))[0], 0)
        package = project / "batoon"
        package.write_text("not a directory", encoding="utf-8")
        original_lstat = Path.lstat
        checked = []

        def inspect(path):
            checked.append(path)
            if path == project / "batoon.py":
                raise PermissionError("synthetic-private-path-must-not-leak")
            if path == package / "__init__.py":
                raise AssertionError("must not inspect child of non-directory")
            return original_lstat(path)

        with patch.object(Path, "lstat", inspect):
            code, out, err = self.call_local(
                "project-check", str(project), "--check-import-shadowing", "--json",
            )
        self.assertEqual((code, err), (1, ""))
        self.assertNotIn("synthetic-private", out)
        report = json.loads(out)
        self.assertTrue(report["layout_ok"])
        self.assertEqual(report["import_shadowing"], {
            "ok": False, "package_directory": "not_regular",
            "candidates": {"batoon.py": "unavailable", "batoon/__init__.py": "not_checked"},
        })
        self.assertIn(package, checked)
        self.assertNotIn(package / "__init__.py", checked)
        package.unlink()
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "__init__.py").touch()
        try:
            package.symlink_to(outside, target_is_directory=True)
        except (OSError, NotImplementedError):
            return  # Unprivileged Windows source smoke may not allow links.
        checked.clear()
        with patch.object(Path, "lstat", inspect):
            code, out, err = self.call_local(
                "project-check", str(project), "--check-import-shadowing", "--json",
            )
        self.assertEqual((code, err), (1, ""))
        shadow = json.loads(out)["import_shadowing"]
        self.assertFalse(shadow["ok"])
        self.assertEqual(shadow["package_directory"], "not_regular")
        self.assertEqual(shadow["candidates"]["batoon/__init__.py"], "not_checked")
        self.assertNotIn(package / "__init__.py", checked)

    def test_project_check_shadowing_text_and_invalid_root(self):
        project = self.root / "synthetic-private-shadow-text"
        self.assertEqual(self.call_local("init", str(project))[0], 0)
        code, out, err = self.call_local("project-check", str(project), "--check-import-shadowing")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Import shadowing: no checked candidate found", out)
        module = project / "batoon.py"
        module.mkdir()
        code, out, err = self.call_local("project-check", str(project), "--check-import-shadowing")
        self.assertEqual((code, err), (1, ""))
        self.assertIn("Import shadowing: needs attention", out)
        self.assertIn("batoon.py: not_regular", out)
        self.assertNotIn("synthetic-private-shadow-text", out)
        module.rmdir()
        target = self.root / "outside-module"
        target.touch()
        try:
            module.symlink_to(target)
        except (OSError, NotImplementedError):
            pass  # Unprivileged Windows source smoke may not allow links.
        else:
            code, out, err = self.call_local(
                "project-check", str(project), "--check-import-shadowing", "--json",
            )
            self.assertEqual((code, err), (1, ""))
            self.assertEqual(json.loads(out)["import_shadowing"]["candidates"]["batoon.py"], "not_regular")
        missing = self.root / "synthetic-private-shadow-missing-root"
        code, out, err = self.call_local(
            "project-check", str(missing), "--check-import-shadowing", "--json",
        )
        self.assertEqual((code, err), (1, ""))
        report = json.loads(out)
        self.assertFalse(report["layout_ok"])
        self.assertEqual(report["import_shadowing"], {
            "ok": False, "package_directory": "not_checked",
            "candidates": {"batoon.py": "not_checked", "batoon/__init__.py": "not_checked"},
        })
        self.assertNotIn("synthetic-private-shadow-missing-root", out)

    def test_project_check_flags_empty_missing_and_symlink_without_traversal(self):
        project = self.root / "bad"
        project.mkdir()
        (project / "bot.py").touch()
        code, out, _ = self.call_local("project-check", str(project), "--json")
        report = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(report["files"]["bot.py"], "empty")
        self.assertEqual(report["files"]["README.md"], "missing")
        alias = self.root / "alias"
        try:
            alias.symlink_to(project, target_is_directory=True)
        except (OSError, NotImplementedError):
            return  # Unprivileged Windows source smoke may not allow symlinks.
        code, out, _ = self.call_local("project-check", str(alias), "--json")
        report = json.loads(out)
        self.assertEqual(code, 1)
        self.assertEqual(report["directory"], "not_regular")
        self.assertEqual(set(report["files"].values()), {"not_checked"})

    def test_with_test_starter_runs_offline_and_detects_a_changed_handler(self):
        checkout = self.root / "checkout with spaces"
        checkout.mkdir()
        relative = Path(checkout.name) / "my first tested bot"
        project = self.root / relative
        result = self.cli("init", str(relative), "--with-test")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("test_bot.py", result.stdout)
        self.assertEqual(sorted(path.name for path in project.iterdir()),
                         [".gitignore", "README.md", "bot.py", "test_bot.py"])

        guide = (project / "README.md").read_text(encoding="utf-8")
        lines = guide.splitlines()
        powershell = r"& '..\.venv\Scripts\python.exe' -E -m unittest -v test_bot"
        bash = "'../.venv/bin/python' -E -m unittest -v test_bot"
        for line in (powershell, bash):
            self.assertLess(lines.index(line), guide[:guide.index("Read-Host")].count("\n"))
        self.assertNotRegex(guide, r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
        self.assertNotIn("synthetic-env-must-not-be-exposed", guide + result.stdout + result.stderr)

        config = {**os.environ, "PYTHONPATH": str(PACKAGE_PARENT), "PYTHONUTF8": "1",
                  "PYTHONDONTWRITEBYTECODE": "1"}
        for name in ("BALE_BOT_TOKEN", "VIRTUAL_ENV", "PYTHONHOME"):
            config.pop(name, None)

        def run_test():
            return subprocess.run(
                [sys.executable, "-m", "unittest", "-v", "test_bot"],
                cwd=project, env=config, check=False,
                capture_output=True, text=True, encoding="utf-8", timeout=15,
            )

        passed = run_test()
        self.assertEqual(passed.returncode, 0, passed.stderr)
        self.assertIn("Ran 1 test", passed.stderr)
        self.assertIn("OK", passed.stderr)

        starter = project / "bot.py"
        contents = starter.read_text(encoding="utf-8")
        original_reply = 'await message.reply("سلام!")'
        self.assertEqual(contents.count(original_reply), 1)
        starter.write_text(contents.replace(original_reply, 'await message.reply("پاسخ جدید")'),
                           encoding="utf-8")
        failed = run_test()
        self.assertEqual(failed.returncode, 1, failed.stderr)
        self.assertIn("FAILED (failures=1)", failed.stderr)
        self.assertIn("Offline scenario step 1: request parameters differ.", failed.stderr)

    def test_with_test_init_and_import_are_inert_and_do_not_overwrite(self):
        project = self.root / "new project"
        unrelated = self.root / "keep.txt"
        unrelated.write_bytes(b"unchanged")
        with (
            patch.object(bt.App, "from_env", side_effect=AssertionError("no credential reads")),
            patch.object(bt.App, "__init__", side_effect=AssertionError("no app at scaffold time")),
            patch.object(httpx.AsyncClient, "__init__", side_effect=AssertionError("no client")),
            patch.object(socket, "getaddrinfo", side_effect=AssertionError("no network")),
            patch.object(os, "getenv", side_effect=AssertionError("no env reads")),
        ):
            self.assertEqual(self.call_local("init", "--with-test", str(project))[0], 0)
            # Load both generated files without running them as scripts or test modules.
            starter = runpy.run_path(str(project / "bot.py"), run_name="starter_probe")
            bot_module = types.ModuleType("bot")
            bot_module.register_handlers = starter["register_handlers"]
            with patch.dict(sys.modules, {"bot": bot_module}):
                test_script = runpy.run_path(str(project / "test_bot.py"), run_name="test_probe")
            self.assertTrue(issubclass(test_script["StarterTests"], unittest.IsolatedAsyncioTestCase))
            (project / "test_bot.py").write_bytes(b"keep existing tests")
            before = {path.name: path.read_bytes() for path in project.iterdir()}
            code, stdout, stderr = self.call_local("init", "--with-test", str(project))
            self.assertEqual(code, 1)
            self.assertEqual(stdout, "")
            self.assertIn("No files were changed.", stderr)
            self.assertEqual({path.name: path.read_bytes() for path in project.iterdir()}, before)
        self.assertEqual(unrelated.read_bytes(), b"unchanged")

    def test_generated_script_runs_public_polling_offline_and_replies_to_start(self):
        for with_test in (False, True):
            with self.subTest(with_test=with_test):
                self.assert_generated_starter_polls(with_test=with_test)

    def assert_generated_starter_polls(self, *, with_test):
        project = self.root / ("with test" if with_test else "default")
        options = ("--with-test",) if with_test else ()
        self.assertEqual(self.call_local("init", str(project), *options)[0], 0)
        methods, replies = [], []
        chat = {"id": 42, "type": "private"}

        def handle(request):
            method = request.url.path.rsplit("/", 1)[-1]
            methods.append(method)
            if method == "getWebhookInfo":
                result = {"url": ""}
            elif method == "getMe":
                result = {"id": 99, "username": "synthetic"}
            elif method == "getUpdates":
                if methods.count("getUpdates") > 1:
                    raise StopPolling
                result = [{
                    "update_id": 1, "message": {"message_id": 4, "chat": chat, "text": "/start"},
                }]
            elif method == "sendMessage":
                replies.append(json.loads(request.content))
                result = {"message_id": 5, "chat": chat, "text": "سلام!"}
            else:
                self.fail(f"unexpected mock method: {method}")
            return httpx.Response(200, json={"ok": True, "result": result})

        http = httpx.AsyncClient(transport=httpx.MockTransport(handle), trust_env=False)
        bot = bt.Bot("synthetic-bot-token", http_client=http)
        try:
            with patch.object(bt.App, "from_env", return_value=bt.App(bot)) as from_env:
                with self.assertRaises(StopPolling):
                    runpy.run_path(str(project / "bot.py"), run_name="__main__")
            from_env.assert_called_once_with()
        finally:
            import asyncio
            asyncio.run(http.aclose())
        self.assertEqual(methods, ["getWebhookInfo", "getMe", "getUpdates", "sendMessage", "getUpdates"])
        self.assertEqual(replies, [{"chat_id": 42, "reply_to_message_id": 4, "text": "سلام!"}])

    def test_opt_in_doctor_token_format_is_local_and_neutral(self):
        name = "SYNTHETIC-PRIVATE-KEY"
        marker = "synthetic-private-value"
        cases = [(None, "missing_or_blank", 1), (" \t\n", "missing_or_blank", 1),
                 ("https://example.invalid/"+marker, "malformed", 1),
                 (marker+"/x", "malformed", 1), (marker+"\\x", "malformed", 1),
                 (marker+"?x", "malformed", 1), (marker+"#x", "malformed", 1),
                 (marker+" x", "malformed", 1), (marker+"\x00", "malformed", 1),
                 (marker+"\x85x", "malformed", 1), (marker+"\ud800", "malformed", 1),
                 (" \t123:"+marker+"\n", "locally_valid", 0),
                 ("opaqué%+"+marker, "locally_valid", 0)]
        def unexpected(*args, **kwargs):
            raise AssertionError("doctor must not create a client or connect")
        with (patch.object(bt.Bot, "__init__", side_effect=unexpected),
              patch.object(bt.Bot, "from_env", side_effect=unexpected),
              patch.object(httpx.AsyncClient, "__init__", side_effect=unexpected),
              patch.object(socket, "getaddrinfo", side_effect=unexpected),
              patch.object(socket.socket, "connect", side_effect=unexpected),
              patch.object(cli, "version", return_value="1.0")):
            for token, status, code in cases:
                with patch.object(cli.os.environ, "get", side_effect=lambda key,*args: token if key==name else None) as lookup:
                    actual, out, err = self.call_local("doctor", "--env", name, "--json", "--check-token-format")
                    self.assertEqual(len([c for c in lookup.call_args_list if c.args==(name,)]), 1)
                self.assertEqual((actual, err), (code, ""))
                report = json.loads(out)
                self.assertEqual(report["token_format_status"], status)
                self.assertIs(report["token_configured"], status != "missing_or_blank")
                self.assertIs(report["online_validation_performed"], False)
                self.assertNotIn(marker, out+err)
                self.assertNotIn(name, out+err)
            with patch.object(cli.os.environ, "get", side_effect=lambda key,*args: marker+"/x" if key=="BALE_BOT_TOKEN" else None):
                actual, out, err = self.call_local("doctor", "--json")
                self.assertEqual((actual, err), (0, ""))
                self.assertNotIn("token_format_status", json.loads(out))
                actual, out, err = self.call_local("doctor", "--check-token-format")
                self.assertEqual((actual, err), (1, ""))
                self.assertIn("Local token format: malformed", out)
                self.assertIn("no Bale request was made", out)
                self.assertNotIn(marker, out+err)

    def test_inspect_update_binary_stdin_only_and_neutral_output(self):
        marker = 'synthetic-private-update'
        valid = b'{"update_id":123456789,"message":{"message_id":9,"chat":{"id":42},"text":"synthetic-private-update"}}'
        unknown = b'{"update_id":123456789,"future":{"data":"synthetic-private-update"}}'
        cases = [(valid, 'valid', 'message', 0), (unknown, 'valid', 'unknown', 0),
                 (b'{"update_id":123456789,"update_id":2}', 'invalid', None, 1),
                 (b'{"update_id":123456789,"message":{}}', 'invalid', None, 1),
                 (b'\xffsynthetic-private-update', 'invalid', None, 1),
                 (b'', 'invalid', None, 1), (b' '*(1024*1024+1), 'invalid', None, 1)]
        def unexpected(*args, **kwargs):
            raise AssertionError('inspect-update must not read token, files or connect')
        with (patch.object(bt.Bot, '__init__', side_effect=unexpected),
              patch.object(bt.Bot, 'from_env', side_effect=unexpected),
              patch.object(httpx.AsyncClient, '__init__', side_effect=unexpected),
              patch.object(Path, 'open', side_effect=unexpected),
              patch.object(socket.socket, 'connect', side_effect=unexpected),
              patch.object(cli, '_doctor', side_effect=unexpected)):
            for body, status, kind, expected in cases:
                stream = io.BytesIO(body)
                with (patch.object(stream, 'read', wraps=stream.read) as read,
                      patch.object(cli.sys, 'stdin', types.SimpleNamespace(buffer=stream))):
                    code, out, err = self.call_local('inspect-update')
                self.assertEqual([call.args for call in read.call_args_list], [(1024*1024+1,)] + ([(1024*1024+1-len(body),)] if 0 < len(body) < 1024*1024+1 else []))
                self.assertEqual((code, err), (expected, ''))
                self.assertEqual(json.loads(out), {'status': status, 'kind': kind})
                self.assertNotIn(marker, out+err)
                self.assertNotIn('123456789', out+err)

    def test_inspect_update_unavailable_input_and_parser_privacy(self):
        marker = 'synthetic-private-input'
        unavailable = types.SimpleNamespace(buffer=types.SimpleNamespace(read=lambda n: marker))
        broken = types.SimpleNamespace(buffer=io.BytesIO(b''))
        broken.buffer.close()
        for stream in (io.StringIO(marker), None, unavailable, broken):
            with patch.object(cli.sys, 'stdin', stream):
                code, out, err = self.call_local('inspect-update')
            self.assertEqual((code, err), (1, ''))
            self.assertEqual(json.loads(out), {'status':'invalid','kind':None})
            self.assertNotIn(marker, out+err)
        output, error = io.StringIO(), io.StringIO()
        stream = io.BytesIO(b'{}')
        with (contextlib.redirect_stdout(output), contextlib.redirect_stderr(error),
              patch.object(stream, 'read', side_effect=AssertionError('unexpected stdin read')),
              patch.object(cli.sys, 'stdin', types.SimpleNamespace(buffer=stream)),
              self.assertRaises(SystemExit) as stopped):
            cli.main(('inspect-update', '--input='+marker))
        self.assertEqual(stopped.exception.code, 2)
        self.assertEqual(output.getvalue(), '')
        self.assertIn('Invalid inspect-update arguments.', error.getvalue())
        self.assertNotIn(marker, error.getvalue())

    def test_inspect_update_short_reads_wait_for_eof(self):
        from unittest.mock import Mock
        body = b'{"update_id":7,"future":{}}'
        read = Mock(side_effect=[body[:12], body[12:], b''])
        with patch.object(cli.sys, 'stdin', types.SimpleNamespace(buffer=types.SimpleNamespace(read=read))):
            code, out, err = self.call_local('inspect-update')
        self.assertEqual((code, err), (0, ''))
        self.assertEqual(json.loads(out), {'status':'valid','kind':'unknown'})
        cap = 1024*1024+1
        self.assertEqual([call.args for call in read.call_args_list], [(cap,), (cap-12,), (cap-len(body),)])
