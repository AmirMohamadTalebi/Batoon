# مدل‌ها و API عمومی

مدل‌های معرفی‌شده در این صفحه از بستهٔ `batoon` قابل import هستند. برای فهرست کامل امضاها، پارامترهای کلیدی و خروجی هر متد، [مرجع امضای متدهای Bot](bot-api.md) را ببینید.

## App

`bt.App` راه سادهٔ کنار هم قرار دادن Bot و Router است. [مرجع کامل App](app.md) · [پایش و توقف برنامهٔ ناهمگام](monitoring.md)

### سه سطح دسترسی به داده

`message.raw` دیکشنری دریافت‌شده است؛ فقط برای فیلدی که هنوز مدل عمومی ندارد و بعد از بررسی ساختار از آن استفاده کنید. ویژگی‌هایی مثل `message.sender` و `message.entities` مدل دادهٔ **همین ورودی** هستند و درخواست تازه نمی‌فرستند. در مقابل، `await message.get_chat_info()` یا `await message.get_sender_member()` دادهٔ جاری را با درخواست خواندنی از بله می‌گیرند و می‌توانند با خطای دسترسی روبه‌رو شوند. [راهنمای خواندن پیام](reading-message.md)

## ساخت کلاینت

| امضا | خروجی و رفتار |
| --- | --- |
| `Bot(token, *, http_client=None)` | کلاینت با توکن داده‌شده؛ توکن خالی پذیرفته نمی‌شود. |
| `Bot.from_env(variable="BALE_BOT_TOKEN", *, http_client=None)` | نمونهٔ Bot (یا زیرکلاس) از متغیر محیطی؛ برای نام یا مقدار نامعتبر `ValueError` می‌دهد. |
| `await bot.aclose()` | کلاینت HTTP متعلق به Bot را می‌بندد. کلاینت تزریق‌شده را مالک آن می‌بندد. |

[مثال‌ها و پارامترهای ساخت کلاینت](client.md).

## مدیریت وب‌هوک

| امضا | خروجی و رفتار |
| --- | --- |
| `await bot.set_webhook(url: str) -> bool` | ثبت HTTPS با درگاه پیش‌فرض یا ۴۴۳/۸۸، بدون نام کاربری یا رمز، fragment، فاصله یا نویسهٔ کنترلی؛ فقط رشتهٔ دقیقاً خالی غیرفعال می‌کند. |
| `await bot.get_webhook_info() -> WebhookInfo` | وضعیت بدون تغییر؛ `url: str` و `is_active: bool`. جواب خارج از قرارداد، حتی فاصله به‌جای رشتهٔ خالی، `ResponseError` می‌دهد، نه گزارش وضعیت غیرفعال. |
| `await bot.delete_webhook() -> bool` | غیرفعال‌سازی صریح وب‌هوک، بدون اجرای خودکار polling. |

