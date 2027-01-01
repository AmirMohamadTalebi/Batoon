<div align="center">

# کتابخانه Batoon

**Async Python SDK for building bots on Bale**

<a href="https://github.com/AmirMohamadTalebi/Batoon/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/AmirMohamadTalebi/Batoon?style=flat-square&logo=github&color=087387"></a>
<a href="https://www.python.org/"><img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white"></a>
<a href="https://docs.mintra.ir/"><img alt="Persian documentation" src="https://img.shields.io/badge/Docs-Persian-087387?style=flat-square"></a>
<a href="LICENSE"><img alt="Batoon License 1.0" src="https://img.shields.io/badge/License-Batoon%201.0-547185?style=flat-square"></a>

[مستندات فارسی](https://docs.mintra.ir/) · [شروع سریع](https://docs.mintra.ir/quickstart/) · [مرجع API](https://docs.mintra.ir/api-at-a-glance/) · [English](#english)

<a href="https://docs.mintra.ir/"><img width="960" alt="پیش‌نمایش وب‌سایت راهنمای فارسی Batoon" src="https://docs.mintra.ir/assets/batoon-preview.webp"></a>

</div>

<div dir="rtl">

## از اولین فرمان تا یک بازوی حرفه‌ای

Batoon کتابخانه‌ای ناهمگام برای ساخت بازو (ربات) در پیام‌رسان بله است. با چند خط پایتون شروع کنید؛ وقتی پروژه بزرگ‌تر شد، فرمان‌ها را ماژولار کنید، تعامل‌های پیچیده‌تری بسازید و وضعیت گفتگو را نگه دارید.

**ساده برای شروع، قدرتمند برای توسعه.**

این نسخه گزینهٔ آزمایشی تلگرام را هم در اختیار توسعه‌دهنده می‌گذارد: می‌توانید با همان ساختار App و Router پروژه‌ای برای Telegram بسازید. برای انتخاب بستر، تفاوت‌ها و مواردی که هنوز پشتیبانی نمی‌شوند، [راهنمای تلگرام](https://docs.mintra.ir/telegram/) را بخوانید؛ این قابلیت به معنای پوشش کامل یا تأیید سرویس واقعی تلگرام نیست.

| قابلیت | چه کاری انجام می‌دهد؟ |
| --- | --- |
| [فرمان‌ها و Router](https://docs.mintra.ir/routing/) | پاسخ به فرمان‌ها، دسته‌بندی پیام‌ها و جداسازی بخش‌های پروژه |
| [فیلترهای پیام](https://docs.mintra.ir/filters/) | انتخاب پیام‌ها بر اساس متن، نوع رسانه یا شرایط دیگر |
| [دکمه‌ها و callback](https://docs.mintra.ir/keyboard/) | ساخت منو، دکمهٔ تأیید و تعامل چندمرحله‌ای |
| [پیام و رسانه](https://docs.mintra.ir/media/) | ارسال و دریافت متن، عکس، ویدیو و فایل |
| [حافظهٔ گفتگو](https://docs.mintra.ir/state-data/) | نگه‌داری وضعیت و داده‌ با ذخیره‌سازی محلی اختیاری SQLite |
| [Polling و Webhook](https://docs.mintra.ir/updates/) | دریافت رویدادها و اجرای پایدار بازو |
| [تمرین آفلاین](https://docs.mintra.ir/testing/) | آزمایش منطق بازو با دادهٔ ساختگی، بدون ارتباط واقعی با بله |

> **وضعیت نسخه:** وضعیت انتشار و بستهٔ دقیق هر نسخه را در [صفحهٔ نسخه‌ها](https://docs.mintra.ir/releases/) بررسی کنید. شمارهٔ نسخهٔ نصب‌شده را با `python -m batoon --version` بررسی کنید.

## نصب و شروع در چند دقیقه

نیازمندی: **Python 3.11 یا جدیدتر.** برای آزمایش کد توسعه، مخزن را کلون کنید و در پوشهٔ دارای `pyproject.toml` محیط مجازی بسازید.

</div>

```bash
git clone https://github.com/AmirMohamadTalebi/Batoon.git
cd Batoon
python3 -m venv .venv
./.venv/bin/python -m pip install -e .
```

<details>
<summary>Windows (PowerShell)</summary>

```powershell
git clone https://github.com/AmirMohamadTalebi/Batoon.git
cd Batoon
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

</details>

<div dir="rtl">

**اول تمرین بدون توکن:** از [راهنمای ساخت پروژهٔ آزمایشی](https://docs.mintra.ir/quickstart/#cli-init-with-test) استفاده کنید. این تمرین برای پاسخ به فرمان `/start` نیازی به حساب بله یا اتصال به API ندارد؛ نصب وابستگی‌ها ممکن است به اینترنت نیاز داشته باشد.

**سپس اجرای واقعی:** توکن بازوی آزمایشی را طبق [راهنمای امن env](https://docs.mintra.ir/quickstart/#setup-token) در متغیر محیطی `BALE_BOT_TOKEN` قرار دهید. توکن را داخل کد یا فرمان ننویسید. کد زیر را در `bot.py` ذخیره کنید.

</div>

```python
import batoon as bt

app = bt.App.from_env()


@app.command("start")
async def start(message: bt.Message):
    await message.reply("سلام!")


app.run()
```

<div dir="rtl">

در همان ترمینال که توکن تنظیم شده، روی ویندوز `.\.venv\Scripts\python.exe bot.py` و روی لینوکس/macOS دستور `./.venv/bin/python bot.py` را اجرا کنید. در گفت‌وگوی بازوی آزمایشی فرمان `/start` را بفرستید؛ بازو پاسخ «سلام!» می‌دهد. برای توقف `Ctrl+C` را بزنید.

### فرمان با متن دقیق (قابلیت سورس توسعه)

اگر فقط خود فرمان را می‌خواهید و نمی‌خواهید آرگومان، فاصله یا پسوند نام بازو پذیرفته شود، در نسخهٔ توسعه از `@app.command("start", exact=True)` استفاده کنید. در این حالت فقط `/start` پذیرفته می‌شود؛ `/START`، `/start hello` و `/start@MyBot` به مسیرهای عادی پیام واگذار می‌شوند. نام‌های جایگزین نیز فقط با همان املای ثبت‌شده پذیرفته می‌شوند. اگر `description` تعیین می‌کنید، املای عادی نام اصلی (حروف کوچک) باید ثبت شود تا دکمهٔ منو قابل استفاده باشد. فیلترهای اضافی همچنان روی فرمان مطابق اجرا می‌شوند. پیش‌فرض فرمان‌ها تغییر نکرده است.

Development-source option: `@app.command("start", exact=True)` matches the entire literal `/start` case-sensitively. Explicit alias spellings follow the same rule; arguments, whitespace and bot mentions fall through to ordinary message routes. Existing registrations remain unchanged unless opted in. This is not a claim that a previously published wheel includes the option.

### پاسخ به متن عادی (قابلیت سورس توسعه)

برای پاسخ پیش‌فرض به متن عادی، بدون پاسخ ناخواسته به فرمان‌ها، رسانه‌ها یا رویدادهای سیستمی، از `@app.on_message(bt.filters.ordinary_text)` استفاده کنید. این فیلتر را پس از فیلترهای اختصاصی پیام ثبت کنید. متن باید غیرخالی، بدون شروع با /، فاقد نویسه‌های کنترلی نامعتبر و حداکثر ۴۰۹۶ واحد UTF-16 باشد. حتی رسانهٔ ناقص یا فیلدهای سیستمی نامعتبر با مقدار غیرتهی رد می‌شوند. فیلتر معمولی `bt.filters.text` تغییر نکرده است.

Development-source option: register `@app.on_message(bt.filters.ordinary_text)` after specific message filters to match only bounded, nonblank, non-command ordinary text. The opt-in filter rejects non-null media/service fields, invalid controls and surrogate code points, and text over 8,192 UTF-16LE bytes. Existing `filters.text` and unfiltered routes are unchanged. This option is not a claim about a previously published wheel.

## روش‌های نصب بسته

| روش | توضیح |
| --- | --- |
| [PyPI](https://docs.mintra.ir/quickstart/#install-pypi) | نصب آنلاین در صورت موجود بودن نسخهٔ موردنظر در PyPI |
| [Wheel](https://docs.mintra.ir/quickstart/#install-wheel) | نصب فایل `.whl` معتبر؛ ممکن است وابستگی‌های جداگانه لازم باشند |
| [ZIP آفلاین](https://docs.mintra.ir/offline-install/) | در صورت ارائهٔ بستهٔ آماده، شامل wheelهای سازگار وابستگی‌ها؛ با هش همان نسخه بررسی شود |

فایل ZIP سورس گیت‌هاب به‌تنهایی بستهٔ نصب آفلاین نیست. اگر نصب از سورس را انتخاب کرده‌اید، نسخهٔ همان checkout نصب می‌شود.

## مسیر یادگیری

| اگر می‌خواهید… | از اینجا شروع کنید |
| --- | --- |
| env، Bot، Router و App را بفهمید | [مفاهیم پایه](https://docs.mintra.ir/concepts/) |
| اولین پروژه را آفلاین بسازید | [بازوی پشتیبانی](https://docs.mintra.ir/first-project/) |
| نمونه‌های واقعی‌تری ببینید | [فهرست پروژه‌های نمونه](https://docs.mintra.ir/examples/) |
| بازو را پایدار اجرا کنید | [اجرا و بازیابی](https://docs.mintra.ir/running-reliably/) |
| نام دقیق متدها و پارامترها را پیدا کنید | [امضاهای متد Bot](https://docs.mintra.ir/bot-api/) · [مرجع مدل‌ها](https://docs.mintra.ir/reference/) |

[تمام مستندات Batoon](https://docs.mintra.ir/) · [گزارش مشکل در GitHub](https://github.com/AmirMohamadTalebi/Batoon/issues)

## مجوز

Batoon تحت [Batoon License 1.0](LICENSE) منتشر می‌شود؛ مجوز اختصاصیِ منبع‌در‌دسترس، نه مجوز متن‌باز تأییدشدهٔ OSI.

- ساخت و فروش برنامه یا بازوی مستقل با استفاده از Batoon مجاز است.
- فروش خود کتابخانه به‌عنوان بستهٔ مستقل مجاز نیست.
- تغییر کد مجاز است؛ هنگام توزیع نسخهٔ تغییرکردهٔ کتابخانه باید کد منبع آن، رایگان و عمومی، با همان مجوز در دسترس باشد.
- تغییرات خصوصی و توزیع‌نشده نیازی به انتشار ندارند.

متن حاکم در فایل [LICENSE](LICENSE) و [توضیح فارسی](https://docs.mintra.ir/license/) قابل دسترسی است.

</div>

## English

Batoon is an async Python SDK for building bots on **Bale**. It supports command and callback routing, message and media helpers, keyboards, polling/webhooks, and optional SQLite state. Requires **Python 3.11+**. This release also offers opt-in, experimental Telegram support through the common App and Router APIs; see the [Telegram guide](https://docs.mintra.ir/telegram/) for platform differences and limitations. Full live Telegram compatibility is not claimed.

- **Get started:** choose an installation method for the version you need, or use the matching source checkout with the commands above. Follow the [offline start exercise](https://docs.mintra.ir/quickstart/#cli-init-with-test), which uses synthetic events without a real token or Bale connection.
- **Package status:** check the [releases page](https://docs.mintra.ir/releases/) for the current publication status and exact package version. PyPI, wheel and offline ZIP installation guides apply when the corresponding version or artifact is available. Check your installed version with `python -m batoon --version`.
- **Explore:** [Persian documentation](https://docs.mintra.ir/), [example projects](https://docs.mintra.ir/examples/), and [API reference](https://docs.mintra.ir/api-at-a-glance/).
- **License:** source-available under [Batoon License 1.0](LICENSE), not OSI-approved. Commercial independent applications are permitted; selling the standalone library is prohibited. Distributed modifications of the library require corresponding source under the same license at no charge; private undistributed modifications are exempt.

---

<div align="center">

Built by **Amir Mohammad Talebi** · [GitHub](https://github.com/AmirMohamadTalebi)

<a href="https://github.com/AmirMohamadTalebi/Batoon/stargazers">⭐ اگر Batoon برایتان مفید است، با ستاره از پروژه حمایت کنید.</a>

</div>
