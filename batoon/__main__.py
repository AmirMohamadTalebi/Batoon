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
import warnings
from typing import Literal, NoReturn, TypedDict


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

def _starter_test_py(platform: Literal["bale", "telegram"]) -> str:
    """Generate one readable scenario with the selected provider's exact reply shape."""
    reply = '"reply_parameters": {"message_id": 11}' if platform == "telegram" else '"reply_to_message_id": 11'
    return f"""\
import unittest

import batoon as bt
from bot import register_handlers


class StarterTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_replies_but_unknown_text_does_not(self):
        scenario = bt.OfflineBotScenario(platform={platform!r})
        scenario.expect("sendMessage", {{
            "chat_id": 42, "text": "سلام!", {reply},
        }}, result={{
            "message_id": 12, "date": 123, "chat": {{"id": 42, "type": "private"}},
            "text": "سلام!",
        }})

        async with scenario.bot() as bot:
            app = bt.App(bot)
            register_handlers(app)
            # The first event must send the expected reply; the second must not send another.
            events = ((11, 42, "/start"), (22, 43, "ناشناخته"))
            for update_id, (message_id, chat_id, text) in enumerate(events, 1):
                await app.dispatch({{"update_id": update_id, "message": {{
                    "message_id": message_id, "date": 123,
                    "chat": {{"id": chat_id, "type": "private"}}, "text": text,
                    "from": {{"id": chat_id, "first_name": "Fixture", "is_bot": False}},
                }}}})
                self.assertEqual(scenario.matched_count, 1)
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

۱. ترمینال را در پوشهٔ حاوی `bot.py` باز کنید. فرمان‌های زیر برای حالت معمول‌اند: پروژه را با `init` به‌عنوان زیرپوشهٔ مستقیمِ پوشه‌ای ساخته‌اید که Batoon در `.venv` آن نصب است. لازم نیست محیط مجازی را فعال کنید. برای نصب دستی، از راهنمای همان بسته استفاده کنید. [راهنمای فارسی آنلاین](https://docs.mintra.ir/quickstart/) ممکن است پیش‌نمایش نسخه‌ای تازه‌تر باشد. برای تشخیص نسخهٔ نصب‌شده با همان پایتونی که پروژه را ایجاد کردید، `-m batoon --version` را اجرا کنید. اگر گام یا گزینه‌ای در نسخهٔ شما نیست، ابتدا راهنمای هم‌نسخه را پیدا کنید.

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

بدون توکن و اتصال، راهنمای آزمایش آفلاینِ همان نسخه را ببینید؛ [راهنمای آنلاین](https://docs.mintra.ir/testing/) ممکن است مربوط به پیش‌نمایش باشد.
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

اگر محیط مجازی جای دیگری است، مسیر داخل گیومهٔ اول را با مسیر دقیق **همان پایتونی** جایگزین کنید که `-m batoon init` را با آن اجرا کردید. برای این آزمایش توکن وارد نکنید. دیدن `OK` یعنی آزمون گذشت. اگر متن پاسخ `/start` را در `bot.py` عوض کردید، انتظار `scenario.expect` را هم در `test_bot.py` به‌روز کنید. سناریو هر درخواست موردانتظار را یک‌بار می‌سنجد؛ برای رفع ناهماهنگی، مقدار موردانتظار و هندلر محلی را بررسی کنید.

"""


