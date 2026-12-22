"""Offline command-line helpers for getting started with Batoon."""
import argparse
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import sys
from typing import NoReturn


_START_HANDLER = """\
    @app.command("start")
    async def start(message: bt.Message) -> None:
        await message.reply("سلام!")
"""

_BOT_PY = """\
import batoon as bt


def main() -> None:
    app = bt.App.from_env()

""" + _START_HANDLER + """\

    app.run()


if __name__ == "__main__":
    main()
"""

_BOT_WITH_TEST_PY = """\
import batoon as bt


def register_handlers(app: bt.App) -> None:
""" + _START_HANDLER + """\


def main() -> None:
    app = bt.App.from_env()
    register_handlers(app)
    app.run()


if __name__ == "__main__":
    main()
"""

_TEST_BOT_PY = """\
import json
import unittest

import httpx

import batoon as bt
from bot import register_handlers


class StarterTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_replies_but_unknown_text_does_not(self):
        requests = []

        def respond(request: httpx.Request) -> httpx.Response:
            method = request.url.path.rsplit("/", 1)[-1]
            self.assertEqual(method, "sendMessage")
            params = json.loads(request.content)
            requests.append(params)
            return httpx.Response(200, json={"ok": True, "result": {
                "message_id": 12, "chat": {"id": 42, "type": "private"},
                "text": params["text"],
            }})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as http:
            app = bt.App(bt.Bot("synthetic-starter-test-token", http_client=http))
            register_handlers(app)
            await app.dispatch({"update_id": 1, "message": {
                "message_id": 11, "chat": {"id": 42, "type": "private"}, "text": "/start",
            }})
            expected = [{"chat_id": 42, "reply_to_message_id": 11, "text": "سلام!"}]
            self.assertEqual(requests, expected)

            await app.dispatch({"update_id": 2, "message": {
                "message_id": 22, "chat": {"id": 43, "type": "private"}, "text": "ناشناخته",
            }})
            self.assertEqual(requests, expected)
"""

_GITIGNORE = """\
.env
.env.*
.venv/
__pycache__/
*.py[cod]
*.sqlite
*.sqlite-*
*.sqlite3
*.sqlite3-*
*.db
*.db-*
"""

_README = """\
# اولین بازو با Batoon

این پوشه با دستور `python -m batoon init` ساخته شده است. این دستور بازو را اجرا نکرده، توکنی نخوانده و بسته‌ای نصب نکرده است.

## چه فایل‌هایی داریم؟

- `bot.py`: بازوی نمونه که به `/start` پاسخ «سلام!» می‌دهد.
- `.gitignore`: محیط مجازی، فایل‌های محیطی و فایل‌های رایج دیتابیس محلی را از Git کنار می‌گذارد. همچنان توکن را داخل کد، فایل یا گزارش نگذارید.

## اجرای آزمایشی

۱. ترمینال را در پوشهٔ حاوی `bot.py` باز کنید. فرمان‌های زیر برای حالت معمول‌اند: پروژه را با `init` به‌عنوان زیرپوشهٔ مستقیمِ پوشه‌ای ساخته‌اید که Batoon در `.venv` آن نصب است. لازم نیست محیط مجازی را فعال کنید. برای نصب دستی، [راهنمای فارسی نصب از مخزن](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/quickstart.md) را ببینید.

۲. برای **بازوی آزمایشی** توکن بگیرید و در همان ترمینال به‌عنوان `BALE_BOT_TOKEN` وارد کنید. پایتون `.env` را خودکار نمی‌خواند. توکن را فقط در درخواست ورودی فرمان وارد کنید تا در خط فرمان یا تاریخچه ثبت نشود.

**ویندوز، PowerShell**

```powershell
$secureToken = Read-Host "Bale bot token" -AsSecureString
$env:BALE_BOT_TOKEN = [System.Net.NetworkCredential]::new("", $secureToken).Password
$secureToken.Dispose()
Remove-Variable secureToken
& '..\\.venv\\Scripts\\python.exe' 'bot.py'
```

**لینوکس و macOS، Bash**

```bash
read -r -s -p "Bale bot token: " BALE_BOT_TOKEN
printf '\\n'
export BALE_BOT_TOKEN
'../.venv/bin/python' 'bot.py'
```

اگر محیط مجازی جای دیگری است یا پروژه یک زیرپوشهٔ مستقیم نیست، مسیر داخل گیومهٔ اول را با مسیر دقیق **همان پایتونی** جایگزین کنید که `-m batoon init` را با آن اجرا کردید. اگر مسیر فاصله دارد، گیومه‌ها را نگه دارید.

۳. اجرای `bot.py` به بله وصل می‌شود. در گفت‌وگوی خصوصی بازوی آزمایشی، `/start` بفرستید. برای توقف، `Ctrl+C` بزنید. اگر توکن را دیگر لازم ندارید، پنجرهٔ ترمینال را ببندید.

بدون توکن و اتصال، [راهنمای آزمایش آفلاین](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/testing.md) را ببینید.
"""


_OFFLINE_TEST_GUIDE = """\
- `test_bot.py`: بدون توکن یا اتصال، با یک درخواست ساختگی بررسی می‌کند که `/start` پاسخ درست می‌دهد و متن ناشناخته پاسخی نمی‌گیرد.

## ابتدا آزمایش آفلاین

ترمینال را در همین پوشه باز کنید. اگر پروژه زیرپوشهٔ مستقیمِ پوشهٔ دارای `.venv` است، بدون فعال‌کردن محیط مجازی یکی از این فرمان‌ها را اجرا کنید:

**ویندوز، PowerShell**

```powershell
& '..\\.venv\\Scripts\\python.exe' -m unittest -v test_bot
```

**لینوکس و macOS، Bash**

```bash
'../.venv/bin/python' -m unittest -v test_bot
```

اگر محیط مجازی جای دیگری است، مسیر داخل گیومهٔ اول را با مسیر دقیق **همان پایتونی** جایگزین کنید که `-m batoon init` را با آن اجرا کردید. برای این آزمایش توکن وارد نکنید. دیدن `OK` یعنی آزمون گذشت. اگر متن پاسخ `/start` را در `bot.py` عوض کردید، مقدار موردانتظار را هم در `test_bot.py` به‌روز کنید.

"""


