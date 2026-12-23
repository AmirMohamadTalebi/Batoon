# Batoon

[English overview](#english)

> **پیش‌نمایش مستندات، نه انتشار کتابخانه:** این راهنما تغییرات توسعهٔ `0.2.1.x` را هم پوشش می‌دهد، اما کد عمومی فعلاً `0.1.30.2` است. ممکن است بعضی متدها، گزینه‌ها و مثال‌های این راهنما در کد عمومی هنوز در دسترس نباشند. برای کار با آن نسخه، [راهنمای هم‌نسخه با کد](https://github.com/AmirMohamadTalebi/Batoon/blob/d0a5dd06bfbd11baffed56463fd83a5a07002705/README.md) را ببینید. این به‌روزرسانی انتشار Beta یا بستهٔ PyPI نیست.

کتابخانه Batoon یک کتابخانهٔ ناهمگام پایتون برای ساخت **بازو (ربات) در پیام‌رسان بله** است. می‌توانید با چند خط به `/start` جواب بدهید و بعد که نیاز پیدا کردید، فرمان‌ها را بین Routerها تقسیم کنید، دکمه و فایل بفرستید یا مرحلهٔ گفتگو را در SQLite نگه دارید. به **Python 3.11 یا جدیدتر** نیاز دارد.

**برای کد هم‌نسخه با این راهنما از کجا شروع کنم؟** اول [روش نصب را انتخاب کنید](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/quickstart.md#choose-install)، سپس [تمرین آفلاین `/start`](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/quickstart.md#cli-init-with-test) را انجام دهید. ساخت پروژه با `init --with-test` به حساب بله یا توکن واقعی نیاز ندارد؛ خودِ نصب ممکن است وابستگی‌ها را از اینترنت بگیرد.

## سه روش نصب بسته

| روش | برای چه کسی؟ |
| --- | --- |
| [PyPI](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/quickstart.md#install-pypi) | نصب آنلاین پس از اعلام انتشار رسمی. **Batoon هنوز در PyPI منتشر نشده است.** |
| [فایل wheel](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/quickstart.md#install-wheel) | وقتی فایل `.whl` نسخهٔ مشخص را از منبع معتبر دارید. wheel خود کتابخانه به‌تنهایی همهٔ وابستگی‌ها را همراه ندارد. |
| [ZIP آفلاین](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/offline-install.md) | وقتی ZIP آمادهٔ متناسب با رایانهٔ مقصد را همراه وابستگی‌ها و هش اعلام‌شده دارید. گزینهٔ `Download ZIP` گیت‌هاب فقط سورس است، نه این بسته. |

تا قبل از انتشار، برای کار با کد مخزن از مسیر **نصب توسعه از سورس** استفاده کنید. این راهنما وجود فایل انتشار برای دانلود را اعلام نمی‌کند. نصب و تمرین آفلاین با اجرای بازوی واقعی فرق دارد؛ اجرای واقعی نیازمند دسترسی شبکه به API بله است.

## نصب از سورس و اولین اجرا

در پوشهٔ حاوی `pyproject.toml` ترمینال را باز کنید. شمارهٔ پایتون باید ۳٫۱۱ یا بالاتر باشد. دستورها از پایتون داخل `.venv` استفاده می‌کنند و لازم نیست محیط مجازی را فعال کنید.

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

برای اجرای واقعی، [توکن بازوی آزمایشی را با ورودی پنهان در `BALE_BOT_TOKEN`](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/quickstart.md#setup-token) تنظیم کنید؛ توکن را در فایل یا فرمان ننویسید. کد زیر را در `bot.py` ذخیره کنید:

```python
import batoon as bt

app = bt.App.from_env()


@app.command("start")
async def start(message: bt.Message):
    await message.reply("سلام!")


app.run()
```

در همان ترمینال، با `.\.venv\Scripts\python.exe bot.py` (PowerShell) یا `./.venv/bin/python bot.py` (Bash) اجرا کنید. در گفت‌وگوی خصوصی بازوی آزمایشی `/start` بفرستید و برای توقف **Ctrl+C** بزنید. اگر نمی‌خواهید به بله وصل شوید، از [همان تمرین آفلاین](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/quickstart.md#cli-init-with-test) استفاده کنید.

## از اولین پاسخ به یک پروژه

| می‌خواهید… | مثال و راهنما |
| --- | --- |
| تنظیمات و اجزای کتابخانه را بشناسید | [تفاوت env، .venv، .env، Bot، Router و App](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/concepts.md) |
| با دکمه به صفحهٔ بعد بروید | [کاتالوگ آفلاین ۱۸ کالا](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/examples/paginated-catalog.md) و [راهنمای callback](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/callbacks.md). پیش‌نمایش منوی فرمان چیزی منتشر نمی‌کند. |
| مخاطب یا مکان را فقط با انتخاب کاربر بگیرید | [نمونهٔ خصوصی با دکمهٔ انصراف](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/examples/contact-location.md)، بدون ذخیره یا بازگویی داده |
| مرحلهٔ گفتگو بعد از راه‌اندازی دوباره بماند | [تمرین آفلاین SQLite](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/examples/state-survey.md) و [ادغام دادهٔ وضعیت](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/state-data.md) |
| دریافت را متوقف و دوباره راه‌اندازی کنید | [اجرای پایدار و تلاش محدود در polling](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/running-reliably.md)؛ تکرار دریافت به معنی تکرار ارسال نیست. |
| نام دقیق متد یا مدل را پیدا کنید | [خلاصهٔ دستورها](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/api-at-a-glance.md) · [امضاهای Bot](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/bot-api.md) · [فهرست راهنما](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/index.md) |

برای ویرایش مستندات، بسته‌های `requirements-docs.txt` را در محیط پروژه نصب و `-m mkdocs serve` را با همان مفسر اجرا کنید. برای توسعهٔ کتابخانه هم [راهنمای آزمون بدون شبکه](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/testing.md) و [معیارهای آمادگی Beta](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/beta-readiness.md) را ببینید.

## مجوز

[Batoon License 1.0 (خلاصهٔ پیش‌نمایش)](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/license.md) مجوز اختصاصیِ **منبع‌در‌دسترس** است، نه مجوز متن‌باز تأییدشدهٔ OSI. ساخت و فروش برنامه یا بازوی مستقل که از کتابخانه استفاده می‌کند مجاز است، فروش خود کتابخانه به‌عنوان بستهٔ مستقل نه. می‌توانید کد را تغییر دهید؛ فقط اگر نسخهٔ تغییرکردهٔ کتابخانه را توزیع کنید باید منبع آن را رایگان و عمومی با همان مجوز بدهید. تغییر خصوصیِ توزیع‌نشده نیازی به انتشار ندارد. این خلاصه جایگزین متن کامل مجوز نیست.

## English

> **Documentation preview only.** These guides include development changes in `0.2.1.x`; the public source is still `0.1.30.2`. Some APIs, flags and examples may not work with that checkout. See the [README matching the public code](https://github.com/AmirMohamadTalebi/Batoon/blob/d0a5dd06bfbd11baffed56463fd83a5a07002705/README.md). This is not a Beta or PyPI release.

Batoon is an async Python SDK for building bots on **Bale**. It provides command and callback routing, message and media helpers, keyboards, polling and webhook dispatch, and optional SQLite storage for conversation state and polling position. It requires Python 3.11 or later.

- **First run with matching source:** Install from a source checkout using the platform commands above, then follow the [offline `/start` exercise](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/quickstart.md#cli-init-with-test). It uses synthetic events and does not require a bot token or a connection to Bale.
- **Package installation:** Batoon is not yet published on PyPI. A wheel installs a specific version but may need separate dependencies. A release offline ZIP, when provided, bundles compatible dependency wheels; it is not GitHub’s source ZIP. See the [installation guide](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/quickstart.md#choose-install).
- **Explore:** Try the [offline catalog](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/examples/paginated-catalog.md), [opt-in contact or location demo](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/examples/contact-location.md), or [persistent state exercise](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/examples/state-survey.md), and consult the [Persian documentation](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/index.md).
- **License:** [Batoon License 1.0 (preview summary)](https://github.com/AmirMohamadTalebi/Batoon/blob/main/docs/license.md) is source-available, not OSI-approved. You can sell an independent application built with Batoon, but not the standalone library. Distributed modifications to the library must make the corresponding source publicly available at no charge under the same license; private, undistributed changes are exempt.
