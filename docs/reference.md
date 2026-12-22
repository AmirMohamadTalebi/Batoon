# مدل‌ها و API عمومی

مدل‌های معرفی‌شده در این صفحه از بستهٔ `batoon` قابل import هستند. برای فهرست کامل امضاها، پارامترهای کلیدی و خروجی هر متد، [مرجع امضای متدهای Bot](bot-api.md) را ببینید.

## App

`bt.App` راه سادهٔ کنار هم قرار دادن Bot و Router است. [مرجع کامل متدها، پارامترها و نمونه‌های App](app.md).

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
| `await bot.set_webhook(url: str) -> bool` | ثبت نشانی HTTPS (درگاه ۴۴۳ یا ۸۸)؛ رشتهٔ خالی وب‌هوک را غیرفعال می‌کند. |
| `await bot.get_webhook_info() -> WebhookInfo` | وضعیت بدون هیچ تغییر؛ `url: str` و ویژگی فقط‌خواندنی `is_active: bool`. |
| `await bot.delete_webhook() -> bool` | غیرفعال‌سازی صریح وب‌هوک، بدون اجرای خودکار polling. |

[راهنمای وب‌هوک و روش جابه‌جایی بین حالت‌ها](updates.md#webhook). برای تشخیص دستیِ تحویل تکراری بدون اجرای دوبارهٔ handler، [SQLiteWebhookReceiptStore](webhook-receipts.md) را ببینید.

## نام، معرفی و عکس پروفایل بازو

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

`await bot.send_text(chat_id, text, **params)` مدل `Message` را برای ویرایش یا سنجاق بعدی برمی‌گرداند. `await bot.send_message(chat_id, text, **params)` همان درخواست را با خروجی دیکشنری خام انجام می‌دهد. [نمونهٔ ارسال و ویرایش](client.md#send-text)

## ارسال رسانه‌های دیگر

`await bot.send_audio(chat_id, audio, ...)`، `await bot.send_voice(chat_id, voice, ...)`، `await bot.send_animation(chat_id, animation, ...)` و `await bot.send_sticker(chat_id, sticker)` همگی مدل Message برمی‌گردانند؛ فایل محلی با Path، شناسه یا URL با رشته. گزینه‌های هر متد و محدودیت‌های بله در [راهنمای رسانه](media.md) توضیح داده شده‌اند.

## استیکر، نظر و بخش‌های مشخص‌شدهٔ پیام

- `await bot.upload_sticker_file(user_id, sticker: Path)` مقدار خام result را برمی‌گرداند؛ فرمت و اندازه را طبق [راهنمای بستهٔ استیکر](media.md) بررسی کنید.
- `await bot.create_new_sticker_set(user_id, name, title, stickers)` و `await bot.add_sticker_to_set(user_id, name, sticker)` خروجی bool دارند. اجزای InputSticker باید ساختار خام تأییدشده باشند؛ مرجع بله فیلدهای داخلی را اعلام نکرده است.
- `await bot.ask_review(user_id, delay_seconds)` خروجی bool درخواست را برمی‌گرداند؛ دریافت نظر را تضمین نمی‌کند. درخواست کاربر باید صریح باشد. [راهنمای کلاینت](client.md).
- `MessageEntity(type, offset, length)` موقعیت برحسب واحد UTF-16 را نگه می‌دارد؛ `entity.extract(text)` متن آن بازه یا None می‌دهد. `message.entities` و `message.typed_caption_entities` مجموعهٔ مدل‌ها را می‌دهند؛ `message.caption_entities` خامِ قبلی حفظ شده است. [شرح و مثال فارسی](filters.md).

## مشاهدهٔ کیف پول

- `await bot.inquire_transaction(transaction_id: str) -> Transaction` یک درخواست فقط‌خواندنی انجام می‌دهد و مدل دارای id، status، user_id، amount به ریال و created_at خام برمی‌گرداند. وضعیت ناشناخته موفقیت نیست.
- `message.invoice`، `message.successful_payment` و `update.pre_checkout_query` مدل‌های اختیاری برای خواندن داده هستند؛ در دادهٔ ناقص None. پیش‌پرداخت و نتیجهٔ مینی‌اپ مدرک پرداخت نیست. هندلر مستقل `on_pre_checkout_query` اختیاری است؛ خودش هیچ تصمیم مالی یا پاسخی نمی‌فرستد. [فیلدها و محدودیت‌ها](client.md).

## آلبوم عکس و ویدیو

`AlbumPhoto(media: str | Path, caption=None)` و `AlbumVideo(media: str | Path, caption=None, width=None, height=None, duration=None, thumbnail=None)` مدل ورودی آلبوم هستند. برای فایل محلی `Path` و برای شناسه یا URL رشته بدهید. `await bot.send_media_group(chat_id, media, *, reply_to_message_id=None)` فهرست مدل‌های Message را برمی‌گرداند. [مثال، محدودیت‌ها و جزئیات ارسال آلبوم](media.md).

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
| `Update` | `update_id`، `message: Message \| None` برای پیام تازه، `edited_message: Message \| None` برای ویرایش، `callback_query: CallbackQuery \| None` و `raw` |

در پیام سرویس گروه، `Message.new_chat_members` نوع `tuple[User, ...]` و `Message.left_chat_member` نوع `User | None` دارد. این‌ها عضوهای رویداد را نشان می‌دهند، نه فرستندهٔ پیام یا نقش فعلی عضو. [فیلترها و نمونه](filters.md#membership-events).

`Message.from_dict(bot, data)`، `CallbackQuery.from_dict(bot, data)` و `Update.from_dict(bot, data)` دادهٔ خام بله را به مدل تبدیل می‌کنند. Bot به مدل متصل است تا `reply()` و `answer()` بتوانند درخواست بفرستند. مدل‌های یک Update آماده باید به همان Bot تعلق داشته باشند؛ Router در صورت اختلاف پیش از اجرای هندلر خطای ValueError می‌دهد. شناسهٔ رویداد از Update.from_dict به مدل پیام تازه، پیام ویرایش‌شده یا callback ورودی منتقل می‌شود؛ مدل مستقل یا پیام ارسال‌شده به‌صورت پیش‌فرض update_id=None دارد. [راهنمای App](app.md).

```python
event = bt.Update.from_dict(bot, payload)
if event.callback_query is not None:
    print(event.callback_query.data)
```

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
| <code>App.state_for(message: Message &#124; CallbackQuery) -&gt; BoundState</code> | اتصال شناسهٔ گفتگو و فرستنده یا کلیک‌کنندهٔ متعلق به همان Bot؛ عملیات get/set/clear همچنان صریح است. |
| `BoundState.transition(expected, new_state, *, data=None)` | [تغییر اتمی مرحله](app.md#atomic-state-transition)؛ فقط اگر نام فعلی برابر `expected` باشد نام و داده‌ها را جایگزین می‌کند. `None` یعنی انتظار نبودن رکورد. |
| `TransitionStateStore` | قابلیت اختیاری برای ذخیره‌ساز سفارشی؛ قرارداد قبلی `StateStore` تغییری نکرده است. |
| `App(..., state_store=store)` | استفاده از ذخیره‌ساز انتخابی به‌جای حافظهٔ پیش‌فرض. |

[آموزش مرحله‌ای و محدودیت‌ها](app.md#conversation-state).

## Router و دریافت

| عضو | قرارداد |
| --- | --- |
| `Router.describe_routes(*, include_callback_data=False)` | [گزارش فقط‌خواندنی](routing.md#route-manifest) از نوع `RouteManifest`؛ دادهٔ callback پیش‌فرض پنهان است |
| `Router.include_router(other)` | [ترکیب مسیرهای روترها](routing.md#router-composition) با بررسی تداخل؛ بدون تغییر مسیرهای مبدأ |
| `Router.command(name, *, aliases=(), filter=None)` | ثبت هندلر فرمان و نام‌های جایگزین با شرط اختیاری |
| `Router.on_message` | دکوراتور پیام عمومی با یک Message |
| `Router.on_message(filter)` | دکوراتور پیام با [شرط متن یا رسانه](filters.md) |
| `Router.on_edited_message` یا `Router.on_edited_message(filter)` | دکوراتور عمومی یا شرطی [پیام ویرایش‌شده](routing.md#edited-messages) |
| `Router.callback(data)` | دکوراتور هندلر CallbackQuery برای تطبیق دقیق داده |
| `Router.callback_group(namespace)` | دکوراتور [گروه callback](callbacks.md#callback-groups) با ورودی `(callback, value: str)`؛ بعد از کلید دقیق و قبل از هندلر عمومی |
| `Router.on_callback` | دکوراتور عمومی برای callbackهایی که با کلید دقیق یا گروه تطبیق ندارند |
| `await router.dispatch(bot, update, username=None)` | قبول دیکشنری خام یا Update |
| `run_polling(bot, router, *, offset_store=None, timeout=20, on_error=None)` | اجرای مستقل |
| `await start_polling(bot, router, *, offset_store=None, timeout=20, on_error=None)` | اجرا در حلقهٔ رویداد موجود |
| `on_error` | تابع ناهمگام اختیاری با ورودی `(update_id: int, error: Exception)`. [مثال ثبت خطا](updates.md) |
| `OffsetStore` | پروتکل دارای `async load() -> int \| None` و `async save(offset: int) -> None` |
| `AdvancingOffsetStore` | کلاس پایهٔ اختیاری برای ذخیره‌سازهای سفارشی با `async advance(next_offset)` اتمی و غیرکاهشی، علاوه بر `load/save`. [راهنما](updates.md) |
| `ProjectStores.sqlite(path, *, project_key)` | [سه ذخیره‌ساز محلی با فایل و کلید یکسان](app.md#project-stores)، بدون باز کردن فایل در زمان ساخت |
| `SQLiteOffsetStore(path, *, project_key=None)` | پیاده‌سازی آمادهٔ `OffsetStore` برای فایل SQLite محلی. [مثال استفاده در polling](updates.md) |

## دکمه و کیبورد

`CallbackQuery.message` از نوع `Message | None` است. برای ویرایش از `await message.edit_text(text, reply_markup=...)`، `await message.edit_caption(caption, reply_markup=...)` و `await message.edit_reply_markup(reply_markup)` استفاده کنید. خروجی، نتیجهٔ خام بله است. [حالت‌های حفظ و حذف کیبورد](callbacks.md)

| عضو | قرارداد |
| --- | --- |
| `InlineButton.callback(text, data, *, style=None)` | دکمهٔ callback |
| `InlineButton.link(text, url, *, style=None)` | دکمهٔ لینک |
| `InlineButton.copy_text(text, value, *, style=None)` | کپی متن |
| `InlineButton.web_app(text, url, *, style=None)` | باز کردن مینی‌اپ HTTPS |
| `InlineButton.disabled(text)` | دکمهٔ غیرفعال |
| `ButtonStyle` | یکی از `"primary"`، `"success"` یا `"danger"` |
| `InlineButton.to_dict()` | تبدیل دکمه به قالب ارسالی |
| `InlineRow(*buttons)` | ساخت ردیف با ۱ تا ۴ دکمه. `to_list()` دادهٔ ارسالی ردیف را می‌دهد |
| `InlineKeyboard(*rows)` | کیبورد خالی یا با ردیف‌های آماده |
| `keyboard.row(*buttons)` | افزودن یک ردیف و برگرداندن همان کیبورد |
| `keyboard.to_dict()` | قالب `reply_markup` برای وب‌سرویس بله |
| `ReplyKeyboardMarkup(*rows)` | سازندهٔ [کیبورد پاسخ گفتگو](keyboard.md#reply-keyboard)؛ هر ردیف دنباله‌ای از رشته یا `KeyboardButton` است. |
| `reply_keyboard.row(*buttons)` | افزودن یک ردیف غیرخالی و برگرداندن همان کیبورد |
| `KeyboardButton(text, ...)` | دکمهٔ تایپ‌دار کیبورد پاسخ؛ سازنده‌های `.contact()`، `.location()` و `.web_app()` برای رفتار ویژه |
| `ReplyKeyboardRemove()` | بازگرداندن صفحه‌کلید عادی با `reply_markup` یک پیام تازه، نه ویرایش پیام قدیمی |

امضاها و مثال‌های Bot و خطاها در [مرجع کلاینت](client.md) و نمونهٔ انتها‌به‌انتها در [راهنمای کیبورد](keyboard.md) آمده‌اند.

## کپی، فوروارد و حذف پیام

`await message.copy_to(chat_id)` و `await bot.copy_message(chat_id, from_chat_id, message_id)` پیام را در مقصد کپی می‌کنند و شناسهٔ عددی نسخهٔ جدید را برمی‌گردانند. [مثال کپی به کانال آرشیو](routing.md)

`await message.forward_to(chat_id)` و `await bot.forward_message(chat_id, from_chat_id, message_id)` مدل `Message` پیام فورواردشده را برمی‌گردانند. [مثال فوروارد به گروه مدیران](routing.md)

`await message.delete()` و `await bot.delete_message(chat_id, message_id)` نتیجهٔ بولی حذف را برمی‌گردانند. [مثال حذف با ریپلای و مجوزهای لازم](routing.md)

## سنجاق پیام

`await message.pin()` و `await message.unpin()` همان پیام را سنجاق می‌کنند یا از سنجاق برمی‌دارند. اگر شناسه‌ها را دارید، از `await bot.pin_chat_message(chat_id, message_id)` و `await bot.unpin_chat_message(chat_id, message_id)` استفاده کنید. نتیجهٔ هر چهار متد بولی است. [مثال فرمان‌ها و مجوزهای لازم](routing.md)

## دانلود رسانه

`await bot.download_file(file_id, destination)` و میان‌برهای `await message.download_photo(destination)`، `await message.download_video(destination)` و `await message.download_document(destination)` مسیر ذخیره‌شده را به‌شکل `Path` برمی‌گردانند. هر چهار متد `max_size=` را به‌عنوان سقف اختیاری دانلود برحسب بایت می‌پذیرند. [مثال‌های دانلود](media.md)
