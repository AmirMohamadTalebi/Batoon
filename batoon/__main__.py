"""Offline command-line helpers for getting started with Batoon."""
import argparse
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import sys


_BOT_PY = """\
import batoon as bt


def main() -> None:
    app = bt.App.from_env()

    @app.command("start")
    async def start(message: bt.Message) -> None:
        await message.reply("سلام!")

    app.run()


if __name__ == "__main__":
    main()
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


def _init_project(directory: Path) -> int:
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

    try:
        for name, contents in (
            ("bot.py", _BOT_PY),
            (".gitignore", _GITIGNORE),
            ("README.md", _README),
        ):
            with (directory / name).open("x", encoding="utf-8", newline="\n") as file:
                file.write(contents)
    except OSError:
        print("Could not write all starter files. Inspect the new directory; no files were removed.", file=sys.stderr)
        return 1

    print("Created bot.py, .gitignore and README.md. Follow README.md to run your bot.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m batoon", description="Offline Batoon project helpers.")
    parser.add_argument("--version", action="store_true", help="show the installed Batoon version")
    commands = parser.add_subparsers(dest="command")
    init = commands.add_parser("init", help="create starter files in a fresh directory")
    init.add_argument("directory", metavar="DIRECTORY", help="new project directory; its parent must exist")
    args = parser.parse_args(argv)

    if args.version:
        if args.command is not None:
            parser.error("--version cannot be combined with a command")
        try:
            installed = version("batoon")
        except PackageNotFoundError:
            installed = "unknown (package metadata not installed)"
        print(f"Batoon {installed}")
        return 0

    if args.command == "init":
        if not args.directory.strip():
            parser.error("DIRECTORY must not be blank")
        return _init_project(Path(args.directory))
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
