# انواع دکمه و ساخت کیبورد اینلاین

کیبورد اینلاین زیر پیام نمایش داده می‌شود. برای ساخت منو، اول نوع هر دکمه را انتخاب کنید و بعد دکمه‌ها را در ردیف‌ها بچینید.

## چه دکمه‌ای انتخاب کنم؟

سازندهٔ `bt.InlineButton` را بر اساس کاری که می‌خواهید دکمه انجام دهد انتخاب کنید.

| می‌خواهید کاربر چه کاری انجام دهد؟ | سازنده | وقتی کاربر دکمه را می‌زند |
| --- | --- | --- |
| عملی را در ربات اجرا کند، مثلاً راهنما بگیرد | `bt.InlineButton.callback(text, data)` | مقدار `data` به هندلر callback می‌رسد |
| یک صفحه را باز کند | `bt.InlineButton.link(text, url)` | بله نشانی `url` را باز می‌کند |
| یک متن را کپی کند | `bt.InlineButton.copy_text(text, value)` | مقدار `value` در کلیپ‌بورد کپی می‌شود |
| یک مینی‌اپ را باز کند | `bt.InlineButton.web_app(text, url)` | بله مینی‌اپ را از نشانی HTTPS باز می‌کند |
| یک گزینهٔ غیرفعال را ببیند | `bt.InlineButton.disabled(text)` | دکمه کم‌رنگ است و فشردنش کاری انجام نمی‌دهد |

در همهٔ سازنده‌ها، `text` عنوانی است که کاربر روی دکمه می‌بیند. در دکمهٔ callback، `data` کدی است که خودتان انتخاب می‌کنید و بله آن را در `callback.data` می‌فرستد. طول آن طبق API بله بین ۱ تا ۶۴ بایت است. از میان این دکمه‌ها، فقط `InlineButton.callback()` هندلر callback را اجرا می‌کند. متن کپی‌شونده باید ۱ تا ۲۵۶ کاراکتر باشد. [مرجع دکمهٔ اینلاین بله](https://docs.bale.ai/#inlinekeyboardbutton)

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

`InlineKeyboard` ردیف‌ها را نگه می‌دارد. `.row(button1, button2)` دکمه‌ها را کنار هم قرار می‌دهد و همان کیبورد را برمی‌گرداند. هر ردیف یک تا چهار دکمه می‌گیرد. عرض دکمه‌ها را کلاینت بله تعیین می‌کند.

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

Batoon مدل را موقع ارسال به JSON تبدیل می‌کند.

برای فرستادن فیلد خام API، همچنان می‌توانید یک دیکشنری به `reply_markup` بدهید.
