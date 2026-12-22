# پوشش API بله در Batoon

**نسخهٔ بررسی‌شده:** `Batoon 0.19.0`، در مقایسه با [مستندات رسمی بازوی بله](https://docs.bale.ai/) در ۲۲ دسامبر ۲۰۲۶. این صفحه از روی کد و مستندات تهیه شده است؛ کار با حساب واقعی، مجوزهای بازو و رفتار نسخه‌های مختلف اپ بله در این بررسی آزموده نشده‌اند.

برای کارهای رایج، اول سراغ دستور اختصاصی پایتون بروید؛ مثلاً `await bot.send_photo(...)` برای فرستادن عکس. `bot.call(...)` راه خام است: نام رسمی متد و دادهٔ JSON را مستقیم به بله می‌فرستد، بی‌آنکه پشتیبانی از تمام ورودی‌ها یا مدل آمادهٔ خروجی را تضمین کند. اگر هنوز بازوی خودتان را اجرا نکرده‌اید، از [اولین ربات](quickstart.md) شروع کنید یا [پروژهٔ پشتیبانی آفلاین](first-project.md) را اجرا کنید.

## کدام دستور به کار من می‌آید؟

| نیاز | API پایتون و محدودیت |
| --- | --- |
| دریافت پیام‌ها و callback به‌صورت پیوسته | `app.run()`، `await app.start()` یا مسیر webhook با `app.dispatch(...)`. برای دریافت دستی یک دسته، `await bot.get_updates(offset=..., limit=..., timeout=...)` مدل‌های `Update` را می‌دهد ولی هندلر اجرا نمی‌کند. آن را با polling همان بازو هم‌زمان اجرا نکنید؛ `offset` می‌تواند روی صف بله اثر بگذارد. [رفتار offset و دریافت دستی](updates.md) |
| جلوگیری اختیاری از اجرای دوبارهٔ وب‌هوک | `SQLiteWebhookReceiptStore` شناسهٔ رویداد را برای هر پروژه جدا نگه می‌دارد؛ اگر قبلاً رزرو شده باشد، میزبان دوباره هندلر را اجرا نمی‌کند. هیچ تضمین اثر خارجی دقیقاً یک‌بار نیست. [راهنمای دفتر رسید](webhook-receipts.md) |
| کشف بلوک‌های پیشنهادی | `WorkflowSpec.capabilities()` فهرست عملگرها و محدودیت‌های شمای فعلی را به صورت JSON مستقل می‌دهد؛ نه مجوز اجرا و نه تعریف یک جریان. [راهنمای گردش کار](workflow-spec.md) |
| پیش‌نمایش گردش کار مرتب | `WorkflowSpec` چند شرط و پاسخ پیشنهادی را روی پیام ساختگی بررسی می‌کند؛ اولین قانون منطبق برنده است و هیچ پیام واقعی ارسال نمی‌شود. [راهنمای گردش کار](workflow-spec.md) |
| پیش‌نمایش پاسخ پیشنهادی | `ActionSpec` متن پاسخ را به‌شکل JSON ذخیره و مقصد نمادین همان گفتگو را نشان می‌دهد؛ بدون ارسال یا مجوز اجرا. [راهنمای پیش‌نمایش](action-spec.md) |
| ذخیرهٔ شرط قابل بازخوانی | `FilterSpec` متن و نوع گفتگو و ترکیب‌های محدود را به‌صورت JSON می‌گیرد و به فیلتر Batoon تبدیل می‌کند؛ اجرای کد دلخواه ندارد. [راهنمای شرط‌ها](filter-spec.md) |
| تنظیم ذخیره‌سازهای پروژه | `ProjectStores.sqlite(...)` سه ذخیره‌ساز صریح را با نام پروژهٔ ثابت تنظیم می‌کند؛ هیچ مسیر دریافتی را فعال نمی‌کند؛ میزبان باید فقط یکی را انتخاب کند. [راهنمای App](app.md#project-stores) |
| حافظهٔ مرحلهٔ گفتگو | `app.state` مرحلهٔ هر کاربر در همان گفتگو را با ذخیره‌سازی اختیاری نگه می‌دارد؛ `app.state_for(message)` و `app.state_for(callback)` شناسه‌ها را از رویداد همان بازو می‌گیرند؛ حافظهٔ داخلی موقت و SQLite پایدار با کلید پروژه است. این امکانات کتابخانه‌اند، نه متد API بله. [راهنمای App](app.md#conversation-state) |
| فهرست مسیرها بدون اجرا | `app.describe_routes()` یک نمای فقط‌خواندنی از فرمان‌ها، فیلترها، تعداد callbackها و وجود هندلر پیش‌پرداخت می‌دهد؛ می‌توان آن را برای ابزار محلی به JSON تبدیل کرد. [راهنمای مسیریابی](routing.md#route-manifest) |
| کنار هم گذاشتن چند بخش ربات | هر `Router` مثل فهرست فرمان‌های یک بخش است: مثلاً «پشتیبانی» و «راهنما» هرکدام فهرست جدا دارند، ولی یک ربات پاسخ می‌دهد. `app.include_router(...)` مسیرهای ثبت‌شدهٔ هر بخش را به فهرست اصلی اضافه می‌کند؛ تغییر بعدیِ فهرستِ همان بخش به‌طور خودکار منتقل نمی‌شود و مسیرهای تکراری پذیرفته نمی‌شوند. [راهنمای مسیریابی](routing.md) |
| رسیدگی به ویرایش پیام | `@app.on_edited_message` مسیر جداگانه دارد؛ ویرایش، هندلر پیام تازه یا فرمان را دوباره اجرا نمی‌کند. [مسیریابی](routing.md#edited-messages) · [رویدادهای بله](https://docs.bale.ai/#update) |
| منوی اینلاین یا منوی پاسخ | `InlineKeyboard` و `InlineButton` یا `ReplyKeyboardMarkup`، `KeyboardButton` و `ReplyKeyboardRemove`. قابلیت‌های هر نوع دکمه متفاوت است؛ درخواست مخاطب و مکان به انتخاب کاربر وابسته است. [انواع کیبورد](keyboard.md) · [کیبورد پاسخ بله](https://docs.bale.ai/#replykeyboardmarkup) |
| فایل صوتی، پیام صوتی، انیمیشن و استیکر | برای ارسال به‌ترتیب از `bot.send_audio`، `bot.send_voice`، `bot.send_animation` و `bot.send_sticker` استفاده کنید. ورودی در `message.audio`، `message.voice`، `message.animation` و `message.sticker` به شکل مدل‌های `Audio`، `Voice`، `Animation` و `Sticker` خوانده می‌شود؛ اگر داده موجود یا معتبر نباشد آن فیلد `None` است. [ارسال و خواندن رسانه](media.md) |
| آلبوم عکس و ویدیو | `bot.send_media_group(...)` با `AlbumPhoto` و `AlbumVideo`؛ برای آلبوم صوتی، سند یا انیمیشن مدل اختصاصی در این متد وجود ندارد. [ارسال آلبوم](media.md) |
| دریافت یا ارسال مخاطب و مکان | `message.contact` و `message.location`، فیلترهای متناظر، و `bot.send_contact(...)` و `bot.send_location(...)` برای ارسال کارت و نقطهٔ ثابت. دادهٔ شخصی را فقط با اجازه و برای کاربرد مشخص جمع‌آوری یا ارسال کنید. [فیلترها](filters.md) · [کلاینت](client.md) |
| دریافت دادهٔ مینی‌اپ | `message.web_app_data` و `filters.web_app_data` صرفاً دادهٔ پیام را می‌خوانند؛ دادهٔ آن به‌تنهایی مدرک هویت یا پرداخت نیست. این قابلیت جایگزین ساخت مینی‌اپ یا اعتبارسنجی سمت سرور نیست. [مدل‌ها](reference.md) · [WebAppData در بله](https://docs.bale.ai/#webappdata) |
| مدیریت گروه یا لینک دعوت | برای مشاهده از `bot.get_chat(...)` استفاده کنید؛ لینک ممکن است در پاسخ نباشد. `export_chat_invite_link` فقط خواندن نیست و لینک قبلی را تعویض می‌کند؛ `revoke_chat_invite_link` نیز لینک داده‌شده را باطل می‌کند و جایگزین می‌سازد. ساخت لینک، تغییر مجوز عضو یا خروج بازو را فقط با اختیار لازم و پس از بررسی گفت‌وگوی هدف انجام دهید. [راهنمای گروه و دعوت](client.md) |
| خواندن بخش‌های مشخص متن یا کپشن | `message.entities` و `message.typed_caption_entities` مدل `MessageEntity` را برای **دادهٔ دریافتی** می‌دهند. نقطهٔ شروع و طول برحسب UTF-16 هستند؛ به‌جای برش مستقیم رشته، `entity.extract(...)` را روی متن اصلی اجرا کنید. این مدل برای ساخت بخش‌های قالب‌دارِ ارسالی نیست. [راهنمای متن و کپشن](filters.md) |
| فرستادن درخواست ثبت نظر | `bot.ask_review(...)` از بله می‌خواهد فرم نظر دربارهٔ همین بازو را نمایش دهد. این متد نظر ثبت نمی‌کند و متن یا امتیاز کاربر را برنمی‌گرداند. `True` یعنی درخواست پذیرفته شده، نه اینکه فرم نمایش داده شده یا کاربر نظر داده است. [راهنمای کلاینت](client.md) |
| صورتحساب، تصمیم پیش از پرداخت و استعلام | `bot.send_invoice(...)` صورتحساب می‌فرستد و `bot.create_invoice_link(...)` شناسهٔ صورتحساب قابل پرداخت می‌سازد. `bot.answer_pre_checkout_query(...)` فقط تصمیم صریح برنامه را به بله می‌فرستد؛ `bot.inquire_transaction(...)` صرفاً وضعیت را می‌خواند. هندلر پیش‌پرداخت به شکل مستقل و اختیاری ثبت می‌شود، اما هیچ تصمیم خودکاری گرفته نمی‌شود. [راهنمای کیف پول](client.md) |
| ساخت یا تکمیل بستهٔ استیکر | `bot.upload_sticker_file(...)` فایل محلی را می‌فرستد و `result` خام را برمی‌گرداند. ساخت بسته یا افزودن استیکر به شیء JSON معتبر `InputSticker` نیاز دارد؛ مرجع عمومی بله فیلدهای داخل آن را کامل مشخص نکرده است. کل پاسخ آپلود را به‌جای این شیء نگذارید. [راهنمای بستهٔ استیکر](media.md) |

**ربات‌ساز گرافیکی محلی هنوز در حد طرح است.** کنار هم گذاشتن Routerها یک ابزار کدنویسی برای مرتب کردن بخش‌های ربات است، نه صفحهٔ گرافیکی یا ساخت خودکار ربات. [پروژهٔ پشتیبانی آفلاین](first-project.md) یک نمونهٔ متنی برای امتحان این نوع گردش کار است.

اگر بله زمان انتظار معتبری همراه با خطا بفرستد، `APIError.retry_after` آن را به ثانیه نشان می‌دهد. Batoon به‌خاطر این فیلد خودش درخواست ارسال را تکرار نمی‌کند. [راهنمای خطاها](client.md)

## جدول کامل متدها

نام‌های جدول به شکل رسمی **بله** هستند. **نام‌دار** یعنی Batoon دستور مشخصی برای کار دارد؛ ممکن است این دستور روی `Bot`، `Message` یا `CallbackQuery` باشد. برای نام پایتون و پارامترهای آن، [خلاصهٔ دستورها](api-at-a-glance.md) یا [مرجع API](reference.md) را باز کنید. وجود دستور اختصاصی به معنی پشتیبانی از تمام گزینه‌های رسمی نیست. وجود مدل، فیلتر یا دکمه هم به‌تنهایی به معنی داشتن دستور ارسال نیست.

| خانواده | متدهای نام‌دار | محدودیت‌های مهم |
| --- | --- | --- |
| [دریافت رویداد و وب‌هوک](https://docs.bale.ai/#getupdates) (۴) | `getUpdates`، `setWebhook`، `deleteWebhook`، `getWebhookInfo`؛ [راهنمای دریافت](updates.md) | ثبت وب‌هوک به‌معنی راه‌اندازی سرور HTTPS یا احراز مبدأ درخواست نیست. |
| [ارسال، ویرایش و تعامل](https://docs.bale.ai/#sendmessage) (۱۰) | `sendMessage`، `forwardMessage`، `copyMessage`، `editMessageText`، `editMessageCaption`، `editMessageReplyMarkup`، `deleteMessage`، `answerCallbackQuery`، `sendChatAction`، `askReview`؛ [پیام و مسیریابی](routing.md)، [callback](callbacks.md) و [درخواست نظر](client.md) | پذیرفتن درخواست نظر به‌معنی ثبت نظر کاربر نیست. |
| [رسانه و کارت‌ها](https://docs.bale.ai/#sendmediagroup) (۱۰) | `sendPhoto`، `sendVideo`، `sendDocument`، `sendAudio`، `sendVoice`، `sendAnimation`، `sendMediaGroup`، `sendLocation`، `sendContact`، `getFile`؛ [رسانه](media.md) و [ارسال مخاطب و موقعیت](client.md) | محدودیت قالب و پارامترهای هر روش را در راهنمای رسانه ببینید. |
| [گفت‌وگو و مدیریت گروه](https://docs.bale.ai/#getchat) (۱۷) | `getChat`، `getChatAdministrators`، `getChatMembersCount`، `getChatMember`، `pinChatMessage`، `unpinChatMessage`، `unpinAllChatMessages`، `setChatTitle`، `setChatDescription`، `deleteChatPhoto`، `createChatInviteLink`، `revokeChatInviteLink`، `exportChatInviteLink`، `banChatMember`، `unbanChatMember`، `promoteChatMember`، `leaveChat`؛ [گفت‌وگو و مجوزها](client.md) | داشتن متد یعنی وجود رابط پایتون، نه داشتن مجوز اجرای آن در بله. |
| [پروفایل، فرمان و تاپیک](https://docs.bale.ai/#setmycommands) (۱۶) | `getMe`؛ `createForumTopic`، `editForumTopic`، `deleteForumTopic`؛ `setMyCommands`، `getMyCommands`، `deleteMyCommands`؛ `setMySettings`، `setMyName`، `getMyName`، `setMyDescription`، `getMyDescription`، `setMyShortDescription`، `getMyShortDescription`، `setMyProfilePhoto`، `removeMyProfilePhoto`؛ [راهنمای کلاینت](client.md) | نوع گفت‌وگو و مجوزهای لازم همچنان باید در بله برقرار باشند. |
| [استیکر](https://docs.bale.ai/#sendsticker) (۴) | `sendSticker`، `uploadStickerFile`، `createNewStickerSet`، `addStickerToSet`؛ [راهنمای رسانه](media.md). | ساخت یا تنظیم بسته به `InputSticker` معتبر نیاز دارد. |
| [پرداخت کیف‌پولی](https://docs.bale.ai/#sendinvoice) (۴) | `sendInvoice`، `createInvoiceLink`، `answerPreCheckoutQuery`، `inquireTransaction`؛ [راهنمای کیف پول](client.md). | این‌ها چهار دستور جداگانه‌اند، نه گردش کامل پرداخت یا تحویل سفارش. استعلام فقط خواندنی است و ارسال تصمیم پیش‌پرداخت باید صریح باشد. |

هر **۶۵ متد فراخواندنی از ۶۵ متدِ این دامنه** در Batoon دستور نام‌دار دارند. این شمارش فقط وجود رابط را در این نسخه نشان می‌دهد؛ نه پشتیبانی از تمام گزینه‌ها یا تأیید رفتار در بلهٔ واقعی. مدل‌ها و فیلترها، کمک‌تابع‌هایی مانند دانلود مستقیم فایل (`download_file`) و فرستادن متن با خروجی مدل (`send_text`، با همان درخواست `sendMessage`)، مستندات جداگانهٔ مینی‌اپ و سرویس‌های کسب‌وکاری و انبوه در این شمارش نیستند. همهٔ امکانات یا نام‌های API تلگرام را مستندِ بله در نظر نگیرید.

**خروجی خام در بعضی دستورهای اختصاصی:** سه متد لینک دعوت و متدهای تغییر عنوان، توضیح و حذف عکس گفت‌وگو مقدار `result` را همان‌طور که از بله رسیده برمی‌گردانند؛ رشته، دیکشنری یا مقدار `True` را از پیش فرض نکنید. پاسخ خام ممکن است لینک خصوصی داشته باشد؛ آن را در لاگ چاپ نکنید. تغییرهای گروهی در این بررسی به‌صورت زنده اجرا نشدند.

ارسال استیکر تکی با ساخت بسته فرق دارد. در این بررسی، فرم نظر برای کاربر واقعی نمایش داده نشد، فایلی در بله آپلود نشد و هیچ صورتحساب یا عملیات پرداختی در بلهٔ واقعی اجرا نشد. این جدول وضعیت همین نسخه است، نه قول انتشار قابلیت‌ها.

## نمونهٔ آفلاین: دستور اختصاصی و فراخوانی خام

اگر متد اختصاصی دارید، اول همان را انتخاب کنید. `bot.call("MethodName", ...)` نام رسمی متد و پارامترهای JSON را می‌گیرد و مقدار `result` بله را برمی‌گرداند. خطاهای عمومی کلاینت همچنان اعمال می‌شوند، ولی این مسیر مدل خروجی یا اعتبارسنجی اختصاصی متد، مسیریابی رویداد یا آپلود فایلی دلخواه با multipart را به شما نمی‌دهد. قبل از استفاده، نوع ورودی، پاسخ، نیاز به مجوز و اثر متد را در [بخش «ایجاد درخواست» در مرجع بله](https://docs.bale.ai/) بخوانید.

در این نمونه تعداد اعضای یک گفت‌وگو را با هر دو رابط می‌خوانیم؛ هیچ تنظیمی عوض نمی‌شود. `MockTransport` به‌جای اتصال، پاسخ ساختگی را از تابع داخل همین برنامه می‌گیرد. برای اجرا نه توکن واقعی لازم است، نه حساب بله.

```python
import asyncio

import batoon as bt
import httpx


def fake_bale(request):
    assert request.url.path.endswith("/getChatMembersCount")
    return httpx.Response(200, json={"ok": True, "result": 42})


async def main():
    transport = httpx.MockTransport(fake_bale)
    async with httpx.AsyncClient(transport=transport) as http:
        async with bt.Bot("TEST_TOKEN", http_client=http) as bot:
            named = await bot.get_chat_members_count(123)
            raw = await bot.call("getChatMembersCount", chat_id=123)
            assert named == raw == 42
            print(f"تعداد اعضا در پاسخ آزمایشی: {named}")


asyncio.run(main())
```

برای امتحان کد خودتان با همین روش، [راهنمای تست بدون شبکه](testing.md) را ببینید. برای گزارش مشکل در اتصال واقعی، [توکن و URL درخواست را در لاگ نگه ندارید](client.md#safe-logging).
