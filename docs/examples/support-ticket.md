# ثبت محلی درخواست پشتیبانی

این بازو در گفتگوی خصوصی یک درخواست می‌گیرد و آن را در SQLite نگه می‌دارد. کاربر بعد از خاموش و روشن شدن برنامه همچنان می‌تواند وضعیتش را ببیند یا درخواست را حذف کند. این نمونه **درخواست را به تیم پشتیبانی ارسال نمی‌کند** و برای هر کاربر در هر گفتگو فقط یک درخواست نگه می‌دارد.

## راه‌اندازی

۱. [Batoon را نصب کنید](../quickstart.md) و متغیر محیطی `BALE_BOT_TOKEN` را طبق [راهنمای تنظیم توکن](../quickstart.md#setup-token) تنظیم کنید. توکن را داخل کد یا فایل SQLite نگذارید.
۲. کد زیر را در فایل `support_ticket.py` در یک پوشهٔ خصوصی ذخیره کنید و در همان پوشه `python support_ticket.py` را اجرا کنید. در اجرای بعدی همان پوشه و همان `project_key` را نگه دارید. برای هر بازوی دیگر، فایل یا کلید پروژهٔ جدا و فقط یک اجرای polling داشته باشید.

```python
import batoon as bt

stores = bt.ProjectStores.sqlite("support-tickets.sqlite3", project_key="local-support")
app = bt.App.from_env(state_store=stores.state)
private = bt.filters.chat_type("private") & bt.filters.has_sender


@app.command("start", aliases="help", filter=private)
async def help_message(message: bt.Message) -> None:
    await app.bot.send_text(
        message.chat.id,
        "/ticket ثبت درخواست محلی؛ /status بررسی وضعیت؛ /delete_ticket حذف محلی.",
    )


@app.command("ticket", filter=private)
async def open_ticket(message: bt.Message) -> None:
    state = app.state_for(message)
    if await state.transition(None, "waiting_for_text"):
        text = "متن کوتاه درخواست را بفرست. رمز، توکن یا اطلاعات حساس نفرست. برای حذف: /delete_ticket"
    else:
        text = "یک درخواست یا پیش‌نویس داری. برای بررسی: /status و برای حذف: /delete_ticket"
    await app.bot.send_text(message.chat.id, text)


@app.command("status", filter=private)
async def ticket_status(message: bt.Message) -> None:
    current = await app.state_for(message).get()
    if current is None:
        text = "درخواست محلی نداری. برای شروع: /ticket"
    elif current.state == "waiting_for_text":
        text = "هنوز منتظر متن درخواست هستم. برای حذف: /delete_ticket"
    else:
        text = "درخواست در این برنامه ذخیره شده و برای کسی ارسال نشده است. برای حذف: /delete_ticket"
    await app.bot.send_text(message.chat.id, text)


@app.command("delete_ticket", filter=private)
async def delete_ticket(message: bt.Message) -> None:
    removed = await app.state_for(message).clear()
    text = "درخواست محلی پاک شد." if removed else "درخواست محلی برای حذف وجود ندارد."
    await app.bot.send_text(message.chat.id, text)


@app.on_message(private & bt.filters.text)
async def capture_ticket(message: bt.Message) -> None:
    if not isinstance(message.text, str):
        return
    body = message.text.strip()
    if body.startswith("/"):
        return  # فرمان ناشناخته را به‌عنوان متن درخواست نگیر.
    state = app.state_for(message)
    current = await state.get()
    if current is None or current.state != "waiting_for_text":
        return
    if not 1 <= len(body) <= 1000:
        await app.bot.send_text(message.chat.id, "درخواست باید ۱ تا ۱۰۰۰ نویسه باشد.")
        return
    try:
        body.encode("utf-8")
    except UnicodeEncodeError:
        await app.bot.send_text(message.chat.id, "متن معتبر نیست؛ دوباره بفرست.")
        return
    if await state.transition("waiting_for_text", "recorded", data={"request": body}):
        await app.bot.send_text(message.chat.id, "درخواست محلی ذخیره شد؛ برای کسی ارسال نشده است.")


if __name__ == "__main__":
    app.run(offset_store=stores.offsets)
```

## امتحان‌کردن

- در گفتگوی خصوصی `/ticket` و بعد یک متن آزمایشی بفرستید. پاسخ فقط ثبت محلی را اعلام می‌کند؛ متن را تکرار نمی‌کند. فرستادن یک متن دیگر، درخواست ثبت‌شده را جایگزین نمی‌کند.
- برنامه را ببندید و در همان پوشه دوباره اجرا کنید. با `/status` وضعیت درخواست را ببینید. `/delete_ticket` درخواست یا پیش‌نویس همان کاربر را حذف می‌کند.
- از حساب آزمایشی دیگر `/status` بفرستید؛ نباید درخواست کاربر اول نمایش داده شود. پیام و فرمان در گروه هم نادیده گرفته می‌شوند.

`App` فرمان‌ها را به هندلرها می‌دهد؛ `state_for(message)` وضعیت ذخیره‌شده را به همان گفتگو و همان فرستنده محدود می‌کند. `transition()` متن را فقط وقتی ذخیره می‌کند که درخواست هنوز منتظر متن باشد. `stores.offsets` پیشرفت دریافت پیام‌ها را جدا از وضعیت گفتگو نگه می‌دارد؛ ثبت وضعیت، ارسال پاسخ و ثبت این موقعیت یک تراکنش مشترک نیستند. اگر برنامه پس از ذخیره و قبل از پاسخ متوقف شد، با `/status` وضعیت را بررسی کنید.

SQLite در این نمونه رمزگذاری نشده است. دسترسی فایل و نسخه‌های پشتیبان را محدود کنید، فایل را در Git نگذارید و برای تمرین متن ساختگی بفرستید. حذف محلی، پیام اصلی در بله، نسخه‌های پشتیبان یا آثار قبلی روی دیسک را پاک نمی‌کند. این نمونه صف کارکنان، اعلان پشتیبانی یا نگهداری تاریخچه ندارد.