_PROJECT_CHECK_GUIDE = """\
## بررسی پوشهٔ پروژه بدون توکن

اگر پروژه را جابه‌جا کرده‌اید یا یکی از فایل‌ها را پیدا نمی‌کنید، این بررسی را از پوشهٔ پروژه انجام دهید؛ کد بازو اجرا نمی‌شود و محتویات فایل‌ها خوانده نمی‌شود. گزینهٔ `-I` کمک می‌کند پایتون Batoon نصب‌شده در محیط مجازی را به‌جای فایل هم‌نامِ داخل پروژه اجرا کند.

- ویندوز، PowerShell: `& '..\\.venv\\Scripts\\python.exe' -I -m batoon project-check{options}`
- لینوکس و macOS، Bash: `'../.venv/bin/python' -I -m batoon project-check{options}`

اگر محیط مجازی جای دیگری است، مسیر پایتون را مثل فرمان‌های بالا اصلاح کنید. نتیجهٔ سالم فقط چیدمان فایل‌ها را تأیید می‌کند، نه صحت کد یا توکن.
اگر هنگام import خطا می‌گیرید، به همان فرمان‌های بالا گزینه‌های `--check-import-shadowing --check-httpx-shadowing` را اضافه کنید. فقط نام‌های ثابت `batoon.py`، `batoon/__init__.py`، `httpx.py` و `httpx/__init__.py` در پوشهٔ پروژه از نظر احتمال تداخل یا وضعیت نامطمئن بررسی می‌شوند؛ هیچ ماژول محلی import نمی‌شود و نتیجهٔ سالم، مسیر واقعی import را تضمین نمی‌کند.
برای بررسی شش نام رایج کتابخانهٔ استاندارد پایتون نیز `--check-stdlib-shadowing` را اضافه کنید: asyncio، json، typing، logging، unittest و pathlib. فقط فایل .py و پوشهٔ دارای __init__.py با همین نام‌های ثابت در ریشهٔ پروژه بررسی می‌شوند؛ رفتار بزرگی/کوچکی حروف به فایل‌سیستم بستگی دارد. این بررسی فقط احتمال تداخل را نشان می‌دهد، نه مسیر واقعی import.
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


def _webhook_uncertain_test_py(platform: Literal["bale", "telegram"]) -> str:
    """Append a no-I/O, persisted uncertain-receipt example to the opt-in test."""
    return f"""
    async def test_uncertain_receipt_is_not_replayed_after_reopen(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "receipts.sqlite3"
            receipts = bt.SQLiteWebhookReceiptStore(path, project_key="example")
            scenario = bt.OfflineBotScenario(platform={platform!r})
            async with scenario.bot() as bot:
                app = bt.App(bot)
                attempts = []

                @app.command("broken")
                async def broken(message):
                    attempts.append(message.message_id)
                    raise RuntimeError("Synthetic handler failure")

                body = (
                    b'{{"update_id":6,"message":{{"message_id":6,"date":123,'
                    b'"chat":{{"id":3,"type":"private"}},'
                    b'"from":{{"id":3,"first_name":"Fixture","is_bot":false}},'
                    b'"text":"/broken"}}}}'
                )
                with self.assertRaisesRegex(RuntimeError, "Synthetic handler failure"):
                    await handle_authenticated_body(app, body=body, receipts=receipts)
                self.assertEqual(await receipts.status(6), "uncertain")
                self.assertEqual(attempts, [6])

                # Reopen the same local receipt database and build a new App.
                reopened = bt.SQLiteWebhookReceiptStore(path, project_key="example")
                restarted = bt.App(bot)

                @restarted.command("broken")
                async def would_replay(message):
                    attempts.append(message.message_id)

                self.assertEqual(await reopened.status(6), "uncertain")
                self.assertEqual(await handle_authenticated_body(
                    restarted, body=body, receipts=reopened), "uncertain")
                self.assertEqual(attempts, [6])
                self.assertEqual(await reopened.status(6), "uncertain")
            self.assertEqual(scenario.matched_count, 0)
"""


_WEBHOOK_GUIDE = """\
## نمونهٔ اتصال وب‌هوک (بدون سرور)

`webhook_example.py` فقط تابع نمونه برای میزبان HTTP دلخواه است؛ import یا اجرای فایل هیچ سرور، اتصال یا بازویی راه نمی‌اندازد. میزبان باید احراز اصالت درخواست طبق سیاست خودش را انجام دهد و خواندن بدنه را به حداکثر ۱ میبی‌بایت محدود کند. تابع `handle_authenticated_body` احراز اصالت را انجام نمی‌دهد. پس از این مرحله، App با هندلرهای ثبت‌شده و SQLiteWebhookReceiptStore اختصاصی همان بازو/پروژه را صریحاً بدهید. نمونه پاسخ HTTP/ACK نمی‌فرستد، وب‌هوک را تنظیم یا پاک نمی‌کند و عملیات نامطمئن را خودکار تکرار نمی‌کند. dispatched فقط پایان اجرای محلی و ثبت رسید است؛ تضمین تحویل یا اجرای دقیقاً یک‌بار نیست. bot.py همچنان polling است؛ همزمان هر دو شیوه را برای یک بازو استفاده نکنید. برای فرمان خطاب‌دار مانند /help@MyBot، نام کاربری شناخته‌شدهٔ بازو را بدون @ به username بدهید. این نام از ورودی استنباط نمی‌شود، احراز اصالت نیست و نمونه برای دریافت نام هیچ درخواست getMe نمی‌فرستد.
"""


_WEBHOOK_TEST_GUIDE = """\
- `test_webhook_example.py`: آزمایش محلی ساختگی برای نمونهٔ وب‌هوک، بدون توکن و اینترنت. از پوشهٔ پروژه با همان Python محیط مجازی و گزینهٔ `-E -m unittest -v test_webhook_example` اجرا کنید. نتیجه فقط رفتار محلی نمونه است، نه احراز HTTP یا تحویل واقعی. آزمون دوم خطای ساختگی هندلر را بررسی می‌کند: با بازخوانی همان دفتر رسید SQLite موقت، وضعیت uncertain می‌ماند و همان رویداد دوباره به هندلر واگذار نمی‌شود. uncertain مجوز تکرار عملیات یا تضمین اجرای دقیقاً یک‌بار در سرویس خارجی نیست؛ نتیجهٔ نامعلوم را مستقل بررسی کنید.
"""


_REQUIREMENTS_GUIDE = """\
- `requirements.txt`: فقط نسخهٔ عمومی دقیق Batoon نصب‌شده در همان مفسری که init را اجرا کرده مشخص می‌کند. خود init بسته‌ای نصب نمی‌کند و به اینترنت وصل نمی‌شود. برای انتقال پروژه به یک محیط تازه، پس از انتخاب مفسر و منبع نصب مورداعتماد، می‌توانید دستی از `python -m pip install -r requirements.txt` استفاده کنید. این pin مستقیم نسخه است، نه قفل وابستگی‌های غیرمستقیم، هش فایل، بستهٔ آفلاین یا تضمین موجود بودن همان نسخه/بایت‌ها.
"""


def _starter_requirement_version() -> str | None:
    """Read the exact safe public version, without disclosing local build labels."""
    try:
        installed = version("batoon")
    except (PackageNotFoundError, OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
        return None
    # Unlike metadata display, pinning must not silently drop a +local
    # suffix (which may itself reveal a private build/customer identifier).
    if type(installed) is not str or len(installed) > 128 or not _PUBLIC_PACKAGE_VERSION.fullmatch(installed):
        return None
    return installed


def _init_project(
    directory: Path, *, with_test: bool = False, variable: str | None = None, with_sqlite: bool = False,
    with_webhook_example: bool = False, platform: str = "bale", with_requirements: bool = False,
) -> int:
    if platform not in ("bale", "telegram") or (
        variable == ("BALE_BOT_TOKEN" if platform == "telegram" else "TELEGRAM_BOT_TOKEN")
    ):
        print("Invalid starter platform or token variable.", file=sys.stderr)
        return 2
    requirement_version = _starter_requirement_version() if with_requirements else None
    if with_requirements and requirement_version is None:
        print("Cannot pin Batoon: installed public version metadata is missing or unsupported. No directory was created.", file=sys.stderr)
        return 1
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
    if with_requirements:
        files_heading = "## چه فایل‌هایی داریم؟\n\n"
        readme = readme.replace(files_heading, files_heading + _REQUIREMENTS_GUIDE + "\n", 1)
    check_options = ((" --with-test" if with_test else "") + (" --with-webhook-example" if with_webhook_example else "")
                     + (" --with-requirements" if with_requirements else ""))
    readme += "\n" + _PROJECT_CHECK_GUIDE.format(options=check_options)
    bot_test = _starter_test_py("telegram" if telegram else "bale")
    webhook_test = _WEBHOOK_TEST_PY
    if telegram:
        readme = (readme.replace("اولین بازو با Batoon", "اولین ربات تلگرام با Batoon")
                  .replace("بازو", "ربات").replace("Bale bot token", "Telegram bot token")
                  .replace("به بله وصل می‌شود", "به تلگرام وصل می‌شود")
                  .replace("https://docs.mintra.ir/quickstart/", "https://docs.mintra.ir/telegram/"))
        readme = readme.replace(
            "## چه فایل‌هایی داریم؟",
            "پشتیبانی تلگرام آزمایشی و محدود به قابلیت‌های مستندشده است. فقط توکن ربات تلگرام را وارد کنید؛ "
            "از توکن بله استفاده نکنید. Batoon وب‌هوک یا ربات تلگرام را خودکار ایجاد نمی‌کند.\n\n## چه فایل‌هایی داریم؟",
            1,
        )
        doctor_options = " --platform telegram" + (f" --env {variable}" if variable is not None else "")
        readme += (
            "\n## بررسی آفلاین تنظیم توکن تلگرام\n\n"
            "اگر ربات اجرا نشد، در همان ترمینال و با همان پایتونی که Batoon روی آن نصب است، "
            f"به‌جای اجرای bot.py فرمان `python -I -m batoon doctor{doctor_options} --check-token-format` را اجرا کنید. "
            "اگر مسیر پایتون شما متفاوت است، python را با مسیر همان مفسر جایگزین کنید. "
            "فقط متغیر توکن انتخاب‌شده و قالب محلی آن بررسی می‌شود؛ "
            "توکن نمایش داده نمی‌شود و هیچ درخواست شبکه‌ای انجام نمی‌شود. معتبر بودن توکن یا تعلق آن به تلگرام را ثابت نمی‌کند.\n"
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
    if requirement_version is not None:
        files += (("requirements.txt", f"batoon=={requirement_version}\n"),)
    if with_test:
        files += (("test_bot.py", bot_test),)
    if with_webhook_example:
        files += (("webhook_example.py", _WEBHOOK_EXAMPLE_PY),)
        if with_test:
            # Append after the existing provider-specific fixture rendering.
            webhook_test += _webhook_uncertain_test_py("telegram" if telegram else "bale")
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
    if with_requirements:
        print("Created requirements.txt with the installed Batoon version pin. No packages were installed.")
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


_ShadowName = Literal["batoon", "httpx", "asyncio", "json", "typing", "logging", "unittest", "pathlib"]
_STDLIB_SHADOW_NAMES: tuple[_ShadowName, ...] = (
    "asyncio", "json", "typing", "logging", "unittest", "pathlib",
)


class _ShadowReport(TypedDict):
    ok: bool
    package_directory: str
    candidates: dict[str, str]


class _StdlibShadowReport(TypedDict):
    ok: bool
    modules: dict[str, _ShadowReport]


def _shadow_candidate(path: Path) -> str:
    status = _layout_status(path)
    # Even an empty Python module can shadow the installed package.
    return "potential" if status in {"present", "empty"} else status


def _import_shadowing(
    path: Path, directory: str, *, name: _ShadowName = "batoon",
) -> _ShadowReport:
    package_directory = "not_checked"
    module = package = "not_checked"
    if directory == "present":
        module = _shadow_candidate(path / f"{name}.py")
        package_directory = _layout_status(path / name, directory=True)
        if package_directory == "present":
            # Never inspect the child through an observed symlink, junction,
            # unknown or non-directory parent.
            package = _shadow_candidate(path / name / "__init__.py")
        elif package_directory == "missing":
            package = "missing"
    return {
        "ok": module == package == "missing",
        "package_directory": package_directory,
        "candidates": {f"{name}.py": module, f"{name}/__init__.py": package},
    }


def _stdlib_shadowing(path: Path, directory: str) -> _StdlibShadowReport:
    modules: dict[str, _ShadowReport] = {name: _import_shadowing(path, directory, name=name) for name in _STDLIB_SHADOW_NAMES}
    return {"ok": all(report["ok"] for report in modules.values()), "modules": modules}


# Opt-in starter syntax inspection. Keep the default layout check metadata-only.
_STARTER_WINDOWS = os.name == "nt"
_STARTER_SOURCE_MAX_BYTES = 256 * 1024
_STARTER_CODING_COOKIE = re.compile(br"^[ \t\f]*#.*?coding[:=][ \t]*([-\w.]+)")
_STARTER_BLANK_LINE = re.compile(br"^[ \t\f]*(?:[#\r\n]|$)")


class _SyntaxFileReport(TypedDict):
    status: str
    line: int | None
    column: int | None


class _SyntaxReport(TypedDict):
    ok: bool
    files: dict[str, _SyntaxFileReport]


def _syntax_status(status: str, line: int | None = None, column: int | None = None) -> _SyntaxFileReport:
    return {"status": status, "line": line, "column": column}


def _ordinary_entry(entry: os.stat_result, *, directory: bool = False) -> bool:
    attributes = getattr(entry, "st_file_attributes", 0)
    return not (attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or stat.S_ISLNK(entry.st_mode)) and (
        stat.S_ISDIR(entry.st_mode) if directory else stat.S_ISREG(entry.st_mode)
    )


def _same_entry(left: os.stat_result, right: os.stat_result, *, directory: bool = False) -> bool:
    # Do not assume a zero/unknown file identifier can prove identity.
    return (
        _ordinary_entry(left, directory=directory) and _ordinary_entry(right, directory=directory)
        and left.st_ino > 0 and left.st_ino == right.st_ino and left.st_dev == right.st_dev
    )


def _same_source(left: os.stat_result, right: os.stat_result, *, cross_view: bool = False) -> bool:
    if not _same_entry(left, right) or (
        left.st_size, left.st_mtime_ns
    ) != (right.st_size, right.st_mtime_ns):
        return False
    if _STARTER_WINDOWS:
        # On Windows (CPython 3.12+), path lstat and descriptor fstat can
        # expose different meanings of ctime for the very same file.
        # Compare their common creation timestamp exactly; still compare
        # ctime independently within each view before/after the read.
        left_birth = getattr(left, "st_birthtime_ns", None)
        right_birth = getattr(right, "st_birthtime_ns", None)
        if left_birth is not None or right_birth is not None:
            if not (type(left_birth) is int and type(right_birth) is int and left_birth == right_birth):
                return False
            if cross_view:
                return True
        # Older Windows Python has no birthtime_ns; retain the old check.
    return left.st_ctime_ns == right.st_ctime_ns


def _starter_source_snapshot(
    root: Path, name: str, expected_root: os.stat_result, root_fd: int | None,
    *, maximum_bytes: int = _STARTER_SOURCE_MAX_BYTES,
) -> tuple[bytes | None, str]:
    """Read one bounded, fixed child; never read observed links or nonregular files.

    Where the platform supports directory-relative nofollow access, use the
    opened directory as the anchor. Otherwise verify native metadata before
    and after opening/reading. This is not a filesystem security sandbox.
    """
    child = root / name
    flags = (os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
             | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
             | getattr(os, "O_NOINHERIT", 0))

    def entry() -> os.stat_result:
        return (os.stat(name, dir_fd=root_fd, follow_symlinks=False)
                if root_fd is not None else child.lstat())

    def root_unchanged() -> bool:
        return _same_entry(expected_root, root.lstat(), directory=True)

    try:
        if not root_unchanged():
            return None, "changed"
        before = entry()
        if not _ordinary_entry(before):
            return None, "not_regular"
        if before.st_ino <= 0:
            return None, "unavailable"
        if before.st_size <= 0:
            return None, "empty"
        if before.st_size > maximum_bytes:
            return None, "too_large"
        fd = os.open(name, flags, dir_fd=root_fd) if root_fd is not None else os.open(child, flags)
        try:
            opened = os.fstat(fd)
            if not _ordinary_entry(opened):
                return None, "not_regular"
            # Check the directory and actual file identity before reading
            # any bytes, including on platforms without O_NOFOLLOW.
            if not (_same_source(before, opened, cross_view=True) and root_unchanged()):
                return None, "changed"
            current = entry()
            if not (_same_source(before, current) and _same_source(opened, current, cross_view=True)):
                return None, "changed"
            data = bytearray()
            while len(data) <= maximum_bytes:
                size = min(65536, maximum_bytes + 1 - len(data))
                chunk = os.read(fd, size)
                if type(chunk) is not bytes or len(chunk) > size:
                    return None, "unavailable"
                if not chunk:
                    break
                data.extend(chunk)
            if len(data) > maximum_bytes:
                return None, "too_large"
            if (len(data) != opened.st_size or not _same_source(opened, os.fstat(fd))
                    or not root_unchanged()):
                return None, "changed"
            current = entry()
            if not (_same_source(before, current) and _same_source(opened, current, cross_view=True)):
                return None, "changed"
            return bytes(data), "present"
        finally:
            os.close(fd)
    except FileNotFoundError:
        # The layout stage already saw this entry. Its disappearance is a
        # change, not a clean missing optional test.
        return None, "changed"
    except (OSError, ValueError):
        return None, "unavailable"


def _starter_source_syntax(source: bytes) -> _SyntaxFileReport:
    # Starter files are UTF-8. Never resolve a source-controlled codec name;
    # reject unfamiliar coding declarations before calling the compiler.
    bom = source.startswith(b"\xef\xbb\xbf")
    body = source[3:] if bom else source
    lines = re.split(br"\r\n|\r|\n", body, maxsplit=2)
    cookie = _STARTER_CODING_COOKIE.match(lines[0])
    if cookie is None and len(lines) > 1 and _STARTER_BLANK_LINE.match(lines[0]):
        cookie = _STARTER_CODING_COOKIE.match(lines[1])
    if cookie is not None:
        encoding = cookie.group(1).lower().replace(b"_", b"-")
        allowed = {b"utf-8", b"utf-8-sig"} if bom else {b"utf-8", b"utf8", b"utf-8-sig"}
        if encoding not in allowed:
            return _syntax_status("invalid_encoding")
    try:
        text = source.decode("utf-8-sig")
    except UnicodeError:
        return _syntax_status("invalid_encoding")
    if not text.strip():
        return _syntax_status("empty")
    try:
        # Use decoded text, a fixed synthetic filename and no warning
        # output. Exceptions may carry a private source line: never print
        # the exception, message, original path or source.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            compile(text, "<batoon-starter>", "exec", dont_inherit=True, optimize=0)
    except SyntaxError as error:
        def coordinate(value: object) -> int | None:
            return value if type(value) is int and 0 < value <= _STARTER_SOURCE_MAX_BYTES + 1 else None
        return _syntax_status(
            "indentation_error" if isinstance(error, IndentationError) else "syntax_error",
            coordinate(error.lineno), coordinate(error.offset),
        )
    except (ValueError, OverflowError, RecursionError, MemoryError, SystemError):
        return _syntax_status("unavailable")
    return _syntax_status("ok")


def _starter_snapshot_anchor(
    path: Path, expected_root: os.stat_result | None,
) -> tuple[os.stat_result, int | None]:
    root_entry = path.lstat()
    if expected_root is None or not _same_entry(expected_root, root_entry, directory=True):
        raise OSError
    # POSIX directory anchoring/final nofollow: a directory or child
    # replacement must not redirect a read. Windows falls back to
    # the explicit reparse/identity checks in the snapshot helper.
    if (os.open in os.supports_dir_fd and os.stat in os.supports_dir_fd
            and os.stat in os.supports_follow_symlinks
            and hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW")):
        # These flags are guarded above and absent from Windows typeshed.
        # No default is safe here: directory anchoring requires both.
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY") | getattr(os, "O_NOFOLLOW")
                     | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NONBLOCK", 0))
        try:
            if not _same_entry(root_entry, os.fstat(fd), directory=True):
                raise OSError
            return root_entry, fd
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
    return root_entry, None


def _starter_syntax_report(
    path: Path, directory: str, files: dict[str, str], required: tuple[str, ...],
    expected_root: os.stat_result | None,
) -> _SyntaxReport:
    names = tuple(name for name in files if name.endswith(".py"))
    reports = {name: _syntax_status(files[name]) for name in names}
    root_fd: int | None = None
    if directory == "present":
        try:
            root_entry, root_fd = _starter_snapshot_anchor(path, expected_root)
            for name in names:
                if files[name] != "present":
                    continue
                source, status = _starter_source_snapshot(path, name, root_entry, root_fd)
                reports[name] = _starter_source_syntax(source) if source is not None else _syntax_status(status)
        except (OSError, ValueError):
            for name in names:
                if files[name] == "present":
                    reports[name] = _syntax_status("unavailable")
        finally:
            if root_fd is not None:
                try:
                    os.close(root_fd)
                except OSError:
                    for name in names:
                        if files[name] == "present":
                            reports[name] = _syntax_status("unavailable")
    return {
        "ok": directory == "present" and all(
            item["status"] == "ok" or (name not in required and item["status"] == "missing")
            for name, item in reports.items()
        ),
        "files": reports,
    }


_STARTER_REQUIREMENT_MAX_BYTES = 256


class _RequirementPinReport(TypedDict):
    ok: bool
    status: str


def _starter_requirement_pin_report(
    path: Path, directory: str, file_status: str, expected_root: os.stat_result | None,
) -> _RequirementPinReport:
    status = file_status
    source: bytes | None = None
    root_fd: int | None = None
    if directory == "present" and file_status == "present":
        try:
            root_entry, root_fd = _starter_snapshot_anchor(path, expected_root)
            source, status = _starter_source_snapshot(
                path, "requirements.txt", root_entry, root_fd,
                maximum_bytes=_STARTER_REQUIREMENT_MAX_BYTES,
            )
        except (OSError, ValueError):
            status, source = "unavailable", None
        finally:
            if root_fd is not None:
                try:
                    os.close(root_fd)
                except OSError:
                    status, source = "unavailable", None
    if source is not None:
        # This is deliberately not a pip requirements parser. Accept just
        # the generated single exact public Batoon pin, with LF/CRLF or no
        # final newline. Do not echo input, load codecs, expand variables,
        # follow includes, or consult package indexes.
        body = source.removesuffix(b"\r\n") if source.endswith(b"\r\n") else source.removesuffix(b"\n")
        if not body.startswith(b"batoon=="):
            status = "unsupported_format"
        else:
            candidate = body[8:]
            if len(candidate) > 128 or not candidate.isascii():
                status = "unsupported_format"
            else:
                pinned = candidate.decode("ascii")
                if not _PUBLIC_PACKAGE_VERSION.fullmatch(pinned):
                    status = "unsupported_format"
                else:
                    installed = _starter_requirement_version()
                    status = ("metadata_unavailable" if installed is None
                              else "match" if pinned == installed else "mismatch")
    return {"ok": status == "match", "status": status}


def _project_check(
    path: Path, *, require_test: bool, as_json: bool, check_import_shadowing: bool = False,
    require_webhook_example: bool = False, check_syntax: bool = False,
    check_httpx_shadowing: bool = False, check_stdlib_shadowing: bool = False,
    require_requirements: bool = False, check_requirements_pin: bool = False,
) -> int:
    # Only opt-in content checks capture the original directory identity.
    expected_root: os.stat_result | None = None
    if check_syntax or check_requirements_pin:
        try:
            expected_root = path.lstat()
        except (OSError, ValueError):
            pass
    directory = _layout_status(path, directory=True)
    names: tuple[str, ...] = ("bot.py", "README.md", ".gitignore", "test_bot.py")
    required: tuple[str, ...] = names if require_test else names[:-1]
    if require_webhook_example:
        names += ("webhook_example.py", "test_webhook_example.py")
        required += ("webhook_example.py",)
        if require_test:
            required += ("test_webhook_example.py",)
    if require_requirements or check_requirements_pin:
        names += ("requirements.txt",)
        required += ("requirements.txt",)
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
    httpx_shadow = _import_shadowing(path, directory, name="httpx") if check_httpx_shadowing else None
    stdlib_shadow = _stdlib_shadowing(path, directory) if check_stdlib_shadowing else None
    syntax = _starter_syntax_report(path, directory, files, required, expected_root) if check_syntax else None
    pin = (_starter_requirement_pin_report(path, directory, files["requirements.txt"], expected_root)
           if check_requirements_pin else None)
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
        if httpx_shadow is not None:
            report["httpx_shadowing"] = httpx_shadow
        if stdlib_shadow is not None:
            report["stdlib_shadowing"] = stdlib_shadow
        if syntax is not None:
            report["syntax_check"] = syntax
        if pin is not None:
            report["requirements_pin"] = pin
        print(json.dumps(report))
    else:
        print("Starter layout: " + ("ok" if layout_ok else "needs attention"))
        print(f"Project directory: {directory}")
        for name, status in files.items():
            label = " (optional)" if name not in required else ""
            print(f"{name}{label}: {status}")
        if require_requirements and pin is None:
            print("Requirements check is layout only; the pin or file contents were not validated.")
        if syntax is None:
            if pin is None:
                print("File layout only. No file contents or credentials were read; no project code was executed.")
        else:
            print("Syntax check: " + ("ok" if syntax["ok"] else "needs attention"))
            for name, item in syntax["files"].items():
                position = (f" (line {item['line']}" + (f", column {item['column']}" if item["column"] is not None else "") + ")"
                            if item["line"] is not None else "")
                print(f"{name}: {item['status']}{position}")
            print(("Bounded UTF-8 starter Python sources were checked in memory; no project code was executed."
                   if pin is not None else
                   "Only bounded UTF-8 starter Python sources were checked in memory; no project code was executed."))
            print("No token environment lookup or credential-file inspection. Output omits source text, private paths and parser messages.")
        if pin is not None:
            print("Starter Batoon pin: " + pin["status"])
            print("This check accepts only a single exact public batoon==VERSION pin and compares it with this Python's installed metadata.")
            print("No general requirements parsing, package installation, index lookup, or project code execution.")
            if pin["status"] == "mismatch":
                print("The starter pin and installed Batoon version differ. Inspect requirements.txt and run python -I -m batoon --version.")
            elif pin["status"] == "unsupported_format":
                print("This check supports only the single generated Batoon pin; review other requirements formats separately.")
            elif pin["status"] == "metadata_unavailable":
                print("Installed public Batoon version metadata is missing or unsupported. Check the selected Python environment.")
        if shadow is not None:
            print("Import shadowing: " + ("no checked candidate found" if shadow["ok"] else "needs attention"))
            print(f"batoon directory: {shadow['package_directory']}")
            for name, status in shadow["candidates"].items():
                print(f"{name}: {status}")
            print("Only these two root-relative candidates were checked; Python import resolution was not tested.")
            print("Use isolated Python (-I) to run this check without relying on local imports.")
            if not shadow["ok"]:
                print("Inspect potential or uncertain Batoon-named entries before running the bot.")
        if httpx_shadow is not None:
            print("HTTPX shadowing: " + ("no checked candidate found" if httpx_shadow["ok"] else "needs attention"))
            print(f"httpx directory: {httpx_shadow['package_directory']}")
            for name, status in httpx_shadow["candidates"].items():
                print(f"{name}: {status}")
            print("Only these two root-relative HTTPX candidates were checked; Python import resolution was not tested.")
            print("Use isolated Python (-I) to run this check without relying on local imports.")
            if not httpx_shadow["ok"]:
                print("Inspect potential or uncertain HTTPX-named entries before running the bot.")
        if stdlib_shadow is not None:
            print("Standard library shadowing: " + ("no checked candidate found" if stdlib_shadow["ok"] else "needs attention"))
            for module_name, details in stdlib_shadow["modules"].items():
                print(f"{module_name} directory: {details['package_directory']}")
                for name, status in details["candidates"].items():
                    print(f"{name}: {status}")
            print("Only six fixed lowercase module/source-package names at the project root were checked.")
            print("Filesystem case behavior may vary. Python import resolution was not tested.")
            print("Use isolated Python (-I) to run this check without relying on local imports.")
            if not stdlib_shadow["ok"]:
                print("Inspect possible or uncertain standard-library-named entries before running the bot or tests.")
        if directory != "present":
            print("Next: open or select the actual starter directory and check its path and permissions.")
        elif not layout_ok:
            print("Next: restore missing, empty or unavailable files from your backup; check file types and permissions.")
            print("If you need a new starter, use init with a new directory rather than replacing your existing project.")
        elif ((shadow is not None and not shadow["ok"])
              or (httpx_shadow is not None and not httpx_shadow["ok"])
              or (stdlib_shadow is not None and not stdlib_shadow["ok"])):
            print("Next: resolve the possible local import collision or check unavailable entry types and permissions.")
        elif pin is not None and not pin["ok"]:
            print("Next: review the starter pin status and selected Python environment; no files were changed.")
        elif syntax is not None and not syntax["ok"]:
            print("Next: inspect the reported source position or file status in your editor. Syntax checking does not validate bot behavior or credentials.")
        elif syntax is not None:
            print("Next: follow README.md for offline testing or setup. Syntax status does not validate bot behavior or credentials.")
        else:
            print("Next: follow README.md for offline testing or setup. Layout status does not validate bot code.")
    return 0 if (layout_ok and (shadow is None or shadow["ok"])
                 and (httpx_shadow is None or httpx_shadow["ok"])
                 and (stdlib_shadow is None or stdlib_shadow["ok"])
                 and (syntax is None or syntax["ok"])
                 and (pin is None or pin["ok"])) else 1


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


def _doctor(
    variable: str | None, *, as_json: bool, parser: _CLIParser, check_token_format: bool = False,
    platform: str | None = None,
) -> int:
    # The explicit platform selects the same default as Bot.from_env().
    # Keep the legacy report and lookup when the caller omits it.
    default_variable = "TELEGRAM_BOT_TOKEN" if platform == "telegram" else "BALE_BOT_TOKEN"
    platform_name = "Telegram" if platform == "telegram" else "Bale"
    selected = variable if variable is not None else default_variable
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
        if platform is not None:
            report["platform"] = platform
        if format_status is not None:
            report["token_format_status"] = format_status
        print(json.dumps(report))
    else:
        print(f"Python: {python_version}")
        print(f"Batoon (installed metadata): {installed if installed is not None else 'unknown'}")
        print(f"Using a virtual environment: {'yes' if in_venv else 'no'}")
        if platform is not None:
            print(f"Selected platform: {platform_name}")
        label = "Selected token variable" if variable is not None else default_variable
        print(f"{label}: {'present and nonblank' if configured else 'missing or blank'}")
        if format_status is not None:
            print(f"Local token format: {format_status}")
            if platform is not None:
                print("Local format does not establish a token's platform or authenticity.")
        print(f"Token not validated online; no {platform_name} request was made.")
        if format_status == "malformed":
            print("Next: set the raw bot token, not a URL or text with control characters, and run doctor again.")
        elif configured:
            print(f"Next: run your bot when you are ready to connect to {platform_name}.")
        else:
            print("Next: set the token environment variable in this terminal and run doctor again.")
    return 0 if configured and format_status != "malformed" else 1


def _inspect_update(*, explain: bool = False) -> int:
    from .update_payload import inspect_update_payload
    from .webhook_body import _DEFAULT_MAX_BYTES, _webhook_body_error_reason, parse_webhook_body

    status = "invalid"
    kind: str | None = None
    reason: str | None = "input_unavailable"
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
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    else:
        try:
            info = inspect_update_payload(parse_webhook_body(bytes(body)))
        except (OSError, ValueError, TypeError, AttributeError) as error:
            if explain:
                reason = _webhook_body_error_reason(error)
        else:
            status, kind, reason = "valid", info.kind, None
    report: dict[str, str | None] = {"status": status, "kind": kind}
    if explain:
        report["reason"] = reason
    print(json.dumps(report))
    return 0 if status == "valid" else 1


def main(argv: Sequence[str] | None = None) -> int:
    parser = _CLIParser(prog="python -m batoon", description="Offline Batoon project helpers.")
    parser.add_argument("--version", action="store_true", help="show the installed Batoon version")
    commands = parser.add_subparsers(dest="command")
    init = commands.add_parser("init", help="create starter files in a fresh directory", allow_abbrev=False)
    init.redact_command = "init"
    init.add_argument("directory", metavar="DIRECTORY", help="new project directory; its parent must exist")
    init.add_argument("--with-test", action="store_true", help="also create an offline starter test")
    init.add_argument("--with-requirements", action="store_true",
                      help="also write a direct pin of the exact installed public Batoon version")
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
    doctor.add_argument("--platform", action="append", metavar="PLATFORM",
                        help="select bale (default) or telegram (experimental); chooses the default token variable unless --env is supplied")
    doctor.add_argument("--json", action="store_true", help="print machine-readable status only")
    doctor.add_argument("--check-token-format", action="store_true",
                        help="check local token format without authenticating or connecting")
    project_check = commands.add_parser("project-check", allow_abbrev=False,
                                        help="inspect a starter layout; optionally check local Python syntax without running code")
    project_check.redact_command = "project-check"
    project_check.add_argument("directory", nargs="?", default=".", metavar="DIRECTORY",
                               help="starter project directory (default: current directory)")
    project_check.add_argument("--with-test", action="store_true", help="require a starter test file")
    project_check.add_argument("--with-requirements", action="store_true",
                               help="require a regular nonempty requirements.txt (layout only)")
    project_check.add_argument("--check-requirements-pin", action="store_true",
                               help="compare the single generated exact Batoon pin with installed public metadata (no pip)")
    project_check.add_argument("--with-webhook-example", action="store_true", help="require the opt-in webhook example layout")
    project_check.add_argument("--check-import-shadowing", action="store_true",
                               help="inspect two known Batoon-named entries without importing them")
    project_check.add_argument("--check-httpx-shadowing", action="store_true",
                               help="inspect two known HTTPX-named entries without importing them")
    project_check.add_argument("--check-stdlib-shadowing", action="store_true",
                               help="inspect six fixed standard library source-module/package names without importing them")
    project_check.add_argument("--check-syntax", action="store_true",
                               help="check fixed UTF-8 starter Python files in memory, without executing them")
    project_check.add_argument("--json", action="store_true", help="print machine-readable status only")
    inspect_update = commands.add_parser("inspect-update", allow_abbrev=False,
                                         help="inspect one UTF-8 JSON update from binary stdin without dispatch")
    inspect_update.redact_command = "inspect-update"
    inspect_update.add_argument("--explain", action="store_true",
                                help="include a fixed local validation reason, never raw update content")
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
        if args.with_requirements:
            return _init_project(Path(args.directory), with_test=args.with_test,
                                 variable=variables[0] if variables else None, with_sqlite=args.with_sqlite,
                                 with_webhook_example=args.with_webhook_example, platform=platform,
                                 with_requirements=True)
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
        platforms = args.platform or []
        if len(platforms) > 1 or (platforms and platforms[0] not in ("bale", "telegram")):
            doctor.error("supply one supported token platform")
        platform = platforms[0] if platforms else None
        if args.environment_only:
            if args.check_token_format:
                doctor.error("token format checking requires token lookup")
            if platform is not None:
                doctor.error("platform selection requires token lookup")
            return _environment_doctor(as_json=args.json)
        variables = args.env or []
        if len(variables) > 1:
            doctor.error("only one environment name is allowed")
        chosen = variables[0] if variables else None
        if chosen is not None and (not chosen.strip() or "=" in chosen or "\0" in chosen):
            doctor.error("invalid environment variable name")
        if platform is not None:
            # Match the explicitly selected Bot.from_env platform. Legacy
            # variable-only doctor invocations retain their existing contract.
            opposite = "BALE_BOT_TOKEN" if platform == "telegram" else "TELEGRAM_BOT_TOKEN"
            if chosen is not None and chosen.upper() == opposite:
                doctor.error("the token variable belongs to the other platform")
            return _doctor(chosen, as_json=args.json, parser=doctor,
                           check_token_format=args.check_token_format, platform=platform)
        if args.check_token_format:
            return _doctor(chosen, as_json=args.json, parser=doctor, check_token_format=True)
        return _doctor(chosen, as_json=args.json, parser=doctor)
    if args.command == "project-check":
        if not args.directory.strip() or "\0" in args.directory:
            project_check.error("supply a valid project directory")
        if args.check_requirements_pin:
            return _project_check(Path(args.directory), require_test=args.with_test, as_json=args.json,
                                  check_import_shadowing=args.check_import_shadowing,
                                  require_webhook_example=args.with_webhook_example,
                                  check_syntax=args.check_syntax, check_httpx_shadowing=args.check_httpx_shadowing,
                                  check_stdlib_shadowing=args.check_stdlib_shadowing,
                                  require_requirements=args.with_requirements, check_requirements_pin=True)
        if args.with_requirements:
            return _project_check(Path(args.directory), require_test=args.with_test, as_json=args.json,
                                  check_import_shadowing=args.check_import_shadowing,
                                  require_webhook_example=args.with_webhook_example,
                                  check_syntax=args.check_syntax, check_httpx_shadowing=args.check_httpx_shadowing,
                                  check_stdlib_shadowing=args.check_stdlib_shadowing, require_requirements=True)
        if args.check_stdlib_shadowing:
            return _project_check(Path(args.directory), require_test=args.with_test, as_json=args.json,
                                  check_import_shadowing=args.check_import_shadowing,
                                  require_webhook_example=args.with_webhook_example,
                                  check_syntax=args.check_syntax, check_httpx_shadowing=args.check_httpx_shadowing,
                                  check_stdlib_shadowing=True)
        if args.check_httpx_shadowing:
            return _project_check(Path(args.directory), require_test=args.with_test, as_json=args.json,
                                  check_import_shadowing=args.check_import_shadowing,
                                  require_webhook_example=args.with_webhook_example,
                                  check_syntax=args.check_syntax, check_httpx_shadowing=True)
        if args.check_syntax:
            return _project_check(Path(args.directory), require_test=args.with_test, as_json=args.json,
                                  check_import_shadowing=args.check_import_shadowing,
                                  require_webhook_example=args.with_webhook_example, check_syntax=True)
        if args.with_webhook_example:
            return _project_check(Path(args.directory), require_test=args.with_test, as_json=args.json,
                                  check_import_shadowing=args.check_import_shadowing, require_webhook_example=True)
        return _project_check(Path(args.directory), require_test=args.with_test, as_json=args.json,
                              check_import_shadowing=args.check_import_shadowing)
    if args.command == "inspect-update":
        return _inspect_update(explain=True) if args.explain else _inspect_update()
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
