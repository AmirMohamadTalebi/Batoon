# ربات مدیریت و اشتراک فایل با لینک

مدیر یک عکس، ویدیو یا سند را در گفتگوی خصوصی بازو می‌فرستد و لینک می‌گیرد. وقتی کاربر لینک را باز کند، بله کد فایل را در پیام `/start` به بازو می‌دهد. ربات شناسهٔ فایل را از SQLite می‌خواند و همان فایل را در گفتگوی کاربر می‌فرستد. [پیوند شروع بازو در بله](https://docs.bale.ai/links)

SQLite نوع فایل و `file_id` را نگه می‌دارد. خود فایل در بله می‌ماند و برای هر کاربر با همان شناسه دوباره ارسال می‌شود. کلید دیتابیس به لینک عمومی تبدیل می‌شود تا توکن بازو و شناسهٔ فایل در لینک قرار نگیرند.

تا وقتی فایل در بله در دسترس باشد، این روش کار می‌کند. اگر بعد از حذف پیام هم به نسخهٔ فایل نیاز دارید، هنگام ثبت آن را [دانلود و روی سیستم ذخیره کنید](../media.md).

## تنظیمات

پس از نصب، [توکن را با ورودی پنهان تنظیم کنید](../quickstart.md). توکن را در خود فرمان ننویسید. سپس دو مقدار نمونهٔ **نام بازو** و **شناسهٔ مدیر** را با مقادیر مربوط به بازوی آزمایشی‌تان عوض کنید و در همان ترمینال تنظیم کنید.

**ویندوز (PowerShell)**

```powershell
$env:BALE_BOT_USERNAME = "my_file_bot"
$env:BALE_ADMIN_ID = "123456789"
```

**لینوکس و macOS (Bash)**

```bash
export BALE_BOT_USERNAME="my_file_bot"
export BALE_ADMIN_ID="123456789"
```

نام بازو را بدون `@` وارد کنید. `BALE_ADMIN_ID` شناسهٔ عددی حساب مدیر است. اگر آن را نمی‌دانید، نمونه را با مقدار اولیه اجرا کنید، در گفتگوی خصوصی بازو `/id` بفرستید، مقدار واقعی را تنظیم کنید و برنامه را دوباره اجرا کنید.

## کد کامل

کد را با نام `file_link_bot.py` ذخیره کنید.

```python
import os
import secrets
import sqlite3
from contextlib import closing
from urllib.parse import urlencode

import batoon as bt

router = bt.Router()
DATABASE = "file_links.sqlite3"


def init_db():
    with closing(sqlite3.connect(DATABASE)) as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS files (
                code TEXT PRIMARY KEY,
                kind TEXT NOT NULL CHECK (kind IN ('photo', 'video', 'document')),
                file_id TEXT NOT NULL
            )
        """)


def save_file(kind, file_id):
    code = secrets.token_urlsafe(18)
    with closing(sqlite3.connect(DATABASE)) as db, db:
        db.execute("INSERT INTO files VALUES (?, ?, ?)", (code, kind, file_id))
    return code


def find_file(code):
    with closing(sqlite3.connect(DATABASE)) as db:
        return db.execute(
            "SELECT kind, file_id FROM files WHERE code = ?", (code,)
        ).fetchone()


@router.command("id")
async def show_id(message):
    sender = message.sender
    if message.chat.type == "private" and sender is not None:
        await message.reply(str(sender.id))


@router.on_message(bt.filters.photo)
@router.on_message(bt.filters.video)
@router.on_message(bt.filters.document)
async def register_file(message):
    sender = message.sender
    admin_id = int(os.environ["BALE_ADMIN_ID"])
    if message.chat.type != "private" or sender is None or sender.id != admin_id:
        await message.reply("فقط مدیر می‌تواند در گفتگوی خصوصی فایل ثبت کند.")
        return

    if photo := message.best_photo:
        kind, file_id = "photo", photo.file_id
    elif video := message.video:
        kind, file_id = "video", video.file_id
    elif document := message.document:
        kind, file_id = "document", document.file_id
    else:
        return

    code = save_file(kind, file_id)
    username = os.environ["BALE_BOT_USERNAME"]
    query = urlencode({"start": code})
    await message.reply(f"لینک دریافت فایل:\nhttps://ble.ir/{username}?{query}")


@router.command("start")
async def start(message):
    if message.chat.type != "private":
        return

    code = message.command_args
    if not code:
        await message.reply("برای دریافت فایل، لینک آن را باز کن.")
        return

    found = find_file(code)
    if found is None:
        await message.reply("فایلی برای این لینک پیدا نشد.")
        return

    kind, file_id = found
    if kind == "photo":
        await message.reply_photo(file_id)
    elif kind == "video":
        await message.reply_video(file_id)
    else:
        await message.reply_document(file_id)


if __name__ == "__main__":
    init_db()
    bt.run_polling(bt.Bot(os.environ["BALE_BOT_TOKEN"]), router)
```

## اجرای نمونه و بررسی نتیجه

کد را از پوشهٔ حاوی `pyproject.toml` و در همان ترمینال تنظیمات اجرا کنید: در PowerShell با `.\.venv\Scripts\python.exe file_link_bot.py` و در Bash با `./.venv/bin/python file_link_bot.py`.

1. با حساب مدیر، در گفتگوی خصوصی بازو یک عکس، ویدیو یا سند بفرستید. بازو باید لینک دریافت را برگرداند و دیتابیس `file_links.sqlite3` در پوشهٔ اجرا ساخته شود.
2. لینک را با یک حساب دیگر باز کنید. بازو باید همان نوع فایل را به حساب دوم بفرستد. اگر کلاینت دکمهٔ شروع نشان داد، آن را بزنید.
3. از حساب دوم یک فایل برای بازو بفرستید. بازو آن را ثبت نمی‌کند و لینک جدیدی نمی‌دهد.
4. ربات را دوباره راه‌اندازی کنید و همان لینک را امتحان کنید. تا وقتی با همان دیتابیس و همان بازو اجرا می‌کنید، رکورد فایل قابل بازیابی است.

در این نمونه، مدیر اجازهٔ ثبت فایل دارد و هر کسی که لینک معتبر را داشته باشد می‌تواند فایل را دریافت کند. لینک‌ها تاریخ انقضا ندارند. برای تحویل به گیرندهٔ مشخص، شناسهٔ او را کنار رکورد ذخیره کنید و در هندلر `/start` با شناسهٔ فرستنده مقایسه کنید.
