# پیام‌ها و مسیریابی

روی یک Router می‌توانید فرمان‌های مختلف و یک هندلر عمومی پیام ثبت کنید. هندلر پیام و فرمان هر دو یک `Message` می‌گیرند.

```python
import batoon as bt

router = bt.Router()


@router.command("where")
async def where(message: bt.Message):
    await message.reply(f"شناسهٔ گفتگو: {message.chat.id}")


@router.on_message
async def echo(message: bt.Message):
    if message.text is not None:
        await message.reply(message.text)
```

فرمان را در دکوراتور بدون `/` بنویسید. نام فرمان به بزرگی حروف حساس نیست. متن کامل در `message.text` و آرگومان‌ها در `message.command_args` در دسترس‌اند. ثبت دوبارهٔ همان نام فرمان، هندلر آن را جایگزین می‌کند.

اگر فرمان ثبت شده و شرط‌هایش برقرار باشند، همان هندلر اجرا می‌شود. در غیر این صورت، Router فیلترهای پیام را به‌ترتیب ثبت بررسی می‌کند. **اولین فیلتر منطبق** برنده است؛ فقط وقتی هیچ فیلتری منطبق نباشد، هندلر عمومیِ بدون فیلتر اجرا می‌شود، اگر آن را ثبت کرده باشید. [تمرین آفلاین ترتیب اجرا](#routing-order-demo) این حالت‌ها را کنار هم نشان می‌دهد.

فرم `/where@MyBot` فقط با نام کاربری همان بازو (بدون توجه به بزرگی حروف) به هندلر فرمان می‌رسد. polling این نام را با `get_me()` می‌گیرد. موقع dispatch دستی، نام کاربری خود بازو را بدون `@`، فاصله یا نشانی کامل در `username=` بدهید؛ این روش هویت را از شبکه نمی‌گیرد. اگر نام کاربری را ندارید یا اشتباه وارد کنید، فرمان منشن‌دار به هندلر فرمان نمی‌رسد، اما هنوز ممکن است فیلتر پیام یا هندلر عمومی آن را بگیرد. فرمان بدون مقصد را `/where` بنویسید، نه `/where@`.

<a id="routing-order-demo"></a>

## تمرین آفلاین: کدام هندلر پیام را می‌گیرد؟

قرار است `/help` فقط در گفتگوی خصوصی پاسخ ویژه بدهد. برای پیام عادی هم می‌خواهیم اگر متن «نصب» **یا** «راهنما» باشد **و** گفتگو خصوصی باشد، پیام به بخش راهنما برود. بنویسید `(a | b) & c`: پرانتز باعث می‌شود شرط خصوصی برای هر دو واژه اعمال شود. از `and` و `or` پایتون برای ترکیب فیلترها استفاده نکنید.

این فایل را با نام `offline_routing.py` کنار `.venv` ذخیره کنید و با `.\.venv\Scripts\python.exe offline_routing.py` در PowerShell یا `./.venv/bin/python offline_routing.py` در Bash اجرا کنید. همهٔ پیام‌ها ساختگی‌اند؛ نیازی به توکن یا اتصال به بله نیست.

```python
import asyncio
import json

import batoon as bt
import httpx

router = bt.Router()
f = bt.filters
private = f.chat_type("private")
help_words = (f.text("نصب") | f.text("راهنما")) & private


@router.command("help", filter=private)
async def command_help(message: bt.Message):
    await message.reply("فرمان راهنما")


@router.on_message(help_words)
async def text_help(message: bt.Message):
    await message.reply("راهنمای متنی")


@router.on_message(f.text)
async def other_text(message: bt.Message):
    await message.reply("متن عمومی")


@router.on_message
async def fallback(message: bt.Message):
    await message.reply("پیام بی‌متن")


async def demo():
    sent = []

    def fake_bale(request):
        assert request.url.path.endswith("/sendMessage")
        reply = json.loads(request.content)
        sent.append(reply)
        print(reply["text"])
        return httpx.Response(200, json={"ok": True, "result": {
            "message_id": 99, "chat": {"id": reply["chat_id"]}, "text": reply["text"],
        }})

    inputs = (("private", "/help"), ("group", "/help"), ("private", "نصب"),
              ("private", "راهنما"), ("group", "راهنما"), ("group", None))
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake_bale), trust_env=False) as http:
        bot = bt.Bot("SYNTHETIC_ONLY", http_client=http)
        for uid, (kind, text) in enumerate(inputs, 1):
            chat = {"id": 42 if kind == "private" else -42, "type": kind}
            message = {"message_id": uid, "chat": chat}
            if text is not None:
                message["text"] = text
            await router.dispatch(bot, {"update_id": uid, "message": message})
    return sent


if __name__ == "__main__":
    asyncio.run(demo())
```

```text
فرمان راهنما
متن عمومی
راهنمای متنی
راهنمای متنی
متن عمومی
پیام بی‌متن
```

در گروه، شرط فرمان `/help` رد می‌شود، اما پیام هنوز متن است و به هندلر «متن عمومی» می‌رسد. اگر می‌خواهید آنجا اصلاً پاسخی ندهید، خود هندلر عمومی هم باید آن مورد را رد کند. برای دیدن اثر ترتیب، بخش ثبت `other_text` را بالاتر از `text_help` بگذارید؛ در این صورت «نصب» و «راهنما» در گفتگوی خصوصی هم به «متن عمومی» می‌روند. برگشتن از اولین هندلرِ منطبق، حتی بدون پاسخ، Router را به فیلتر بعدی نمی‌فرستد. [راهنمای فیلترها](filters.md)

اگر به `on_message()` یا `on_edited_message()` خودِ تابع سازندهٔ فیلتر را بدهید، مثلاً `f.chat_type` به‌جای `f.chat_type("private")`، همان موقع `TypeError` می‌گیرید و هندلرهای ثبت‌شده تغییر نمی‌کنند. `partial(f.regex, max_length=80)` هم هنوز سازنده است؛ اول آن را با الگو فراخوانی کنید و نتیجه را بدهید. فیلترهای آماده مثل `f.text` را بدون پرانتز بدهید. این قاعده روی App و Router یکسان است.

<a id="router-composition"></a>

## تقسیم هندلرها بین چند فایل

وقتی بازو بزرگ‌تر می‌شود، لازم نیست همهٔ فرمان‌ها در یک فایل باشند. مثلاً فایل `support.py` فقط هندلرهای بخش پشتیبانی را روی روتر خودش ثبت می‌کند:

```python
# support.py
import batoon as bt

support = bt.Router()


@support.command("support", aliases=("helpdesk",))
async def support_info(message: bt.Message):
    await message.reply("سؤالت را بنویس.")
```

آن را در فایل اصلی `bot.py` کنار هندلرهای برنامه قرار دهید:

```python
# bot.py
import batoon as bt
from support import support

app = bt.App.from_env()
app.include_router(support)
app.run()
```

اگر به‌جای App مستقیماً Router می‌سازید، همین کار را با `main_router.include_router(support)` انجام دهید. هر دو متد همگام‌اند (به `await` نیاز ندارند) و مقدار `None` برمی‌گردانند. اول ثبت هندلرها را در هر بخش تمام کنید، بعد بخش‌ها را به ترتیب دلخواه اضافه کنید و سپس polling یا webhook را راه بیندازید.

- **کپی در زمان اضافه‌کردن:** مسیرهایی که همین حالا در بخش ثبت شده‌اند به مقصد اضافه می‌شوند. ثبت بعدی در فایل مبدأ، مسیرهای مقصد را تغییر نمی‌دهد و برعکس. این کپی شامل خود تابع‌ها و شرط‌های موجود است؛ دادهٔ مشترکی که تابع شما استفاده می‌کند جداگانه کپی نمی‌شود. می‌توانید یک بخش را در دو App مستقل استفاده کنید.
- **ترتیب اجرا:** فرمان بر فیلتر پیام اولویت دارد. در callback ابتدا کلید دقیق، سپس [گروه با مقدار غیرخالی](callbacks.md#callback-groups) و در آخر هندلر عمومی بررسی می‌شود. فیلترهای پیام تازه و ویرایش‌شده جدا هستند؛ در هر دسته، فیلترهای قبلی پیش از فیلترهای بخش تازه بررسی می‌شوند. در زمان بررسی پیام فقط اولین فیلتر منطبق اجرا می‌شود. Batoon هم‌پوشانی شرط‌ها را حدس نمی‌زند؛ شرط خاص‌تر را جلوتر ثبت یا اضافه کنید.
- **تداخل:** نام فرمان و نام جایگزین بدون توجه به بزرگی حروف بررسی می‌شوند. کلیدهای دقیق callback و نام گروه‌های callback هرکدام در دستهٔ خود و با حساسیت به بزرگی حروف بررسی می‌شوند. برای هر دسته فقط یک هندلر عمومی می‌تواند وجود داشته باشد: پیام تازه، ویرایش و callback. اگر این مسیرها تداخل داشته باشند، یا یک بخش را مستقیم یا از راه چند زیرمجموعه دوبار به همان ترکیب اضافه کنید، `ValueError` می‌گیرید و هیچ مسیری از آن بخش اضافه نمی‌شود. مثلاً هر بخش منوی مستقل می‌تواند گروه جداگانه‌ای مثل `item` یا `support` داشته باشد. اگر دو بخش هر دو گروه `item` را ثبت کرده باشند، حتی سایر مسیرهای بخش دوم هم اضافه نمی‌شوند. کلید دقیق `item:17` و گروه `item` با هم تداخل ثبت ندارند؛ در اجرا کلید دقیق برنده است. ثبت دوبارهٔ مستقیم با دکوراتورها همچنان آخرین هندلر همان کلید یا گروه را جایگزین می‌کند.

### پیش‌نمایش تداخل قبل از اضافه کردن یک بخش

`app.include_conflicts(support)` یا `main_router.include_conflicts(support)` قبل از ادغام، تداخل‌ها را به‌ترتیب رسیدگی گزارش می‌کند؛ اگر تداخلی نباشد، نتیجه `()` است. هر مورد `kind` و `count` دارد. مثلاً اگر ماژول پشتیبانی هم یک نام جایگزینِ فرمان و هم دو کلید دقیق callback را با برنامهٔ اصلی مشترک داشته باشد، مورد `command` با تعداد ۱ و مورد `callback` با تعداد ۲ می‌بینید. حالا می‌توانید هر دو تداخل را پیش از اضافه کردن بخش اصلاح کنید.

به‌طور پیش‌فرض فقط نوع و تعداد را می‌بینید. برای دیدن نام‌های فرمانِ متداخل در بررسی محلی، `include_command_names=True` بدهید و `command_names` را بخوانید؛ کلید یا نام گروه callback در هیچ حالت برنمی‌گردد. `source` یعنی یک یا چند بخش تکراری از راه ترکیب‌های تو‌در‌تو به مقصد رسیده‌اند و `self` یعنی همان Router را خواسته‌اید به خودش اضافه کنید.

این گزارش چیزی را اضافه نمی‌کند، فیلتر یا هندلر اجرا نمی‌کند و هم‌پوشانی احتمالیِ شرط‌ها را حدس نمی‌زند. بعد از هر تغییر در مسیرها می‌توانید دوباره آن را بخوانید. `include_router()` همچنان پیش از تغییر تنظیمات، در صورت وجود تداخل روی اولین مورد خطا می‌دهد.

<a id="route-manifest"></a>

در خروجی JSON، `pre_checkout.has_handler` فقط نشان می‌دهد هندلر اختیاری پیش‌پرداخت وجود دارد؛ دادهٔ پرداخت، هویت یا خود هندلر گزارش نمی‌شود. این وضعیت به‌خودی‌خود هیچ پاسخ مالی نمی‌فرستد.

## دیدن فهرست مسیرها بدون اجرای بازو

بعد از ثبت یا [ترکیب بخش‌ها](#router-composition)، `app.describe_routes()` یک تصویر خواندنی از مسیرهای **همین لحظه** به شکل `RouteManifest` می‌دهد. اگر مستقیماً با روتر کار می‌کنید، `router.describe_routes()` همان کار را انجام می‌دهد. هیچ پیام یا درخواستی ارسال نمی‌شود و هیچ هندلر یا فیلتری اجرا نمی‌شود.

```python
# بعد از ثبت یا ترکیب هندلرها:
manifest = app.describe_routes()
for route in manifest.commands:
    print(route.name, route.alias_of, route.has_filter)

data = manifest.to_dict()  # برای نمایش در ابزار محلی یا ذخیره به‌صورت JSON
```

| بخش | معنی |
| --- | --- |
| `commands` | تمام نام‌های فرمان قابل تطبیق، به ترتیب ثبت نخستین هر نام؛ نام‌ها به حروف کوچکِ قابل مقایسه تبدیل شده‌اند. `has_filter` فقط می‌گوید فرمان شرط دارد یا نه. |
| `messages`، `edited_messages` | مسیرهای پیام تازه و ویرایش جدا هستند. `filter_positions` شماره‌های ۱، ۲ و … به ترتیب بررسی شرط‌هاست؛ اسم یا محتوای شرط را نشان نمی‌دهد. `has_fallback` مشخص می‌کند هندلر عمومی وجود دارد یا نه. |
| `callbacks` | `count` تعداد مسیرهای دقیق و `has_fallback` وجود هندلر عمومی را نشان می‌دهد. `group_count` تعداد گروه‌هاست؛ اگر صفر باشد، کلید آن در JSON نمی‌آید. نام گروه‌ها در گزارش نمی‌آید. |

`route.alias_of` نام اصلی فرمان هنگام ثبت **همان نام جایگزین** است. اگر بعدها نام اصلی را مستقیم دوباره ثبت کرده‌اید، لزوماً نام اصلی و نام جایگزین به یک تابع نمی‌رسند؛ هر نام آخرین ثبت مستقل خودش را نگه می‌دارد. اگر یک نام جایگزین را به‌شکل نام اصلی دوباره ثبت کنید، `alias_of` آن `None` می‌شود.

برای بررسی دادهٔ دقیق callback **فقط در ابزار قابل اعتماد محلی**، از `app.describe_routes(include_callback_data=True)` استفاده کنید. فقط کلیدهای دقیق، به‌ترتیب ثبت نخستین و با حروف اصلی برمی‌گردند؛ این گزینه نام گروه‌ها را هم آشکار نمی‌کند. مقدار callback ممکن است شناسهٔ خصوصی یا دادهٔ حساس برنامه داشته باشد. خروجی فعال‌شده را روی وب عمومی، در لاگ یا در گزارش مشترک قرار ندهید. حالت پیش‌فرض `manifest.callbacks.data is None` است و کلید `data` اصلاً در `to_dict()` نمی‌آید. از قرار دادن دادهٔ حساس در خود نام فرمان یا alias هم خودداری کنید.

مدل اصلی تغییرناپذیر و مستقل از روتر است. تغییر مسیرها در آینده فقط در گزارش جدید دیده می‌شود. `to_dict()` هر بار دیکشنری و فهرست تازه می‌سازد و `schema_version=1` دارد. این داده شامل توکن، آپدیت‌های کاربران، کد تابع یا محتوای فیلتر نیست و نمی‌توان با آن یک روتر اجرایی بازسازی کرد.

### آمار مسیرها بدون نشان دادن نام‌ها

`app.route_summary()` یا همین متد روی Router، فقط شمارنده‌ها و وضعیت وجود هندلرهای عمومی را به‌صورت یک تصویر تغییرناپذیر از تنظیمات محلی برمی‌گرداند. مثلاً بعد از اضافه کردن دو ماژول، می‌توانید ببینید چند کلید فرمان، فیلتر پیام یا گروه callback ثبت شده، بدون اینکه نام فرمان، دادهٔ دکمه، نام گروه یا کد هندلر وارد گزارش شود. `summary.to_dict()` برای گزارش شمارنده‌ها یک دیکشنری تازه می‌دهد؛ قالب `describe_routes().to_dict()` تغییر نکرده است.

`included_routers` تعداد Routerهای متمایزِ اضافه‌شده، مستقیم یا تو‌در‌تو، به‌جز خود Router مقصد است. بخش خالی هم اگر اضافه شود در این عدد می‌آید؛ بخش تکراری همان‌طور که در ترکیب توضیح دادیم پذیرفته نمی‌شود. `command_keys` نام‌های اصلی **و** نام‌های جایگزین را می‌شمارد؛ `command_aliases` فقط زیرمجموعهٔ نام‌های جایگزین است. `route_count` مجموع جایگاه‌های ثبت مؤثر است، نه تعداد تابع‌های متمایز: یک تابع با دو نام فرمان، دو جایگاه است. جایگزینی مستقیم همان مسیر، تعداد جایگاه‌های مؤثر را زیاد نمی‌کند.

خواندن آمار چیزی را اجرا نمی‌کند. این گزارش وضعیت محلی ثبت مسیرهاست، نه تأیید اتصال بازو به بله یا رسیدن پیام واقعی.

## دیدن نام فرمان یک پیام، بدون اجرا

`app.command_route_for(message, username="MyBot")` (یا همین متد روی Router) مسیر فرمانی را که **نامش** ثبت شده پیدا می‌کند. مثلاً اگر `find` نام جایگزین `search` باشد، برای `/FiNd@MYBOT shoes` مقدار `CommandRoute(name="find", alias_of="search", ...)` می‌گیرید. برای متن عادی، نام ناشناخته یا منشن بازوی دیگر، نتیجه `None` است.

این فقط توضیح مسیر بر اساس متن است: فیلتر و هندلر اجرا نمی‌شوند، به بله درخواست نمی‌زند و اجازهٔ کاربر را تأیید نمی‌کند. `has_filter` می‌گوید مسیر شرط دارد، نه اینکه شرط برقرار است. اگر فرمان منشن دارد، نام کاربری خود بازو را بدون `@` بدهید.

## پیش‌نمایش مسیر انتخاب‌شده برای یک پیام نمونه

`app.message_route_for(message, username="MyBot")` و همین متد روی Router، انتخابی را که واقعاً برای پیام انجام می‌شود نشان می‌دهند: نخست فرمان، بعد اولین فیلتر منطبق و در آخر هندلر عمومی. اگر هیچ مسیری نباشد، نتیجه `None` است. در نتیجهٔ `MessageRoute`، مقدار `kind` یکی از `"command"`، `"filtered"` یا `"fallback"` است. برای فرمان، `route.command` نام (و در صورت وجود نام جایگزین) را دارد. برای مسیر فیلترشده، `route.filter_position` شمارهٔ فیلتر در ترتیب ثبت است و از ۱ شروع می‌شود.

مثلاً اگر `/help` فقط برای گفتگوی خصوصی ثبت شده باشد، پیش‌نمایش همان پیام در گروه می‌تواند `"filtered"` و شمارهٔ ۲ نشان بدهد، نه `"command"`. برای بررسی یک **پیام ویرایش‌شده**، `edited=True` بدهید تا فقط فیلترها و هندلر عمومی ویرایش بررسی شوند. App برای بررسی از یک `Message` متعلق به بازوی همان App استفاده می‌کند.

برخلاف `describe_routes()` و `command_route_for()`، این متد واقعاً فیلترهای ثبت‌شده را ارزیابی می‌کند. خود Batoon هیچ هندلری را اجرا نمی‌کند و درخواستی نمی‌فرستد، اما فیلتر سفارشی شما ممکن است اثر جانبی داشته باشد یا خطا بدهد؛ خطای فیلتر پنهان نمی‌شود. برای پیش‌نمایش از فیلترهای قابل اعتماد و ترجیحاً بدون اثر جانبی استفاده کنید. نتیجه نه تضمین می‌کند اجرای بعدی همان مسیر را می‌گیرد و نه مجوز ارسال یا انجام یک عمل است.

در نمایش معمول شیء، نام فرمان و نام جایگزین پنهان است؛ برای دیدن آن‌ها در بررسی محلی، خودِ `route.command` را بخوانید. فیلتر `f.is_command` هم فقط شکل فرمان را بررسی می‌کند. مثلاً `/help@bot:extra` نام کاربری معتبرِ مسیر نیست و با `f.text & ~f.is_command` هنوز می‌تواند به هندلر متن برسد. شکل درستِ فرمان لزوماً به این معنی نیست که فرمان برای همین بازو یا در همین Router ثبت شده است.

## پیش‌نمایش منوی فرمان‌ها

برای فرمانی که می‌خواهید در منوی بله معرفی کنید، در `app.command("help", description="راهنمای بازو")` یا `router.command(...)` توضیح بنویسید. `app.command_menu()` و `router.command_menu()` فهرست محلی `BotCommand` می‌دهند: فقط نام‌های اصلیِ دارای توضیح، نه نام‌های جایگزین. فرمان بی‌توضیح همچنان اجرا می‌شود. ثبت دوبارهٔ یک نام بدون توضیح، آن را از پیش‌نمایش حذف می‌کند.

پیش‌نمایش چیزی را به بله نمی‌فرستد و فیلترها را اجرا نمی‌کند. بعد از مرور فهرست، با `await app.publish_command_menu()` صریحاً همان منوی فعلی Router را بفرستید. در حالت معمول، اگر پیش‌نمایش خالی باشد، این متد `False` برمی‌گرداند و به منوی موجود دست نمی‌زند. فقط اگر عمداً می‌خواهید در صورت خالی بودن پیش‌نمایش، منوی موجود پاک شود، `clear_if_empty=True` بدهید. اگر درخواستی فرستاده شود، نتیجه همان `True` یا `False` پاسخ بله است؛ خطا برمی‌گردد و خودکار تکرار نمی‌شود.

این منو برای همان بازو است و بله آن را هنگام نوشتن `/` در گفتگوی خصوصی پیشنهاد می‌دهد. انتشار یک فهرست غیرخالی **کل منوی قبلی** را جایگزین می‌کند؛ اگر می‌خواهید ورودی‌های دیگری را دستی نگه دارید، صریحاً فهرست کامل را به [`bot.set_my_commands(...)`](client.md) بدهید. توضیح برای کاربران قابل مشاهده است. برای فرمان داخلی یا مخصوص مدیر، فیلتر داشتن باعث پنهان شدن پیشنهاد از منو نمی‌شود؛ اگر نمی‌خواهید فرمان معرفی شود، برایش توضیح منو نگذارید. انتشار یا پاک کردن منو هندلرها و مجوزشان را تغییر نمی‌دهد.

## آرگومان فرمان

`message.command_args` متن بعد از فرمان را یک‌جا برمی‌گرداند. فاصله‌های ابتدا و انتهای آرگومان حذف می‌شوند و فاصله‌های داخل عبارت حفظ می‌شوند. برای فرمان بدون آرگومان یا پیام عادی، خروجی رشتهٔ خالی `""` است.

### گرفتن کد لینک شروع

اگر کاربر لینک `https://ble.ir/my_bot?start=f_a81q` را باز کند، بله پیام `/start f_a81q` را به بازو می‌دهد.

```python
@router.command("start")
async def start(message: bt.Message):
    code = message.command_args
    if not code:
        await message.reply("سلام! اگر لینک داری، از همان لینک وارد شو.")
        return
    await message.reply(f"کد لینک: {code}")
```

کد می‌تواند برای پیدا کردن یک فایل یا سفارش استفاده شود. [مثال ربات اشتراک فایل](examples/file-links.md)

<a id="command-aliases"></a>

### گرفتن عبارت جست‌وجو با نام جایگزین

با `aliases="find"` هر دو فرمان `/search کفش ورزشی` و `/find کفش ورزشی` به یک هندلر می‌رسند و مقدار `query` در هر دو برابر `"کفش ورزشی"` است. در گروه، `/find@MyBot کفش ورزشی` هم به همان هندلر می‌رسد.

```python
@router.command("search", aliases="find")
async def search(message: bt.Message):
    query = message.command_args
    if not query:
        await message.reply("مثال: /search کفش ورزشی")
        return
    await message.reply(f"عبارت جست‌وجو: {query}")
```

نام اصلی و نام‌های جایگزین را بدون `/` بنویسید. برای **یک نام**، `aliases="find"` ساده‌ترین شکل است و «find» را یک نام می‌گیرد، نه حروف جدا. اگر tuple تک‌عضوی می‌نویسید، ویرگول لازم است: `aliases=("find",)`. عبارت `("find")` در پایتون خودِ رشته است، نه tuple. برای **چند نام**، از `aliases=("find", "lookup")` یا `aliases=["find", "lookup"]` استفاده کنید. اگر نام‌ها را در کد تولید می‌کنید، یک iterable از رشته‌ها هم پذیرفته می‌شود.

هنگام اعمال دکوراتور، نام اصلی و تک‌تک نام‌های جایگزین باید رشتهٔ غیرخالیِ یونیکد معتبر، بدون فاصله یا `@` باشند؛ وگرنه `ValueError` می‌گیرید. فاصله شروع آرگومان است و `@` برای نام کاربری بازوی مقصد استفاده می‌شود، پس بخشی از نام ثبت‌شده نیستند. همهٔ نام‌ها پیش از ثبت بررسی می‌شوند: مثلاً در `aliases=["find", "old find"]` حتی نام معتبر اول هم ثبت نمی‌شود و ثبت‌های قبلی دست‌نخورده می‌مانند. تطبیق به بزرگی حروف حساس نیست؛ در یک ثبت معتبر، آخرین ثبت هر نام همچنان جای قبلی را می‌گیرد. نام‌های محلی مثل `راهنما` و `خبر!` همچنان کار می‌کنند؛ قواعد انتشار منوی بله جدا هستند.

### یادداشت آزمایشی: نوع هندلر و پیشنهاد ویرایشگر

در بسته‌ای که فایل `py.typed` دارد، ابزارهای سازگار می‌توانند تعریف نوع‌های خود کتابخانه را بخوانند. در بررسی آزمایشی، نوع تابع، نام آرگومان‌ها و گزینه‌های اختیاری آن پس از ثبت در **App و Router** در این حالت‌ها حفظ شدند:

- فرمان: `command()`.
- پیام تازه و ویرایش‌شده: `on_message` و `on_edited_message`، هم بدون فیلتر و هم با فیلتر.
- دکمه: `callback()` برای کلید دقیق، `callback_group()` برای گروه و `on_callback` برای هندلر عمومی.
- پیش‌پرداخت: `on_pre_checkout_query`؛ این بررسی هیچ درخواست یا تصمیم پرداختی اجرا نمی‌کند.

مثلاً اگر تابع فرمان یک گزینهٔ نام‌دارِ اختیاری به نام `greeting` از نوع `str` داشته باشد، در فراخوانی مستقیم آن تابع در تست، بررسی‌کننده می‌تواند `greeting=123` را خطا بگیرد. Router این گزینه را از فرمان استخراج نمی‌کند؛ فقط دادهٔ معمول رویداد را می‌دهد. به همین شکل، بررسی‌کننده هندلر گروهِ بدون پارامتر `value` یا هندلر پیامِ نامتناسب را رد می‌کند.

با `mypy 2.5.0` دو بررسی جدا انجام شد: `mypy -p batoon` با تنظیمات عادی روی **۱۹ ماژول** بسته، و یک **نمونهٔ مصرف‌کننده** در حالت سخت‌گیرانه بیرون از مخزن با wheel نصب‌شده. این نتیجه به معنی قبولی تمام بسته در حالت سخت‌گیرانه یا تضمین پیشنهاد درست در همهٔ ویرایشگرها نیست. mypy فقط ابزار توسعه است؛ با نصب معمول Batoon نصب نمی‌شود و برای اجرای ربات لازم نیست.

## محدود کردن فرمان با فیلتر

پارامتر `filter=` یک [فیلتر آمادهٔ پیام](filters.md#filter-factories) می‌گیرد. مثلاً `filter=bt.filters.chat_type("private")` درست است؛ دادن خودِ تابع `bt.filters.chat_type` هنگام ثبت فرمان `TypeError` می‌دهد، بدون تغییر مسیرهای قبلی. فیلتر برای نام اصلی و همهٔ نام‌های جایگزین اعمال می‌شود. در این مثال، `/settings` و `/config` فقط برای شناسهٔ مدیر در گفتگوی خصوصی اجرا می‌شوند.

بعد از [نصب Batoon و تنظیم توکن](quickstart.md)، `BALE_ADMIN_ID` را در ترمینال اجرای برنامه روی **شناسهٔ عددیِ کاربر مدیر** بگذارید، نه نام کاربری یا شناسهٔ گفتگو. برای دیدن شناسهٔ حساب خودتان، در گفتگوی خصوصیِ بازوی آزمایشی از [نمونهٔ `/whoami`](#sender-info) استفاده کنید. مقدار نمونهٔ زیر را با شناسهٔ مجاز عوض کنید: PowerShell: `$env:BALE_ADMIN_ID = "123456789"`؛ Bash: `export BALE_ADMIN_ID="123456789"`.

این تنظیم یک فهرست دسترسی در **برنامهٔ شما** است و نقش کسی را در بله تغییر نمی‌دهد. برای کارهایی که به نقش فعلی در گروه وابسته‌اند، [نمونهٔ بررسی نقش گروه](#pin-with-role) را ببینید.

```python
import os

import batoon as bt

router = bt.Router()
f = bt.filters
admin_id = int(os.environ["BALE_ADMIN_ID"])
private_admin = f.chat_type("private") & f.sender_id(admin_id)


@router.command("settings", aliases=("config",), filter=private_admin)
async def settings(message: bt.Message):
    await message.reply("تنظیمات مدیر باز شد.")


bt.run_polling(bt.Bot(os.environ["BALE_BOT_TOKEN"]), router)
```

با حساب مدیر در گفتگوی خصوصی هر دو فرمان را امتحان کنید. اگر همان فرمان را در گروه یا از حساب دیگری بفرستید، هندلر تنظیمات اجرا نمی‌شود. وقتی فیلتر فرمان تطبیق پیدا نکند، Router می‌تواند پیام را طبق ترتیب عادی به هندلرهای پیام بدهد. در این مثال هندلر پیام ثبت نشده، پس ربات پاسخ نمی‌دهد.

<a id="edited-messages"></a>

## دریافت ویرایش یک پیام

گاهی کاربر پیام قبلی را اصلاح می‌کند؛ مثلاً زمان پیشنهادی‌اش را عوض می‌کند. بله در این حالت نسخهٔ جدید همان پیام را در `edited_message` می‌فرستد، نه در `message`. اگر لازم است اصلاح را جداگانه بررسی کنید، قبل از `app.run()` هندلر مخصوص ویرایش را ثبت کنید:

```python
import batoon as bt

app = bt.App.from_env()


@app.on_edited_message(bt.filters.text)
async def review_edit(message: bt.Message):
    await message.reply("اصلاح پیام دریافت شد؛ نسخهٔ جدید را بررسی می‌کنیم.")


app.run()
```

- `@app.on_edited_message`، بدون پرانتز، هندلر عمومی ویرایش‌هاست. اگر مستقیماً از Router استفاده می‌کنید، همین دو شکل با `@router.on_edited_message` در دسترس‌اند.
- در شکل دارای فیلتر، اولین فیلتر منطبق به ترتیب ثبت اجرا می‌شود. اگر هیچ فیلتری منطبق نبود، هندلر عمومی ویرایش، در صورت ثبت، اجرا می‌شود.
- متن ویرایش‌شده حتی اگر شبیه فرمان باشد، باعث اجرای دوبارهٔ `command` یا `on_message` نمی‌شود. اگر هیچ هندلر ویرایشی ثبت نشده باشد، برنامه مثل قبل آن رویداد را پردازش نمی‌کند.
- `message.message_id` شناسهٔ همان پیام است؛ `message.update_id` شناسهٔ رویداد ویرایش است. بله نسخهٔ جدید را می‌فرستد، نه متن قبلی. اگر به مقایسه نیاز دارید، نسخهٔ قبلی را خودتان با شناسهٔ گفتگو و پیام ذخیره کنید.

این هندلر هم در polling و هم در پردازش وب‌هوک با `app.dispatch()` یا `router.dispatch()` کار می‌کند. این مسیر با `message.edit_text()` فرق دارد: یکی خبرِ ویرایش یک پیام ورودی را دریافت می‌کند و دیگری خودش درخواست ویرایش پیام می‌فرستد. [ساختار Update در بله](https://docs.bale.ai/#update).

## پاسخ به پیام

`reply()` به همان پیام پاسخ می‌دهد و اگر پیام شناسهٔ تاپیک داشته باشد، همان تاپیک را پیش‌فرض می‌گیرد. خروجی، مدل پیام ارسال‌شده است.

```python
sent = await message.reply("دریافت شد")
print(sent.message_id, sent.chat.id)
```

پیام‌های بدون متن مثل عکس می‌توانند `message.text == None` داشته باشند. فیلدهای اضافی پاسخ بله از `message.raw` در دسترس‌اند.

## گرفتن پیام اصلی از روی ریپلای

`message.reply_to_message` یک `Message` برای پیام اصلی است. وقتی پیام ریپلای نباشد یا دادهٔ پیام اصلی در آپدیت موجود نباشد، مقدار آن `None` است.

### مثال کامل فرمان /save

بعد از [نصب Batoon و تنظیم توکن](quickstart.md)، کد را در `save_photo.py` ذخیره کنید و با `python save_photo.py` اجرا کنید. در گفتگوی بازو روی یک عکس ریپلای کنید و `/save` بفرستید.

```python
import os
from pathlib import Path

import batoon as bt

router = bt.Router()


@router.command("save", filter=bt.filters.reply_to(bt.filters.photo))
async def save_photo(message: bt.Message):
    original = message.reply_to_message
    if original is None:
        return

    filename = f"{original.chat.id}_{original.message_id}.jpg"
    destination = Path("downloads") / filename
    try:
        saved = await original.download_photo(destination)
    except FileExistsError:
        await message.reply("این عکس قبلاً ذخیره شده.")
    else:
        await message.reply(f"عکس ذخیره شد: {saved.name}")


bt.run_polling(bt.Bot(os.environ["BALE_BOT_TOKEN"]), router)
```

فیلتر `reply_to(photo)` روی پیام اصلی بررسی می‌شود. اگر `/save` بدون ریپلای یا در پاسخ به پیام دیگری مثل متن فرستاده شود، هندلر ذخیره اجرا نمی‌شود. `original.download_photo()` نسخهٔ دارای بیشترین تعداد پیکسل را انتخاب می‌کند و آن را در پوشهٔ `downloads/` ذخیره می‌کند. [راهنمای دانلود عکس](media.md)

## کپی پیام به کانال آرشیو

`await message.copy_to(chat_id)` محتوای پیام را در گفتگوی مقصد کپی می‌کند و شناسهٔ عددی پیام تازه را برمی‌گرداند. بله کپی را روی سرور انجام می‌دهد و فایل روی سیستم بازو دانلود نمی‌شود. پیام کپی‌شده پیوندی به پیام اصلی ندارد. پیام‌های سرویس و رسید پرداخت قابل کپی نیستند. [مستندات copyMessage بله](https://docs.bale.ai/#copymessage)

در مثال زیر بازو باید به پیام اصلی دسترسی داشته باشد و بتواند در کانال آرشیو پیام بفرستد. پس از [تنظیم توکن](quickstart.md)، `BALE_ADMIN_ID` را روی شناسهٔ عددی مدیر و `BALE_ARCHIVE_CHAT` را روی شناسهٔ عددی یا نام کاربری کانال مثل `@my_archive` بگذارید.

```python
import os

import batoon as bt

router = bt.Router()
admin = bt.filters.sender_id(int(os.environ["BALE_ADMIN_ID"]))
archive = os.environ["BALE_ARCHIVE_CHAT"]
archive_chat_id = archive if archive.startswith("@") else int(archive)


@router.command("archive", filter=admin)
async def archive_reply(message: bt.Message):
    original = message.reply_to_message
    if original is None:
        await message.reply("روی پیام موردنظر ریپلای کن و /archive بفرست.")
        return

    new_id = await original.copy_to(archive_chat_id)
    await message.reply(f"پیام در کانال آرشیو کپی شد. شناسه: {new_id}")


bt.run_polling(bt.Bot(os.environ["BALE_BOT_TOKEN"]), router)
```

کد را اجرا کنید. در گفتگویی که بازو پیام فرمان را دریافت می‌کند، با حساب مدیر روی پیام موردنظر ریپلای کنید و `/archive` بفرستید. اگر فقط شناسه‌های مبدأ را دارید، از `await bot.copy_message(archive_chat_id, source_chat_id, source_message_id)` استفاده کنید.

## فوروارد پیام به گروه مدیران

برای انتخاب بین فوروارد و کپی، به اطلاعات مبدأ و خروجی موردنیاز نگاه کنید.

| متد | رفتار در مقصد | خروجی |
| --- | --- | --- |
| `await message.forward_to(chat_id)` | پیام فورواردشده است و بله می‌تواند اطلاعات مبدأ را نمایش دهد | مدل `Message` پیام فورواردشده |
| `await message.copy_to(chat_id)` | یک کپی مستقل در گفتگو، بدون پیوند به پیام اصلی | شناسهٔ عددی پیام کپی‌شده |

هر دو روی سرور بله انجام می‌شوند. [مستندات فوروارد بله](https://docs.bale.ai/#forwardmessage) · [مستندات کپی بله](https://docs.bale.ai/#copymessage)

### مثال کامل فرمان /report

پس از [تنظیم توکن](quickstart.md)، `BALE_MOD_CHAT_ID` را روی شناسهٔ عددی گروه مدیران بگذارید. بازو باید بتواند در آن گروه پیام بفرستد و به پیام اصلی هم دسترسی داشته باشد. روی پیام موردنظر ریپلای کنید و `/report` بفرستید.

```python
import os

import batoon as bt

router = bt.Router()
moderators_chat_id = int(os.environ["BALE_MOD_CHAT_ID"])


@router.command("report")
async def report(message: bt.Message):
    original = message.reply_to_message
    if original is None:
        await message.reply("روی پیام موردنظر ریپلای کن و /report بفرست.")
        return

    forwarded = await original.forward_to(moderators_chat_id)
    await message.reply(f"پیام به گروه مدیران فرستاده شد. شناسه: {forwarded.message_id}")


bt.run_polling(bt.Bot(os.environ["BALE_BOT_TOKEN"]), router)
```

اگر شناسه‌های مبدأ را از قبل دارید، از `await bot.forward_message(moderators_chat_id, source_chat_id, source_message_id)` استفاده کنید.

## حذف پیام با ریپلای مدیر

`await message.delete()` همان پیام را حذف می‌کند و نتیجهٔ بولی بله را برمی‌گرداند. برای حذف پیام اصلی یک ریپلای، متد را روی `message.reply_to_message` اجرا کنید.

برای حذف پیام دیگران در گروه، بازو باید مدیر همان گروه باشد. در کانال، بازو به مجوز `can_delete_messages` نیاز دارد. طبق مستندات بله، پیام باید کمتر از ۴۸ ساعت قبل ارسال شده باشد. در گفتگوی خصوصی، بازو می‌تواند پیام‌های ورودی و خروجی را حذف کند. [مجوزها و محدودیت‌های deleteMessage](https://docs.bale.ai/#deletemessage)

### مثال کامل فرمان /delete

بعد از [تنظیم توکن](quickstart.md)، `BALE_ADMIN_ID` را روی شناسهٔ عددی مدیر و `BALE_MOD_CHAT_ID` را روی شناسهٔ عددی گروه مدیریت‌شده بگذارید. این دو مقدار تعیین می‌کنند چه کسی و در کدام گروه می‌تواند فرمان را اجرا کند. دسترسی حذف خود بازو را هم در تنظیمات گروه بررسی کنید.

```python
import os

import batoon as bt

router = bt.Router()
admin_id = int(os.environ["BALE_ADMIN_ID"])
moderated_chat_id = int(os.environ["BALE_MOD_CHAT_ID"])
admin_in_group = bt.filters.sender_id(admin_id) & bt.filters.chat_type("group")


@router.command("delete", filter=admin_in_group)
async def delete_reply(message: bt.Message):
    if message.chat.id != moderated_chat_id:
        return

    original = message.reply_to_message
    if original is None or original.chat.id != message.chat.id:
        await message.reply("روی یک پیام در همین گروه ریپلای کن و /delete بفرست.")
        return

    try:
        deleted = await original.delete()
    except bt.APIError:
        await message.reply("بله حذف پیام را نپذیرفت. مجوز بازو و زمان پیام را بررسی کن.")
        return

    if deleted:
        await message.reply("پیام اصلی حذف شد.")
    else:
        await message.reply("حذف پیام تأیید نشد.")


bt.run_polling(bt.Bot(os.environ["BALE_BOT_TOKEN"]), router)
```

کد را اجرا کنید. در همان گروه با حساب مدیر روی پیام موردنظر ریپلای کنید و `/delete` بفرستید. اگر فقط شناسه‌های گفتگو و پیام را دارید، از `await bot.delete_message(chat_id, message_id)` استفاده کنید.

## سنجاق کردن پیام با ریپلای مدیر

`await message.pin()` پیام را سنجاق می‌کند و سنجاق‌های قبلی را حفظ می‌کند. `await message.unpin()` فقط سنجاق همین پیام را برمی‌دارد. هر دو نتیجهٔ بولی بله را برمی‌گردانند.

در گروه یا کانال، بازو باید مدیر همان گفتگو باشد و دسترسی `can_pin_messages` داشته باشد. اجازهٔ اجرای فرمان توسط کاربر و مجوز سنجاق‌کردن برای خود بازو جداگانه بررسی می‌شوند. [سنجاق پیام در بله](https://docs.bale.ai/#pinchatmessage) · [برداشتن سنجاق در بله](https://docs.bale.ai/#unpinchatmessage)

<a id="pin-with-role"></a>

### مثال کامل فرمان‌های /pin و /unpin

برای این نمونه از گروه آزمایشی و دادهٔ غیرواقعی استفاده کنید. پس از [تنظیم توکن](quickstart.md)، `BALE_MOD_CHAT_ID` را در ترمینال اجرای برنامه روی **شناسهٔ عددی همان گروه** بگذارید. آن را می‌توانید با فرمان `/where` از ابتدای همین صفحه در گروه آزمایشی ببینید. مقدار نمونه را عوض کنید: PowerShell: `$env:BALE_MOD_CHAT_ID = "-123456789"`؛ Bash: `export BALE_MOD_CHAT_ID="-123456789"`. این مقدار شناسهٔ گروه است، نه شناسهٔ مدیر. در همان گروه، روی یک پیام آزمایشی ریپلای کنید و `/pin` یا `/unpin` بفرستید. بازو برای هر فرمان، نقش فعلی فرستنده را از بله می‌پرسد. مالک گروه اجازه دارد. مدیر هم در صورتی اجازه دارد که `can_pin_messages` برابر `True` باشد. خود بازو همچنان باید در گروه مدیر باشد و مجوز سنجاق داشته باشد. [مستندات getChatMember بله](https://docs.bale.ai/#getchatmember)

```python
import os

import batoon as bt

router = bt.Router()
moderated_chat_id = int(os.environ["BALE_MOD_CHAT_ID"])
f = bt.filters
moderated_group = f.chat_id(moderated_chat_id) & f.chat_type("group") & f.has_sender


async def change_pin(message: bt.Message, *, pin: bool):
    original = message.reply_to_message
    if original is None or original.chat.id != message.chat.id:
        await message.reply("روی یک پیام در همین گروه ریپلای کن.")
        return

    sender = message.sender
    if sender is None:
        return

    try:
        member = await bot.get_chat_member(message.chat.id, sender.id)
    except bt.BatoonError:
        await message.reply("بررسی نقش و مجوز شما ممکن نشد.")
        return

    if member.status != "creator" and (
        member.status != "administrator" or member.can_pin_messages is not True
    ):
        await message.reply("اجازهٔ مدیریت سنجاق‌های گروه را نداری.")
        return

    try:
        succeeded = await original.pin() if pin else await original.unpin()
    except bt.APIError:
        await message.reply("بله درخواست را نپذیرفت. مجوز سنجاق بازو را بررسی کن.")
        return

    if succeeded:
        await message.reply("پیام سنجاق شد." if pin else "سنجاق پیام برداشته شد.")
    else:
        await message.reply("بله انجام عملیات را تأیید نکرد.")


@router.command("pin", filter=moderated_group)
async def pin_reply(message: bt.Message):
    await change_pin(message, pin=True)


@router.command("unpin", filter=moderated_group)
async def unpin_reply(message: bt.Message):
    await change_pin(message, pin=False)


bot = bt.Bot(os.environ["BALE_BOT_TOKEN"])
bt.run_polling(bot, router)
```

`f.chat_id(moderated_chat_id)` هر دو فرمان را به گروه مشخص‌شده محدود می‌کند. در گفتگوهای دیگر هندلر اجرا نمی‌شود و استعلام نقش هم انجام نمی‌شود. اگر فقط شناسه‌های گفتگو و پیام را دارید، از `bot.pin_chat_message(chat_id, message_id)` یا `bot.unpin_chat_message(chat_id, message_id)` استفاده کنید.

<a id="sender-info"></a>

## اطلاعات فرستنده

`message.sender` کاربر فرستنده را به شکل `User` می‌دهد. برای بررسی دسترسی، شناسهٔ عددی `sender.id` را با شناسهٔ مدیر مقایسه کنید. نام و نام کاربری برای نمایش مناسب‌اند.

```python
@router.command("whoami")
async def whoami(message: bt.Message):
    sender = message.sender
    if sender is not None:
        name = sender.first_name or "کاربر"
        await message.reply(f"سلام {name}! شناسهٔ تو {sender.id} است.")
    elif message.sender_chat is not None:
        await message.reply("این پیام از طرف یک گفتگو فرستاده شده.")
```

کانال یا مدیر ناشناس می‌تواند از طرف یک گفتگو پیام بفرستد. در آن حالت `message.sender_chat` اطلاعات گفتگو را دارد و `message.sender` برابر `None` است. این کار مانع استفادهٔ اشتباهی از حساب ساختگی می‌شود که بله ممکن است در فیلد خام `from` بفرستد.

اگر فیلد خام `sender_chat` مقدار داشته باشد اما شناسهٔ گفتگو معتبر نباشد، هم `message.sender_chat` و هم `message.sender` برابر `None` هستند. در این حالت، از `from` برای حدس زدن فرستنده استفاده نمی‌شود؛ اطلاعات اصلی همچنان در `message.raw` باقی می‌ماند.

اگر پیام فوروارد شده باشد، `message.forward_from` و `message.forward_from_chat` اطلاعات فرستنده یا گفتگوی **پیام اصلی** را، در صورت وجود، می‌دهند. شناسه و زمان پیام اصلی از `message.forward_from_message_id` و `message.forward_date` در دسترس‌اند. [ساختار پیام در بله](https://docs.bale.ai/#message) · [تمام فیلدهای User](reference.md)

## مدل Update

```python
update = bt.Update.from_dict(bot, payload)
if update.message is not None:
    print(update.message.chat.id)
await router.dispatch(bot, update, username="MyBot")
```

در آپدیت ویرایش، نسخهٔ تازه در `update.edited_message` قرار دارد، نه در `update.message`. برای callback از `update.callback_query` و برای بدنهٔ خام از `update.raw` استفاده کنید. رویدادهای بدون مسیر مخصوص همچنان در دادهٔ خام در دسترس‌اند.