[راهنمای وب‌هوک و روش جابه‌جایی بین حالت‌ها](updates.md#webhook). برای تشخیص دستیِ تحویل تکراری بدون اجرای دوبارهٔ handler، [SQLiteWebhookReceiptStore](webhook-receipts.md) را ببینید. معتبر بودن شکل URL اثبات اصالت درخواست ورودی یا در دسترس بودن سرور نیست. اگر URL پارامتر یا مسیر محرمانه دارد، مقدار کامل آن را چاپ نکنید.

## نام، معرفی و عکس پروفایل بازو

- `await bot.get_me()` همچنان دیکشنری خام `getMe` را می‌دهد. برای دسترسی با ویژگی‌هایی مثل `profile.id` و `profile.username`، از `await bot.get_me_user()` استفاده کنید که مدل `User` می‌سازد. هر دو نام به یک متد بله اشاره دارند. کمک‌تابع مدل، شناسهٔ صحیح مثبت، `is_bot` بولی و `first_name` رشته‌ای می‌خواهد؛ پاسخ ناسازگار `ResponseError` می‌دهد. این مدل برای احراز هویت کاربر ورودی یا تشخیص مجوز نیست.
- `app.command_menu()` فقط پیش‌نمایش محلی است. بعد از مرور منو، `await app.publish_command_menu()` منوی همان لحظه را صریحاً منتشر می‌کند. اگر پیش‌نمایش خالی باشد، به‌طور پیش‌فرض بدون درخواست `False` برمی‌گردد؛ پاک‌کردن منوی خالی‌شده نیاز به `clear_if_empty=True` دارد. `False` می‌تواند پاسخ بله به درخواست واقعی هم باشد. هنگام شروع، ثبت فرمان یا ترکیب Router انتشار خودکار انجام نمی‌شود. [راهنمای منوی فرمان](routing.md)
- `await bot.set_my_commands(commands)` **کل منو** را جایگزین می‌کند. دنباله‌ای از `BotCommand` یا نگاشت‌هایی با دقیقاً دو کلید `command` و `description` بدهید. برای انتشار، نام فرمان بدون `/` و شامل ۲ تا ۳۲ حرف یا رقم لاتین یا زیرخط و توضیح غیرخالی تا ۲۵۶ نویسه باشد. این شرط برای منوی منتشرشده است و پیش‌نمایش مسیر یا فیلترِ کنترل دسترسی نیست. برای خواندن منو `get_my_commands()` و برای پاک کردن صریح آن `delete_my_commands()` را ببینید. [مدل فرمان بله](https://docs.bale.ai/#botcommand)

`await bot.set_my_name(name)` مقدار `bool` و `await bot.get_my_name()` نام نمایشی بازو را به‌صورت `str` برمی‌گرداند. [مثال تنظیم نام بازو](client.md)

`await bot.set_my_description(description)` مقدار `bool` و `await bot.get_my_description()` خود متن را به‌صورت `str` برمی‌گرداند. [مثال تنظیم و خواندن متن معرفی](client.md)

`await bot.set_my_short_description(short_description)` مقدار `bool` و `await bot.get_my_short_description()` متن کوتاه پروفایل را به‌صورت `str` برمی‌گرداند. [مثال معرفی کوتاه پروفایل](client.md)

`await bot.set_my_profile_photo(photo)` یک `Path` به تصویر محلی می‌گیرد و نتیجهٔ بولی برمی‌گرداند. [مثال آپلود لوگو](client.md)

`await bot.remove_my_profile_photo()` عکس پروفایل بازو را حذف می‌کند و نتیجهٔ بولی برمی‌گرداند. [مثال حذف عکس](client.md)

## تنظیمات بازو

`await bot.set_my_settings(can_join_groups=..., has_topics_enabled=..., allows_users_to_create_topics=...)` نتیجهٔ بولی می‌دهد. هر گزینه یک `bool` اختیاری می‌پذیرد. [مثال تنظیم عضویت و تاپیک](client.md)

## دریافت دستی آپدیت و ارسال مخاطب/موقعیت

- `bot.get_updates(*, offset=None, limit=None, timeout=None)` ناهمگام است، فقط پارامتر کلیدی می‌پذیرد و با یک درخواست، فهرست `Update` برمی‌گرداند. offset ممکن است رویدادهای قبلی را تأیید کند؛ [راهنمای دریافت دستی](updates.md).
- `await bot.send_contact(chat_id, phone_number, first_name, *, last_name=None, reply_to_message_id=None, reply_markup=None)` مدل Message برمی‌گرداند.
- `await bot.send_location(chat_id, latitude, longitude, *, horizontal_accuracy=None, reply_to_message_id=None, reply_markup=None)` مدل Message برمی‌گرداند. [نمونه‌ها و نکات حریم خصوصی](client.md).

## ارسال مستقیم متن

`await bot.send_text(chat_id, text, **params)` برای یک درخواست `sendMessage`، مدل `Message` می‌دهد؛ مقصد معتبر، متن غیرخالی و شناسه‌های صحیح یا `None` برای پاسخ و تاپیک را پیش از ارسال بررسی می‌کند. `await bot.send_message(chat_id, text, **params)` همان نام درخواست را با خروجی دیکشنری می‌فرستد؛ آن را با `bot.call("sendMessage", ...)` که خروجی عمومی `result` دارد یکی نگیرید.

داخل هندلر، `await message.answer(text)` پیام جداگانه می‌سازد و `await message.reply(text)` پیش‌فرض شناسهٔ همان پیام را اضافه می‌کند. هر دو تاپیک معتبر ورودی را پیش‌فرض به ارث می‌برند. اگر شناسهٔ تاپیکِ ورودی شکل نامعتبر داشته باشد یا برای حذف تاپیکِ موجود `message_thread_id=None` بدهید، پیش از ارسال خطا می‌گیرید؛ این خطا را با ارسال به گفت‌وگوی عمومی دور نزنید. [نمونهٔ ارسال و ویرایش](client.md#send-text)

## ارسال رسانه‌های دیگر

`await bot.send_audio(chat_id, audio, ...)`، `await bot.send_voice(chat_id, voice, ...)`، `await bot.send_animation(chat_id, animation, ...)` و `await bot.send_sticker(chat_id, sticker)` همگی مدل Message برمی‌گردانند؛ فایل محلی با Path، شناسه یا URL با رشته. گزینه‌های هر متد و محدودیت‌های بله در [راهنمای رسانه](media.md) توضیح داده شده‌اند.

## استیکر، نظر و بخش‌های مشخص‌شدهٔ پیام

- `await bot.upload_sticker_file(user_id, sticker: Path)` مقدار خام result را برمی‌گرداند؛ فرمت و اندازه را طبق [راهنمای بستهٔ استیکر](media.md) بررسی کنید.
- `await bot.create_new_sticker_set(user_id, name, title, stickers)` و `await bot.add_sticker_to_set(user_id, name, sticker)` خروجی bool دارند. اجزای InputSticker باید ساختار خام تأییدشده باشند؛ مرجع بله فیلدهای داخلی را اعلام نکرده است.
- `await bot.ask_review(user_id, delay_seconds)` خروجی bool درخواست را برمی‌گرداند؛ دریافت نظر را تضمین نمی‌کند. درخواست کاربر باید صریح باشد. [راهنمای کلاینت](client.md).
- `MessageEntity(type, offset, length)` موقعیت برحسب واحد UTF-16 را نگه می‌دارد؛ `entity.extract(text)` متن اصلی آن بازه یا `None` می‌دهد. `message.entities` و `message.typed_caption_entities` مجموعهٔ مدل‌ها را می‌دهند؛ `message.caption_entities` خامِ قبلی حفظ شده است.
- `message.entity_texts(kind=None, *, caption=False)` قطعه‌های معتبر را به‌ترتیب ورود و در صورت تعیین `kind` فقط با تطبیق دقیق نوع می‌دهد. `message.entity_types(*, caption=False)` نوع‌های یکتای دارای قطعهٔ معتبر را به‌ترتیب نخستین رخداد می‌دهد. این دو ابزار محلی‌اند و از متن بدون متادیتا منشن یا هشتگ حدس نمی‌زنند. [مثال فارسی متن و کپشن](reading-message.md)

## پاسخ‌های رسانه‌ای از روی Message

| خانواده | مقصد و خروجی |
| --- | --- |
| `answer_photo`، `answer_video`، `answer_document`، `answer_audio`، `answer_voice`، `answer_animation` | `Message` در همان گفتگو و تاپیک پیش‌فرض، بدون ارجاع به پیام ورودی. |
| `reply_photo`، `reply_video`، `reply_document`، `reply_audio`، `reply_voice`، `reply_animation` | `Message` با همان مقصد پیش‌فرض و شناسهٔ پیام برای پاسخ. گزینه‌های هر خانواده را طبق نوع رسانه استفاده کنید؛ انیمیشن در این میان‌برها کپشن نمی‌گیرد. |
| `answer_contact` / `reply_contact` و `answer_location` / `reply_location` | `Message`، فقط روی پیام بدون تاپیک. |
| `answer_media_group` / `reply_media_group` | `list[Message]` با آلبوم عکس و ویدیو، فقط روی پیام بدون تاپیک. |
| `answer_sticker` | `Message` بدون ارجاع به پیام ورودی، فقط روی پیام بدون تاپیک؛ میان‌بر `reply_sticker` وجود ندارد. |

برای عکس، ویدیو و سند، میان‌بر `reply_*` گزینه‌های کلیدی متد مربوط را می‌پذیرد. اگر شناسهٔ تاپیک را صریح می‌دهید، نوع صحیح و مقصد مجاز را جداگانه بررسی کنید؛ `None` برای جا انداختن تاپیک موجود پذیرفته نمی‌شود. رسانه‌های بدون پشتیبانی تاپیک، به‌جای رفتن به گفت‌وگوی عمومی خطای محلی می‌دهند. [مثال انتخاب مقصد](media-routing-practice.md)

## مشاهدهٔ کیف پول

- `await bot.inquire_transaction(transaction_id: str) -> Transaction` یک درخواست فقط‌خواندنی انجام می‌دهد و مدل دارای id، status، user_id، amount به ریال و created_at خام برمی‌گرداند. وضعیت ناشناخته موفقیت نیست.
- `message.invoice`، `message.successful_payment` و `update.pre_checkout_query` مدل‌های اختیاری برای خواندن داده هستند؛ در دادهٔ ناقص None. پیش‌پرداخت و نتیجهٔ مینی‌اپ مدرک پرداخت نیست. هندلر مستقل `on_pre_checkout_query` اختیاری است؛ خودش هیچ تصمیم مالی یا پاسخی نمی‌فرستد. [فیلدها و محدودیت‌ها](client.md).

## آلبوم عکس و ویدیو

`AlbumPhoto(media: str | Path, caption=None)` و `AlbumVideo(media: str | Path, caption=None, width=None, height=None, duration=None, thumbnail=None)` مدل ورودی آلبوم هستند. برای فایل محلی `Path` و برای شناسه یا URL رشته بدهید. `await bot.send_media_group(chat_id, media, *, reply_to_message_id=None)` پس از یک درخواست موفق، فهرست مدل‌های `Message` را به ترتیب پاسخ می‌دهد.

قبل از باز کردن اولین فایل، همهٔ آیتم‌ها، زیرنویس تا ۱۰۲۴ نویسه، ابعاد یا مدت صحیح نامنفی و مسیر فایل عادی بررسی می‌شوند. بندانگشتی فقط برای ویدیوی محلی و با `Path` محلی پذیرفته می‌شود؛ کتابخانه محتوای فایل را برای JPEG یا حجم و ابعاد آن بررسی نمی‌کند. اگر بندانگشتی مورد دوم پیدا نشود، درخواست آلبوم فرستاده نمی‌شود؛ باز نشدن یک فایل در مرحلهٔ بعدی هم باعث بسته‌شدن فایل‌های بازشدهٔ قبلی می‌شود. `attach://...` را دستی نفرستید و مسیر را فقط از منبع مورداعتماد انتخاب کنید. پذیرفته شدن بررسی محلی، پذیرش در بله یا رسیدن رسانه را تضمین نمی‌کند. [مثال و محدودیت‌های آلبوم](media.md)

## مدل‌ها

| مدل | فیلدها و رفتار |
| --- | --- |
| `Chat` | `id`، `type`، `title`، `username`، `first_name` و `last_name` |
| `BotCommand` | نام فرمان در `command` و توضیح آن در `description`. [ثبت و خواندن منوی فرمان‌ها](client.md) |
| `ChatFullInfo` | خروجی `bot.get_chat()`، شامل فیلدهای `Chat` و `photo`، `bio`، `description`، `invite_link`، `linked_chat_id` و `raw` |
| `ChatPhoto` | `small_file_id`، `small_file_unique_id`، `big_file_id` و `big_file_unique_id` |
| `ForumTopic` | خروجی `bot.create_forum_topic(chat_id, name)`، شامل `message_thread_id: int` و `name: str`. [مثال ساخت تاپیک](client.md) |
| `ForumTopicCreated` | رویداد ساخت تاپیک از `message.forum_topic_created`، با دادهٔ خام در `raw`. [مثال خوش‌آمدگویی](client.md) |
| `ChatMember` | نقش فعلی، مدل `User` و مجوزهای عضو. از `bot.get_chat_member()` یا در فهرست `bot.get_chat_administrators()` در دسترس است |
| `User` | مدل کاربر. از `message.sender`، `callback.sender` و پیام‌های سرویس [ورود و خروج عضو](filters.md#membership-events) در دسترس است |
| `PhotoSize` | `file_id`، `file_unique_id`، `width`، `height` و `file_size` اختیاری. از طریق `message.photo` در دسترس است |
| `Video` | شناسه‌ها، ابعاد، مدت و اطلاعات اختیاری فایل. از طریق `message.video` در دسترس است |
| `Audio` | شناسه‌های فایل، مدت، عنوان، نام، MIME و حجم اختیاری؛ از `message.audio` |
| `Voice` | `file_id` و `file_unique_id`؛ از `message.voice` |
| `Animation` | شناسه‌ها، ابعاد، مدت، بندانگشتی و اطلاعات اختیاری فایل؛ از `message.animation` |
| `Sticker` | شناسه‌ها، نوع، ابعاد و حجم اختیاری؛ از `message.sticker` |
| `Document` | شناسه‌ها و نام، MIME و حجم اختیاری فایل. از طریق `message.document` در دسترس است |
| `File` | خروجی `await bot.get_file(file_id)`، شامل `file_id`، `file_unique_id`، حجم، مسیر و پاسخ خام |
| `Message` | `update_id: int \| None` (شناسهٔ رویداد ورودی، نه پیام)، `message_id`، `chat: Chat`، `text: str \| None`، `command_args: str`، `reply_to_message: Message \| None` و `raw`. متد `reply(text, **params)` ناهمگام است و مدل پیام ارسال‌شده را می‌دهد |
| `CallbackQuery` | `update_id: int \| None` (شناسهٔ رویداد ورودی)، `id`، `data: str \| None` و `raw`. متد ناهمگام `answer(text=None, *, show_alert=False)` نتیجهٔ بولی را برمی‌گرداند. [حالت‌های پاسخ](callbacks.md) |
| `Contact` | مدل کارت مخاطب؛ `phone_number`، `first_name`، `last_name` و `user_id` اختیاری از طریق `message.contact` |
| `Location` | `latitude` و `longitude`؛ از طریق `message.location` |
| `WebAppData` | `data: str` دادهٔ خام و غیرقابل‌اعتماد مینی‌اپ؛ از طریق `message.web_app_data` |
| `Update` | `update_id`، شاخه‌های پیام تازه، ویرایش، callback و پیش‌پرداخت، و `raw`. ویژگی `kind` فقط شکل شاخهٔ محلی را دسته‌بندی می‌کند. |

در پیام سرویس گروه، `Message.new_chat_members` نوع `tuple[User, ...]` و `Message.left_chat_member` نوع `User | None` دارد. این‌ها عضوهای رویداد را نشان می‌دهند، نه فرستندهٔ پیام یا نقش فعلی عضو. [فیلترها و نمونه](filters.md#membership-events).

`Message.from_dict(bot, data)`، `CallbackQuery.from_dict(bot, data)` و `Update.from_dict(bot, data)` دادهٔ خام بله را به مدل تبدیل می‌کنند. Bot به مدل متصل است تا `reply()` و `answer()` بتوانند درخواست بفرستند. مدل‌های یک Update آماده باید به همان Bot تعلق داشته باشند؛ Router در صورت اختلاف پیش از اجرای هندلر خطای ValueError می‌دهد. شناسهٔ رویداد از Update.from_dict به مدل پیام تازه، پیام ویرایش‌شده یا callback ورودی منتقل می‌شود؛ مدل مستقل یا پیام ارسال‌شده به‌صورت پیش‌فرض update_id=None دارد. [راهنمای App](app.md).

```python
event = bt.Update.from_dict(bot, payload)
if event.callback_query is not None:
    print(event.callback_query.data)
```

### نوع رویداد و مرز نمایش مدل

`update.kind` یکی از `message`، `edited_message`، `callback_query`، `pre_checkout_query`، `unknown` و `invalid` است. رویدادِ بدون شاخهٔ شناخته‌شده می‌تواند `unknown` باشد؛ شناسه یا شکل ناسازگار، یا چند شاخهٔ شناخته‌شدهٔ هم‌زمان، `invalid` است. این بررسی، مسیر را اجرا نمی‌کند، مالکیت پیام یا اعتبار وب‌هوک را نمی‌سنجد و تأیید پرداخت نیست. برای شمارش دسته‌ها، `kind` را ثبت کنید، نه دادهٔ کامل رویداد.

در نمایش پیش‌فرض `repr()`، مدل‌هایی مثل `Chat`، `ChatFullInfo`، `ChatPhoto`، `File` و `Message` بعضی جزئیات حساس مانند نام و شناسهٔ گفتگو، شناسه و مسیر فایل، متن و دادهٔ خام پیام را نشان نمی‌دهند. این **حذف از نمایش** است، نه حذف فیلد یا ناشناس‌سازی: خواندن مستقیم ویژگی‌هایی مثل `message.text`، `file.file_path` و `raw`، یا تبدیل مدل به دیکشنری، دوباره می‌تواند همان داده را بیرون بدهد. بعضی داده‌ها مثل `message_id` همچنان در نمایش می‌آیند؛ مدل کامل را به‌عنوان گزارش بی‌خطر نفرستید. [لاگ امن و گزارش محدود](client.md#safe-logging)

## وضعیت موقت گفتگو

`await bot.send_chat_action(chat_id, action)` یک `ChatAction` مثل `"typing"` می‌گیرد و نتیجهٔ بولی برمی‌گرداند. [مثال نمایش وضعیت پیش از گزارش](client.md)

## تاپیک‌های گفتگوی خصوصی

`message.message_thread_id` شناسهٔ تاپیک پیام دریافتی را به‌صورت `int | None` می‌دهد. [مثال خواندن شناسهٔ تاپیک](client.md)

`await bot.edit_forum_topic(chat_id, message_thread_id, name)` نام تاپیک را عوض می‌کند و نتیجهٔ بولی برمی‌گرداند. [مثال تغییر نام تاپیک](client.md)

`await bot.delete_forum_topic(chat_id, message_thread_id)` تاپیک را حذف می‌کند و نتیجهٔ بولی برمی‌گرداند. [مثال حذف تاپیک آزمایشی](client.md)

## فیلدهای User

| فیلد | کاربرد |
| --- | --- |
| `id` | شناسهٔ عددی و یکتای کاربر یا بازو |
| `first_name` و `last_name` | نام و نام خانوادگی |
| `username` | نام کاربری |
| `is_bot` | اگر فرستنده بازو باشد، `True` است |
| `language_code` | کد زبان کاربر، در صورت وجود |
| `has_main_web_app` | وضعیت داشتن مینی‌اپ اصلی بازو |
| `has_topics_enabled` | وضعیت تاپیک در گفتگوهای خصوصی بازو |
| `allows_users_to_create_topics` | اجازهٔ ایجاد و حذف تاپیک توسط کاربر |
| `can_join_groups` | امکان اضافه شدن بازو به گروه |
| `raw` | دیکشنری اصلی کاربر، شامل فیلدهای اضافه‌ای که بله فرستاده |

جز `id`، فیلدی که در داده نباشد `None` می‌گیرد. چهار فیلد مربوط به تنظیمات بازو از پاسخ `getMe` می‌آیند. برای مدل‌کردن آن پاسخ می‌توانید از `bt.User.from_dict(await bot.get_me())` استفاده کنید. [ساختار User در بله](https://docs.bale.ai/#user)

## فیلدهای ChatMember

| فیلد | کاربرد |
| --- | --- |
| `status` | نقش گزارش‌شده توسط بله، مثل `creator`، `administrator`، `member` یا `restricted` |
| `user` | مدل `User` عضو |
| `can_pin_messages`، `can_delete_messages` | دسترسی سنجاق و حذف پیام |
| `can_manage_video_chats`، `can_restrict_members`، `can_promote_members` | مدیریت تماس، محدودکردن اعضا و ارتقای نقش |
| `can_change_info`، `can_invite_users` | تغییر اطلاعات گفتگو و دعوت اعضا |
| `can_post_stories`، `can_post_messages`، `can_edit_messages` | مجوزهای انتشار ماجرا، ارسال و ویرایش پیام |
| `is_member`، `can_send_messages`، `can_send_audios`، `can_send_documents`، `can_send_photos`، `can_send_videos` | وضعیت و دسترسی‌های ارسال عضو محدودشده |
| `raw` | پاسخ خام بله |

مجوزی که بله نفرستاده باشد `None` است. مالک گروه با نقش `creator` شناخته می‌شود و ممکن است پرچم‌های جداگانهٔ مجوز را نداشته باشد. [مثال بررسی نقش و مجوز سنجاق](routing.md) · [ساختار ChatMember در بله](https://docs.bale.ai/#chatmember)

`await bot.get_chat_members_count(chat_id)` تعداد اعضای گفتگو را به‌صورت `int` برمی‌گرداند. [مثال فرمان /stats](client.md)

## مدیریت گفتگو، عضویت و دعوت

| متد | خروجی |
| --- | --- |
| `set_chat_title(chat_id, title)`، `set_chat_description(chat_id, description)`، `delete_chat_photo(chat_id)` | مقدار خام result؛ شکل خروجی در مرجع بله مشخص نشده است. |
| `unpin_all_chat_messages(chat_id)` | bool؛ پیام‌ها حذف نمی‌شوند. |
| `ban_chat_member(chat_id, user_id)` | bool |
| `unban_chat_member(chat_id, user_id, *, only_if_banned=True)` | bool؛ پیش‌فرض از حذف عضو مسدودنشده جلوگیری می‌کند. |
| `promote_chat_member` | bool؛ پرچم‌ها کلیدی و از پیش تعریف‌شده‌اند. [امضای دقیق](bot-api.md) |
| `create_chat_invite_link(chat_id)`، `revoke_chat_invite_link(chat_id, invite_link)`، `export_chat_invite_link(chat_id)` | مقدار خام result؛ ساختار پاسخ مشخص نیست؛ لینک خصوصی را چاپ نکنید. |
| `leave_chat(chat_id)` | bool؛ بازو از گروه یا کانال خارج می‌شود. |

در این جدول همهٔ متدها async هستند و به Bot تعلق دارند. عملیات فقط با فراخوانی صریح انجام می‌شود؛ مجوزها، نتایج احتمالی و هشدار تغییر لینک را در [راهنمای کلاینت](client.md) بخوانید.

## ذخیرهٔ وضعیت گفتگو

| نوع و متد | کاربرد |
| --- | --- |
| `ConversationState` | نمای مستقل دارای `state` (مرحله) و `data` (دیکشنری JSON). |
| `StateStore` | قرارداد async متدهای get، set و clear روی جفت شناسهٔ گفتگو و کاربر. |
| `MemoryStateStore()` | حافظهٔ موقت در process؛ پیش‌فرض برای هر App جداگانه. |
| `SQLiteStateStore(path, *, project_key)` | فضای پایدار با کلید پروژهٔ جدا؛ داده رمزنگاری نشده است. |
| <code>App.state_for(message: Message &#124; CallbackQuery) -&gt; BoundState</code> | فقط اتصال محلی گفتگو/کاربر متعلق به همان شیء Bot: پیام باید فرستندهٔ کاربر (نه `sender_chat`) و شناسه‌های صحیح گفتگو، پیام و کاربر داشته باشد. callback باید شناسهٔ رشته‌ای، دادهٔ رشته‌ای یا `None`، پیام متصل معتبر و شناسهٔ صحیح کلیک‌کننده داشته باشد. کلید شامل تاپیک نیست. خواندن و نوشتن همچنان صریح است؛ بررسی مجوز انجام نمی‌شود. |
| `BoundState.transition(expected, new_state, *, data=None)` | [تغییر اتمی مرحله](app.md#atomic-state-transition)؛ فقط اگر نام فعلی برابر `expected` باشد نام و داده‌ها را جایگزین می‌کند. `None` یعنی انتظار نبودن رکورد. |
| `TransitionStateStore` | قابلیت اختیاری تغییر اتمی مرحله برای ذخیره‌ساز سفارشی؛ قرارداد قبلی `StateStore` تغییری نکرده است. |
| `BoundState.update_data(data, *, expected=None)` | [ادغام اتمی کلیدهای سطح اول](state-data.md) بدون تغییر نام مرحله. موفق: نمای مستقل `ConversationState`؛ رکورد غایب یا ناسازگاری مرحله: `None`. `expected=None` یعنی بدون شرط اضافه روی نامِ رکورد موجود، نه ایجاد رکورد غایب. |
| `UpdatingStateStore` | قابلیت اختیاری ادغام؛ ذخیره‌ساز سفارشی باید آن را صریح پیاده کند، وگرنه `BoundState.update_data` خطای `NotImplementedError` می‌دهد. |
| `BoundState.remove_data(*keys, expected=None)` | [حذف اتمی کلیدهای سطح اول](state-data.md)، بدون حذف رکورد یا تغییر مرحله. دست‌کم یک نام کلید بدهید؛ اگر کلیدها از قبل غایب‌اند رکورد بازنویسی نمی‌شود. نتیجه نمای مستقل `ConversationState` است؛ رکورد غایب یا مرحلهٔ نامنطبق: `None`. حذف از رکورد فعلی به معنی پاک کردن پیام یا پشتیبان نیست. |
| `RemovingStateStore` | قرارداد جدا و اختیاری حذف؛ حافظه و SQLite آن را دارند. ذخیره‌ساز قدیمی بدون آن همچنان کار می‌کند، ولی `remove_data` خطای `NotImplementedError` می‌دهد. |
| `App(..., state_store=store)` | استفاده از ذخیره‌ساز انتخابی به‌جای حافظهٔ پیش‌فرض. |

[آموزش مرحله‌ای و محدودیت‌ها](app.md#conversation-state).

## Router و دریافت

| عضو | قرارداد |
| --- | --- |
| `Router.describe_routes(*, include_callback_data=False)` | [گزارش فقط‌خواندنی](routing.md#route-manifest) از نوع `RouteManifest`؛ نام فرمان‌ها در آن هست و دادهٔ دقیق callback پیش‌فرض پنهان است. |
| `Router.route_summary()` یا `App.route_summary()` | مدل تغییرناپذیر `RouteSummary`، فقط شمارنده‌ها و پرچم‌های محلی؛ نام مسیر، دادهٔ دکمه، هندلر و فیلتر اجرا یا نمایش داده نمی‌شوند. `to_dict()` دیکشنری تازهٔ قابل تبدیل به JSON می‌دهد. |
| `Router.include_conflicts(other, *, include_command_names=False)` یا `App.include_conflicts(router, ...)` | پیش‌نمایش تعارضِ ساختاری، به شکل `tuple[RouterIncludeConflict, ...]` و در صورت نبود تعارض `()`. هیچ فیلتر یا هندلری فراخوانی نمی‌شود و هم‌پوشانی شرط‌ها سنجیده نمی‌شود. |
| `Router.include_router(other)` | [ترکیب مسیرهای روترها](routing.md#router-composition)؛ در صورت تداخل قبل از تغییر مقصد روی نخستین مورد خطا می‌دهد. مسیرهای مبدأ تغییر نمی‌کنند. |
| `Router.command(name, *, aliases=(), filter=None, description=None)` | ثبت هندلر و نام‌های جایگزین با شرط و توضیح اختیاری؛ App همین امکانات را ارائه می‌دهد. |
| `Router.command_menu()` یا `App.command_menu()` | پیش‌نمایش محلی `list[BotCommand]` از فرمان‌های اصلیِ دارای توضیح به ترتیب ثبت؛ بدون نام مستعار، بدون ارزیابی فیلتر، بدون انتشار. |
| `Router.command_route_for(message, *, username=None)` یا همتای App | نمای `CommandRoute` شامل `name`، `alias_of` و `has_filter`، یا `None`. برای فرمان خطاب‌به یک بازو، نام کاربری منطبق لازم است؛ این متد فیلتر را اجرا و مجوز را تأیید نمی‌کند. |
| `Router.message_route_for(message, *, username=None, edited=False)` یا همتای App | `MessageRoute` با `kind` برابر `command`، `filtered` یا `fallback`، یا `None`. فیلترها واقعاً فراخوانی می‌شوند؛ هندلر اجرا نمی‌شود. `route.command` جزئیات فرمان و `route.filter_position` شمارهٔ فیلتر از ۱ را می‌دهد. App پیام متعلق به همان بازو را می‌خواهد. `edited=True` فقط مسیر ویرایش را بررسی می‌کند. |
| `Router.on_message` | دکوراتور پیام عمومی با یک Message |
| `Router.on_message(filter)` | دکوراتور پیام با [شرط متن یا رسانه](filters.md) |
| `Router.on_edited_message` یا `Router.on_edited_message(filter)` | دکوراتور عمومی یا شرطی [پیام ویرایش‌شده](routing.md#edited-messages) |
| `Router.callback(data)` | دکوراتور هندلر CallbackQuery برای تطبیق دقیق داده |
| `Router.callback_group(namespace)` | دکوراتور [گروه callback](callbacks.md#callback-groups) با ورودی `(callback, value: str)`؛ بعد از کلید دقیق و قبل از هندلر عمومی |
| `Router.callback_route_for(data)` یا همتای App | پیش‌نمایش رشته یا `None`؛ نتیجهٔ `"exact"`، `"group"`، `"fallback"` یا `None` است. کلید داخلی، هندلر و مجوز اجرا را برنمی‌گرداند و به شبکه وصل نمی‌شود. [مثال مسیر](media-routing-practice.md) |
| `Router.on_callback` | دکوراتور عمومی برای callbackهایی که با کلید دقیق یا گروه تطبیق ندارند |
| `await router.dispatch(bot, update, username=None)` | قبول دیکشنری خام یا Update |
| `run_polling(bot, router, *, offset_store=None, timeout=20, on_error=None, max_rate_limit_wait=None)` | اجرای مستقل؛ همتای App: `app.run(...)` |
| `await start_polling(bot, router, *, offset_store=None, timeout=20, on_error=None, max_rate_limit_wait=None)` | اجرا در حلقهٔ رویداد موجود؛ همتای App: `await app.start(...)` |
| `max_rate_limit_wait` | `None` غیرفعال؛ عدد صحیح ۱ تا ۶۰، سقف انتظار **فقط هنگام دریافت polling** با ۴۲۹ و پیشنهاد عددی معتبر بله. تلاش‌های دریافت بودجهٔ مشترک دارند؛ این گزینه ارسال و خطای هندلر را دوباره اجرا نمی‌کند. [راهنمای اجرای پایدار](running-reliably.md) |
| `on_error` | تابع ناهمگام اختیاری با ورودی `(update_id: int, error: Exception)`. [مثال ثبت خطا](updates.md) |
| `OffsetStore` | پروتکل دارای `async load() -> int \| None` و `async save(offset: int) -> None` |
| `AdvancingOffsetStore` | کلاس پایهٔ اختیاری برای ذخیره‌سازهای سفارشی با `async advance(next_offset)` اتمی و غیرکاهشی، علاوه بر `load/save`. [راهنما](updates.md) |
| `ProjectStores.sqlite(path, *, project_key)` | [سه ذخیره‌ساز محلی با فایل و کلید یکسان](app.md#project-stores)، بدون باز کردن فایل در زمان ساخت |
| `SQLiteOffsetStore(path, *, project_key=None)` | پیاده‌سازی آمادهٔ `OffsetStore` برای فایل SQLite محلی. [مثال استفاده در polling](updates.md) |
| `await store.inspect_checkpoint()` | مدل `OffsetCheckpoint` فقط‌خواندنی برای فایل و کلید همان ذخیره‌ساز: وضعیت `missing_database`، `missing_table`، `unset` یا `stored`. دادهٔ خراب یا فایل غیرقابل‌دسترسی خطاست، نه `unset`. `next_offset=0` مقدار ثبت‌شده است. |
| `await stores.receipts.counts()` | مدل `WebhookReceiptCounts` برای همان پروژه با `processing`، `completed`، `uncertain` و `total`. خواندن گزارش رسید را تغییر نمی‌دهد، رویدادی را اجرا یا نتیجهٔ بیرونی را تأیید نمی‌کند. [دفتر رسید](webhook-receipts.md) |

در `RouteSummary`، `command_keys` هم نام اصلی و هم جایگزین را می‌شمارد؛ `command_aliases` زیرمجموعهٔ آن است، نه موردی برای جمع دوباره. `route_count` شمار جایگاه‌های ثبت مؤثر است، نه تعداد تابع‌ها یا Routerهای اضافه‌شده. مثلاً یک تابع ثبت‌شده با دو نام فرمان، دو جایگاه است. این شمارش اتصال به بله یا موفقیت اجرای بازو را نشان نمی‌دهد.

در گزارش ترکیب، `RouterIncludeConflict.kind` نوع تعارض و `count` تعداد آن است. مثلاً یک نام مستعار فرمان و دو کلید دقیق callback مشترک، دو مورد `command` با تعداد ۱ و `callback` با تعداد ۲ می‌دهند. نام فرمان‌های متداخل فقط با `include_command_names=True` در `command_names` می‌آید؛ داده یا نام گروه callback هیچ‌وقت در این گزارش نیست. در مقابل، `message_route_for()` انتخاب برای **یک پیام** را با ارزیابی فیلترهای موجود بررسی می‌کند؛ اگر فیلتر سفارشی اثر جانبی داشته باشد یا خطا بدهد، پیش‌نمایش آن را خنثی یا پنهان نمی‌کند. [راهنمای ترکیب، فیلتر و پیش‌نمایش](routing.md)

### ترکیب فیلترهای ورودی

`bt.filters.any_of(*conditions)` با دست‌کم یک تطبیق و `bt.filters.all_of(*conditions)` فقط با تطبیق همهٔ شرط‌ها موفق می‌شود. `any_of()` خالی هیچ پیامی را نمی‌پذیرد ولی `all_of()` خالی برای جلوگیری از پذیرش ناخواسته خطا می‌دهد. `bt.filters.regex(pattern, *, flags=0)` یا `bt.filters.Regex(pattern, *, flags=0)` الگوی مورداعتماد برنامه‌نویس را روی متن پیام جست‌وجو می‌کند، نه کپشن آن. [راهنمای فیلترها](filters.md)

### کنترل هویت پیش از polling

پس از بررسی وب‌هوک، polling پاسخ `getMe` را از نظر شکل هویت بازو بررسی می‌کند. اگر `id` حاضر باشد باید عدد صحیح مثبت، اگر `is_bot` حاضر باشد باید `True`، و اگر نام کاربری مقداری جز `None` داشته باشد باید نام سادهٔ قابل استفاده در فرمان باشد؛ مثل `team_bot`، نه `@team_bot` یا URL. پاسخ ناسازگار `ResponseError` می‌دهد **پیش از خواندن موقعیت ذخیره‌شده یا درخواست دریافت پیام**.

نبودن نام کاربری یا `None` معتبر است: فرمان سادهٔ `/start` هنوز مسیر دارد، ولی فرمان `/start@team_bot` بدون نام قابل تطبیق به هندلر همان فرمان نمی‌رسد. این قاعده از اجرای هندلر عمومی پیام منع نمی‌کند؛ اگر چنین هندلری دارید خودتان متن نامرتبط را فیلتر کنید. `get_me_user()` مدل عمومیِ جداگانه با شرایط سخت‌گیرانه‌تر برای فیلدهای لازم است؛ polling از `get_me()` استفاده می‌کند و راهی برای تأیید مجوز مقصد نیست.

`bt.filters.entity(kind, *, text=None, caption=False, ignore_case=False)` وجود قطعهٔ معتبر دریافتی را با نوع دقیق می‌سنجد؛ `text` در صورت تعیین باید متن **کامل قطعه** باشد و `ignore_case` فقط بر تطبیق متن اثر دارد، نه نوع. `caption=True` متن معمول پیام را بررسی نمی‌کند. [مثال فیلتر هشتگ کپشن](media-routing-practice.md)

`bt.filters.forwarded` با مبدأ گزارش‌شدهٔ قابل خواندن، `bt.filters.has_sender_chat` با فرستندهٔ گفتگویی قابل خواندن و `bt.filters.has_attachment` با یکی از مدل‌های عکس، ویدیو، سند، فایل صوتی، صدای ضبط‌شده، انیمیشن یا استیکر تطبیق می‌خورند. `has_reply` و `has_thread` وجود پیام نقل‌شده و شناسهٔ صحیح تاپیک را می‌سنجند. این‌ها به‌تنهایی دسترسی یا امکان دانلود را تأیید نمی‌کنند؛ پیام فورواردی ممکن است دادهٔ مبدأ قابل استفاده نداشته باشد. [راهنمای فیلترها](filters.md)

## دکمه و کیبورد

`CallbackQuery.message` از نوع `Message | None` است. برای ویرایش از `await message.edit_text(text, reply_markup=...)`، `await message.edit_caption(caption, reply_markup=...)` و `await message.edit_reply_markup(reply_markup)` استفاده کنید. خروجی، نتیجهٔ خام بله است. [حالت‌های حفظ و حذف کیبورد](callbacks.md)

| عضو | قرارداد |
| --- | --- |
| `InlineButton.callback(text, data, *, style=None)` | دکمهٔ callback |
| `InlineButton.callback_group(text, namespace, value, *, style=None)` | دکمه با `namespace:value` و مقدار رشته یا عدد صحیح، با سقف ۶۴ بایت UTF-8. فقط داده را می‌سازد و مسیر ثبت نمی‌کند. |
| `callback_value(data, *, namespace)` از `batoon.keyboard` | پسوند دست‌نخورده برای نام گروه دقیق یا `None`؛ مثلاً `"items:17:detail"` برای گروه `items` مقدار `"17:detail"` می‌دهد. اعتبار دامنهٔ مقدار و حق کلیک جداست. |
| `InlineButton.link(text, url, *, style=None)` | دکمهٔ لینک |
| `InlineButton.copy_text(text, value, *, style=None)` | کپی متن |
| `InlineButton.web_app(text, url, *, style=None)` | باز کردن مینی‌اپ HTTPS |
| `InlineButton.disabled(text)` | دکمهٔ غیرفعال |
| `ButtonStyle` | یکی از `"primary"`، `"success"` یا `"danger"` |
| `InlineButton.to_dict()` | تبدیل دکمه به قالب ارسالی |
| `InlineRow(*buttons)` | ساخت ردیف با ۱ تا ۴ دکمه. `to_list()` دادهٔ ارسالی ردیف را می‌دهد |
| `InlineKeyboard(*rows)` | کیبورد خالی یا با ردیف‌های آماده |
| `InlineKeyboard.paginate(items, *, namespace, page=1, page_size=8, columns=2)` | چیدن یک صفحه با شماره‌گذاری از ۱ و دکمه‌های قبلی و بعدی؛ فقط چیدمان. هندلر، واکشی کالا و بررسی حق دسترسی با برنامهٔ شماست. |
| `keyboard.row(*buttons)` | افزودن یک ردیف و برگرداندن همان کیبورد |
| `keyboard.to_dict()` | قالب `reply_markup` برای وب‌سرویس بله |
| `ReplyKeyboardMarkup(*rows)` | سازندهٔ [کیبورد پاسخ گفتگو](keyboard.md#reply-keyboard)؛ هر ردیف دنباله‌ای از رشته یا `KeyboardButton` است. |
| `ReplyKeyboardMarkup.from_buttons(buttons, *, columns=2)` | یک فهرست دکمهٔ پاسخ را به ردیف‌ها می‌چیند. |
| `reply_keyboard.row(*buttons)` | افزودن یک ردیف غیرخالی و برگرداندن همان کیبورد |
| `KeyboardButton(text, ...)` | دکمهٔ تایپ‌دار کیبورد پاسخ؛ سازنده‌های `.contact()`، `.location()` و `.web_app()` برای رفتار ویژه |
| `ReplyKeyboardRemove()` | بازگرداندن صفحه‌کلید عادی با `reply_markup` یک پیام تازه، نه ویرایش پیام قدیمی |

امضاها و مثال‌های Bot و خطاها در [مرجع کلاینت](client.md) و نمونهٔ انتها‌به‌انتها در [راهنمای کیبورد](keyboard.md) آمده‌اند.

## خواندن وضعیت گفتگو از روی پیام

| امضا | نتیجه |
| --- | --- |
| `await message.get_chat_info()` | `ChatFullInfo` برای `message.chat.id` با همان درخواست `getChat` |
| `await message.get_chat_members_count()` | `int` برای کل گفتگو با `getChatMembersCount`، نه شمارش اعضای یک تاپیک |
| <code>await message.get_sender_member() -&gt; ChatMember &#124; None</code> | `getChatMember` برای فرستندهٔ کاربرِ غیررباتِ مشخص؛ بدون چنین فرستنده‌ای `None` و بدون درخواست. نه فرستندهٔ کانالی و نه مبدأ فوروارد. |

این متدها خواندنی‌اند ولی در صورت اجرا به شبکه نیاز دارند. برای درخواست ارسالی از مدل پیام شناسهٔ صحیح گفتگو لازم است. خطای مجوز در پاسخ بله با `None` جایگزین نمی‌شود. [مثال انتخاب نوع داده](reading-message.md) · [بررسی امن مدیر و فرستنده](group-administration.md)

## کپی، فوروارد و حذف پیام

`await message.copy_to(chat_id)` و `await bot.copy_message(chat_id, from_chat_id, message_id)` پیام را در مقصد کپی می‌کنند و شناسهٔ عددی نسخهٔ جدید را برمی‌گردانند. [مثال کپی به کانال آرشیو](routing.md)

`await message.forward_to(chat_id)` و `await bot.forward_message(chat_id, from_chat_id, message_id)` مدل `Message` پیام فورواردشده را برمی‌گردانند. [مثال فوروارد به گروه مدیران](routing.md)

در پیام **دریافتی**، `message.forward_origin` مدل `ForwardOrigin` با فیلدهای اختیاری `user`، `chat`، `message_id` و `date` است، یا اگر هیچ‌کدام قابل خواندن نباشند `None`. این نما از `forward_from`، `forward_from_chat`، `forward_from_message_id` و `forward_date` گزارش‌شده ساخته می‌شود؛ جای خالی را با فرستندهٔ فعلی پر نمی‌کند و درخواست شبکه ندارد. این اطلاعات هویت یا مجوز کسی را ثابت نمی‌کنند و نباید بی‌دلیل به گفتگو یا لاگ دیگری فرستاده شوند.

`await message.delete()` و `await bot.delete_message(chat_id, message_id)` نتیجهٔ بولی حذف را برمی‌گردانند. [مثال حذف با ریپلای و مجوزهای لازم](routing.md)

## سنجاق پیام

`await message.pin()` و `await message.unpin()` همان پیام را سنجاق می‌کنند یا از سنجاق برمی‌دارند. اگر شناسه‌ها را دارید، از `await bot.pin_chat_message(chat_id, message_id)` و `await bot.unpin_chat_message(chat_id, message_id)` استفاده کنید. `await bot.unpin_latest_chat_message(chat_id)` عمداً بدون شناسهٔ پیام، یک سنجاق را برمی‌دارد: بله جدیدترین پیام سنجاق‌شده را بر اساس **زمان اصلی ارسال پیام** انتخاب می‌کند، نه آخرین نوبت سنجاق‌کردن. با `unpin_all_chat_messages()` که همه را برمی‌دارد متفاوت است. برای عملیات دقیق روی پیام معلوم، شناسهٔ همان پیام را بدهید. [امضای متد و راهنما](bot-api.md)

<a id="typed-admin-errors"></a>

## ورودی عملیات تغییر‌دهنده و خطا

| عملیات | شرط ورودی که کتابخانه محلی بررسی می‌کند |
| --- | --- |
| تنظیم مشخصات بازو | نام، ۱ تا ۶۴ نویسه و نه فقط فاصله؛ معرفی و معرفی کوتاه به‌ترتیب حداکثر ۵۱۲ و ۲۵۵ نویسه، رشتهٔ خالی مجاز. عکس، `pathlib.Path`. هر گزینهٔ تنظیمات، `bool` یا `None`؛ `None` یعنی فیلد ارسال نشود. |
| ساخت، ویرایش یا حذف تاپیک | مقصد عدد یا رشتهٔ معتبر غیرخالی؛ برای ویرایش یا حذف، شناسهٔ تاپیک `int` واقعی. نام حداکثر ۶۴ نویسه؛ ساخت نام خالی نمی‌پذیرد، اما ویرایش می‌تواند نام خالی را به بله بفرستد. |
| حذف، سنجاق، کپی یا فوروارد پیام | شناسهٔ پیام `int` واقعی است، نه `bool` یا رشتهٔ رقم‌ها. مقصد و برای کپی/فوروارد مبدأ باید شناسهٔ عددی یا رشتهٔ معتبر غیرخالی باشند. |

ورودی خارج از نوع یا قالب در مسیرهای بالا پیش از درخواست با `TypeError` یا `ValueError` متوقف می‌شود. قبول محلی یعنی درخواست قابل ساخت است، نه مجوز انجام کار. در بسیاری از این متدهای اختصاصی، توضیح آزاد خطای بله برای جلوگیری از بازتاب متن یا دادهٔ خصوصی حذف می‌شود، اما `APIError.status_code`، `error_code` و در صورت وجود مقدار معتبر `retry_after` قابل استفاده‌اند. این رفتار را به همهٔ فراخوانی‌های خام `bot.call()` تعمیم ندهید. [مدیریت ارسال نامشخص و لاگ امن](operator-checklist.md)

## دانلود رسانه

`await bot.download_file(file_id, destination, max_size=...)` فایل کامل را بدون جایگزینی مقصد موجود می‌نویسد و مسیر مطلق `Path` را برمی‌گرداند؛ `max_size` اختیاری و برحسب بایت است. متدهای `download_photo`، `download_video`، `download_document`، `download_audio`، `download_voice`، `download_animation` و `download_sticker` روی `Message` همان سقف را می‌پذیرند. `download_media(destination, *, max_size=None)` بدون تشخیص حدسی فقط وقتی ادامه می‌دهد که پیام یک نوع رسانهٔ قابل دانلود داشته باشد؛ با نبود رسانه یا وجود چند نوع، پیش از دانلود `ValueError` می‌دهد. برای عکس از بهترین عکس پیام استفاده می‌شود. [مثال‌های دانلود](media.md)

## ابزار خط فرمان

`python -m batoon init PATH --with-test --with-sqlite --env SUPPORT_BOT_TOKEN` پوشهٔ شروع را بدون تغییر پوشهٔ موجود می‌سازد. `python -m batoon project-check PATH --with-test` فقط فایل‌های لازم را بررسی می‌کند و کد را اجرا نمی‌کند. مقدار محرمانهٔ توکن را در فرمان وارد نکنید.

`python -m batoon doctor --environment-only [--json]` نسخهٔ پایتون، وضعیت محیط مجازی و فرادادهٔ نصب `batoon` و `httpx` را گزارش می‌دهد. توکن و حتی وضعیت متغیر آن را نمی‌خواند، با `--env` ترکیب نمی‌شود و به شبکه وصل نمی‌شود. کد صفر فقط یعنی پایتون حداقل لازم را دارد و فرادادهٔ هر دو بسته قابل خواندن و معتبر است؛ برای بررسی سازگاری وابستگی‌ها `pip check` را جدا اجرا کنید. [فرمان‌ها و خروجی‌ها](starter-tools.md)