def _init_project(directory: Path, *, with_test: bool = False) -> int:
    try:
        directory.mkdir()
    except FileExistsError:
        print("The destination already exists; choose a new directory. No files were changed.", file=sys.stderr)
        return 1
    except (FileNotFoundError, NotADirectoryError):
        print("The parent must be an existing directory. No files were created.", file=sys.stderr)
        return 1
    except OSError:
        print("Could not create the project directory. Check the path and permissions.", file=sys.stderr)
        return 1

    readme = _README
    if with_test:
        live_heading = "## اجرای آزمایشی"
        readme = readme.replace("\n" + live_heading, _OFFLINE_TEST_GUIDE + live_heading, 1)
    files: tuple[tuple[str, str], ...] = (
        ("bot.py", _BOT_WITH_TEST_PY if with_test else _BOT_PY),
        (".gitignore", _GITIGNORE),
        ("README.md", readme),
    )
    if with_test:
        files += (("test_bot.py", _TEST_BOT_PY),)

    try:
        for name, contents in files:
            with (directory / name).open("x", encoding="utf-8", newline="\n") as file:
                file.write(contents)
    except OSError:
        print("Could not write all starter files. Inspect the new directory; no files were removed.", file=sys.stderr)
        return 1

    if with_test:
        print("Created bot.py, .gitignore, README.md and test_bot.py. Follow README.md to test your bot offline.")
    else:
        print("Created bot.py, .gitignore and README.md. Follow README.md to run your bot.")
    return 0


class _CLIParser(argparse.ArgumentParser):
    redact_errors = False

    def error(self, message: str) -> NoReturn:
        if self.redact_errors:
            message = "Invalid doctor arguments. Use 'python -m batoon doctor --help'."
        super().error(message)


def _installed_batoon_version() -> str | None:
    try:
        return version("batoon")
    except PackageNotFoundError:
        return None


def _doctor(variable: str | None, *, as_json: bool, parser: _CLIParser) -> int:
    selected = variable if variable is not None else "BALE_BOT_TOKEN"
    try:
        token = os.environ.get(selected)
    except UnicodeError:
        token = None
        valid_lookup = False
    else:
        valid_lookup = True
    if not valid_lookup:
        parser.error("invalid environment variable name")
    configured = bool(token and token.strip())
    installed = _installed_batoon_version()
    python_version = ".".join(str(part) for part in sys.version_info[:3])
    in_venv = sys.prefix != sys.base_prefix

    if as_json:
        print(json.dumps({
            "schema_version": 1,
            "python_version": python_version,
            "batoon_version": installed,
            "virtual_environment": in_venv,
            "token_configured": configured,
            "online_validation_performed": False,
        }))
    else:
        print(f"Python: {python_version}")
        print(f"Batoon (installed metadata): {installed if installed is not None else 'unknown'}")
        print(f"Using a virtual environment: {'yes' if in_venv else 'no'}")
        label = "Selected token variable" if variable is not None else "BALE_BOT_TOKEN"
        print(f"{label}: {'present and nonblank' if configured else 'missing or blank'}")
        print("Token not validated online; no Bale request was made.")
        if configured:
            print("Next: run your bot when you are ready to connect to Bale.")
        else:
            print("Next: set the token environment variable in this terminal and run doctor again.")
    return 0 if configured else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = _CLIParser(prog="python -m batoon", description="Offline Batoon project helpers.")
    parser.add_argument("--version", action="store_true", help="show the installed Batoon version")
    commands = parser.add_subparsers(dest="command")
    init = commands.add_parser("init", help="create starter files in a fresh directory")
    init.add_argument("directory", metavar="DIRECTORY", help="new project directory; its parent must exist")
    init.add_argument("--with-test", action="store_true", help="also create an offline starter test")
    doctor = commands.add_parser("doctor", help="check local Python and token setup without connecting",
                                 allow_abbrev=False)
    doctor.redact_errors = True
    doctor.add_argument("--env", action="append", metavar="NAME", help="check one token variable by name")
    doctor.add_argument("--json", action="store_true", help="print machine-readable status only")
    arguments = list(sys.argv[1:] if argv is None else argv)
    first_command = next((argument for argument in arguments if argument in {"init", "doctor"}), None)
    parser.redact_errors = first_command == "doctor"
    args, extra = parser.parse_known_args(arguments)
    if extra:
        if args.command == "doctor":
            doctor.error("unrecognized arguments")
        parser.error("unrecognized arguments: " + " ".join(extra))

    if args.version:
        if args.command is not None:
            parser.error("--version cannot be combined with a command")
        installed = _installed_batoon_version()
        suffix = installed if installed is not None else "unknown (package metadata not installed)"
        print(f"Batoon {suffix}")
        return 0

    if args.command == "init":
        if not args.directory.strip():
            parser.error("DIRECTORY must not be blank")
        return _init_project(Path(args.directory), with_test=args.with_test)
    if args.command == "doctor":
        variables = args.env or []
        if len(variables) > 1:
            doctor.error("only one environment name is allowed")
        chosen = variables[0] if variables else None
        if chosen is not None and (not chosen or "=" in chosen or "\0" in chosen):
            doctor.error("invalid environment variable name")
        return _doctor(chosen, as_json=args.json, parser=doctor)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
