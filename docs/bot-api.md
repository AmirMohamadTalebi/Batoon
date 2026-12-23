# مرجع امضای متدهای Bot

این صفحه **۶۵ نام درخواست بلهٔ دارای رابط نام‌دار در کد Batoon** را فهرست می‌کند؛ ۶۱ رابط روی `Bot` و ۴ رابط روی `Message` یا `CallbackQuery` است. این تعداد مربوط به این فهرست و کد کتابخانه است، نه شمار کل متدهای سرویس بله. ردیف‌های «—» سازنده یا کمک‌تابع پایتون‌اند و متد مستقلی در بله نیستند. [آزمون قرارداد امضاها](https://github.com/AmirMohamadTalebi/Batoon/blob/main/tests/test_bot_api_docs.py) برای مقایسهٔ ایستای نام، پارامتر، مقدار پیش‌فرض و annotation خروجی با کد نوشته شده است؛ این مقایسه نه پوشش همهٔ گزینه‌های بله است و نه شاهد اجرای زنده. [راهنمای پوشش](api-coverage.md)

`bot` یعنی یک شیء `bt.Bot` و `bt` نام کوتاه `batoon` است. همهٔ ردیف‌ها به‌جز ساخت `bt.Bot(...)` و `bt.Bot.from_env(...)` ناهمگام‌اند و در تابع `async` با `await` اجرا می‌شوند. `*` یعنی پارامترهای بعد از آن باید با نام فرستاده شوند؛ `**params` یعنی پارامترهای کلیدی اضافه، نه پشتیبانی تضمینی از هر گزینه. `Any` یعنی نوع خروجی آن متد تضمین نشده است؛ برای رابط‌های با خروجی خام، آن را بدون بررسی رشته یا دیکشنری فرض نکنید. `Self` یعنی نمونه‌ای از همان کلاس.

در امضا، `_ReplyMarkup` نام داخلیِ نوع «`InlineKeyboard`، `ReplyKeyboardMarkup`، `ReplyKeyboardRemove` یا `dict[str, Any]`» است. `_MarkupDefault.KEEP` یعنی با ندادن `reply_markup`، ویرایش متن یا کپشن کیبورد ثبت‌شده در همان مدل پیام را دوباره می‌فرستد؛ اگر مدل کیبورد نداشته باشد فیلد را نمی‌فرستد. این مقدار آخرین وضعیت کیبورد را از سرور نمی‌خواند. برای حذف کیبورد اینلاین در ویرایش، `None` را صریح بدهید. این نام‌های داخلی را در کد خودتان import نکنید. `ChatAction` یکی از مقادیر `typing`، `upload_photo`، `record_video`، `upload_video`، `record_voice`، `upload_voice` یا `choose_sticker` است.

## دریافت رویداد و وب‌هوک

[راهنمای polling، دریافت دستی و وب‌هوک](updates.md). در فراخوانی تکی `get_updates()`، `limit` در بازهٔ ۱ تا ۱۰۰ و `timeout` عدد صحیح نامنفی است. `offset` می‌تواند رویدادهای قبلی صف را تأیید کند؛ آن را برای آزمایش کنار poller فعال همان بازو استفاده نکنید. `set_webhook("")` غیرفعال‌سازی صریح است؛ نشانی پر باید HTTPS معتبر روی درگاه مجاز باشد. در `get_webhook_info()` پاسخ ناسازگار، وضعیت غیرفعال حساب نمی‌شود.

| نام در API بله | امضای پایتون | نوع خروجی |
| --- | --- | --- |
| `getUpdates` | <code>bot.get_updates(*, offset: int &#124; None = None, limit: int &#124; None = None, timeout: int &#124; None = None)</code> | <code>list[Update]</code> |
| `setWebhook` | <code>bot.set_webhook(url: str)</code> | <code>bool</code> |
| `deleteWebhook` | <code>bot.delete_webhook()</code> | <code>bool</code> |
| `getWebhookInfo` | <code>bot.get_webhook_info()</code> | <code>WebhookInfo</code> |

## پیام، ویرایش و تعامل

[پیام و مسیریابی](routing.md) · [ویرایش و پاسخ callback](callbacks.md) · [درخواست اختیاری نظر](client.md#ask-review).

در [ارسال متن بله](https://docs.bale.ai/#sendmessage)، `reply_to_message_id`، `message_thread_id` و `reply_markup` گزینه‌های مستندند. `**params` در `send_message()` به معنی تضمین پشتیبانی از گزینه‌ای مثل `parse_mode` نیست. `send_message()` نتیجه را به شکل دیکشنری می‌دهد؛ `send_text()` متن، مقصد و نوع شناسه‌های پاسخ یا تاپیک را پیش از درخواست بررسی می‌کند و مدل `Message` می‌دهد. `message.answer()` و `message.reply()` برای پیام تاپیک‌دار اجازه نمی‌دهند با `message_thread_id=None` تاپیک حذف و مقصد ناخواسته عمومی شود. طبق [راهنمای پاسخ callback بله](https://docs.bale.ai/#answercallbackquery)، پذیرش درخواست به‌معنی نمایش اعلان در همهٔ کلاینت‌ها نیست.

| نام در API بله | امضای پایتون | نوع خروجی |
| --- | --- | --- |
| `sendMessage` | <code>bot.send_message(chat_id: int &#124; str, text: str, **params: Any)</code> | <code>dict[str, Any]</code> |
| `forwardMessage` | <code>bot.forward_message(chat_id: int &#124; str, from_chat_id: int &#124; str, message_id: int)</code> | <code>Message</code> |
| `copyMessage` | <code>bot.copy_message(chat_id: int &#124; str, from_chat_id: int &#124; str, message_id: int)</code> | <code>int</code> |
| `editMessageText` | <code>message.edit_text(text: str, *, reply_markup: InlineKeyboard &#124; dict[str, Any] &#124; None &#124; _MarkupDefault = _MarkupDefault.KEEP, **params: Any)</code> | <code>dict[str, Any] &#124; bool</code> |
| `editMessageCaption` | <code>message.edit_caption(caption: str, *, reply_markup: InlineKeyboard &#124; dict[str, Any] &#124; None &#124; _MarkupDefault = _MarkupDefault.KEEP, **params: Any)</code> | <code>dict[str, Any] &#124; bool</code> |
| `editMessageReplyMarkup` | <code>message.edit_reply_markup(reply_markup: InlineKeyboard &#124; dict[str, Any] &#124; None)</code> | <code>dict[str, Any] &#124; bool</code> |
| `deleteMessage` | <code>bot.delete_message(chat_id: int &#124; str, message_id: int)</code> | <code>bool</code> |
| `answerCallbackQuery` | <code>callback.answer(text: str &#124; None = None, *, show_alert: bool = False)</code> | <code>bool</code> |
| `sendChatAction` | <code>bot.send_chat_action(chat_id: int &#124; str, action: ChatAction)</code> | <code>bool</code> |
| `askReview` | <code>bot.ask_review(user_id: int, delay_seconds: int)</code> | <code>bool</code> |

## رسانه، کارت تماس و موقعیت

[ارسال رسانه و دانلود](media.md) · [کارت تماس و موقعیت](client.md#send-contact-location). در متدهای ارسال رسانه، فایل محلی را با `Path` بدهید؛ رشته به‌عنوان شناسهٔ فایل یا نشانی به سرویس می‌رود. `attach://...` ورودی کاربر نیست؛ کتابخانه رشتهٔ پیوست را موقع ارسال فایل محلی می‌سازد. `send_media_group()` همهٔ آیتم‌ها و مسیرهای فایل محلی را پیش از درخواست بررسی می‌کند، ولی قالب و پذیرش سمت سرویس را تضمین نمی‌کند. `get_file()` فقط فراداده را می‌گیرد؛ `download_file()` محتوای فایل را هم می‌گیرد.

| نام در API بله | امضای پایتون | نوع خروجی |
| --- | --- | --- |
| `sendPhoto` | <code>bot.send_photo(chat_id: int &#124; str, photo: Path &#124; str, **params: Any)</code> | <code>Message</code> |
| `sendVideo` | <code>bot.send_video(chat_id: int &#124; str, video: Path &#124; str, **params: Any)</code> | <code>Message</code> |
| `sendDocument` | <code>bot.send_document(chat_id: int &#124; str, document: Path &#124; str, **params: Any)</code> | <code>Message</code> |
| `sendAudio` | <code>bot.send_audio(chat_id: int &#124; str, audio: Path &#124; str, *, caption: str &#124; None = None, reply_to_message_id: int &#124; None = None, reply_markup: _ReplyMarkup &#124; None = None, message_thread_id: int &#124; None = None)</code> | <code>Message</code> |
| `sendVoice` | <code>bot.send_voice(chat_id: int &#124; str, voice: Path &#124; str, *, caption: str &#124; None = None, reply_to_message_id: int &#124; None = None, reply_markup: _ReplyMarkup &#124; None = None, message_thread_id: int &#124; None = None)</code> | <code>Message</code> |
| `sendAnimation` | <code>bot.send_animation(chat_id: int &#124; str, animation: Path &#124; str, *, reply_to_message_id: int &#124; None = None, reply_markup: _ReplyMarkup &#124; None = None, message_thread_id: int &#124; None = None)</code> | <code>Message</code> |
| `sendMediaGroup` | <code>bot.send_media_group(chat_id: int &#124; str, media: Sequence[AlbumPhoto &#124; AlbumVideo], *, reply_to_message_id: int &#124; None = None)</code> | <code>list[Message]</code> |
| `sendLocation` | <code>bot.send_location(chat_id: int &#124; str, latitude: float, longitude: float, *, horizontal_accuracy: float &#124; None = None, reply_to_message_id: int &#124; None = None, reply_markup: _ReplyMarkup &#124; None = None)</code> | <code>Message</code> |
| `sendContact` | <code>bot.send_contact(chat_id: int &#124; str, phone_number: str &#124; int, first_name: str, *, last_name: str &#124; None = None, reply_to_message_id: int &#124; None = None, reply_markup: _ReplyMarkup &#124; None = None)</code> | <code>Message</code> |
| `getFile` | <code>bot.get_file(file_id: str)</code> | <code>File</code> |

## گفت‌وگو، عضویت و دسترسی مدیر

[مدیریت گروه و مجوزها](client.md#chat-admin) · [دعوت و اطلاعات گفتگو](client.md) · [خروج بازو](client.md#leave-chat).

| نام در API بله | امضای پایتون | نوع خروجی |
| --- | --- | --- |
| `getChat` | <code>bot.get_chat(chat_id: int &#124; str)</code> | <code>ChatFullInfo</code> |
| `getChatAdministrators` | <code>bot.get_chat_administrators(chat_id: int &#124; str)</code> | <code>list[ChatMember]</code> |
| `getChatMembersCount` | <code>bot.get_chat_members_count(chat_id: int &#124; str)</code> | <code>int</code> |
| `getChatMember` | <code>bot.get_chat_member(chat_id: int &#124; str, user_id: int)</code> | <code>ChatMember</code> |
| `pinChatMessage` | <code>bot.pin_chat_message(chat_id: int &#124; str, message_id: int)</code> | <code>bool</code> |
| `unpinChatMessage` | <code>bot.unpin_chat_message(chat_id: int &#124; str, message_id: int)</code> | <code>bool</code> |
| — | <code>bot.unpin_latest_chat_message(chat_id: int &#124; str)</code> | <code>bool</code> |
| `unpinAllChatMessages` | <code>bot.unpin_all_chat_messages(chat_id: int &#124; str)</code> | <code>bool</code> |
| `setChatTitle` | <code>bot.set_chat_title(chat_id: int &#124; str, title: str)</code> | <code>Any</code> |
| `setChatDescription` | <code>bot.set_chat_description(chat_id: int &#124; str, description: str)</code> | <code>Any</code> |
| `deleteChatPhoto` | <code>bot.delete_chat_photo(chat_id: int &#124; str)</code> | <code>Any</code> |
| `createChatInviteLink` | <code>bot.create_chat_invite_link(chat_id: int &#124; str)</code> | <code>Any</code> |
| `revokeChatInviteLink` | <code>bot.revoke_chat_invite_link(chat_id: int &#124; str, invite_link: str)</code> | <code>Any</code> |
| `exportChatInviteLink` | <code>bot.export_chat_invite_link(chat_id: int &#124; str)</code> | <code>Any</code> |
| `banChatMember` | <code>bot.ban_chat_member(chat_id: int &#124; str, user_id: int)</code> | <code>bool</code> |
| `unbanChatMember` | <code>bot.unban_chat_member(chat_id: int &#124; str, user_id: int, *, only_if_banned: bool = True)</code> | <code>bool</code> |
| `promoteChatMember` | <code>bot.promote_chat_member(chat_id: int &#124; str, user_id: int, *, can_change_info: bool &#124; None = None, can_post_messages: bool &#124; None = None, can_edit_messages: bool &#124; None = None, can_delete_messages: bool &#124; None = None, can_manage_video_chats: bool &#124; None = None, can_invite_users: bool &#124; None = None, can_restrict_members: bool &#124; None = None)</code> | <code>bool</code> |
| `leaveChat` | <code>bot.leave_chat(chat_id: int &#124; str)</code> | <code>bool</code> |

`unpin_latest_chat_message()` متد جداگانه‌ای در API بله نیست: همان [`unpinChatMessage`](https://docs.bale.ai/#unpinchatmessage) را بدون `message_id` می‌فرستد. بله فقط سنجاق یک پیام را برمی‌دارد و پیام را بر اساس **زمان اصلی ارسال پیام** انتخاب می‌کند، نه زمان سنجاق‌شدن. برای یک پیامِ معلوم، شناسهٔ آن را به `unpin_chat_message()` بدهید؛ `unpin_all_chat_messages()` همهٔ سنجاق‌ها را برمی‌دارد.

## پروفایل بازو، منوی فرمان و تاپیک

[تنظیمات، فرمان‌ها و تاپیک‌ها](client.md).

| نام در API بله | امضای پایتون | نوع خروجی |
| --- | --- | --- |
| `getMe` | <code>bot.get_me()</code> | <code>dict[str, Any]</code> |
| `createForumTopic` | <code>bot.create_forum_topic(chat_id: int &#124; str, name: str)</code> | <code>ForumTopic</code> |
| `editForumTopic` | <code>bot.edit_forum_topic(chat_id: int &#124; str, message_thread_id: int, name: str)</code> | <code>bool</code> |
| `deleteForumTopic` | <code>bot.delete_forum_topic(chat_id: int &#124; str, message_thread_id: int)</code> | <code>bool</code> |
| `setMyCommands` | <code>bot.set_my_commands(commands: Sequence[BotCommand &#124; Mapping[str, str]])</code> | <code>bool</code> |
| `getMyCommands` | <code>bot.get_my_commands()</code> | <code>list[BotCommand]</code> |
| `deleteMyCommands` | <code>bot.delete_my_commands()</code> | <code>bool</code> |
| `setMySettings` | <code>bot.set_my_settings(*, can_join_groups: bool &#124; None = None, has_topics_enabled: bool &#124; None = None, allows_users_to_create_topics: bool &#124; None = None)</code> | <code>bool</code> |
| `setMyName` | <code>bot.set_my_name(name: str)</code> | <code>bool</code> |
| `getMyName` | <code>bot.get_my_name()</code> | <code>str</code> |
| `setMyDescription` | <code>bot.set_my_description(description: str)</code> | <code>bool</code> |
| `getMyDescription` | <code>bot.get_my_description()</code> | <code>str</code> |
| `setMyShortDescription` | <code>bot.set_my_short_description(short_description: str)</code> | <code>bool</code> |
| `getMyShortDescription` | <code>bot.get_my_short_description()</code> | <code>str</code> |
| `setMyProfilePhoto` | <code>bot.set_my_profile_photo(photo: Path)</code> | <code>bool</code> |
| `removeMyProfilePhoto` | <code>bot.remove_my_profile_photo()</code> | <code>bool</code> |

## استیکر و بستهٔ استیکر

[ارسال استیکر](media.md#send-sticker) · [آپلود و ساخت بسته](media.md#sticker-packs). خروجی آپلود خام است و فیلدهای داخلی `InputSticker` در مرجع عمومی بله کامل مستند نشده‌اند.

| نام در API بله | امضای پایتون | نوع خروجی |
| --- | --- | --- |
| `sendSticker` | <code>bot.send_sticker(chat_id: int &#124; str, sticker: Path &#124; str)</code> | <code>Message</code> |
| `uploadStickerFile` | <code>bot.upload_sticker_file(user_id: int, sticker: Path)</code> | <code>Any</code> |
| `createNewStickerSet` | <code>bot.create_new_sticker_set(user_id: int, name: str, title: str, stickers: Sequence[Mapping[str, Any]])</code> | <code>bool</code> |
| `addStickerToSet` | <code>bot.add_sticker_to_set(user_id: int, name: str, sticker: Mapping[str, Any])</code> | <code>bool</code> |

## صورتحساب و کیف‌پول

[مدل‌های پرداخت، تصمیم صریح و استعلام](client.md). ساخت صورتحساب یا پذیرش درخواست پیش‌پرداخت تأیید نهایی نیست و خودکار انجام نمی‌شود؛ استعلام فقط خواندنی است.

| نام در API بله | امضای پایتون | نوع خروجی |
| --- | --- | --- |
| `sendInvoice` | <code>bot.send_invoice(chat_id: int &#124; str, *, title: str, description: str, payload: str, provider_token: str, prices: Sequence[LabeledPrice], photo_url: str &#124; None = None, reply_to_message_id: int &#124; None = None, message_thread_id: int &#124; None = None)</code> | <code>Message</code> |
| `createInvoiceLink` | <code>bot.create_invoice_link(*, title: str, description: str, payload: str, provider_token: str, prices: Sequence[LabeledPrice])</code> | <code>str</code> |
| `answerPreCheckoutQuery` | <code>bot.answer_pre_checkout_query(pre_checkout_query_id: str, *, ok: bool, error_message: str &#124; None = None)</code> | <code>bool</code> |
| `inquireTransaction` | <code>bot.inquire_transaction(transaction_id: str)</code> | <code>Transaction</code> |

## سازنده و کمک‌تابع‌ها

[ساخت کلاینت](client.md) · [فراخوانی خام](client.md#raw-api-call) · [دانلود فایل](media.md). `download_file`، `get_me_user` و `send_text` کمک‌تابع‌های کتابخانه‌اند، نه نام‌های جدا در API بله. `get_me_user` از همان `getMe` برای گرفتن مدل کاربر و `send_text` از همان `sendMessage` برای گرفتن مدل پیام استفاده می‌کنند.

**چه وقت `call()`؟** اگر رابط اختصاصی هست، معمولاً اول آن را انتخاب کنید. اگر لازم است درخواست JSON مستندِ دیگری بسازید، `bot.call("getChatMembersCount", chat_id=42)` نام بله را می‌گیرد و مقدار خام `result` را برمی‌گرداند، نه مسیر پایتون یا مدل اختصاصی. خطاهای عمومی پاسخ همچنان برقرارند، ولی همهٔ بررسی‌های اختصاصی و سیاست عدم تغییر مسیر هر رابط را در آن فرض نکنید. فایل محلی، فرمان روتر و تصمیم دسترسی را نمی‌توان با این راه جایگزین کرد.

| نام در API بله | امضای پایتون | نوع خروجی |
| --- | --- | --- |
| — | <code>bt.Bot(token: str, *, http_client: httpx.AsyncClient &#124; None = None)</code> | <code>Bot</code> |
| — | <code>bt.Bot.from_env(variable: str = 'BALE_BOT_TOKEN', *, http_client: httpx.AsyncClient &#124; None = None)</code> | <code>Self</code> |
| — | <code>bot.aclose()</code> | <code>None</code> |
| — | <code>bot.call(method: str, **params: Any)</code> | <code>Any</code> |
| — | <code>bot.get_me_user()</code> | <code>User</code> |
| — | <code>bot.send_text(chat_id: int &#124; str, text: str, **params: Any)</code> | <code>Message</code> |
| — | <code>bot.download_file(file_id: str, destination: Path &#124; str, *, max_size: int &#124; None = None)</code> | <code>Path</code> |
