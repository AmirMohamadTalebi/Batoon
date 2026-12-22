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

`answer()` پاسخ به فشردن دکمه است، نه ارسال پیام جدا در گفتگو. حتی اگر متن ندارید، در کلاینت‌های پشتیبانی‌شده با `answer()` حالت انتظار دکمه را پایان دهید. طبق مرجع بله، متن اعلان اختیاری و بین صفر تا ۲۰۰ نویسه است. Batoon متن را کوتاه نمی‌کند و اعتبارسنجی طول را به بله می‌سپارد. برای توضیح طولانی‌تر یک پیام جدا بفرستید.

بله برای اجرای موفق `True` را مستند کرده است. اگر نتیجهٔ پاسخ `False` باشد، Batoon همان مقدار را برمی‌گرداند. اگر بله نتیجه‌ای غیربولی در پاسخ موفق بفرستد، `ResponseError` می‌گیرید؛ این متد خودکار دوباره درخواست نمی‌فرستد. در نسخه‌های قدیمی کلاینت، اعلان یا هشدار ممکن است نمایش داده نشود. مرجع بله شروع شدن `callback.id` با `1` را نشانهٔ کلاینت قدیمی می‌داند. اگر نمایش متن ضروری است، خودتان راه جایگزین مثل ارسال پیام جدا را انتخاب کنید. مقدار بازگشتی تأیید مشاهدهٔ اعلان توسط کاربر نیست. [مستندات answerCallbackQuery](https://docs.bale.ai/#answercallbackquery)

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

<a id="callback-state"></a>

## نگه‌داشتن وضعیت برای کسی که دکمه را زده

اگر دکمهٔ یک منو باید مرحلهٔ گفتگوی کاربر را تغییر دهد، خودِ `callback` را به `app.state_for()` بدهید. فراخوانی `app.state_for(callback.message)` درست نیست: فرستندهٔ آن پیام غالباً **بازو** است، نه کاربری که دکمه را زده. روش درست، شناسهٔ گفتگو را از پیام متصل و شناسهٔ کاربر را از `callback.sender` می‌گیرد.

```python
@app.callback("topic:install")
async def choose_install(callback: bt.CallbackQuery):
    try:
        state = app.state_for(callback)
    except ValueError:
        await callback.answer("گفتگو یا کاربر این دکمه مشخص نیست.")
        return
    await state.set("choose_priority", data={"topic": "نصب"})
    await callback.answer("موضوع ثبت شد.")
```

وقتی همین کاربر در همان گفتگو پیام متنی بفرستد، `app.state_for(message)` همان وضعیت را می‌خواند. کلید کاربران دیگر جداست، حتی اگر همان دکمه را بزنند. اگر شناسهٔ کاربر یا پیام متصل معتبر نباشد، وضعیت عمومی یا جایگزین ساخته نمی‌شود. این متد خودش چیزی ذخیره و مجوز کاربر را بررسی نمی‌کند؛ در مثال بالا نوشتن فقط با `state.set()` انجام می‌شود.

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
