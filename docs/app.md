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
@app.command("help", aliases="support")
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

`/help` و `/support` به همان تابع می‌رسند. برای یک نام، رشته بدهید؛ برای چند نام، tuple یا list. [مثال نام‌های جایگزین و خطای ثبت](routing.md#command-aliases).

مثل Router، فرمان تطبیق‌یافته در اولویت است؛ سپس اولین فیلتر منطبق و در صورت نبود آن هندلر عمومی پیام بررسی می‌شود. برای callback، ترتیب بررسی این است: کلید دقیق، [گروهِ دکمه](callbacks.md#callback-groups)، سپس هندلر عمومی. مثلاً `@app.callback_group("item")` برای دادهٔ `"item:17"`، خودِ callback و مقدار رشته‌ای `"17"` را به هندلر می‌دهد. [مسیریابی](routing.md)، [فیلترهای پیام](filters.md) و [callback](callbacks.md) جزئیات را توضیح می‌دهند.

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

برای اجرای فایل `bot.py` از ترمینال، `app.run()` مناسب است. اگر حلقهٔ رویداد از قبل در حال اجراست، مثل نوت‌بوک Jupyter یا کد ناهمگام یک سرویس وب، از `await app.start()` استفاده کنید. `app.run()` در همان حلقه با `RuntimeError` راه درست را نشان می‌دهد؛ پیش از ساخت coroutine یا فرستادن درخواست متوقف می‌شود و کلاینت را نمی‌بندد.

```python
async def main():
    await app.start(timeout=30)
```

هر دو متد polling را شروع می‌کنند و تا توقف آن ادامه می‌دهند. گزینه‌های زیر در هر دو یکسان‌اند:

| پارامتر | معنی |
| --- | --- |
| `timeout=20` | مدت انتظار long polling به ثانیه؛ فقط عدد صحیحِ مثبت، مثل `30` |
| `offset_store=None` | ذخیره‌ساز اختیاری موقعیت دریافت، مانند SQLiteOffsetStore |
| `on_error=None` | تابع ناهمگام گزارش خطای هندلر، با ورودی شناسهٔ آپدیت و خطا |

در صورت خطای هندلر، polling مانند قبل متوقف می‌شود و موقعیت آپدیت ناموفق تأیید نمی‌شود. اگر webhook فعال باشد، polling آغاز نخواهد شد. [جزئیات polling، retry و مدیریت خطا](updates.md).

### پردازش تک‌آپدیت و مدیریت کلاینت

برای آزمایش آفلاین یا برنامه‌ای که آپدیت را از webhook دریافت می‌کند، `await app.dispatch(payload, username="MyBot")` فقط همان آپدیت را به Router می‌دهد و خودش polling را شروع نمی‌کند. تشخیص فرمان‌هایی مثل `/start@MyBot` در این حالت به username داده‌شده وابسته است.

در `dispatch` شناسهٔ بالادستی `update_id` باید عدد صحیح نامنفی باشد؛ `0` معتبر است، اما `False` و `"7"` نیستند. دیکشنری خام **پیش از اجرا** با همان قواعد شکل پایهٔ polling بررسی می‌شود. شناسهٔ مفقود، پیامِ بدون شناسهٔ گفتگو، نوع نادرست دادهٔ callback یا چند نوع شناخته‌شدهٔ هم‌زمان با `ValueError` رد می‌شود؛ هیچ هندلری اجرا نمی‌شود. نوع ناشناخته با شناسهٔ معتبر همچنان مجاز است. این بررسی جای احراز درخواست توسط میزبان یا ثبت صریح رسید را نمی‌گیرد.

`Update.from_dict` به‌تنهایی تغییر نکرده است: برای مشاهدهٔ داده می‌تواند یک ویرایش اختیاریِ ناقص را در `raw` حفظ کند ولی `edited_message=None` برگرداند. دادن **همان مدل ساخته‌شده** با شناسهٔ معتبر مانند قبل هندلر ویرایش را اجرا نمی‌کند؛ اما دادن دیکشنری خامِ ویرایش ناقص به `dispatch` خطاست. مدل دستی با `raw={}` لازم نیست شناسه را داخل raw تکرار کند؛ شناسهٔ خود `Update` بررسی می‌شود.

اگر به‌جای دیکشنری، یک `Update` آماده می‌دهید، پیام تازه، پیام ویرایش‌شده، callback و درخواست پیش‌پرداخت آن باید متعلق به **همان شیء Bot** باشند؛ حتی دو شیء Bot با توکن یکسان، یکی نیستند. در غیر این صورت پیش از اجرای هندلر، `ValueError` می‌گیرید. در برنامهٔ چندبازویی، دادهٔ ورودی هر بازو را فقط به App همان بازو بدهید.

در هندلر پیام تازه، ویرایش و callback، `message.update_id` یا `callback.update_id` شمارهٔ رویداد دریافتی از بله است (نه شمارهٔ پیام). می‌توانید این شماره را **برای هر بازو جداگانه** کنار نتیجهٔ پردازش ذخیره کنید تا دریافت دوبارهٔ همان رویداد را بشناسید. این شماره هنگام خواندن دادهٔ ورودی با `Update.from_dict` تعیین می‌شود؛ پیام تازهٔ ارسال‌شده، پیام نقل‌شدهٔ داخل callback، یا پیامی که جداگانه ساخته‌اید، به‌طور پیش‌فرض `None` دارد.

در `app.run()` و `await app.start()`، مقدار `timeout` از نوع نادرست مثل `True`، `2.5` یا `"30"` با `TypeError` رد می‌شود؛ `0` یا عدد صحیح منفی `ValueError` می‌دهد. این بررسی قبل از شروع polling انجام می‌شود: نه درخواست شبکه‌ای فرستاده می‌شود و نه کلاینت بسته می‌شود. پس از اصلاح مقدار، می‌توانید همان App را اجرا کنید.

اگر برنامه وارد چرخهٔ polling شده باشد، `app.run()` و `await app.start()` موقع توقف یا خطای اجرا کلاینت HTTP **متعلق به Bot** را می‌بندند. اگر خودتان کلاینت HTTP را تزریق کرده‌اید، مالکیت و بستن آن با شماست. برای اجرای دستی/وب‌هوک، وقتی کار برنامه به پایان رسید `await app.aclose()` را فراخوانی کنید؛ این متد هم تنها کلاینت متعلق به Bot را می‌بندد. یک Bot با کلاینت بسته‌شده را دوباره به اجرا نگذارید؛ برای شروع جدید App تازه بسازید.

<a id="conversation-state"></a>

## نگه‌داشتن مرحلهٔ گفتگو

اگر کاربر باید کاری را در چند مرحله انجام دهد، `app.state` می‌تواند مرحلهٔ فعلی را بین هندلرها نگه دارد. هیچ پیام یا داده‌ای خودکار ذخیره نمی‌شود؛ خودتان مشخص می‌کنید چه چیزی و چه زمانی نوشته یا پاک شود.

کلید هر وضعیت **جفتِ شناسهٔ عددی گفتگو و کاربر** است. به همین دلیل دو کاربر در یک گروه یا یک کاربر در دو گفتگو وضعیت مشترک ندارند. در هندلر پیام، شناسه‌ها را از `message.chat.id` و `message.sender.id` بگیرید. اگر `message.sender` وجود ندارد (مثل بعضی پیام‌های کانال)، این مسیر را اجرا نکنید. شناسهٔ گروه جایگزین شناسهٔ کاربر نیست.

```python
import batoon as bt

app = bt.App.from_env()


@app.command("topic")
async def choose_topic(message):
    sender = message.sender
    if sender is None:
        return
    await app.state.set(message.chat.id, sender.id, "choose_topic")
    await message.reply("یکی را بفرست: python یا math. برای لغو /cancel را بزن.")


@app.on_message(bt.filters.text)
async def handle_topic(message):
    sender = message.sender
    if sender is None:
        return
    chat_id = message.chat.id
    current = await app.state.get(chat_id, sender.id)
    if current is None or current.state != "choose_topic":
        return
    if message.text not in ("python", "math"):
        return
    await app.state.set(chat_id, sender.id, "topic_selected", data={"topic": message.text})
    await message.reply("موضوع انتخاب شد.")


@app.command("cancel")
async def cancel(message):
    sender = message.sender
    if sender is not None and await app.state.clear(message.chat.id, sender.id):
        await message.reply("وضعیت گفتگو پاک شد.")


app.run()
```

| متد | رفتار |
| --- | --- |
| `await app.state.get(chat_id, user_id)` | `ConversationState` با `.state` و `.data` یا `None` اگر چیزی ذخیره نشده باشد |
| `await app.state.set(chat_id, user_id, state, data=...)` | وضعیت قبلی همان جفت را با یک مرحلهٔ غیرخالی و دادهٔ جدید جایگزین می‌کند. اگر داده ندهید، دادهٔ قبلی با دیکشنری خالی جایگزین می‌شود. |
| `await app.state.clear(chat_id, user_id)` | وضعیت همان جفت را پاک می‌کند. اگر چیزی وجود داشت `True` وگرنه `False` می‌دهد. |

- دادهٔ اختیاری باید دیکشنری با کلیدهای رشته‌ای باشد. مقدارها می‌توانند رشته، عدد متناهی، بولی، `None`، لیست یا دیکشنری‌های مشابه باشند. نام مرحله و همهٔ رشته‌ها و کلیدهای داده باید UTF-8 معتبر باشند. داده‌های دوری، `NaN` و شیءهای پایتون مثل فایل یا `Message` پذیرفته نمی‌شوند. تغییر دادهٔ ورودی یا `.data`ی که از `get` گرفته‌اید، وضعیت ذخیره‌شده را عوض نمی‌کند؛ برای ذخیرهٔ تغییر، دوباره `set` کنید.
- پیش‌فرض، هر App یک `MemoryStateStore` جدا دارد. این حافظه فقط در همان فرایند است و بعد از ساخت برنامهٔ تازه یا راه‌اندازی مجدد باقی نمی‌ماند. پاک‌سازی خودکار و تاریخ انقضا ندارد؛ وضعیت‌های پایان‌یافته را پاک کنید.
- هر عملیاتِ حافظه به‌تنهایی انجام می‌شود و آخرین نوشتنِ کامل برنده است. دنبالهٔ `get` و `set` عملیات واحد نیست؛ اگر چند هندلر هم‌زمان یک وضعیت را تغییر می‌دهند و به شرط‌گذاری یا شمارش دقیق نیاز دارید، خودتان هماهنگی یا ذخیره‌ساز مناسب فراهم کنید.
- برای استفادهٔ پیشرفته، ذخیره‌ساز خودتان را با `App(..., state_store=store)` یا `App.from_env(state_store=store)` بدهید؛ قرارداد آن `bt.StateStore` است. **یک نمونهٔ جدا برای هر بازو استفاده کنید** یا خودتان فضای داده‌ها را جدا کنید. اگر یک ذخیره‌ساز را به چند App بدهید، جفت‌های یکسان بین آنها مشترک می‌شوند؛ Batoon توکن را به کلید اضافه نمی‌کند. توکن، شمارهٔ تلفن و دادهٔ حساس را در وضعیت ذخیره نکنید.

<a id="bound-state"></a>

### استفاده از وضعیت پیام یا دکمه

در هندلر پیام، `app.state_for(message)` وضعیت را به گفتگو و فرستندهٔ پیام وصل می‌کند. در هندلر دکمه، `app.state_for(callback)` گفتگو را از پیام متصل و کاربر را از خودِ کلیک می‌گیرد. این متد چیزی از ذخیره‌ساز نمی‌خواند و چیزی نمی‌نویسد؛ فقط `BoundState` می‌سازد. بعد، `await state.get()`، `await state.set("مرحله", data=...)` و `await state.clear()` را هرجا لازم است اجرا کنید.

```python
@app.command("topic")
async def choose_topic(message: bt.Message):
    if message.sender is None:
        return  # پیام کانال یا مدیر ناشناس ممکن است فرستندهٔ کاربر نداشته باشد.
    state = app.state_for(message)
    await state.set("choose_topic")
    await message.reply("یکی را بفرست: python یا math.")
```

- `Message` یا `CallbackQuery` باید متعلق به **همان شیء Bot** باشد؛ پیام متصل به دکمه هم باید متعلق به همان Bot باشد. Bot دیگری با همان توکن کافی نیست. اگر گفتگو، پیام متصل یا فرستنده/کلیک‌کنندهٔ لازم معتبر نباشد، `ValueError` می‌گیرید؛ وضعیت عمومی یا جایگزین ساخته نمی‌شود.
- کلید گفتگو و کاربر همان لحظه مشخص می‌شود. تغییر بعدی دادهٔ خام پیام آن را عوض نمی‌کند. این ابزار جای بررسی مجوز کاربران را نمی‌گیرد؛ آن را روی پیام دریافتیِ معتبرِ بازوی خود به کار ببرید.
- وضعیت دکمه و پیام همان کاربر در یک گفتگو مشترک است و هر دو از ذخیره‌ساز App استفاده می‌کنند، چه حافظه باشد چه SQLite یا ذخیره‌ساز سفارشی. [نمونهٔ وضعیت دکمه](callbacks.md#callback-state)

<a id="sqlite-state"></a>

### نگه‌داشتن وضعیت پس از راه‌اندازی مجدد

اگر می‌خواهید کاربر پس از خاموش و روشن شدن برنامه از همان مرحله ادامه دهد، به‌جای حافظه از `SQLiteStateStore` استفاده کنید. همان متدهای `app.state.get`، `set` و `clear` کار می‌کنند.

```python
from pathlib import Path

import batoon as bt

store = bt.SQLiteStateStore(Path("support-state.sqlite3"), project_key="support-bot")
app = bt.App.from_env(state_store=store)
# هندلرها را مثل مثال بالا ثبت کنید، سپس app.run() را اجرا کنید.
```

- مسیر فایل و `project_key` را برای راه‌اندازی بعدی ثابت نگه دارید. فایل و جدول مخصوص وضعیت در **اولین عملیات** ایجاد می‌شوند، نه هنگام ساختن store. پوشهٔ مقصد باید از قبل وجود داشته باشد. برای هر بازو یک کلید جدا تعیین کنید، حتی اگر فایل مشترک است. کلید نام کوتاه ثابتی برای پروژه است (۱ تا ۶۴ حرف یا رقم انگلیسی، نقطه، خط تیره یا زیرخط؛ شروع با حرف یا رقم). توکن، شمارهٔ تلفن یا شناسهٔ کاربران را به‌عنوان کلید ندهید.
- وضعیت به جفت شناسهٔ گفتگو و کاربر **در همان پروژه** محدود است. `clear` فقط همان وضعیت را حذف می‌کند. جدول‌های دیگر و موقعیت polling در `SQLiteOffsetStore` دست‌کاری نمی‌شوند. جدول ناسازگار به‌صورت خودکار جایگزین یا مهاجرت داده نمی‌شود.
- فایل محلی را مثل دادهٔ برنامه محافظت کنید. SQLite آن را برایتان رمزگذاری نمی‌کند. فقط دادهٔ لازم برای مرحلهٔ گفتگو را نگه دارید و دادهٔ حساس را در وضعیت ذخیره نکنید. برای بازیابی بعد از از دست رفتن فایل، پشتیبان‌گیری بر عهدهٔ شماست.
- هر نوشتن یا حذف یک عملیات مستقل است. آخرین نوشتنِ ثبت‌شده باقی می‌ماند؛ `get` و `set` با هم یک تراکنش نیستند. تماس SQLite در یک رشتهٔ جدا انجام می‌شود. اگر انتظارِ عملیات را لغو کنید، درخواستِ شروع‌شده ممکن است همچنان ثبت شود. خواندن بلافاصله بعد از لغو، پایان عملیات قبلی را تضمین نمی‌کند و ممکن است هنوز وضعیت قبلی را نشان دهد. تا نتیجهٔ عملیات مشخص نشده، بر اساس آن خواندن خودکار دوباره ننویسید؛ ابتدا پایان عملیات را مشخص کنید یا وضعیت را با منطق برنامه تطبیق دهید. [اجرای رشتهٔ جدا در پایتون](https://docs.python.org/3.11/library/asyncio-task.html#asyncio.to_thread) · [حدود لغو عملیات شروع‌شده](https://docs.python.org/3.11/library/concurrent.futures.html#concurrent.futures.Future.cancel)

<a id="project-stores"></a>

### تنظیم ذخیره‌سازهای یک پروژه با یک فایل

اگر برای یک بازو هم وضعیت گفتگو و هم پیشرفت دریافت آپدیت‌ها را نگه می‌دارید، `ProjectStores.sqlite(path, project_key=...)` کمک می‌کند هر ذخیره‌ساز از **همان فایل SQLite محلی و همان کلید پروژه** استفاده کند. این فراخوانی فایل را باز یا ایجاد نمی‌کند. فایل و جدول لازم هنگام عملیات ذخیره‌ساز ایجاد می‌شود؛ قبل از آن مسیر یک فایل قابل‌نوشتن با پوشهٔ والد موجود انتخاب کنید.

```python
import batoon as bt

stores = bt.ProjectStores.sqlite("support.sqlite3", project_key="support-bot")
app = bt.App.from_env(state_store=stores.state)
# اگر حالت دریافت بازو polling است، پس از ثبت هندلرها:
app.run(offset_store=stores.offsets)
```

| ویژگی | چه زمانی استفاده می‌شود؟ |
| --- | --- |
| `stores.state` | [نگه‌داشتن مرحلهٔ گفتگو](#conversation-state)، با وصل کردن آن به App یا فراخوانی مستقیم متدهایش |
| `stores.offsets` | [ذخیرهٔ موقعیت polling](updates.md)، فقط وقتی آن را به `offset_store=` می‌دهید |
| `stores.receipts` | [ثبت دستی رسید پردازش وب‌هوک](webhook-receipts.md) در برنامهٔ خودتان؛ به‌صورت خودکار به App یا به وب‌هوک وصل نمی‌شود |

- برای همان بازو **polling یا وب‌هوک** را انتخاب کنید، نه هر دو هم‌زمان. ساخت این شیء هیچ حالتی را فعال نمی‌کند و متدهای سه ذخیره‌ساز یک تراکنش مشترک نیستند.
- برای هر بازو در فایل مشترک یک کلید ثابت و جدا بدهید و در اجراهای بعد همان کلید و مسیر را نگه دارید. کلید باید با حرف یا رقم انگلیسی شروع شود و ۱ تا ۶۴ حرف یا رقم انگلیسی، زیرخط، خط تیره یا نقطه داشته باشد. آن را رمز عبور یا مرز دسترسی حساب نکنید؛ از فایل خصوصی برنامه محافظت کنید و توکن و اطلاعات شخصی را در کلید نگذارید.
- از `SQLiteOffsetStore(path)` قدیمیِ بدون کلید به این روش که بروید، موقعیت قبلی خودکار منتقل نمی‌شود؛ کلید جدید تا پیش از ذخیرهٔ موقعیت خودش خالی است. قبل از جابه‌جایی یک بازوی فعال، موقعیت دریافت و رفتار تحویل مجدد را بررسی کنید. استفادهٔ مستقیم از هر ذخیره‌ساز همچنان به همان شکل ممکن است.

## مرجع سریع

| امضا | کاربرد |
| --- | --- |
| `App(bot, *, router=None, state_store=None)` | استفاده از کلاینت Bot، Router و [ذخیره‌ساز وضعیت](#conversation-state) اختیاری |
| `App.from_env(variable="BALE_BOT_TOKEN", *, http_client=None, router=None, state_store=None)` | ساخت از محیط، با کلاینت HTTP و Router اختیاری؛ نمونهٔ App برمی‌گرداند |
| `app.state_for(message)` یا `app.state_for(callback)` | [وضعیت گفتگو و فرستنده یا کلیک‌کننده](#bound-state)، بدون دسترسی خودکار به ذخیره‌ساز |
| `app.state` | دسترسی به [وضعیت گفتگو](#conversation-state) |
| `app.bot` و `app.router` | دسترسی مستقیم به اجزای اصلی |
| `app.describe_routes(*, include_callback_data=False)` | [گزارش فقط‌خواندنی مسیرها](routing.md#route-manifest)، بدون اجرا |
| `app.include_router(router)` | کپی مسیرهای یک بخش تنظیم‌شده؛ خطا در صورت تداخل، بدون ثبت ناقص |
| `app.on_pre_checkout_query` | ثبت هندلر مستقل پیش‌پرداخت؛ هیچ تصمیم موافق یا مخالف خودکار نیست |
| `app.command(name, *, aliases=(), filter=None)` | ثبت فرمان |
| `app.on_message` یا `app.on_message(filter)` | ثبت هندلر عمومی یا شرطی پیام |
| `app.on_edited_message` یا `app.on_edited_message(filter)` | ثبت هندلر عمومی یا شرطی برای پیام ویرایش‌شده |
| `app.callback(data)` | ثبت هندلر callback مشخص |
| `app.callback_group(namespace)` | ثبت [هندلر گروه](callbacks.md#callback-groups) با ورودی `(callback, value)`؛ بعد از تطبیق دقیق |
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
