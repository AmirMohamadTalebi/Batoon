"""Offline module CLI and starter smoke tests in fresh temporary directories."""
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
import tempfile
import unittest
import venv
from unittest.mock import patch

import httpx

import batoon as bt
from batoon import __main__ as cli


ROOT = Path(__file__).resolve().parents[1]


class StopPolling(Exception):
    pass


class CLITests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "batoon", *args], cwd=self.root, check=False,
            capture_output=True, text=True, encoding="utf-8", timeout=15,
            env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1",
                 "BALE_BOT_TOKEN": "synthetic-env-must-not-be-exposed"},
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
        result = self.cli("--version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith("Batoon "))
        self.assertNotIn("synthetic-env", result.stdout)

    def test_version_reads_metadata_only_when_asked_and_source_fallback_is_truthful(self):
        with patch.object(cli, "version", return_value="99.1.2") as metadata:
            self.assertEqual(self.call_local()[0], 0)
            metadata.assert_not_called()
            self.assertEqual(self.call_local("--version"), (0, "Batoon 99.1.2\n", ""))
            metadata.assert_called_once_with("batoon")

        with patch.object(cli, "version", side_effect=cli.PackageNotFoundError("batoon")):
            result = self.call_local("--version")
            self.assertEqual(result, (0, "Batoon unknown (package metadata not installed)\n", ""))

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
        self.assertIn(r"& '..\.venv\Scripts\python.exe' 'bot.py'", guide.splitlines())
        self.assertIn("'../.venv/bin/python' 'bot.py'", guide.splitlines())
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
        (project / "bot.py").write_text("import sys\nprint(sys.prefix)\n", encoding="utf-8")
        empty_path = self.root / "no default python"
        empty_path.mkdir()
        env = {**os.environ, "PATH": str(empty_path)}
        for name in ("VIRTUAL_ENV", "BALE_BOT_TOKEN", "PYTHONPATH", "PYTHONHOME"):
            env.pop(name, None)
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
            "import os, sys\nprint(os.fsencode(sys.prefix).hex())\n", encoding="utf-8",
        )
        empty_path = self.root / "no default python"
        empty_path.mkdir()
        env = {**os.environ, "PATH": str(empty_path)}
        for name in ("VIRTUAL_ENV", "BALE_BOT_TOKEN", "PYTHONPATH", "PYTHONHOME"):
            env.pop(name, None)
        run = subprocess.run(
            [powershell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
             "$ErrorActionPreference = 'Stop'; " + run_line + "; exit $LASTEXITCODE"],
            cwd=project, env=env, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=30, check=False,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        prefix = os.fsdecode(bytes.fromhex(run.stdout.strip()))
        self.assertEqual(Path(prefix).resolve(), environment.resolve())

    def test_quickstart_windows_command_has_a_portable_literal_script_path(self):
        guide = (ROOT / "docs" / "quickstart.md").read_text(encoding="utf-8")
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

    def test_generated_script_runs_public_polling_offline_and_replies_to_start(self):
        project = self.root / "new"
        self.assertEqual(self.call_local("init", str(project))[0], 0)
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
