# App؛ ساخت و اجرای سادهٔ ربات

`bt.App` نقطهٔ شروع ساده برای ساخت بازو است. App درون خودش یک Bot (ارتباط با بله) و یک Router (انتخاب تابع مناسب) دارد. رفتار مسیریابی یا کلاینت جدیدی ایجاد نمی‌کند؛ از همان API قبلی استفاده می‌کند.

## اولین بازو

بعد از [تنظیم توکن](quickstart.md) این مثال را در `bot.py` ذخیره کنید:

```python
import batoon as bt

app = bt.App.from_env()

@app.command("start")
async def greet(message: bt.Message):
    await message.reply("سلام!")

app.run()
```

در همان ترمینال که توکن را وارد کردید، در PowerShell با `.\.venv\Scripts\python.exe bot.py` یا در Bash با `./.venv/bin/python bot.py` اجرا کنید. اگر نام متغیر محیطی را عوض کرده‌اید، برای مثال `bt.App.from_env("SUPPORT_BOT_TOKEN")` را به‌جای حالت پیش‌فرض بنویسید. اگر متغیر وجود نداشته باشد یا خالی باشد، ساخت App با `ValueError` متوقف می‌شود؛ مقدار توکن در متن خطا نمایش داده نمی‌شود.

## فرمان، فیلتر و callback

```python
@app.command("help", aliases=("h",))
async def help_message(message):
    await message.reply("فرمان /start را بفرستید.")

@app.on_message(bt.filters.text("سلام"))
async def say_hello(message):
    await message.reply("سلام، خوش آمدید!")

@app.on_message
async def other_message(message):
    if message.text is not None:
        await message.reply("برای راهنما /help را بفرستید.")

@app.callback("confirm")
async def confirm(callback):
    await callback.answer("تأیید شد")

@app.on_callback
async def other_callback(callback):
    await callback.answer("این گزینه شناخته نشد")
```

مثل Router، فرمان تطبیق‌یافته در اولویت است؛ سپس اولین فیلتر منطبق و در صورت نبود آن هندلر عمومی پیام بررسی می‌شود. برای callback نیز تطبیق دقیق داده بر هندلر عمومی اولویت دارد. [مسیریابی](routing.md)، [فیلترهای پیام](filters.md) و [callback](callbacks.md) جزئیات را توضیح می‌دهند.

### رسیدگی به پیام ویرایش‌شده

