# ارسال و دانلود عکس، ویدیو و فایل

فرض کنید `cover.jpg` روی سیستم شماست و می‌خواهید یک بار آن را آپلود کنید و بعد همان عکس را دوباره بفرستید. در هر دو بار از `send_photo` استفاده می‌کنید.

## ۱. اولین ارسال از روی سیستم

```python
from pathlib import Path

sent = await bot.send_photo(chat_id, Path("cover.jpg"), caption="جلد")
```

`Path("cover.jpg")` به Batoon می‌گوید فایل را از روی سیستم باز کند و آپلود کند. مسیر نسبی از پوشه‌ای خوانده می‌شود که برنامه را در آن اجرا کرده‌اید. بعد از ارسال، `sent` مدل پیام ارسال‌شده است.

متدهای ارسال و پاسخِ عکس، ویدیو و سند برای ساخت `Message` به شناسهٔ عدد صحیح پیام و گفتگو در نتیجه نیاز دارند. اطلاعات اختیاری را از `sent.raw` می‌توانید بخوانید. اگر نتیجهٔ موفق بله شکل قابل‌استفاده نداشته باشد، `ResponseError` می‌گیرید؛ درخواست خودکار تکرار نمی‌شود.

## ۲. انتخاب نسخهٔ عکس

بله ممکن است برای **همان یک عکس** چند نسخه با اندازه‌های متفاوت برگرداند. مثلاً یک پیش‌نمایش کوچک و یک نسخهٔ بزرگ‌تر. `sent.photo` فقط [نسخه‌های قابل‌استفادهٔ عکس](filters.md#photo-sizes) را دارد. `sent.best_photo` از میان آن‌ها نسخهٔ دارای بیشترین تعداد پیکسل را انتخاب می‌کند. اگر هیچ نسخه‌ای قابل‌استفاده نباشد، `sent.photo` خالی است و `sent.best_photo` مقدار `None` دارد.

```python
photo = sent.best_photo
if photo is not None:
    print(photo.file_id, photo.width, photo.height)
```

کپشن همچنان جداست. متن کپشن را از `sent.caption` بخوانید.

## ۳. ارسال دوباره با شناسه

```python
photo = sent.best_photo
if photo is not None:
    await bot.send_photo(chat_id, photo.file_id, caption="همان عکس با کپشن جدید")
```

`photo.file_id` یک رشته است. بله فایل موجود را با این شناسه پیدا می‌کند و Batoon فایل را دوباره آپلود نمی‌کند. از همان بازویی استفاده کنید که شناسه را گرفته است. برای ارسال مجدد، `file_id` را بدهید. `file_unique_id` برای تشخیص تکرار فایل کاربرد دارد. [قرارداد ارسال مجدد در بله](https://docs.bale.ai/#ارسال-با-استفاده-از-file_id)

### نگهداری یک نسخهٔ مستقل

ذخیرهٔ `file_id` در دیتابیس فقط شناسه را نگه می‌دارد. استفادهٔ دوباره از آن به در دسترس بودن فایل روی سرور بله بستگی دارد. مستندات بله مدت اعتبار شناسه پس از حذف پیام اصلی را مشخص نکرده‌اند. اگر لازم است بعد از حذف پیام هم نسخهٔ خودتان را داشته باشید، فایل را دانلود کنید و مسیر نسخهٔ محلی را نگه دارید. پس از دانلود موفق، حذف پیام در بله فایل محلی را پاک نمی‌کند. [مستندات ارسال مجدد بله](https://docs.bale.ai/#ارسال-با-استفاده-از-file_id)

## مثال کامل عکس، ویدیو و سند

```python
import os
from pathlib import Path

import batoon as bt

router = bt.Router()


@router.command("media")
async def media(message):
    sent_photo = await message.reply_photo(Path("cover.jpg"), caption="جلد")
    sent_video = await message.reply_video(Path("demo.mp4"))
    sent_document = await message.reply_document(Path("guide.pdf"))

    if photo := sent_photo.best_photo:
        await message.reply_photo(photo.file_id, caption="ارسال دوبارهٔ عکس")
    if video := sent_video.video:
        await message.reply_video(video.file_id)
    if document := sent_document.document:
        await message.reply_document(document.file_id)


bt.run_polling(bt.Bot(os.environ["BALE_BOT_TOKEN"]), router)
```

این سه فایل را در پوشهٔ اجرا بگذارید و `/media` بفرستید. متدهای `reply_photo`، `reply_video` و `reply_document` به پیام ورودی در همان گفتگو و تاپیک پاسخ می‌دهند. برای ارسال مستقیم به گفتگویی مشخص، از `bot.send_photo(chat_id, photo)`، `bot.send_video(chat_id, video)` و `bot.send_document(chat_id, document)` استفاده کنید.

اگر متادیتای ویدیو یا سند در پیام موجود باشد، به‌ترتیب از `message.video` و `message.document` قابل دسترسی است. اگر مسیر محلی پیدا نشود، پایتون `FileNotFoundError` می‌دهد.

گزینه‌های مستندِ مشترک برای [عکس](https://docs.bale.ai/#sendphoto)، [ویدیو](https://docs.bale.ai/#sendvideo) و [سند](https://docs.bale.ai/#senddocument)، `caption`، `reply_to_message_id`، `reply_markup` و `message_thread_id` هستند. آنها را با نام بدهید؛ `**params` گزینه‌ها را به درخواست می‌فرستد، نه اینکه هر گزینهٔ اضافی را تأیید کند. گزینه‌ای که لازم ندارید را ندهید: `None` صریح در درخواست JSON به صورت `null` فرستاده می‌شود، اما هنگام آپلود multipart حذف می‌شود.

در جدول رسمی `sendPhoto`، `from_chat_id` الزامی نوشته شده، اما توضیح همان بخش روشن نمی‌کند این الزام به کدام روش ارسال مربوط است. Batoon آن را اجباری نکرده و اگر بدهید آن را در درخواست می‌فرستد. نیاز سرور به این فیلد در روش‌های مختلف تأیید نشده است.

<a id="audio-voice-animation"></a>

## ارسال فایل صوتی، پیام صوتی و انیمیشن

| می‌خواهید چه چیزی بفرستید؟ | متد | شکل نمایش در بله |
| --- | --- | --- |
| آهنگ یا پادکست MP3 یا M4A | `await bot.send_audio(chat_id, audio)` | فایل در پخش‌کنندهٔ صوت |
| پیام صوتی | `await bot.send_voice(chat_id, voice)` | پیام از نوع ویس |
| GIF یا ویدئوی H.264/MPEG-4 AVC بدون صدا | `await bot.send_animation(chat_id, animation)` | انیمیشن |

برای **فایل روی سیستم**، از `Path` استفاده کنید. اگر فایل روی بله است، شناسهٔ فایل را به شکل رشته بدهید. نشانی عمومی HTTP یا HTTPS را هم می‌توانید به شکل رشته بدهید. در این حالت سرور بله فایل را دریافت می‌کند، نه Batoon. هر سه متد پس از موفقیت یک `Message` برمی‌گردانند؛ شناسهٔ پیام در `sent.message_id` است.

```python
from pathlib import Path

# داخل یک تابع async که bot و chat_id در اختیارش هستند:
sent = await bot.send_audio(chat_id, Path("lesson.mp3"), caption="درس اول")
await bot.send_voice(chat_id, "VOICE_FILE_ID")  # شناسهٔ واقعی فایل همین بازو را بدهید.
await bot.send_animation(chat_id, Path("demo.gif"))
```

- `caption=None` فقط در `send_audio` و `send_voice` وجود دارد. مرجع فعلی بله برای این دو کپشن حداکثر ۴۰۹۶ نویسه ذکر می‌کند. `send_animation` طبق مستندات بله کپشن ندارد؛ توضیح را در پیامی جداگانه بفرستید.
- برای هر سه، `reply_to_message_id=None`، `message_thread_id=None` و `reply_markup=None` اختیاری‌اند و با اسم داده می‌شوند. اولی شناسهٔ پیامِ مورد پاسخ است و دومی شناسهٔ تاپیک گروه یا تالار. برای سومی می‌توانید [کیبورد اینلاین، کیبورد پاسخ، حذف کیبورد](keyboard.md) یا یک دیکشنری معتبر بله بدهید.
- برای نمایش ویس از طریق نشانی اینترنتی، بله نوع محتوای `audio/ogg` و حداکثر ۱ مگابایت را مشخص کرده است. در همین روش، فایل‌های بزرگ‌تر تا ۲۰ مگابایت به‌شکل فایل عادی فرستاده می‌شوند. [محدودیت‌های ارسال با نشانی اینترنتی](https://docs.bale.ai/#sending-by-url)
- طبق مستندات فعلی بله، سقف هر فایل ۵۰ مگابایت است. Batoon قالب و حجم فایل را از پیش بررسی نمی‌کند و فایل را تبدیل نمی‌کند؛ پذیرش فایل و نحوهٔ نمایش با بله است.
- برای پارامترهای پیشرفته ابتدا مرجع بله را ببینید. متدهای بالا فقط گزینه‌های مستند خودشان را می‌پذیرند. اگر قرارداد رسمی عوض شد، برای درخواست JSON خام می‌توانید از [`bot.call()`](client.md#raw-api-call) با شناسهٔ فایل یا نشانی استفاده کنید. `bot.call()` فایل محلی را آپلود نمی‌کند.

[قرارداد رسمی فایل صوتی](https://docs.bale.ai/#sendaudio) · [پیام صوتی](https://docs.bale.ai/#sendvoice) · [انیمیشن](https://docs.bale.ai/#sendanimation)

## ویرایش کپشن رسید پس از یک روز

فرض کنید مدیر فروشگاه عکس رسید را برای بازو می‌فرستد. بازو با `file_id` عکس را برای مشتری می‌فرستد و کپشن همان پیام را پس از انقضا تغییر می‌دهد.

```python
from time import time

import batoon as bt


async def send_receipt(bot, customer_chat_id, file_id):
    sent = await bot.send_photo(customer_chat_id, file_id, caption="مهلت بررسی: ۲۴ ساعت")
    return {
        "chat_id": sent.chat.id,
        "message_id": sent.message_id,
        "expires_at": int(time()) + 24 * 60 * 60,
    }


async def expire_receipt(bot, receipt):
    if time() < receipt["expires_at"]:
        return False

    message = bt.Message.from_dict(bot, {
        "message_id": receipt["message_id"],
        "chat": {"id": receipt["chat_id"]},
    })
    return await message.edit_caption("مهلت بررسی این رسید منقضی شد.", reply_markup=None)
```

خروجی `send_receipt()` را در دیتابیس نگه دارید. یک کار دوره‌ای در برنامهٔ فروشگاه می‌تواند رکوردهای سررسیدشده را بخواند، `expire_receipt()` را اجرا کند و پس از موفقیت وضعیت رکورد را ثبت کند. به این ترتیب، زمان انقضا با راه‌اندازی دوبارهٔ ربات از بین نمی‌رود. زمان‌بندی را برنامهٔ فروشگاه انجام می‌دهد و Batoon خود پیام را ویرایش می‌کند.

`edit_caption()` روی پیام رسانه‌ای که بازو مجاز به ویرایش آن است کار می‌کند. در این مثال، پیام قابل ویرایش همان نسخه‌ای است که بازو برای مشتری فرستاده. اگر فقط کپشن عوض می‌شود، `reply_markup` را ندهید تا کیبورد **موجود در همین مدل پیام** دوباره ارسال شود؛ کتابخانه آخرین وضعیت کیبورد را از بله نمی‌خواند. `reply_markup=None` کیبورد خالی می‌فرستد. [مرجع بله](https://docs.bale.ai/#editmessagecaption) `caption` را اختیاری می‌داند، ولی `message.edit_caption(...)` در پایتون کپشن می‌خواهد. `caption=""` یک رشتهٔ خالی را می‌فرستد و معادلِ نفرستادن فیلد نیست. اگر فقط کیبورد را تغییر می‌دهید، از `message.edit_reply_markup(...)` استفاده کنید.

## ارسال آلبوم عکس و ویدیو

برای فرستادن چند عکس و ویدیو **در یک درخواست**، از `bot.send_media_group(chat_id, media)` استفاده کنید. هر عضو فهرست را با `bt.AlbumPhoto(...)` یا `bt.AlbumVideo(...)` بسازید. فقط برای فایلی که روی سیستم خودتان است `Path` بدهید؛ رشته به‌عنوان شناسهٔ فایل روی بله یا نشانی اینترنتی برای بله فرستاده می‌شود. کتابخانه نشانی اینترنتی را از رایانهٔ شما دانلود نمی‌کند.

```python
from pathlib import Path
import batoon as bt

# داخل یک تابع async که bot و message در اختیارش هستند:
sent = await bot.send_media_group(
    message.chat.id,
    [
        bt.AlbumPhoto(Path("cover.jpg"), caption="جلد درس"),
        bt.AlbumVideo("VIDEO_FILE_ID", caption="بخش اول"),
    ],
    reply_to_message_id=message.message_id,
)
print([item.message_id for item in sent])
```

- خروجی، فهرستی از `Message`ها **به ترتیب پاسخ بله** است. شناسهٔ فایل باید متعلق به همین بازو باشد. `reply_to_message_id` اختیاری است و آلبوم را در پاسخ به آن پیام می‌فرستد.
- `caption` زیرنویس اختیاری هر مورد است (حداکثر ۱۰۲۴ نویسه). برای ویدیو می‌توانید `width` و `height` را به پیکسل و `duration` را به ثانیه هم بدهید.
- برای فرستادن تصویر بندانگشتی همراه **ویدیوی محلی** بنویسید: `bt.AlbumVideo(Path("lesson.mp4"), thumbnail=Path("thumb.jpg"))`. طبق مستندات بله بندانگشتی باید JPEG، کوچک‌تر از ۲۰۰ کیلوبایت و حداکثر ۳۲۰×۳۲۰ پیکسل باشد. کتابخانه عکس را تبدیل نمی‌کند و ابعاد یا قالب آن را بررسی نمی‌کند.
- وقتی `Path` دارید، کتابخانه فایل‌ها را برای همان درخواست باز می‌کند، نام‌های داخلی جداگانه می‌سازد و فایل‌ها را حتی در صورت خطا یا لغو می‌بندد. خودتان رشتهٔ `attach://...` نسازید.
- فهرست خالی در کتابخانه رد می‌شود. مرجع بله تعداد حداقل یا حداکثر مشخصی ذکر نکرده؛ این کتابخانه محدودیت عددی دیگری تحمیل نمی‌کند. سند، صوت و انیمیشن در این متد نیستند؛ برای یک سند از `send_document` استفاده کنید.

[قرارداد رسمی ارسال آلبوم](https://docs.bale.ai/#sendmediagroup) · [فیلدهای عکس](https://docs.bale.ai/#inputmediaphoto) · [فیلدهای ویدیو](https://docs.bale.ai/#inputmediavideo)

<a id="send-sticker"></a>

## ارسال استیکر

با `await bot.send_sticker(chat_id, sticker)` یک استیکر ثابت یا متحرک (مانند TGS) بفرستید. خروجی `Message` است و شناسهٔ پیام را می‌توانید از `sent.message_id` بخوانید.

```python
from pathlib import Path

# داخل تابع async که bot و chat_id در اختیارش هستند:
sent = await bot.send_sticker(chat_id, Path("hello.tgs"))  # فایل محلی
await bot.send_sticker(chat_id, "STICKER_FILE_ID")         # شناسهٔ فایل همین بازو
```

- برای فایل محلی `Path` بدهید. برای ارسال مجدد، `file_id` را بدهید، نه `file_unique_id`. طبق راهنمای عمومی بله نشانی عمومی HTTP یا HTTPS را نیز می‌توانید به‌شکل رشته بدهید. در این حالت بله فایل را دریافت می‌کند؛ نوع محتوای فایل (MIME) باید درست باشد و بله موفقیت همهٔ حالت‌ها را تضمین نمی‌کند. اگر نشانی پذیرفته نشد، از فایل محلی یا شناسهٔ فایل استفاده کنید.
- بله برای `sendSticker` فقط `chat_id` و `sticker` را مستند کرده است. اگر متن یا کیبورد لازم دارید، آن را با `bot.send_message(chat_id, text, reply_markup=keyboard)` در پیامی جدا بفرستید. این متد بستهٔ استیکر نمی‌سازد و قالب فایل را تبدیل نمی‌کند.

[قرارداد رسمی استیکر](https://docs.bale.ai/#sendsticker) · [شرایط ارسال با نشانی اینترنتی](https://docs.bale.ai/#sending-by-url)

## خواندن فایل صوتی، پیام صوتی، انیمیشن و استیکر دریافتی

`message.audio` در بله **فایل صوتی** است، اما `message.voice` **پیام صوتی** است؛ برای هرکدام فیلتر خودش را انتخاب کنید. ویژگی‌ها اطلاعات فایل را می‌خوانند و خودشان چیزی دانلود نمی‌کنند.

| ویژگی پیام | اطلاعات لازم | اطلاعات اختیاری (در صورت نبود: `None`) |
| --- | --- | --- |
| `message.audio` → `Audio` | `file_id`، `file_unique_id`، `duration` به ثانیه | `title`، `file_name`، `mime_type`، `file_size` |
| `message.voice` → `Voice` | `file_id`، `file_unique_id` | مرجع بله فیلد دیگری برای این نوع تعریف نکرده است |
| `message.animation` → `Animation` | دو شناسهٔ فایل، `width` و `height` به پیکسل، `duration` به ثانیه | `thumbnail` از نوع `PhotoSize`، `file_name`، `mime_type`، `file_size` |
| `message.sticker` → `Sticker` | دو شناسهٔ فایل، `width`، `height` و `type` (مثلاً `regular` یا `mask`) | `file_size` |

```python
import batoon as bt

# داخل برنامه‌ای که app را ساخته‌اید:
@app.on_message(bt.filters.audio)
async def audio_info(message):
    audio = message.audio
    if audio is not None:
        await message.reply(f"مدت فایل صوتی: {audio.duration} ثانیه")
```

اگر نوع رسانه در پیام نیست یا فیلدهای اصلی آن ناقص است، ویژگی متناظر `None` خواهد بود. فیلترهای قبلی همچنان دادهٔ خام را بررسی می‌کنند. بله برای سازگاری ممکن است انیمیشن را **همراه با** `document` بفرستد: در آن صورت `message.document` همچنان قابل خواندن است، ولی برای هندلر انیمیشن از `filters.animation` استفاده کنید؛ `filters.document` آن را یک سند جداگانه حساب نمی‌کند. فیلدهای ناشناخته هم در `message.raw` باقی می‌مانند.

**شناسه و حریم خصوصی:** برای دانلود یا ارسال مجدد از `file_id` همان بازو استفاده کنید. `file_unique_id` برای تشخیص فایل یکسان است و برای دانلود یا ارسال کافی نیست. عنوان، نام فایل، شناسه‌ها یا محتوای رسانهٔ خصوصی را در لاگ یا پیام عمومی نگذارید. `file_size` برحسب بایت است و می‌تواند از سقف عدد صحیح ۳۲‌بیتی بزرگ‌تر باشد؛ در پایتون آن را به صورت `int` نگه دارید، نه عدد اعشاری یا عدد ۳۲‌بیتی. مقدار `None` یعنی حجم اعلام نشده است، نه صفر.

مرجع رسمی: [Audio](https://docs.bale.ai/#audio)، [Voice](https://docs.bale.ai/#voice)، [Animation](https://docs.bale.ai/#animation) و [Sticker](https://docs.bale.ai/#sticker).

<a id="sticker-packs"></a>

## آپلود فایل استیکر و مدیریت بسته

اگر فقط می‌خواهید استیکر را **در یک گفتگو بفرستید**، از [`send_sticker`](#send-sticker) استفاده کنید. متدهای این بخش برای **ساخت یا تغییر یک بستهٔ استیکر** هستند. `user_id` شناسهٔ عددی مالک فایل یا بسته است، نه شناسهٔ گروه یا نام کاربری. فقط برای مالکی اقدام کنید که به شما اجازه داده است.

| متد | ورودی | خروجی |
| --- | --- | --- |
| `await bot.upload_sticker_file(user_id, sticker)` | مسیر فایل محلی از نوع `Path` با پسوند WEBP، PNG، TGS یا WEBM؛ نه شناسهٔ فایل یا URL | `result` خام بله؛ مرجع بله فیلدهای پاسخ را مشخص نکرده است. |
| `await bot.create_new_sticker_set(user_id, name, title, stickers)` | نام کوتاه و عنوان بسته، به‌علاوهٔ فهرست ۱ تا ۵۰ شیء خام و معتبر `InputSticker` | بولی؛ بله در حالت موفق `True` برمی‌گرداند. |
| `await bot.add_sticker_to_set(user_id, name, sticker)` | نام کوتاه بستهٔ موجود و یک شیء خام و معتبر `InputSticker` | بولی؛ بله در حالت موفق `True` برمی‌گرداند. |

برای مرحلهٔ آپلود، فایل نمونه را روی سیستم خودتان بگذارید و این فراخوانی را در تابع async اجرا کنید:

```python
from pathlib import Path

# bot و owner_user_id را پیش از اجرا مشخص کنید.
uploaded = await bot.upload_sticker_file(owner_user_id, Path("hello.webp"))
```

آپلود نه بسته‌ای می‌سازد و نه چیزی به گفتگو می‌فرستد؛ فایل برای استفادهٔ بعدی در بسته آپلود می‌شود. Batoon فقط پسوند را بررسی می‌کند و فایل را تبدیل نمی‌کند. پاسخ آپلود را هم به‌شکل خودکار به شیء سازندهٔ بسته تبدیل نمی‌کند.

**قبل از ساخت بسته:** `InputSticker` نام شیء JSON ورودی بله است. مستندات عمومی بله این نام را آورده‌اند، اما فیلدهای داخل شیء را مشخص نکرده‌اند. Batoon فقط بیرون درخواست را می‌سازد و دیکشنری‌های تأییدشدهٔ فراخواننده را بدون تغییر فیلدها به بله می‌دهد. شناسهٔ فایل به‌تنهایی، مسیر فایل، یا کل پاسخ خام آپلود جایگزین تضمین‌شدهٔ `InputSticker` نیست. اگر ساختار شیء را برای بله تأیید نکرده‌اید، ساخت یا تغییر بسته را انجام ندهید. این گردش کار در بلهٔ واقعی آزمایش نشده است.

- `name` نام کوتاه بسته است و `title` نامی است که کاربر می‌بیند. هنگام ساخت، هر دو ۱ تا ۶۴ نویسه‌اند. نام کوتاه با حرف انگلیسی آغاز می‌شود و حروف انگلیسی، رقم و زیرخط می‌پذیرد. قاعدهٔ پسوندِ نام بازو و زیرخط را از مرجع بله بررسی کنید؛ کتابخانه نام را تغییر نمی‌دهد یا پسوندی نمی‌سازد.
- `stickers` در متد ساخت، حتی اگر فقط یک استیکر دارید، باید فهرست شیءها باشد. `sticker` در متد افزودن یک شیء واحد است. هر شیء باید کلیدهای رشته‌ای و مقدارهای قابل تبدیل به JSON داشته باشد. فرمت استیکر تازه باید با بستهٔ موجود سازگار باشد.

[آپلود فایل](https://docs.bale.ai/#uploadstickerfile) · [ساخت بسته](https://docs.bale.ai/#createnewstickerset) · [افزودن به بسته](https://docs.bale.ai/#addstickertoset)

## بررسی حجم فایل پیش از دانلود

`await bot.get_file(file_id)` فقط اطلاعات فایل را از بله می‌گیرد و محتوای فایل را دانلود نمی‌کند.

| فیلد مدل `File` | کاربرد |
| --- | --- |
| `file_id` | شناسهٔ قابل استفاده برای دانلود یا ارسال مجدد |
| `file_unique_id` | شناسهٔ پایدار برای تشخیص تکرار |
| `file_size` | حجم اعلام‌شده از طرف بله برحسب بایت. اگر معتبر و موجود نباشد، `None` است |
| `file_path` | مسیر نسبی فایل روی سرور بله یا `None` |
| `raw` | پاسخ خام برای دسترسی به فیلدهای اضافی |

مثال زیر فایل بزرگ‌تر از ۵ مگابایت یا فایل با حجم نامشخص را دانلود نمی‌کند. شرط روی حجم اعلام‌شده در متادیتا اعمال می‌شود.

```python
async def save_small_file(bot, file_id, destination):
    info = await bot.get_file(file_id)
    if info.file_size is None:
        print("حجم فایل مشخص نیست.")
        return None
    if info.file_size > 5_000_000:
        print("فایل بزرگ‌تر از ۵ مگابایت است.")
        return None
    return await bot.download_file(file_id, destination, max_size=5_000_000)


saved = await save_small_file(bot, file_id, "downloads/guide.pdf")
```

`download_file()` در زمان دانلود دوباره مسیر را از بله می‌گیرد. برای محدود کردن حجم واقعی، علاوه بر بررسی متادیتا می‌توانید از `max_size=` هم استفاده کنید. [مستندات مدل File در بله](https://docs.bale.ai/#file)

## دانلود با file_id

اگر شناسه را دارید، مثلاً از پیام قبلی یا دیتابیس، آن را همراه مسیر مقصد بدهید. این مثال را با توکن همان بازویی اجرا کنید که شناسه را دریافت کرده است.

```python
import asyncio
import os
from pathlib import Path

import batoon as bt


async def main():
    async with bt.Bot(os.environ["BALE_BOT_TOKEN"]) as bot:
        file_id = input("file_id: ")
        try:
            saved = await bot.download_file(file_id, Path("downloads/guide.pdf"))
        except FileExistsError:
            print("فایل مقصد از قبل وجود دارد.")
        else:
            print(f"ذخیره شد: {saved}")


asyncio.run(main())
```

نام و پسوند مقصد را متناسب با فایل انتخاب کنید. Batoon بایت‌های فایل را ذخیره می‌کند و فرمت آن را تبدیل نمی‌کند. سقف دانلود طبق مستندات فعلی بله ۲۰ مگابایت است. [مستندات getFile بله](https://docs.bale.ai/#getfile)

`download_file()` فایل کامل را درخواست می‌کند؛ دانلود تکه‌ای یا ادامهٔ دانلود قبلی را پشتیبانی نمی‌کند. اگر سرور به‌جای پاسخ `200`، فقط بخشی از فایل (`206`) یا پاسخی بدون محتوای فایل (`204` یا `205`) برگرداند، `ResponseError` می‌گیرید و فایل مقصد ساخته نمی‌شود. یک فایل واقعاً خالی با پاسخ `200` همچنان به‌صورت فایل صفر‌بایتی ذخیره می‌شود.

در پاسخ `200` بدون فشرده‌سازی، اگر `Content-Length` اعلام شده با تعداد بایت‌های دریافتی یکسان نباشد، دانلود ناموفق است و فایل ناقص منتشر نمی‌شود. در صورت نبودن این هدر، دانلود به روش عادی انجام می‌شود؛ برای فایل فشرده‌شده در مسیر انتقال نباید حجم پس از بازکردن را با اندازهٔ اعلام‌شدهٔ دادهٔ فشرده مقایسه کرد.

اگر بله صریحاً اعلام کند که فایل در دسترس نیست یا نشانی دانلود پاسخ HTTP `404` یا `410` بدهد، `FileUnavailableError` دریافت می‌کنید. می‌توانید این خطا را بگیرید و از کاربر بخواهید فایل را دوباره بفرستد.

```python
try:
    saved = await bot.download_file(file_id, "downloads/guide.pdf")
except bt.FileUnavailableError:
    print("فایل در بله در دسترس نیست. لطفاً دوباره بفرستید.")
```

## محدود کردن حجم حین دانلود

برای اعمال سقف روی بایت‌های واقعی فایل، `max_size` را برحسب بایت به `download_file()` بدهید. این روش حتی وقتی بله حجم را در متادیتا اعلام نکرده باشد کار می‌کند.

```python
try:
    saved = await bot.download_file(
        file_id, "downloads/guide.pdf", max_size=5_000_000,
    )
except bt.FileTooLargeError as error:
    print(f"دانلود متوقف شد. حداکثر حجم: {error.max_size} بایت.")
else:
    print(f"ذخیره شد: {saved}")
```

فایلی که حجمش دقیقاً برابر سقف باشد پذیرفته می‌شود. وقتی یک قطعهٔ دریافت‌شده حجم را از سقف عبور بدهد، انتقال متوقف و فایل موقت پاک می‌شود. در نتیجه فایل ناقص در مقصد نمی‌ماند. `error.received_size` تعداد بایت‌های دریافت‌شده تا لحظهٔ تشخیص عبور از سقف است.

## دانلود مستقیم از پیام

این ربات عکس، ویدیو یا سند دریافتی را در پوشهٔ `downloads` ذخیره می‌کند. در نام فایل از شناسهٔ گفتگو و پیام استفاده شده تا فایل‌های پیام‌های مختلف با هم تداخل نداشته باشند. اگر فایل دیگر در دسترس نباشد، از فرستنده می‌خواهد دوباره آن را بفرستد. این نمونه هر فرستنده‌ای را می‌پذیرد؛ برای استفادهٔ واقعی، پیش از دانلود گفتگو یا فرستندهٔ مجاز را تعیین کنید و نام یا پسوند فایل را نشانهٔ نوع یا ایمنی محتوا ندانید.

```python
import os
from pathlib import Path

import batoon as bt

router = bt.Router()


async def save(message, download, extension):
    destination = Path("downloads") / f"{message.chat.id}_{message.message_id}{extension}"
    try:
        saved = await download(destination, max_size=5_000_000)
    except bt.FileTooLargeError:
        await message.reply("فایل از سقف ۵ مگابایت بزرگ‌تره.")
    except bt.FileUnavailableError:
        await message.reply("فایل در دسترس نیست. لطفاً دوباره بفرستید.")
    except FileExistsError:
        await message.reply("این فایل قبلاً ذخیره شده.")
    else:
        await message.reply(f"ذخیره شد: {saved.name}")


@router.on_message(bt.filters.photo)
async def photo(message):
    await save(message, message.download_photo, ".jpg")


@router.on_message(bt.filters.video)
async def video(message):
    await save(message, message.download_video, ".mp4")


@router.on_message(bt.filters.document)
async def document(message):
    await save(message, message.download_document, ".bin")


bt.run_polling(bt.Bot(os.environ["BALE_BOT_TOKEN"]), router)
```

`download_photo()` از `best_photo` استفاده می‌کند. دو متد دیگر شناسهٔ ویدیو یا سند پیام را برمی‌دارند. اگر پیام رسانهٔ موردنظر را نداشته باشد، متد مربوط به آن `ValueError` می‌دهد. برای عکس، اگر هیچ نسخهٔ قابل‌استفاده‌ای نباشد، این خطا پیش از درخواست دانلود رخ می‌دهد.

هر سه میان‌بر `max_size=` را برحسب بایت می‌پذیرند. مثلاً `await message.download_photo("downloads/photo.jpg", max_size=5_000_000)` سقف ۵ مگابایت را حین دانلود اعمال می‌کند. اگر حجم از سقف عبور کند، دانلود متوقف می‌شود و فایل ناقص باقی نمی‌ماند.

پوشهٔ مقصد در صورت نیاز ساخته می‌شود. در صورت وجود فایل مقصد، `FileExistsError` دریافت می‌کنید. دانلود ناقص با نام مقصد ظاهر نمی‌شود. در سیستم‌های غیر ویندوزی، فایل‌سیستم مقصد باید از hard link پشتیبانی کند.

## ربات ارسال فایل با لینک شروع

برای اجرای کد کامل، [نمونهٔ ربات مدیریت و اشتراک فایل](examples/file-links.md) را ببینید.

۱. مدیر فایل را در گفتگوی بازو می‌فرستد. هندلر رسانه بعد از بررسی شناسهٔ عددی مدیر، نوع فایل و `file_id` را همراه یک کد در دیتابیس ثبت می‌کند. اگر نسخهٔ محلی هم می‌خواهید، همان‌جا فایل را دانلود کنید.
۲. بازو لینک شروعی مثل `https://ble.ir/my_file_bot?start=f_a81q` به مدیر می‌دهد تا آن را به اشتراک بگذارد.
۳. بله پارامتر لینک را در پیام `/start f_a81q` به بازو می‌دهد. هندلر `@router.command("start")` کد را از `message.text` می‌خواند، رکورد را پیدا می‌کند و با متد ارسال همان نوع، فایل را با `file_id` به کاربر می‌فرستد.

این لینک گفتگو با بازو را باز می‌کند و فایل به‌صورت پیام در همان گفتگو می‌رسد. برای فایل خصوصی، هندلر `/start` می‌تواند شناسهٔ گیرنده را هم با دسترسی ثبت‌شده مقایسه کند. لینک شروع نیازی به قراردادن توکن بازو یا آدرس دانلود API در پیام ندارد. [پیوند شروع بازو در بله](https://docs.bale.ai/links)
