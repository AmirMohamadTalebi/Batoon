# Batoon

[English overview](#english)

> **راهنماهای وب‌سایت ممکن است از نسخهٔ نصب‌شده جلوتر باشند:** پیش از اجرای مثال‌ها، شمارهٔ نسخهٔ نصب‌شده را با `python -m batoon --version` و [نسخه‌های مستندشده](https://mintra.ir/releases/) تطبیق دهید؛ امکان دارد کد قدیمی بعضی متدها یا گزینه‌ها را نداشته باشد. اگر نسخهٔ `0.1.30.2` را دارید از [راهنمای ثابت همان نسخه](https://github.com/AmirMohamadTalebi/Batoon/blob/d0a5dd06bfbd11baffed56463fd83a5a07002705/README.md) شروع کنید. انتشار مستندات به معنی انتشار Beta یا بستهٔ PyPI نیست.

Batoon یک کتابخانهٔ ناهمگام پایتون برای ساخت **بازو (ربات) در پیام‌رسان بله** است. می‌توانید با چند خط به `/start` جواب بدهید و بعد که نیاز پیدا کردید، فرمان‌ها را بین Routerها تقسیم کنید، دکمه و فایل بفرستید یا مرحلهٔ گفتگو را در SQLite نگه دارید. به **Python 3.11 یا جدیدتر** نیاز دارد.

**برای کد هم‌نسخه با این راهنما از کجا شروع کنم؟** اول [روش نصب را انتخاب کنید](https://mintra.ir/quickstart/#choose-install)، سپس [تمرین آفلاین `/start`](https://mintra.ir/quickstart/#cli-init-with-test) را انجام دهید. ساخت پروژه با `init --with-test` به حساب بله یا توکن واقعی نیاز ندارد؛ خودِ نصب ممکن است وابستگی‌ها را از اینترنت بگیرد.

## سه روش نصب بسته

| روش | برای چه کسی؟ |
| --- | --- |
| [PyPI](https://mintra.ir/quickstart/#install-pypi) | نصب آنلاین، فقط برای نسخه‌ای که موجود بودنش در PyPI تأیید شده است. |
| [فایل wheel](https://mintra.ir/quickstart/#install-wheel) | وقتی فایل `.whl` نسخهٔ مشخص را از منبع معتبر دارید. wheel خود کتابخانه به‌تنهایی همهٔ وابستگی‌ها را همراه ندارد. |
| [ZIP آفلاین](https://mintra.ir/offline-install/) | وقتی ZIP آمادهٔ متناسب با رایانهٔ مقصد را همراه وابستگی‌ها و هش اعلام‌شده دارید. گزینهٔ `Download ZIP` گیت‌هاب فقط سورس است، نه این بسته. |

**اگر رایانهٔ مقصد اینترنت ندارد:** با یک ZIP نصبِ آماده، بعد از بررسی هش اعلام‌شده، دستورهای داخل `README-offline.txt` را دنبال کنید. اگر فقط فایل wheel دارید، wheelهای وابستگی‌ها هم باید متناسب با رایانهٔ مقصد در دسترس باشند. اگر هیچ‌کدام را ندارید، [ZIP کد GitHub](https://github.com/AmirMohamadTalebi/Batoon) به‌تنهایی نصب آفلاین را ممکن نمی‌کند؛ در یادداشت انتشارِ همان نسخه دنبال بستهٔ نصب آفلاین بگردید.

اگر به اینترنت دسترسی دارید و می‌خواهید **کد منبع یک نسخهٔ مشخص** را امتحان کنید، مسیر نصب از سورس را دنبال کنید؛ کد همان checkout نصب می‌شود و ممکن است وابستگی‌ها را از اینترنت بگیرد. پس از تطبیق نسخه، برای نخستین تمرین به [`init --with-test` بدون توکن](https://mintra.ir/quickstart/#cli-init-with-test) بروید. بخش اجرای واقعی پایین به شبکهٔ بله نیاز دارد.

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

برای اجرای واقعی، [توکن بازوی آزمایشی را با ورودی پنهان در `BALE_BOT_TOKEN`](https://mintra.ir/quickstart/#setup-token) تنظیم کنید؛ توکن را در فایل یا فرمان ننویسید. کد زیر را در `bot.py` ذخیره کنید:

```python
import batoon as bt

app = bt.App.from_env()


@app.command("start")
async def start(message: bt.Message):
    await message.reply("سلام!")


app.run()
```

در همان ترمینال، با `.\.venv\Scripts\python.exe bot.py` (PowerShell) یا `./.venv/bin/python bot.py` (Bash) اجرا کنید. در گفت‌وگوی خصوصی بازوی آزمایشی `/start` بفرستید و برای توقف **Ctrl+C** بزنید. اگر نمی‌خواهید به بله وصل شوید، از [همان تمرین آفلاین](https://mintra.ir/quickstart/#cli-init-with-test) استفاده کنید.

## از اولین پاسخ به یک پروژه

| می‌خواهید… | مثال و راهنما |
| --- | --- |
| تنظیمات و اجزای کتابخانه را بشناسید | [تفاوت env، .venv، .env، Bot، Router و App](https://mintra.ir/concepts/) |
| با دکمه به صفحهٔ بعد بروید | [کاتالوگ آفلاین ۱۸ کالا](https://mintra.ir/examples/paginated-catalog/) و [راهنمای callback](https://mintra.ir/callbacks/). پیش‌نمایش منوی فرمان چیزی منتشر نمی‌کند. |
| مخاطب یا مکان را فقط با انتخاب کاربر بگیرید | [نمونهٔ خصوصی با دکمهٔ انصراف](https://mintra.ir/examples/contact-location/)، بدون ذخیره یا بازگویی داده |
| مرحلهٔ گفتگو بعد از راه‌اندازی دوباره بماند | [تمرین آفلاین SQLite](https://mintra.ir/examples/state-survey/) و [ادغام دادهٔ وضعیت](https://mintra.ir/state-data/) |
| دریافت را متوقف و دوباره راه‌اندازی کنید | [اجرای پایدار و تلاش محدود در polling](https://mintra.ir/running-reliably/)؛ تکرار دریافت به معنی تکرار ارسال نیست. |
| نام دقیق متد یا مدل را پیدا کنید | [خلاصهٔ دستورها](https://mintra.ir/api-at-a-glance/) · [امضاهای Bot](https://mintra.ir/bot-api/) · [فهرست راهنما](https://mintra.ir/) |

مستندات در [وب‌سایت مستقل Batoon](https://mintra.ir/) نگه‌داری می‌شوند. برای توسعهٔ کتابخانه هم [راهنمای آزمون بدون شبکه](https://mintra.ir/testing/) و [معیارهای آمادگی Beta](https://mintra.ir/beta-readiness/) را ببینید.

## مجوز

[Batoon License 1.0 (خلاصهٔ فارسی)](https://mintra.ir/license/) مجوز اختصاصیِ **منبع‌در‌دسترس** است، نه مجوز متن‌باز تأییدشدهٔ OSI. ساخت و فروش برنامه یا بازوی مستقل که از کتابخانه استفاده می‌کند مجاز است، فروش خود کتابخانه به‌عنوان بستهٔ مستقل نه. می‌توانید کد را تغییر دهید؛ فقط اگر نسخهٔ تغییرکردهٔ کتابخانه را توزیع کنید باید منبع آن را رایگان و عمومی با همان مجوز بدهید. تغییر خصوصیِ توزیع‌نشده نیازی به انتشار ندارد. متن حاکم، فایل `LICENSE` همراه همان نسخه است؛ این خلاصه جایگزین آن نیست.

## English

> **Website guides may be newer than your installed version.** Match `python -m batoon --version` with the [documented versions](https://mintra.ir/releases/) before running examples; older checkouts may lack some APIs or options. For `0.1.30.2`, use the [README pinned to that version](https://github.com/AmirMohamadTalebi/Batoon/blob/d0a5dd06bfbd11baffed56463fd83a5a07002705/README.md). Documentation updates are not a Beta or PyPI release.

Batoon is an async Python SDK for building bots on **Bale**. It provides command and callback routing, message and media helpers, keyboards, polling and webhook dispatch, and optional SQLite storage for conversation state and polling position. It requires Python 3.11 or later.

- **First run with matching source:** Install from a source checkout using the platform commands above, then follow the [offline `/start` exercise](https://mintra.ir/quickstart/#cli-init-with-test). It uses synthetic events and does not require a bot token or a connection to Bale.
- **Package installation:** Use PyPI only if the exact version you want is listed there. A wheel installs a specific version but may need separate dependencies. A release offline ZIP, when provided, bundles compatible dependency wheels; it is not GitHub’s source ZIP. See the [installation guide](https://mintra.ir/quickstart/#choose-install).
- **Explore:** Try the [offline catalog](https://mintra.ir/examples/paginated-catalog/), [opt-in contact or location demo](https://mintra.ir/examples/contact-location/), or [persistent state exercise](https://mintra.ir/examples/state-survey/), and consult the [Persian documentation](https://mintra.ir/).
- **License:** [Batoon License 1.0 (summary)](https://mintra.ir/license/) is source-available, not OSI-approved. You can sell an independent application built with Batoon, but not the standalone library. Distributed modifications to the library must make the corresponding source publicly available at no charge under the same license; private, undistributed changes are exempt. The LICENSE file distributed with your version governs its terms.
