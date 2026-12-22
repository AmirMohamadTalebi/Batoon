# دریافت و پاسخ به callback

وقتی کاربر یک [دکمهٔ callback](keyboard.md) را می‌زند، Router یک `CallbackQuery` به هندلر شما می‌دهد. مقدار `callback.data` همان داده‌ای است که در ساخت دکمه تعیین کرده‌اید.

## هندلر اختصاصی و عمومی

| دکوراتور | زمان اجرا |
| --- | --- |
| `@router.callback("about")` | فقط وقتی داده دقیقاً `"about"` باشد |
| `@router.on_callback` | وقتی داده مسیر اختصاصی ندارد یا مقدار آن `None` است |

تطبیق به بزرگی حروف حساس است و برای هر رویداد حداکثر یک هندلر اجرا می‌شود. اگر دوباره همان مقدار را ثبت کنید، هندلر قبلی آن مقدار جایگزین می‌شود.

```python
button = bt.InlineButton.callback("درباره ما", "about")


@router.callback("about")
async def about(callback: bt.CallbackQuery):
    await callback.answer("ساخته‌شده با Batoon")


@router.on_callback
async def fallback(callback: bt.CallbackQuery):
    await callback.answer()
```

برای ساخت کیبورد، افزودن دکمه به پیام و اجرای ربات، [مثال کامل منو](keyboard.md) را ببینید.

## چه پاسخی می‌توان فرستاد؟

| فراخوانی | آنچه کاربر می‌بیند |
| --- | --- |
| `await callback.answer()` | دکمه از حالت انتظار خارج می‌شود |
| `await callback.answer("انجام شد")` | اعلان کوتاه نمایش داده می‌شود |
| `await callback.answer("دسترسی ندارید", show_alert=True)` | پیام به‌صورت هشدار نمایش داده می‌شود |

`answer()` پاسخ به فشردن دکمه است. برای ارسال یک پیام جدا در گفتگو از متدهای ارسال `Bot` استفاده کنید. در نسخه‌هایی از کلاینت بله که این قابلیت را پشتیبانی می‌کنند، حتی اگر متنی برای نمایش ندارید، با `answer()` دکمه را از حالت انتظار خارج کنید. [مستندات answerCallbackQuery](https://docs.bale.ai/#answercallbackquery)

## کاربری که دکمه را زده

`callback.sender` کاربری است که دکمه را زده. اگر اطلاعات کاربر در دادهٔ بله نباشد، مقدار آن `None` است. برای مثال، این هندلر فقط درخواست مدیر را تأیید می‌کند.

```python
@router.callback("approve")
async def approve(callback: bt.CallbackQuery):
    sender = callback.sender
    if sender is None or sender.id != admin_id:
        await callback.answer("دسترسی ندارید.", show_alert=True)
        return
    await callback.answer("تأیید شد.")
```

## ویرایش پیام دکمه

`callback.message` پیام متصل به دکمه است. اگر بله پیام یا شناسه‌های لازم را نفرستد، مقدار آن `None` است.

| کار | فراخوانی |
| --- | --- |
| تغییر متن و حفظ کیبورد | `await message.edit_text("متن تازه")` |
| تغییر متن و حذف دکمه‌ها در یک درخواست | `await message.edit_text("متن تازه", reply_markup=None)` |
| حذف دکمه‌ها و حفظ متن | `await message.edit_reply_markup(None)` |
| جایگزینی دکمه‌ها و حفظ متن | `await message.edit_reply_markup(keyboard)` |

اگر `reply_markup` را به `edit_text()` ندهید، Batoon کیبورد موجود در دادهٔ پیام را همراه متن تازه می‌فرستد. اگر دادهٔ پیام کیبورد نداشته باشد، پارامتر را ارسال نمی‌کند. دادن `None` به‌صراحت کیبورد خالی می‌فرستد و دادن کیبورد تازه آن را جایگزین می‌کند. برای پیام قدیمی که وضعیتش در جای دیگری تغییر کرده، ویرایش را از روی تازه‌ترین مدل پیام انجام دهید.

در [مثال کامل تأیید سفارش](examples/order-confirmation.md) هم ویرایش یک‌مرحله‌ای و هم دو فراخوانی جدا را می‌بینید.
