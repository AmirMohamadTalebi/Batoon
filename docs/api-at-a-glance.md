# خلاصهٔ دستورها

کاری را که می‌خواهید انجام دهید در جدول پیدا کنید. پیوند هر گروه، مثال و جزئیات ورودی و خروجی را نشان می‌دهد. در نمونه‌ها، `bt` نام کوتاه بستهٔ `batoon` است.

## اجرای ربات و ثبت هندلر

| کار | سینتکس |
| --- | --- |
| ساخت و اجرای سادهٔ بازو | `app = bt.App.from_env()` و `app.run()` |
| ثبت فرمان از طریق App | `@app.command("start")` |
| ساخت کلاینت با توکن | `bot = bt.Bot(token)` |
| خواندن امن توکن از محیط | `bot = bt.Bot.from_env()` یا `bt.Bot.from_env("SUPPORT_BOT_TOKEN")` |
| تنظیم و خواندن نام نمایشی بازو | `await bot.set_my_name("آمار گروه")` و `await bot.get_my_name()` |
| تنظیم عکس پروفایل از روی فایل | `await bot.set_my_profile_photo(Path("logo.jpg"))` |
| پاک کردن عکس پروفایل بازو | `await bot.remove_my_profile_photo()` |
| اجازهٔ عضویت در گروه و فعال‌کردن تاپیک خصوصی | `await bot.set_my_settings(can_join_groups=True, has_topics_enabled=True)` |
| ساخت تاپیک در گفتگوی خصوصی | `await bot.create_forum_topic(chat_id, "پشتیبانی")` |
| خواندن شناسهٔ تاپیک پیام دریافتی | `message.message_thread_id` |
| تشخیص پیام سرویس ساخت تاپیک | `message.forum_topic_created` یا فیلتر `bt.filters.forum_topic_created` |
| محدود کردن هندلر به تاپیک یک گفتگو | `f.chat_id(chat_id) & f.thread_id(topic_id)` با `f = bt.filters` |
| تغییر نام تاپیک موجود | `await bot.edit_forum_topic(chat_id, thread_id, "پشتیبانی · حل شد")` |
| حذف تاپیک در گفتگوی خصوصی | `await bot.delete_forum_topic(chat_id, thread_id)` |
| تنظیم و خواندن متن معرفی بازو | `await bot.set_my_description("سلام!")` و `await bot.get_my_description()` |
| تنظیم و خواندن معرفی کوتاه پروفایل | `await bot.set_my_short_description("نمایش آمار گروه")` و `await bot.get_my_short_description()` |
| اجرای مستقل | `bt.run_polling(bot, router)` |
| تنظیم مدت انتظار polling | `bt.run_polling(bot, router, timeout=45)` |
| ادامهٔ polling از موقعیت ذخیره‌شده | `bt.run_polling(bot, router, offset_store=bt.SQLiteOffsetStore("updates.sqlite3"))` |
| ثبت خطای آپدیت همراه شناسهٔ آن | `bt.run_polling(bot, router, on_error=log_update_error)` |
| اجرا در برنامهٔ async | `await bt.start_polling(bot, router)` |
| ثبت URL وب‌هوک | `await bot.set_webhook("https://example.com/bale")` |
| بررسی وضعیت وب‌هوک | `(await bot.get_webhook_info()).is_active` |
| غیرفعال کردن صریح وب‌هوک | `await bot.delete_webhook()` |
| تحویل آپدیت وب‌هوک به Router | `await router.dispatch(bot, payload)` |
| گرفتن فرمان | `@router.command("start")` |
| ثبت و خواندن منوی فرمان‌ها | `await bot.set_my_commands([bt.BotCommand("stats", "تعداد اعضا")])` و `await bot.get_my_commands()` |
| پاک کردن پیشنهادهای منوی فرمان | `await bot.delete_my_commands()` |
| ثبت چند نام برای یک فرمان | `@router.command("search", aliases=("find",))` |
| محدود کردن اجرای فرمان به یک شرط | `@router.command("settings", filter=private_admin)` |
| محدود کردن فرمان به گفتگوی مشخص | `@router.command("pin", filter=bt.filters.chat_id(group_id))` |
| خواندن متن بعد از فرمان | `message.command_args` |
| گرفتن پیام عمومی | `@router.on_message` |
| دریافت [ویرایش پیام](routing.md#edited-messages) | `@app.on_edited_message` یا `@router.on_edited_message(bt.filters.text)` |
| گرفتن متن دقیق یا عکس | `@router.on_message(bt.filters.text("سلام"))` یا `@router.on_message(bt.filters.photo)` |
| ترکیب شرط‌های پیام | `(f.photo \| f.video) & f.chat_type("private")` یا `f.text & ~f.sender_id(admin_id)` با `f = bt.filters` |

[اجرای ربات و وب‌هوک](updates.md) · [ترتیب هندلرها و فیلترها](filters.md)

## خواندن و ارسال پیام

| کار | سینتکس |
| --- | --- |
| خواندن متن، کپشن یا شناسهٔ گفتگو | `message.text`، `message.caption` یا `message.chat.id` |
| گرفتن کاربر فرستنده یا کاربری که دکمه را زده | `message.sender` یا `callback.sender` |
| خواندن عضوهای تازه یا عضو خارج‌شده | `message.new_chat_members` یا `message.left_chat_member`. [فیلتر و تمرین آفلاین](filters.md#membership-events) |
| فیلتر پیام بر اساس مشخص بودن فرستنده | `bt.filters.has_sender` یا `~bt.filters.has_sender` |
| پاسخ به پیام ورودی | `await message.reply("سلام")` |
| نمایش وضعیت «در حال نوشتن» | `await bot.send_chat_action(chat_id, "typing")` |
| گرفتن پیام اصلی که کاربر به آن پاسخ داده | `message.reply_to_message` |
| کپی پیام به گفتگوی دیگر | `await message.copy_to(chat_id)` |
| فوروارد پیام به گفتگوی دیگر | `await message.forward_to(chat_id)` |
| حذف پیام در صورت داشتن مجوز | `await message.delete()` |
| سنجاق یا برداشتن سنجاق پیام | `await message.pin()` یا `await message.unpin()` |
| بررسی نقش و مجوز یک عضو | `await bot.get_chat_member(chat_id, user_id)` |
| گرفتن عنوان و نوع گفتگو | `await bot.get_chat(chat_id)` |
| گرفتن فهرست مدیران گفتگو | `await bot.get_chat_administrators(chat_id)` |
| گرفتن تعداد اعضای گفتگو | `await bot.get_chat_members_count(chat_id)` |
| ارسال به گفتگوی مشخص و گرفتن مدل قابل ویرایش | `await bot.send_text(chat_id, "سلام")` |
| ارسال متن و گرفتن دیکشنری خام | `await bot.send_message(chat_id, "سلام")` |
| صدا زدن متد مستقیم بله | `await bot.call("getChat", chat_id=chat_id)` |

[مدل پیام و Update](routing.md) · [کلاینت و خطاها](client.md)

## مدیریت گفتگو

| کار | سینتکس |
| --- | --- |
| تغییر عنوان یا توضیحات | `await bot.set_chat_title(chat_id, title)` یا `await bot.set_chat_description(chat_id, description)` |
| حذف عکس گفتگو | `await bot.delete_chat_photo(chat_id)` |
| برداشتن همهٔ پین‌ها بدون حذف پیام | `await bot.unpin_all_chat_messages(chat_id)` |
| مسدود کردن عضو یا رفع مسدودیت | `await bot.ban_chat_member(chat_id, user_id)` یا `await bot.unban_chat_member(chat_id, user_id)` |
| تعیین صریح مجوز مدیر | `await bot.promote_chat_member(chat_id, user_id, can_delete_messages=True)` |
| ساخت لینک دعوت | `await bot.create_chat_invite_link(chat_id)` |
| ابطال لینک مشخص یا تعویض لینک فعلی | `await bot.revoke_chat_invite_link(chat_id, invite_link)` یا `await bot.export_chat_invite_link(chat_id)` |
| خروج بازو از گفتگو | `await bot.leave_chat(chat_id)` |

[دسترسی‌ها و اثر هر عملیات](client.md#chat-admin) · [عضویت، مجوزها و لینک دعوت](client.md) · [خروج از گفتگو](client.md#leave-chat)

## دکمه و callback

| کار | سینتکس |
| --- | --- |
| دکمهٔ اجرای کاری در ربات | `bt.InlineButton.callback("راهنما", "help")` |
| دکمهٔ باز کردن لینک | `bt.InlineButton.link("بله", "https://bale.ai")` |
| دکمهٔ کپی متن | `bt.InlineButton.copy_text("کپی کد", "BATOON")` |
| دکمهٔ باز کردن مینی‌اپ | `bt.InlineButton.web_app("فروشگاه", "https://example.com/shop")` |
| دکمهٔ غیرفعال | `bt.InlineButton.disabled("ظرفیت تکمیل است")` |
| تعیین رنگ دکمه | `bt.InlineButton.callback("تأیید", "confirm", style="success")` |
| چیدن دکمه‌ها در یک ردیف | `bt.InlineKeyboard().row(button1, button2)` |
| رسیدگی به دکمهٔ مشخص | `@router.callback("help")` |
| رسیدگی به callback بدون مسیر اختصاصی | `@router.on_callback` |
| پاسخ به انتخاب کاربر | `await callback.answer("راهنما")` |
| ویرایش متن پیام زیر دکمه | `await callback.message.edit_text("متن تازه")` پس از بررسی وجود پیام |
| حذف کیبورد اینلاینِ همان پیام | `await message.edit_reply_markup(None)` |
| نمایش [کیبورد پاسخ](keyboard.md#reply-keyboard) | `await message.reply("منو", reply_markup=bt.ReplyKeyboardMarkup().row("راهنما"))` |
| بازگرداندن صفحه‌کلید عادی گفتگو | `await message.reply("منو بسته شد", reply_markup=bt.ReplyKeyboardRemove())` |

[نوع‌های دکمه و گزینه‌های بیشتر بله](keyboard.md) · [تطبیق و پاسخ callback](callbacks.md)

## ارسال مخاطب و موقعیت

| کار | سینتکس |
| --- | --- |
| ارسال کارت مخاطب | `await bot.send_contact(chat_id, phone_number, "نام مخاطب")` |
| ارسال نقطهٔ ثابت روی نقشه | `await bot.send_location(chat_id, latitude, longitude)` |

[نمونه و جزئیات پارامترها](client.md#send-contact-location)

## ارسال و دانلود فایل

| کار | سینتکس |
| --- | --- |
| آپلود عکس، ویدیو یا سند از روی سیستم | `await bot.send_photo(chat_id, Path("cover.jpg"))` یا متدهای `send_video` و `send_document` |
| ارسال گروهی عکس و ویدیو | `await bot.send_media_group(chat_id, [bt.AlbumPhoto(file_id), bt.AlbumVideo(video_id)])` |
| ارسال [فایل صوتی، پیام صوتی یا انیمیشن](media.md#audio-voice-animation) | `await bot.send_audio(chat_id, audio)`، `await bot.send_voice(chat_id, voice)`، `await bot.send_animation(chat_id, animation)` |
| ارسال [استیکر](media.md#send-sticker) | `await bot.send_sticker(chat_id, sticker)` |
| ارسال دوبارهٔ فایل موجود در بله | `await bot.send_photo(chat_id, file_id)` یا متد ارسال همان نوع |
| انتخاب نسخهٔ بزرگ‌تر عکس | `message.best_photo` |
| ویرایش کپشن رسانهٔ ارسال‌شده | `await message.edit_caption("منقضی شد", reply_markup=None)` |
| ذخیرهٔ فایل با شناسه‌اش | `await bot.download_file(file_id, "downloads/file.pdf")` |
| بررسی حجم پیش از دانلود | `info = await bot.get_file(file_id)` و سپس `info.file_size` |
| ذخیرهٔ رسانهٔ پیام | `await message.download_photo(path)` یا متدهای `download_video` و `download_document` |

[راهنمای ارسال و دانلود](media.md) · [نمونهٔ ربات اشتراک فایل](examples/file-links.md)

برای نام دقیق پارامترها، پیش‌فرض‌ها و خروجی‌ها، [مرجع امضای متدهای Bot](bot-api.md) را ببینید. فیلدهای مدل‌ها در [مدل‌ها و API عمومی](reference.md) آمده‌اند.
