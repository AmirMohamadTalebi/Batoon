# Batoon

کتابخانهٔ ناهمگام پایتون برای ساخت بازو در بله، با مسیریابی فرمان‌ها، مدل پیام، کیبورد اینلاین، callback و long polling. به Python 3.11 یا جدیدتر نیاز دارد.

## نصب و اولین اجرا

ترمینال را در ریشهٔ مخزن، یعنی پوشهٔ حاوی `pyproject.toml`، باز کنید. با محیط مجازی نصب کنید تا بسته‌های پروژه با پایتون پروژه‌های دیگر مخلوط نشوند. از پایتونِ داخل `.venv` استفاده می‌کنیم و نیازی به فعال‌سازی محیط نیست.

**ویندوز (PowerShell)**

```powershell
py -3 --version
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

**لینوکس و macOS (Bash)**

```bash
python3 --version
python3 -m venv .venv
./.venv/bin/python -m pip install -e .
```

در [راهنمای شروع](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/quickstart.md) مرحلهٔ ۲ را انجام دهید تا توکن بازوی آزمایشی را با ورودی پنهان در `BALE_BOT_TOKEN` تنظیم کنید. توکن را در کد ننویسید. اگر توکن ندارید، [نمونهٔ آزمایش /start بدون شبکه](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/testing.md) را اجرا کنید.

کد زیر را در `bot.py` ذخیره کنید.

```python
import batoon as bt

app = bt.App.from_env()


@app.command("start")
async def start(message: bt.Message):
    await message.reply("سلام!")


app.run()
```

در همان ترمینال، در PowerShell با `.\.venv\Scripts\python.exe bot.py` یا در Bash با `./.venv/bin/python bot.py` اجرا کنید. در بله `/start` بفرستید و برای توقف **Ctrl+C** بزنید. راه‌حل خطاهای رایج در [راهنمای شروع](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/quickstart.md) آمده است.

## مستندات

از [مفاهیم پایه (env، Bot، Router و App)](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/concepts.md) یا [فهرست راهنما](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/index.md) شروع کنید. برای باز کردن سایت فارسیِ مستندات با منو و جست‌وجو، در ریشهٔ پروژه فرمان‌های متناسب با ترمینال‌تان را اجرا کنید.

**ویندوز (PowerShell)**

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-docs.txt
.\.venv\Scripts\python.exe -m mkdocs serve
```

**لینوکس و macOS (Bash)**

```bash
./.venv/bin/python -m pip install -r requirements-docs.txt
./.venv/bin/python -m mkdocs serve
```

سایت محلی روی [localhost:8000](http://127.0.0.1:8000/) باز می‌شود.

## آزمایش کتابخانه

بدون توکن واقعی اجرا کنید. در PowerShell:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

در Bash:

```bash
./.venv/bin/python -m unittest discover -s tests -v
```

[راهنمای آزمایش بدون شبکه](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/testing.md)