اگر می‌خواهید نسخهٔ اصلاح‌شدهٔ پیام را ببینید، از `@app.on_edited_message` یا `@app.on_edited_message(bt.filters.text)` استفاده کنید. ویرایش یک رویداد جداست و هندلرهای پیام تازه یا فرمان را اجرا نمی‌کند. [مثال دریافت اصلاح پیام](routing.md#edited-messages).

## اضافه کردن بخش‌های جداگانه

اگر هندلرهای راهنما، سفارش یا پشتیبانی را در فایل‌های جدا نوشته‌اید، برای هر بخش یک `bt.Router()` بسازید و بعد از ثبت هندلرهای آن، با `app.include_router(section)` به برنامه اضافه کنید. این متد را قبل از اجرای بازو صدا بزنید؛ هنگام اضافه کردن، هیچ هندلری اجرا نمی‌شود. [نمونهٔ دوفایلی و قواعد اولویت](routing.md#router-composition)

## امکانات پیشرفته

App اجزای اصلی را پنهان نمی‌کند. اگر کلاینت یا مسیریاب خودتان را ساخته‌اید، همان‌ها را استفاده کنید:

```python
router = bt.Router()
bot = bt.Bot.from_env("SUPPORT_BOT_TOKEN")
app = bt.App(bot, router=router)

# هندلرهای app و router در همان مسیریاب ثبت می‌شوند.
@app.command("start")
async def start(message):
    await message.reply("پشتیبانی آماده است")

app.run(
    timeout=45,
    offset_store=bt.SQLiteOffsetStore("support.sqlite3"),
)
```

همان Bot از `app.bot` و همان Router از `app.router` در دسترس‌اند. وقتی Router نداده‌اید، هر App مسیریاب جداگانهٔ خودش را می‌سازد. این موضوع برای چند ربات اهمیت دارد؛ برای هر ربات، توکن و فایل offset جداگانه داشته باشید و تنها یک فرایند polling برای آن اجرا کنید.

### اجرای ناهمگام

اگر حلقهٔ رویداد برنامه از قبل در حال اجراست، از `await app.start()` استفاده کنید. `app.run()` برای اجرای مستقل است.

```python
async def main():
    await app.start(timeout=30)
```

هر دو متد polling را شروع می‌کنند و تا توقف آن ادامه می‌دهند. گزینه‌های زیر در هر دو یکسان‌اند:

| پارامتر | معنی |
| --- | --- |
| `timeout=20` | مدت انتظار long polling به ثانیه؛ مقدار مثبت لازم است |
| `offset_store=None` | ذخیره‌ساز اختیاری موقعیت دریافت، مانند SQLiteOffsetStore |
| `on_error=None` | تابع ناهمگام گزارش خطای هندلر، با ورودی شناسهٔ آپدیت و خطا |

در صورت خطای هندلر، polling مانند قبل متوقف می‌شود و موقعیت آپدیت ناموفق تأیید نمی‌شود. اگر webhook فعال باشد، polling آغاز نخواهد شد. [جزئیات polling، retry و مدیریت خطا](updates.md).

### پردازش تک‌آپدیت و مدیریت کلاینت

برای آزمایش آفلاین یا برنامه‌ای که آپدیت را از webhook دریافت می‌کند، `await app.dispatch(payload, username="MyBot")` فقط همان آپدیت را به Router می‌دهد و خودش polling را شروع نمی‌کند. تشخیص فرمان‌هایی مثل `/start@MyBot` در این حالت به username داده‌شده وابسته است.

اگر به‌جای دیکشنری، یک `Update` آماده می‌دهید، پیام تازه، پیام ویرایش‌شده، callback و درخواست پیش‌پرداخت آن باید متعلق به **همان شیء Bot** باشند؛ حتی دو شیء Bot با توکن یکسان، یکی نیستند. در غیر این صورت پیش از اجرای هندلر، `ValueError` می‌گیرید. در برنامهٔ چندبازویی، دادهٔ ورودی هر بازو را فقط به App همان بازو بدهید.

در هندلر پیام تازه، ویرایش و callback، `message.update_id` یا `callback.update_id` شمارهٔ رویداد دریافتی از بله است (نه شمارهٔ پیام). می‌توانید این شماره را **برای هر بازو جداگانه** کنار نتیجهٔ پردازش ذخیره کنید تا دریافت دوبارهٔ همان رویداد را بشناسید. این شماره هنگام خواندن دادهٔ ورودی با `Update.from_dict` تعیین می‌شود؛ پیام تازهٔ ارسال‌شده، پیام نقل‌شدهٔ داخل callback، یا پیامی که جداگانه ساخته‌اید، به‌طور پیش‌فرض `None` دارد.

`app.run()` و `await app.start()` هنگام خروج یا خطا کلاینت HTTP **متعلق به Bot** را می‌بندند. اگر خودتان کلاینت HTTP را تزریق کرده‌اید، مالکیت و بستن آن با شماست. برای اجرای دستی/وب‌هوک، وقتی کار برنامه به پایان رسید `await app.aclose()` را فراخوانی کنید؛ این متد هم تنها کلاینت متعلق به Bot را می‌بندد. یک Bot با کلاینت بسته‌شده را دوباره به اجرا نگذارید؛ برای شروع جدید App تازه بسازید.

## مرجع سریع

| امضا | کاربرد |
| --- | --- |
| `App(bot, *, router=None)` | استفاده از کلاینت Bot و Router اختیاری موجود |
| `App.from_env(variable="BALE_BOT_TOKEN", *, http_client=None, router=None)` | ساخت از محیط، با کلاینت HTTP و Router اختیاری؛ نمونهٔ App برمی‌گرداند |
| `app.bot` و `app.router` | دسترسی مستقیم به اجزای اصلی |
| `app.describe_routes(*, include_callback_data=False)` | [گزارش فقط‌خواندنی مسیرها](routing.md#route-manifest)، بدون اجرا |
| `app.include_router(router)` | کپی مسیرهای یک بخش تنظیم‌شده؛ خطا در صورت تداخل، بدون ثبت ناقص |
| `app.on_pre_checkout_query` | ثبت هندلر مستقل پیش‌پرداخت؛ هیچ تصمیم موافق یا مخالف خودکار نیست |
| `app.command(name, *, aliases=(), filter=None)` | ثبت فرمان |
| `app.on_message` یا `app.on_message(filter)` | ثبت هندلر عمومی یا شرطی پیام |
| `app.on_edited_message` یا `app.on_edited_message(filter)` | ثبت هندلر عمومی یا شرطی برای پیام ویرایش‌شده |
| `app.callback(data)` | ثبت هندلر callback مشخص |
| `app.on_callback` | ثبت هندلر عمومی callback |
| `app.run(*, offset_store=None, timeout=20, on_error=None)` | اجرای مستقل polling |
| `await app.start(*, offset_store=None, timeout=20, on_error=None)` | اجرای polling در محیط async |
| `await app.dispatch(update, *, username=None)` | پردازش یک Update یا دیکشنری |
| `await app.aclose()` | بستن کلاینت HTTP متعلق به Bot |

## مهاجرت از Bot و Router

استفادهٔ مستقیم از `Router()`، `Bot()` و `run_polling()` همچنان پشتیبانی می‌شود؛ برای کد موجود لازم نیست هیچ‌چیز تغییر کنید. اگر می‌خواهید ورودی برنامه کوتاه‌تر شود، این جابه‌جایی کافی است:

**قبل:**

```python
router = bt.Router()
bot = bt.Bot.from_env()
# ثبت هندلرها با router.command و غیره
bt.run_polling(bot, router)
```

**بعد:**

```python
app = bt.App.from_env()
# ثبت هندلرها با app.command و غیره
app.run()
```

برای شناخت مفاهیم و تفاوت اجزا، [مفاهیم پایه](concepts.md) را بخوانید. برای تست بدون توکن واقعی، [راهنمای تست آفلاین](testing.md) را ببینید.
