# انواع دکمه؛ کیبورد اینلاین و کیبورد پاسخ

کیبورد اینلاین زیر پیام نمایش داده می‌شود. اگر می‌خواهید به‌جای صفحه‌کلید عادیِ گفتگو گزینه‌های قابل انتخاب نشان دهید، از [کیبورد پاسخ](#reply-keyboard) استفاده کنید. برای ساخت منو، اول نوع هر دکمه را انتخاب کنید و بعد دکمه‌ها را در ردیف‌ها بچینید.

## چه دکمه‌ای انتخاب کنم؟

سازندهٔ `bt.InlineButton` را بر اساس کاری که می‌خواهید دکمه انجام دهد انتخاب کنید.

| می‌خواهید کاربر چه کاری انجام دهد؟ | سازنده | وقتی کاربر دکمه را می‌زند |
| --- | --- | --- |
| عملی را در ربات اجرا کند، مثلاً راهنما بگیرد | `bt.InlineButton.callback(text, data)` | مقدار `data` به هندلر callback می‌رسد |
| یک صفحه را باز کند | `bt.InlineButton.link(text, url)` | بله نشانی `url` را باز می‌کند |
| یک متن را کپی کند | `bt.InlineButton.copy_text(text, value)` | مقدار `value` در کلیپ‌بورد کپی می‌شود |
| یک مینی‌اپ را باز کند | `bt.InlineButton.web_app(text, url)` | بله مینی‌اپ را از نشانی HTTPS باز می‌کند |
| یک گزینهٔ غیرفعال را ببیند | `bt.InlineButton.disabled(text)` | دکمه کم‌رنگ است و فشردنش کاری انجام نمی‌دهد |

در همهٔ سازنده‌ها، `text` عنوانی است که کاربر روی دکمه می‌بیند. در دکمهٔ callback، `data` کدی است که خودتان انتخاب می‌کنید و بله آن را در `callback.data` می‌فرستد. از میان این دکمه‌ها، فقط دکمهٔ callback رویداد callback تولید می‌کند. [مرجع دکمهٔ اینلاین بله](https://docs.bale.ai/#inlinekeyboardbutton)

برای جلوگیری از افشای تصادفی داده در لاگ، `repr()` دکمه‌های `InlineButton` و `KeyboardButton` عنوان و داده‌هایی مثل شناسهٔ callback، متن کپی و نشانی را نشان نمی‌دهد. این فقط نمایش محلی شیء است؛ `to_dict()` همچنان دادهٔ کامل را برای ارسال می‌سازد. اگر داده حساس است، خود آن یا دیکشنری دکمه را در لاگ ننویسید. هرچه روی دکمه قرار می‌دهید ممکن است به بله یا کاربر ارسال شود، پس توکن یا رمز روی دکمه نگذارید.

### دادهٔ کوتاه برای دکمهٔ callback

سقف `callback_data` طبق [مرجع بله](https://docs.bale.ai/#inlinekeyboardbutton) **۱ تا ۶۴ بایت UTF-8** است، نه ۶۴ حرف. مثلاً ۳۲ بار حرف «ش» دقیقاً ۶۴ بایت است، ولی ۳۳ بار آن ۶۶ بایت می‌شود. برای دادهٔ دکمه شناسه‌ای کوتاه مثل `item:17` بگذارید و متن توضیح را جدا، در عنوان دکمه یا متن پیام بنویسید.

Batoon هنگام ساخت دکمه، مقدار `callback_data` را بررسی می‌کند. در `InlineButton.callback()` مقدار غیررشته‌ای، از جمله `None`، `TypeError` می‌دهد؛ رشتهٔ خالی، بلندتر از سقف یا غیرقابل‌کدگذاری `ValueError` می‌دهد. در ساخت مستقیم مدل، فیلد اختیاری `callback_data=None` فقط یعنی دکمه از نوع callback نیست. متن پذیرفته‌شده کوتاه یا تغییر داده نمی‌شود. این بررسی محلی مخصوص مدل `InlineButton` است؛ دیکشنری خام `reply_markup` را تغییر نمی‌دهد و به معنی تأیید سرور بله نیست.

### ساخت دکمه برای یک گروه callback

`bt.InlineButton.callback_group("دفتر", "catalog", 17)` دکمه‌ای با دادهٔ `"catalog:17"` می‌سازد. اگر مقدار رشته‌ای مثل `"17:blue"` بدهید، متن پس از اولین دونقطه بدون تغییر می‌ماند. برای مقدار می‌توانید رشتهٔ غیرخالی یا عدد صحیح بدهید؛ `True` و `False` پذیرفته نمی‌شوند. نام گروه باید غیرخالی و بدون دونقطه باشد و دادهٔ کامل، شامل نام و دونقطه، در ۶۴ بایت UTF-8 جا شود.

این متد فقط دکمه را می‌سازد. برای گرفتن کلیک‌ها [هندلر `@router.callback_group("catalog")`](callbacks.md#callback-groups) را جداگانه ثبت کنید. اگر در یک هندلر عمومی فقط می‌خواهید مقدار یک گروه را بخوانید، با `from batoon.keyboard import callback_value` تابع را وارد کنید. `callback_value("catalog:17:blue", namespace="catalog")` مقدار `"17:blue"` را می‌دهد و برای گروه دیگر، دادهٔ ناقص یا رشتهٔ خارج از محدوده، `None` برمی‌گرداند. این بررسی مجوز کاربر یا معتبر بودن شناسهٔ محصول را تأیید نمی‌کند.

### متن دکمهٔ کپی

برای `InlineButton.copy_text()`، متن کپی‌شونده باید یک رشتهٔ معتبر یونیکد با **۱ تا ۲۵۶ نویسه** باشد. برخلاف دادهٔ callback، این سقف برحسب نویسه است، نه بایت: مثلاً ۲۵۶ بار «ش» برای دکمهٔ کپی معتبر است. Batoon هنگام ساخت دکمه، مقدار غیررشته‌ای (از جمله `None`) را با `TypeError` و متن خالی، بیش‌ازحد بلند یا یونیکد نامعتبر را با `ValueError` رد می‌کند. متن معتبر کوتاه یا تغییر داده نمی‌شود؛ این بررسی روی دیکشنری خام `reply_markup` اعمال نمی‌شود. [مرجع دکمهٔ کپی بله](https://docs.bale.ai/#copytextbutton)

<a id="mini-app-url"></a>

### نشانی مینی‌اپ را کامل بنویسید

هر دو سازندهٔ `InlineButton.web_app` و `KeyboardButton.web_app` یک نشانی HTTPS با نام میزبان می‌خواهند. این بررسی هنگام ساخت دکمه انجام می‌شود:

```python
import batoon as bt

inline_app = bt.InlineButton.web_app("فروشگاه", "https://example.com/app")
reply_app = bt.KeyboardButton.web_app("فروشگاه", "https://example.com:8443/app")
```

- نشانی‌هایی مثل `http://example.com/app`، `https:///app`، `https://example.com/my app` و `https://example.com:65536/app` با `ValueError` رد می‌شوند: به‌ترتیب HTTPS نیستند، میزبان ندارند، فاصله دارند یا پورتشان معتبر نیست. نویسه‌های کنترلی هم پذیرفته نمی‌شوند. هر دو `web_app()` برای مقدار غیررشته‌ای مثل `123` یا `None` خطای `TypeError` می‌دهند. اگر `os.getenv(...)` به دلیل نبودن متغیر `None` برگرداند، اول نشانی را تنظیم کنید؛ `web_app(..., None)` دکمهٔ متنی نمی‌سازد. برای دکمهٔ متنی از `KeyboardButton("راهنما")` استفاده کنید. در ساخت مستقیم مدل، فیلد `web_app_url=None` همچنان به معنی نداشتن عملِ مینی‌اپ است.
- Batoon نشانی را کوتاه، اصلاح یا بازنویسی نمی‌کند. این بررسی فقط شکل نشانی را می‌سنجد؛ شبکه، گواهی TLS یا در دسترس بودن صفحه را بررسی نمی‌کند. این قاعده مخصوص دکمهٔ مینی‌اپ است و رفتار لینک عادی `InlineButton.link()` را عوض نمی‌کند.

## رنگ دکمه

به هر دکمهٔ فعال می‌توانید `style=` بدهید. این گزینه ظاهر دکمه را تعیین می‌کند. کاری که دکمه انجام می‌دهد همچنان از نوع آن، مثل لینک یا callback، مشخص می‌شود. بدون `style=`، کلاینت بله ظاهر پیش‌فرض را نشان می‌دهد.

| مقدار | رنگ | کی استفاده کنم؟ |
| --- | --- | --- |
| `"primary"` | سبز فیروزه‌ای بله | برای اقدام اصلی صفحه، مثل «شروع سفارش» |
| `"success"` | سبز تیره | برای تأیید یا ادامه، مثل «تأیید سفارش» |
| `"danger"` | قرمز | برای لغو یا حذف، مثل «لغو سفارش» |

مثلاً در منوی سفارش، شروع را در ردیف اول و تأیید و لغو را کنار هم بگذارید.

```python
keyboard = (
    bt.InlineKeyboard()
    .row(bt.InlineButton.callback("شروع سفارش", "begin", style="primary"))
    .row(
        bt.InlineButton.callback("تأیید سفارش", "confirm", style="success"),
        bt.InlineButton.callback("لغو سفارش", "cancel", style="danger"),
    )
)
await message.reply("سفارش", reply_markup=keyboard)
```

Router دکمه‌ها را با `begin`، `confirm` و `cancel` تشخیص می‌دهد. [راهنمای هندلرهای callback](callbacks.md) · [مرجع رنگ‌ها در بله](https://docs.bale.ai/#style)

## ساخت ردیف و ارسال کیبورد

برای دکمهٔ «راهنما» **زیر پیام**، یک `InlineButton` بسازید. اگر می‌خواهید «راهنما» جای صفحه‌کلید عادی گفتگو ظاهر شود و با فشردنش یک **پیام متنی** فرستاده شود، از [کیبورد پاسخ](#reply-keyboard) استفاده کنید:

```python
import batoon as bt

# زیر همان پیام؛ کلیک به هندلر callback با دادهٔ help می‌رسد.
inline_menu = bt.InlineKeyboard().row(bt.InlineButton.callback("راهنما", "help"))

# جای صفحه‌کلید گفتگو؛ کلیک یک پیام متنی «راهنما» می‌فرستد.
reply_menu = bt.ReplyKeyboardMarkup().row("راهنما")
```

هر ردیف اینلاین یک تا چهار `InlineButton` می‌گیرد. `.row(...)` همان کیبورد را برمی‌گرداند تا بتوانید ردیف بعدی را اضافه کنید. رشتهٔ ساده یا `KeyboardButton` در `InlineKeyboard.row(...)` و `InlineRow(...)` معتبر نیست؛ `TypeError` می‌گیرید و ردیفی به کیبورد اضافه نمی‌شود. رشتهٔ ساده و `KeyboardButton` برای کیبورد پاسخ‌اند. عرض دکمه‌های اینلاین را کلاینت بله تعیین می‌کند.

## مثال کامل منوی دکمه‌دار

```python
import os

import batoon as bt

router = bt.Router()


@router.command("menu")
async def menu(message: bt.Message):
    keyboard = (
        bt.InlineKeyboard()
        .row(
            bt.InlineButton.callback("درباره ما", "about", style="success"),
            bt.InlineButton.callback("راهنما", "help"),
        )
        .row(bt.InlineButton.link("وب‌سایت بله", "https://bale.ai"))
        .row(bt.InlineButton.copy_text("کپی کد", "BATOON"))
        .row(bt.InlineButton.web_app("باز کردن فروشگاه", "https://example.com/shop"))
        .row(bt.InlineButton.disabled("ظرفیت تکمیل است"))
    )
    await message.reply("یک گزینه انتخاب کن:", reply_markup=keyboard)


@router.callback("about")
async def about(callback: bt.CallbackQuery):
    await callback.answer("ساخته‌شده با Batoon")


@router.callback("help")
async def help_button(callback: bt.CallbackQuery):
    await callback.answer("برای نمایش منو /menu را بفرست.", show_alert=True)


@router.on_callback
async def fallback(callback: bt.CallbackQuery):
    await callback.answer()


bt.run_polling(bt.Bot(os.environ["BALE_BOT_TOKEN"]), router)
```

نمونه را با توکن بازو اجرا کنید و `/menu` بفرستید. «درباره ما» و «راهنما» به هندلرهای خودشان می‌رسند. «کپی کد» مقدار `BATOON` را کپی می‌کند. آدرس `example.com/shop` نمونه است و برای آزمایش مینی‌اپ باید آدرس HTTPS مینی‌اپ خودتان را جایگزین کنید. جزئیات انتخاب هندلر و حالت‌های پاسخ در [راهنمای callback](callbacks.md) آمده است.

## ساخت ردیف جداگانه

```python
links = bt.InlineRow(bt.InlineButton.link("بله", "https://bale.ai"))
keyboard = bt.InlineKeyboard(links)
keyboard.row(bt.InlineButton.callback("راهنما", "help"))
```

اگر ردیف‌ها را هنگام ساخت می‌دهید، `InlineKeyboard(row1, row2)` فقط نمونهٔ `InlineRow` می‌پذیرد؛ مثلاً `InlineKeyboard(button)` خطای `TypeError` می‌دهد. Batoon مدل را موقع ارسال به JSON تبدیل می‌کند.

برای [برداشتن دکمه‌های اینلاین](callbacks.md)، همچنان می‌توانید یک `bt.InlineKeyboard()` خالی یا `None` به `message.edit_reply_markup(...)` بدهید. دیکشنری خام در `reply_markup` هم همچنان پذیرفته می‌شود؛ در این حالت خودتان باید ساختار مورد انتظار بله را رعایت کنید.

## صفحه‌بندی دکمه‌های اینلاین

`bt.InlineKeyboard.paginate(items, namespace="catalog-page", page=2, page_size=8, columns=2)` از یک فهرست مرتب `InlineButton` فقط دکمه‌های صفحهٔ دوم را می‌چیند. اگر صفحهٔ قبل یا بعد وجود داشته باشد، در ردیف جداگانه دکمهٔ جابه‌جایی می‌سازد. مثلاً برای ۱۸ محصول، صفحهٔ دوم محصولات ۹ تا ۱۶ را به همان ترتیب دارد و دکمه‌ها دادهٔ `catalog-page:1` و `catalog-page:3` می‌فرستند. دادهٔ خودِ دکمه‌های محصول تغییر نمی‌کند.

صفحه از ۱ شروع می‌شود. `page_size` باید عدد صحیح مثبت، `columns` عدد صحیح بین ۱ تا ۴، و نام گروه غیرخالی و بدون `:` باشد. دادهٔ طولانی‌ترین دکمهٔ جابه‌جایی باید در سقف ۶۴ بایت UTF-8 بماند. اگر فهرست خالی باشد، فقط صفحهٔ ۱ پذیرفته می‌شود و کیبورد اینلاین خالی است؛ می‌توانید به‌جای ارسال کیبورد خالی، پیام «نتیجه‌ای نیست» بدهید.

این متد فقط کیبورد می‌سازد و مسیر یا رویدادی ثبت نمی‌کند. برای جابه‌جایی، `@router.callback_group("catalog-page")` را جدا تعریف کنید. عدد صفحه و دسترسیِ فرد را هنگام کلیک بررسی کنید و فهرستی را که همان فرد مجاز به دیدنش است دوباره بسازید؛ ممکن است فهرست عوض شده باشد. برای شمارهٔ صفحه نام گروهی جدا از دادهٔ دکمه‌های محصول و مسیرهای دقیق callback بگذارید؛ مسیر دقیق بر گروه اولویت دارد. [راهنمای مسیرهای گروهی](callbacks.md#callback-groups)

<a id="reply-keyboard"></a>

## کیبورد پاسخ گفتگو

کیبورد پاسخ به‌جای صفحه‌کلید عادی گفتگو ظاهر می‌شود، نه زیر یک پیام خاص. اگر کاربر یک دکمهٔ متنی مثل «راهنما» را بزند، بله همان متن را مانند یک پیام عادی می‌فرستد. بنابراین آن را با `on_message` می‌گیرید، نه با `callback`. کاربر می‌تواند همان متن را خودش هم تایپ کند؛ روی انتخاب این دکمه به‌عنوان اثبات انجام کاری یا داشتن مجوز حساب نکنید.

### ساخت، استفاده و بستن منو

```python
import batoon as bt

app = bt.App.from_env()


@app.command("menu")
async def show_menu(message: bt.Message):
    keyboard = bt.ReplyKeyboardMarkup().row("راهنما", "بستن")
    await message.reply("یک گزینه انتخاب کنید:", reply_markup=keyboard)


@app.on_message(bt.filters.text("راهنما"))
async def show_help(message: bt.Message):
    await message.reply("برای نمایش دوبارهٔ منو /menu را بفرستید.")


@app.on_message(bt.filters.text("بستن"))
async def close_menu(message: bt.Message):
    await message.reply("منو بسته شد.", reply_markup=bt.ReplyKeyboardRemove())


app.run()
```

با `/menu` شروع کنید. طبق مستندات بله، این کیبورد به‌طور پیش‌فرض می‌ماند تا کیبورد دیگری بفرستید یا در یک پیام تازه از `ReplyKeyboardRemove()` استفاده کنید. این دستور چیزی از تاریخچهٔ پیام‌ها حذف نمی‌کند. برای ویرایش یا حذف دکمه‌های **اینلاین** از متدهای ویرایش پیام و `edit_reply_markup(None)` استفاده کنید؛ این‌ها صفحه‌کلید عادی گفتگو را برنمی‌گردانند.

### ساختار ردیف و گزینه‌های پیشرفته

هر بار `.row(...)` یک ردیف اضافه می‌کند و همان کیبورد را برمی‌گرداند. می‌توانید ردیف‌های آماده هم بدهید؛ مثلاً `bt.ReplyKeyboardMarkup(("راهنما", "بستن"), ("بازگشت",))`.

اگر از قبل یک فهرست تخت دارید، `bt.ReplyKeyboardMarkup.from_buttons(["راهنما", "بستن", "بازگشت"], columns=2)` بدون نوشتن ردیف‌ها، دو دکمه را در ردیف اول و یک دکمه را در ردیف دوم می‌گذارد. دکمه‌های متنی و `KeyboardButton` را می‌توانید ترکیب کنید.

رشتهٔ ساده برای دکمهٔ متنی کافی است. برای رنگ یا رفتار ویژه، از `KeyboardButton` استفاده کنید:

| سازنده | رفتار |
| --- | --- |
| `bt.KeyboardButton(text, style=...)` | ارسال متن دکمه مانند پیام عادی. در صورت نیاز `style=` را با کلیدواژه بدهید. |
| `bt.KeyboardButton.contact(text, *, style=None)` | درخواست ارسال شماره تماسِ خود کاربر به شکل مخاطب با فشردن دکمه. |
| `bt.KeyboardButton.location(text, *, style=None)` | باز کردن نقشه تا کاربر موقعیت فعلی یا انتخابی خود را ارسال کند. |
| `bt.KeyboardButton.web_app(text, url, *, style=None)` | باز کردن مینی‌اپ با [نشانی معتبر HTTPS](#mini-app-url). |

قبل از درخواست تماس یا مکان، روشن بگویید قرار است چه داده‌ای و برای چه کاری دریافت شود. فرستادن دکمه به‌تنهایی داده‌ای را جمع‌آوری نمی‌کند. انتخاب را به کاربر واگذار کنید و اگر ضروری نیست، راهی بدون فرستادن اطلاعات شخصی بگذارید. برای خواندن دادهٔ دریافتی از `message.contact` یا `message.location` استفاده کنید. اگر داده نیامده یا معتبر نباشد، مقدار `None` است؛ پیش از خواندن شماره یا مختصات آن را بررسی کنید. دادهٔ خام در صورت وجود در `message.raw` باقی می‌ماند. آن را بی‌دلیل در لاگ یا گفتگوهای دیگر منتشر نکنید.

ردیف باید دست‌کم یک دکمه و کیبورد ارسالی دست‌کم یک ردیف داشته باشد؛ محدودیت چهار دکمهٔ `InlineRow` را به کیبورد پاسخ تعمیم ندهید. سازنده برای هر دکمه حداکثر یک رفتار ویژه می‌پذیرد. `style` اختیاری است و می‌تواند `primary`، `success` یا `danger` باشد. حالت‌های مستندنشده‌ای مانند `resize_keyboard` یا `one_time_keyboard` جزو این سازنده نیستند.

در فراخوانی‌هایی که API بله کیبورد پاسخ می‌پذیرد، نمونهٔ آن را مستقیم در `reply_markup=` بدهید؛ Batoon آن را به قالب API تبدیل می‌کند. `.to_dict()` برای ساخت دادهٔ خام در دسترس است و روش قبلی پاس دادن دیکشنری به `reply_markup` نیز همچنان کار می‌کند.

[ساختار کیبورد پاسخ در بله](https://docs.bale.ai/#replykeyboardmarkup) · [فیلدهای دکمه](https://docs.bale.ai/#keyboardbutton) · [حذف کیبورد پاسخ](https://docs.bale.ai/#replykeyboardremove)
