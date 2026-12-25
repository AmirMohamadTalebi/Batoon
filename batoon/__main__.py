"""Offline command-line helpers for getting started with Batoon."""
import argparse
from collections.abc import Sequence
from importlib.metadata import PackageNotFoundError, version
import json
import os
from pathlib import Path
import re
import stat
import sys
from typing import NoReturn, TypedDict


_STARTER_TOKEN_VARIABLE = re.compile(r"[A-Z][A-Z0-9_]{0,53}_BOT_TOKEN")
_MINIMUM_PYTHON = (3, 11)  # Keep aligned with pyproject.toml's requires-python.
_PUBLIC_PACKAGE_VERSION = re.compile(
    r"(?:[0-9]+!)?[0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?(?:\.post[0-9]+)?(?:\.dev[0-9]+)?"
)
_LOCAL_VERSION_SUFFIX = re.compile(r"[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*")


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

۱. ترمینال را در پوشهٔ حاوی `bot.py` باز کنید. فرمان‌های زیر برای حالت معمول‌اند: پروژه را با `init` به‌عنوان زیرپوشهٔ مستقیمِ پوشه‌ای ساخته‌اید که Batoon در `.venv` آن نصب است. لازم نیست محیط مجازی را فعال کنید. برای نصب دستی، از راهنمای همان بسته استفاده کنید. [راهنمای فارسی آنلاین](https://mintra.ir/quickstart/) ممکن است پیش‌نمایش نسخه‌ای تازه‌تر باشد. برای تشخیص نسخهٔ نصب‌شده با همان پایتونی که پروژه را ایجاد کردید، `-m batoon --version` را اجرا کنید. اگر گام یا گزینه‌ای در نسخهٔ شما نیست، ابتدا راهنمای هم‌نسخه را پیدا کنید.

۲. برای **بازوی آزمایشی** توکن بگیرید و در همان ترمینال به‌عنوان `BALE_BOT_TOKEN` وارد کنید. پایتون `.env` را خودکار نمی‌خواند. توکن را فقط در درخواست ورودی فرمان وارد کنید تا در خط فرمان یا تاریخچه ثبت نشود.

**ویندوز، PowerShell**

```powershell
$secureToken = Read-Host "Bale bot token" -AsSecureString
$env:BALE_BOT_TOKEN = [System.Net.NetworkCredential]::new("", $secureToken).Password
$secureToken.Dispose()
Remove-Variable secureToken
& '..\\.venv\\Scripts\\python.exe' -E 'bot.py'
```

**لینوکس و macOS، Bash**

```bash
read -r -s -p "Bale bot token: " BALE_BOT_TOKEN
printf '\\n'
export BALE_BOT_TOKEN
'../.venv/bin/python' -E 'bot.py'
```

اگر محیط مجازی جای دیگری است یا پروژه یک زیرپوشهٔ مستقیم نیست، مسیر داخل گیومهٔ اول را با مسیر دقیق **همان پایتونی** جایگزین کنید که `-m batoon init` را با آن اجرا کردید. اگر مسیر فاصله دارد، گیومه‌ها را نگه دارید. گزینهٔ `-E` تنظیمات محیطی پایتون مثل `PYTHONPATH` و `PYTHONHOME` را نادیده می‌گیرد، نه متغیر توکن بازو.

۳. اجرای `bot.py` به بله وصل می‌شود. در گفت‌وگوی خصوصی بازوی آزمایشی، `/start` بفرستید. برای توقف، `Ctrl+C` بزنید. اگر توکن را دیگر لازم ندارید، پنجرهٔ ترمینال را ببندید.

بدون توکن و اتصال، راهنمای آزمایش آفلاینِ همان نسخه را ببینید؛ [راهنمای آنلاین](https://mintra.ir/testing/) ممکن است مربوط به پیش‌نمایش باشد.
"""


_OFFLINE_TEST_GUIDE = """\
- `test_bot.py`: بدون توکن یا اتصال، با یک درخواست ساختگی بررسی می‌کند که `/start` پاسخ درست می‌دهد و متن ناشناخته پاسخی نمی‌گیرد.

## ابتدا آزمایش آفلاین

ترمینال را در همین پوشه باز کنید. اگر پروژه زیرپوشهٔ مستقیمِ پوشهٔ دارای `.venv` است، بدون فعال‌کردن محیط مجازی یکی از این فرمان‌ها را اجرا کنید. گزینهٔ `-E` تنظیمات محیطی پایتون، مثل `PYTHONPATH`، را نادیده می‌گیرد و همچنان اجازه می‌دهد آزمون از فایل‌های همین پوشه استفاده کند:

**ویندوز، PowerShell**

```powershell
& '..\\.venv\\Scripts\\python.exe' -E -m unittest -v test_bot
```

**لینوکس و macOS، Bash**

```bash
'../.venv/bin/python' -E -m unittest -v test_bot
```

اگر محیط مجازی جای دیگری است، مسیر داخل گیومهٔ اول را با مسیر دقیق **همان پایتونی** جایگزین کنید که `-m batoon init` را با آن اجرا کردید. برای این آزمایش توکن وارد نکنید. دیدن `OK` یعنی آزمون گذشت. اگر متن پاسخ `/start` را در `bot.py` عوض کردید، مقدار موردانتظار را هم در `test_bot.py` به‌روز کنید.

"""


_PROJECT_CHECK_GUIDE = """\
## بررسی پوشهٔ پروژه بدون توکن

اگر پروژه را جابه‌جا کرده‌اید یا یکی از فایل‌ها را پیدا نمی‌کنید، این بررسی را از پوشهٔ پروژه انجام دهید؛ کد بازو اجرا نمی‌شود و محتویات فایل‌ها خوانده نمی‌شود. گزینهٔ `-I` کمک می‌کند پایتون Batoon نصب‌شده در محیط مجازی را به‌جای فایل هم‌نامِ داخل پروژه اجرا کند.

- ویندوز، PowerShell: `& '..\\.venv\\Scripts\\python.exe' -I -m batoon project-check{options}`
- لینوکس و macOS، Bash: `'../.venv/bin/python' -I -m batoon project-check{options}`

اگر محیط مجازی جای دیگری است، مسیر پایتون را مثل فرمان‌های بالا اصلاح کنید. نتیجهٔ سالم فقط چیدمان فایل‌ها را تأیید می‌کند، نه صحت کد یا توکن.
"""

_SQLITE_GUIDE = """\
- حالت SQLite: فایل `bot.sqlite3` کنار `bot.py`، هنگام استفاده از ذخیره‌سازی در اجرای واقعی ساخته می‌شود؛ `init` و آزمون نمونه آن را نمی‌سازند. موقعیت دریافت پیام‌ها در آن می‌ماند. وقتی از `app.state` استفاده کنید، وضعیت گفت‌وگو هم می‌ماند. فایل را به Git اضافه نکنید و برای هر بازو پوشه و پایگاه جدا نگه دارید.
"""


_WEBHOOK_EXAMPLE_PY = '''\
import batoon as bt


async def handle_authenticated_body(
    app: bt.App, *, body: bytes, receipts: bt.SQLiteWebhookReceiptStore,
    username: str | None = None,
) -> bt.WebhookDispatchOutcome:
    """Handle bytes only after the caller authenticates and bounds the HTTP request."""
    payload = bt.parse_webhook_body(body)
    if username is None:
        return await app.dispatch_with_receipt(payload, receipts=receipts)
    return await app.dispatch_with_receipt(payload, receipts=receipts, username=username)
'''


_WEBHOOK_TEST_PY = """\
from pathlib import Path
import tempfile
import unittest

import httpx
import batoon as bt
from webhook_example import handle_authenticated_body


class WebhookExampleTests(unittest.IsolatedAsyncioTestCase):
    async def test_authenticated_adapter_dispatches_once_locally(self):
        def unexpected(request):
            self.fail("No network request expected")

        with tempfile.TemporaryDirectory() as directory:
            receipts = bt.SQLiteWebhookReceiptStore(Path(directory) / "receipts.sqlite3", project_key="example")
            async with httpx.AsyncClient(transport=httpx.MockTransport(unexpected), trust_env=False) as http:
                app = bt.App(bt.Bot("synthetic-webhook-test", http_client=http))
                seen = []

                @app.on_message
                async def receive(message):
                    seen.append(message.text)

                body = b'{"update_id":1,"message":{"message_id":2,"chat":{"id":3},"text":"hello"}}'
                self.assertEqual(await handle_authenticated_body(app, body=body, receipts=receipts), "dispatched")
                self.assertEqual(await handle_authenticated_body(app, body=body, receipts=receipts), "completed")
                self.assertEqual(seen, ["hello"])
                with self.assertRaises(ValueError):
                    await handle_authenticated_body(app, body=b'{"update_id":2,"message":{}}', receipts=receipts)
                self.assertIsNone(await receipts.status(2))
                commands = []

                @app.command("help")
                async def help_command(message):
                    commands.append(message.text)

                addressed = b'{"update_id":3,"message":{"message_id":3,"chat":{"id":3},"text":"/help@MyBot"}}'
                other = b'{"update_id":4,"message":{"message_id":4,"chat":{"id":3},"text":"/help@OtherBot"}}'
                unknown = b'{"update_id":5,"message":{"message_id":5,"chat":{"id":3},"text":"/help@MyBot"}}'
                self.assertEqual(await handle_authenticated_body(app, body=addressed, receipts=receipts, username="mybot"), "dispatched")
                self.assertEqual(await handle_authenticated_body(app, body=addressed, receipts=receipts, username="mybot"), "completed")
                self.assertEqual(await handle_authenticated_body(app, body=other, receipts=receipts, username="mybot"), "dispatched")
                self.assertEqual(await handle_authenticated_body(app, body=unknown, receipts=receipts), "dispatched")
                self.assertEqual(commands, ["/help@MyBot"])
                self.assertEqual(seen, ["hello", "/help@OtherBot", "/help@MyBot"])
"""


_WEBHOOK_GUIDE = """\
## نمونهٔ اتصال وب‌هوک (بدون سرور)

`webhook_example.py` فقط تابع نمونه برای میزبان HTTP دلخواه است؛ import یا اجرای فایل هیچ سرور، اتصال یا بازویی راه نمی‌اندازد. میزبان باید احراز اصالت درخواست طبق سیاست خودش را انجام دهد و خواندن بدنه را به حداکثر ۱ میبی‌بایت محدود کند. تابع `handle_authenticated_body` احراز اصالت را انجام نمی‌دهد. پس از این مرحله، App با هندلرهای ثبت‌شده و SQLiteWebhookReceiptStore اختصاصی همان بازو/پروژه را صریحاً بدهید. نمونه پاسخ HTTP/ACK نمی‌فرستد، وب‌هوک را تنظیم یا پاک نمی‌کند و عملیات نامطمئن را خودکار تکرار نمی‌کند. dispatched فقط پایان اجرای محلی و ثبت رسید است؛ تضمین تحویل یا اجرای دقیقاً یک‌بار نیست. bot.py همچنان polling است؛ همزمان هر دو شیوه را برای یک بازو استفاده نکنید. برای فرمان خطاب‌دار مانند /help@MyBot، نام کاربری شناخته‌شدهٔ بازو را بدون @ به username بدهید. این نام از ورودی استنباط نمی‌شود، احراز اصالت نیست و نمونه برای دریافت نام هیچ درخواست getMe نمی‌فرستد.
"""


_WEBHOOK_TEST_GUIDE = """\
- `test_webhook_example.py`: آزمایش محلی ساختگی برای نمونهٔ وب‌هوک، بدون توکن و اینترنت. از پوشهٔ پروژه با همان Python محیط مجازی و گزینهٔ `-E -m unittest -v test_webhook_example` اجرا کنید. نتیجه فقط رفتار محلی نمونه است، نه احراز HTTP یا تحویل واقعی.
"""


def _init_project(
    directory: Path, *, with_test: bool = False, variable: str | None = None, with_sqlite: bool = False,
    with_webhook_example: bool = False, platform: str = "bale",
) -> int:
    if platform not in ("bale", "telegram") or (
        variable == ("BALE_BOT_TOKEN" if platform == "telegram" else "TELEGRAM_BOT_TOKEN")
    ):
        print("Invalid starter platform or token variable.", file=sys.stderr)
        return 2
    try:
        directory.mkdir()
    except FileExistsError:
        print("The destination already exists; choose a new directory. No files were changed.", file=sys.stderr)
        return 1
    except (FileNotFoundError, NotADirectoryError):
        print("The parent must be an existing directory. No files were created.", file=sys.stderr)
        return 1
    except (OSError, UnicodeError):
        print("Could not create the project directory. Check the path and permissions.", file=sys.stderr)
        return 1

    readme = _README
    starter = _BOT_WITH_TEST_PY if with_test else _BOT_PY
    telegram = platform == "telegram"
    # The CLI validated the variable for Bash/PowerShell and Python source.
    arguments = [repr(variable)] if variable is not None else []
    if telegram:
        arguments.append('platform="telegram"')
    if variable is not None or telegram:
        readme = readme.replace("BALE_BOT_TOKEN", variable or "TELEGRAM_BOT_TOKEN")
    env_call = f"bt.App.from_env({', '.join(arguments)})"
    if with_sqlite:
        starter = "from pathlib import Path\n\n" + starter
        env_call = f"bt.App.from_env({', '.join([*arguments, 'state_store=stores.state'])})"
        starter = starter.replace(
            "    app = bt.App.from_env()",
            '    stores = bt.ProjectStores.sqlite(Path(__file__).with_name("bot.sqlite3"), project_key="starter")\n'
            f"    app = {env_call}",
            1,
        )
        starter = starter.replace("app.run()", "app.run(offset_store=stores.offsets)", 1)
        live_heading = "## اجرای آزمایشی"
        readme = readme.replace("\n" + live_heading, _SQLITE_GUIDE + "\n" + live_heading, 1)
    elif variable is not None or telegram:
        starter = starter.replace("bt.App.from_env()", env_call, 1)
    if with_test:
        live_heading = "## اجرای آزمایشی"
        readme = readme.replace("\n" + live_heading, _OFFLINE_TEST_GUIDE + live_heading, 1)
    if with_webhook_example:
        readme += "\n" + _WEBHOOK_GUIDE
        if with_test:
            readme += "\n" + _WEBHOOK_TEST_GUIDE
    check_options = (" --with-test" if with_test else "") + (" --with-webhook-example" if with_webhook_example else "")
    readme += "\n" + _PROJECT_CHECK_GUIDE.format(options=check_options)
    bot_test, webhook_test = _TEST_BOT_PY, _WEBHOOK_TEST_PY
    if telegram:
        readme = (readme.replace("اولین بازو با Batoon", "اولین ربات تلگرام با Batoon")
                  .replace("بازو", "ربات").replace("Bale bot token", "Telegram bot token")
                  .replace("به بله وصل می‌شود", "به تلگرام وصل می‌شود")
                  .replace("https://mintra.ir/quickstart/", "https://mintra.ir/telegram/"))
        readme = readme.replace(
            "## چه فایل‌هایی داریم؟",
            "پشتیبانی تلگرام آزمایشی و محدود به قابلیت‌های مستندشده است. فقط توکن ربات تلگرام را وارد کنید؛ "
            "از توکن بله استفاده نکنید. Batoon وب‌هوک یا ربات تلگرام را خودکار ایجاد نمی‌کند.\n\n## چه فایل‌هایی داریم؟",
            1,
        )
        bot_test = bot_test.replace(
            'bt.Bot("synthetic-starter-test-token", http_client=http)',
            'bt.Bot("synthetic-starter-test-token", http_client=http, platform="telegram")',
        ).replace(
            '"reply_to_message_id": 11', '"reply_parameters": {"message_id": 11}',
        ).replace(
            '"message_id": 11, "chat"', '"message_id": 11, "date": 123, "from": {"id": 42, "first_name": "Fixture", "is_bot": False}, "chat"',
        ).replace(
            '"message_id": 22, "chat"', '"message_id": 22, "date": 123, "from": {"id": 43, "first_name": "Fixture", "is_bot": False}, "chat"',
        ).replace(
            'self.assertEqual(method, "sendMessage")',
            'self.assertEqual(request.url.host, "api.telegram.org")\n            self.assertEqual(method, "sendMessage")',
        )
        webhook_test = webhook_test.replace(
            'bt.Bot("synthetic-webhook-test", http_client=http)',
            'bt.Bot("synthetic-webhook-test", http_client=http, platform="telegram")',
        ).replace('"chat":{"id":3}', '"date":123,"from":{"id":3,"first_name":"Fixture","is_bot":false},"chat":{"id":3,"type":"private"}')
        if with_webhook_example:
            readme += ("\nبرای نمونهٔ وب‌هوک تلگرام App را صریحاً با "
                       f"`bt.App.from_env({', '.join(arguments)})` و هندلرهای ثبت‌شدهٔ خود بسازید. "
                       "میزبان باید پیش از فراخوانی تابع دقیقاً یک مقدار هدر `X-Telegram-Bot-Api-Secret-Token` را "
                       "دریافت کند (هدر غایب یا تکراری را رد کند) و با "
                       "`bt.verify_telegram_webhook_secret(expected, supplied)` آن را با راز تنظیم‌شدهٔ خودش بررسی کند؛ "
                       "فقط در صورت موفقیت، بدنه را بخواند و تابع را فراخوانی کند. نمونه هیچ راز، سرور یا وب‌هوکی را ایجاد نمی‌کند.\n")
    files: tuple[tuple[str, str], ...] = (
        ("bot.py", starter),
        (".gitignore", _GITIGNORE),
        ("README.md", readme),
    )
    if with_test:
        files += (("test_bot.py", bot_test),)
    if with_webhook_example:
        files += (("webhook_example.py", _WEBHOOK_EXAMPLE_PY),)
        if with_test:
            files += (("test_webhook_example.py", webhook_test),)

    try:
        for name, contents in files:
            with (directory / name).open("x", encoding="utf-8", newline="\n") as file:
                file.write(contents)
    except (OSError, UnicodeError):
        print("Could not write all starter files. Inspect the new directory; no files were removed.", file=sys.stderr)
        return 1

    if with_test:
        print("Created bot.py, .gitignore, README.md and test_bot.py. Follow README.md to test your bot offline.")
    else:
        print("Created bot.py, .gitignore and README.md. Follow README.md to run your bot.")
    if with_webhook_example:
        print("Created webhook_example.py (and test_webhook_example.py when requested). See README.md.")
    return 0


def _layout_status(path: Path, *, directory: bool = False) -> str:
    try:
        entry = path.lstat()
    except FileNotFoundError:
        return "missing"
    except (OSError, ValueError):
        return "unavailable"
    # Refuse symlinks, and Windows junctions/reparse points without resolving them.
    attributes = getattr(entry, "st_file_attributes", 0)
    if stat.S_ISLNK(entry.st_mode) or attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return "not_regular"
    if directory:
        return "present" if stat.S_ISDIR(entry.st_mode) else "not_regular"
    if not stat.S_ISREG(entry.st_mode):
        return "not_regular"
    return "present" if entry.st_size else "empty"


class _ShadowReport(TypedDict):
    ok: bool
    package_directory: str
    candidates: dict[str, str]


def _shadow_candidate(path: Path) -> str:
    status = _layout_status(path)
    # Even an empty Python module can shadow the installed package.
    return "potential" if status in {"present", "empty"} else status


def _import_shadowing(path: Path, directory: str) -> _ShadowReport:
    package_directory = "not_checked"
    module = package = "not_checked"
    if directory == "present":
        module = _shadow_candidate(path / "batoon.py")
        package_directory = _layout_status(path / "batoon", directory=True)
        if package_directory == "present":
            # Never inspect the child through an observed symlink, junction,
            # unknown or non-directory parent.
            package = _shadow_candidate(path / "batoon" / "__init__.py")
        elif package_directory == "missing":
            package = "missing"
    return {
        "ok": module == package == "missing",
        "package_directory": package_directory,
        "candidates": {"batoon.py": module, "batoon/__init__.py": package},
    }


def _project_check(
    path: Path, *, require_test: bool, as_json: bool, check_import_shadowing: bool = False,
    require_webhook_example: bool = False,
) -> int:
    directory = _layout_status(path, directory=True)
    names: tuple[str, ...] = ("bot.py", "README.md", ".gitignore", "test_bot.py")
    required: tuple[str, ...] = names if require_test else names[:-1]
    if require_webhook_example:
        names += ("webhook_example.py", "test_webhook_example.py")
        required += ("webhook_example.py",)
        if require_test:
            required += ("test_webhook_example.py",)
    files = {
        name: _layout_status(path / name) if directory == "present" else "not_checked"
        for name in names
    }
    # Missing optional tests are normal, but a broken test file is still actionable.
    layout_ok = (directory == "present" and all(files[name] == "present" for name in required)
                 and files["test_bot.py"] in {"present", "missing"})
    if require_webhook_example:
        layout_ok = layout_ok and files["test_webhook_example.py"] in {"present", "missing"}
    shadow = _import_shadowing(path, directory) if check_import_shadowing else None
    if as_json:
        report: dict[str, object] = {
            "schema_version": 1,
            "directory": directory,
            "files": files,
            "layout_ok": layout_ok,
            "project_code_executed": False,
        }
        if shadow is not None:
            report["import_shadowing"] = shadow
        print(json.dumps(report))
    else:
        print("Starter layout: " + ("ok" if layout_ok else "needs attention"))
        print(f"Project directory: {directory}")
        for name, status in files.items():
            label = " (optional)" if name not in required else ""
            print(f"{name}{label}: {status}")
        print("File layout only. No file contents or credentials were read; no project code was executed.")
        if shadow is not None:
            print("Import shadowing: " + ("no checked candidate found" if shadow["ok"] else "needs attention"))
            print(f"batoon directory: {shadow['package_directory']}")
            for name, status in shadow["candidates"].items():
                print(f"{name}: {status}")
            print("Only these two root-relative candidates were checked; Python import resolution was not tested.")
            print("Use isolated Python (-I) to run this check without relying on local imports.")
            if not shadow["ok"]:
                print("Inspect potential or uncertain Batoon-named entries before running the bot.")
        if directory != "present":
            print("Next: open or select the actual starter directory and check its path and permissions.")
        elif not layout_ok:
            print("Next: restore missing, empty or unavailable files from your backup; check file types and permissions.")
            print("If you need a new starter, use init with a new directory rather than replacing your existing project.")
        elif shadow is not None and not shadow["ok"]:
            print("Next: resolve the possible local import collision or check unavailable entry types and permissions.")
        else:
            print("Next: follow README.md for offline testing or setup. Layout status does not validate bot code.")
    return 0 if layout_ok and (shadow is None or shadow["ok"]) else 1


class _CLIParser(argparse.ArgumentParser):
    redact_command: str | None = None

    def error(self, message: str) -> NoReturn:
        if self.redact_command is not None:
            name = self.redact_command
            message = f"Invalid {name} arguments. Use 'python -m batoon {name} --help'."
        else:
            message = "Invalid arguments. Use 'python -m batoon --help'."
        super().error(message)


def _package_metadata_status(package: str) -> dict[str, str | None]:
    try:
        value = version(package)
    except PackageNotFoundError:
        return {"status": "missing", "version": None}
    except (OSError, ValueError, TypeError, KeyError):
        return {"status": "unreadable", "version": None}
    if not isinstance(value, str) or len(value) > 128:
        return {"status": "invalid", "version": None}
    public, plus, local = value.partition("+")
    if not _PUBLIC_PACKAGE_VERSION.fullmatch(public) or (plus and not _LOCAL_VERSION_SUFFIX.fullmatch(local)):
        return {"status": "invalid", "version": None}
    # Local build identifiers can contain private branch/customer names.
    return {"status": "present", "version": public}


def _environment_doctor(*, as_json: bool) -> int:
    python_version = ".".join(str(part) for part in sys.version_info[:3])
    minimum = ".".join(str(part) for part in _MINIMUM_PYTHON)
    python_meets_minimum = sys.version_info[:2] >= _MINIMUM_PYTHON
    in_venv = sys.prefix != sys.base_prefix
    packages = {name: _package_metadata_status(name) for name in ("batoon", "httpx")}
    metadata_ok = all(info["status"] == "present" for info in packages.values())
    if as_json:
        print(json.dumps({
            "schema_version": 1,
            "mode": "environment_only",
            "python_version": python_version,
            "python_minimum": minimum,
            "python_meets_minimum": python_meets_minimum,
            "virtual_environment": in_venv,
            "packages": packages,
            "metadata_ok": metadata_ok,
            "token_checked": False,
            "online_validation_performed": False,
        }))
    else:
        print(f"Python: {python_version} (minimum {minimum}: {'met' if python_meets_minimum else 'not met'})")
        print(f"Using a virtual environment: {'yes' if in_venv else 'no'}")
        for name, info in packages.items():
            details = info["version"] if info["status"] == "present" else str(info["status"])
            print(f"{name} (installed metadata): {details}")
        print("Metadata only. No token lookup, project code execution, or network access.")
        if not python_meets_minimum:
            print(f"Next: use Python {minimum} or newer in the environment where Batoon is installed.")
        elif not metadata_ok:
            print("Next: use the same Python environment where Batoon and its dependencies were installed.")
    return 0 if python_meets_minimum and metadata_ok else 1


def _doctor(variable: str | None, *, as_json: bool, parser: _CLIParser, check_token_format: bool = False) -> int:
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
    format_status: str | None = None
    if check_token_format:
        if token is None or not configured:
            format_status = "missing_or_blank"
        else:
            from .client import _validated_bot_token
            try:
                _validated_bot_token(token)
            except (TypeError, ValueError):
                format_status = "malformed"
            else:
                format_status = "locally_valid"
    installed = _package_metadata_status("batoon")["version"]
    python_version = ".".join(str(part) for part in sys.version_info[:3])
    in_venv = sys.prefix != sys.base_prefix

    if as_json:
        report: dict[str, object] = {
            "schema_version": 1,
            "python_version": python_version,
            "batoon_version": installed,
            "virtual_environment": in_venv,
            "token_configured": configured,
            "online_validation_performed": False,
        }
        if format_status is not None:
            report["token_format_status"] = format_status
        print(json.dumps(report))
    else:
        print(f"Python: {python_version}")
        print(f"Batoon (installed metadata): {installed if installed is not None else 'unknown'}")
        print(f"Using a virtual environment: {'yes' if in_venv else 'no'}")
        label = "Selected token variable" if variable is not None else "BALE_BOT_TOKEN"
        print(f"{label}: {'present and nonblank' if configured else 'missing or blank'}")
        if format_status is not None:
            print(f"Local token format: {format_status}")
        print("Token not validated online; no Bale request was made.")
        if format_status == "malformed":
            print("Next: set the raw bot token, not a URL or text with control characters, and run doctor again.")
        elif configured:
            print("Next: run your bot when you are ready to connect to Bale.")
        else:
            print("Next: set the token environment variable in this terminal and run doctor again.")
    return 0 if configured and format_status != "malformed" else 1


def _inspect_update() -> int:
    from .update_payload import inspect_update_payload
    from .webhook_body import _DEFAULT_MAX_BYTES, parse_webhook_body

    status = "invalid"
    kind: str | None = None
    try:
        stream = getattr(sys.stdin, "buffer", None)
        if stream is None:
            raise ValueError
        body = bytearray()
        limit = _DEFAULT_MAX_BYTES + 1
        while len(body) < limit:
            remaining = limit - len(body)
            chunk = stream.read(remaining)
            if type(chunk) is not bytes or len(chunk) > remaining:
                raise ValueError
            if not chunk:
                break
            body.extend(chunk)
        info = inspect_update_payload(parse_webhook_body(bytes(body)))
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    else:
        status, kind = "valid", info.kind
    print(json.dumps({"status": status, "kind": kind}))
    return 0 if status == "valid" else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = _CLIParser(prog="python -m batoon", description="Offline Batoon project helpers.")
    parser.add_argument("--version", action="store_true", help="show the installed Batoon version")
    commands = parser.add_subparsers(dest="command")
    init = commands.add_parser("init", help="create starter files in a fresh directory", allow_abbrev=False)
    init.redact_command = "init"
    init.add_argument("directory", metavar="DIRECTORY", help="new project directory; its parent must exist")
    init.add_argument("--with-test", action="store_true", help="also create an offline starter test")
    init.add_argument("--with-sqlite", action="store_true", help="configure persistent SQLite stores")
    init.add_argument("--with-webhook-example", action="store_true", help="also create a local webhook adapter example")
    init.add_argument("--platform", action="append", metavar="PLATFORM",
                      help="bale (default) or telegram (experimental)")
    init.add_argument("--env", action="append", metavar="NAME",
                      help="token variable name only, not a token; uppercase ASCII ending in _BOT_TOKEN")
    doctor = commands.add_parser("doctor", help="check local Python and token setup without connecting",
                                 allow_abbrev=False)
    doctor.redact_command = "doctor"
    doctor_scope = doctor.add_mutually_exclusive_group()
    doctor_scope.add_argument("--env", action="append", metavar="NAME", help="check one token variable by name")
    doctor_scope.add_argument("--environment-only", action="store_true",
                              help="check Python and package metadata without reading token configuration")
    doctor.add_argument("--json", action="store_true", help="print machine-readable status only")
    doctor.add_argument("--check-token-format", action="store_true",
                        help="check local token format without authenticating or connecting")
    project_check = commands.add_parser("project-check", allow_abbrev=False,
                                        help="inspect a starter's file layout without reading or running code")
    project_check.redact_command = "project-check"
    project_check.add_argument("directory", nargs="?", default=".", metavar="DIRECTORY",
                               help="starter project directory (default: current directory)")
    project_check.add_argument("--with-test", action="store_true", help="require a starter test file")
    project_check.add_argument("--with-webhook-example", action="store_true", help="require the opt-in webhook example layout")
    project_check.add_argument("--check-import-shadowing", action="store_true",
                               help="inspect two known Batoon-named entries without importing them")
    project_check.add_argument("--json", action="store_true", help="print machine-readable layout status only")
    inspect_update = commands.add_parser("inspect-update", allow_abbrev=False,
                                         help="inspect one UTF-8 JSON update from binary stdin without dispatch")
    inspect_update.redact_command = "inspect-update"
    arguments = list(sys.argv[1:] if argv is None else argv)
    first_command = next((argument for argument in arguments if argument in {"init", "doctor", "project-check", "inspect-update"}), None)
    parser.redact_command = first_command
    args, extra = parser.parse_known_args(arguments)
    if extra:
        if args.command == "doctor":
            doctor.error("unrecognized arguments")
        if args.command == "inspect-update":
            inspect_update.error("unrecognized arguments")
        parser.error("unrecognized arguments")

    if args.version:
        if args.command is not None:
            parser.error("--version cannot be combined with a command")
        info = _package_metadata_status("batoon")
        installed = info["version"]
        if installed is not None:
            suffix = installed
        elif info["status"] == "missing":
            suffix = "unknown (package metadata not installed)"
        else:
            suffix = "unknown (package metadata unavailable or invalid)"
        print(f"Batoon {suffix}")
        return 0

    if args.command == "init":
        if not args.directory.strip() or "\0" in args.directory:
            init.error("supply a valid project directory")
        variables = args.env or []
        if len(variables) > 1 or (variables and not _STARTER_TOKEN_VARIABLE.fullmatch(variables[0])):
            init.error("supply one valid environment variable name")
        platforms = args.platform or []
        if len(platforms) > 1 or (platforms and platforms[0] not in ("bale", "telegram")):
            init.error("supply one supported starter platform")
        platform = platforms[0] if platforms else "bale"
        if variables and variables[0] == ("BALE_BOT_TOKEN" if platform == "telegram" else "TELEGRAM_BOT_TOKEN"):
            init.error("the token variable belongs to the other platform")
        if platform == "telegram":
            return _init_project(Path(args.directory), with_test=args.with_test,
                                 variable=variables[0] if variables else None, with_sqlite=args.with_sqlite,
                                 with_webhook_example=args.with_webhook_example, platform=platform)
        if args.with_webhook_example:
            return _init_project(Path(args.directory), with_test=args.with_test,
                                 variable=variables[0] if variables else None, with_sqlite=args.with_sqlite,
                                 with_webhook_example=True)
        return _init_project(Path(args.directory), with_test=args.with_test,
                             variable=variables[0] if variables else None, with_sqlite=args.with_sqlite)
    if args.command == "doctor":
        if args.environment_only:
            if args.check_token_format:
                doctor.error("token format checking requires token lookup")
            return _environment_doctor(as_json=args.json)
        variables = args.env or []
        if len(variables) > 1:
            doctor.error("only one environment name is allowed")
        chosen = variables[0] if variables else None
        if chosen is not None and (not chosen.strip() or "=" in chosen or "\0" in chosen):
            doctor.error("invalid environment variable name")
        if args.check_token_format:
            return _doctor(chosen, as_json=args.json, parser=doctor, check_token_format=True)
        return _doctor(chosen, as_json=args.json, parser=doctor)
    if args.command == "project-check":
        if not args.directory.strip() or "\0" in args.directory:
            project_check.error("supply a valid project directory")
        if args.with_webhook_example:
            return _project_check(Path(args.directory), require_test=args.with_test, as_json=args.json,
                                  check_import_shadowing=args.check_import_shadowing, require_webhook_example=True)
        return _project_check(Path(args.directory), require_test=args.with_test, as_json=args.json,
                              check_import_shadowing=args.check_import_shadowing)
    if args.command == "inspect-update":
        return _inspect_update()
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
