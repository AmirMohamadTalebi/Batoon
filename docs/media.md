# ارسال و دانلود عکس، ویدیو و فایل

فرض کنید `cover.jpg` روی سیستم شماست و می‌خواهید یک بار آن را آپلود کنید و بعد همان عکس را دوباره بفرستید. در هر دو بار از `send_photo` استفاده می‌کنید.

## ۱. اولین ارسال از روی سیستم

```python
from pathlib import Path

sent = await bot.send_photo(chat_id, Path("cover.jpg"), caption="جلد")
```

`Path("cover.jpg")` به Batoon می‌گوید فایل را از روی سیستم باز کند و آپلود کند. مسیر نسبی از پوشه‌ای خوانده می‌شود که برنامه را در آن اجرا کرده‌اید. بعد از ارسال، `sent` مدل پیام ارسال‌شده است.

## ۲. انتخاب نسخهٔ عکس

بله ممکن است برای **همان یک عکس** چند نسخه با اندازه‌های متفاوت برگرداند. مثلاً یک پیش‌نمایش کوچک و یک نسخهٔ بزرگ‌تر. `sent.photo` همهٔ نسخه‌ها را دارد. `sent.best_photo` خودش نسخه‌ای را انتخاب می‌کند که تعداد پیکسل بیشتری دارد. اگر پیام عکس نداشته باشد، مقدار آن `None` است.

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

اگر متادیتای ویدیو یا سند در پیام موجود باشد، به‌ترتیب از `message.video` و `message.document` قابل دسترسی است. پارامترهایی مثل `caption` و `reply_markup` را هم می‌توان به متد ارسال داد. اگر مسیر محلی پیدا نشود، پایتون `FileNotFoundError` می‌دهد.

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

`edit_caption()` روی پیام رسانه‌ای که بازو مجاز به ویرایش آن است کار می‌کند. در این مثال، پیام قابل ویرایش همان نسخه‌ای است که بازو برای مشتری فرستاده. اگر فقط کپشن عوض می‌شود، `reply_markup` را حذف کنید تا کیبورد موجود در مدل حفظ شود. `None` دکمه‌ها را برمی‌دارد. [ویرایش کپشن در مستندات بله](https://docs.bale.ai/#editmessagecaption)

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
    return await bot.download_file(file_id, destination)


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

این ربات عکس، ویدیو یا سند دریافتی را در پوشهٔ `downloads` ذخیره می‌کند. در نام فایل از شناسهٔ گفتگو و پیام استفاده شده تا فایل‌های پیام‌های مختلف با هم تداخل نداشته باشند.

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

`download_photo()` از `best_photo` استفاده می‌کند. دو متد دیگر شناسهٔ ویدیو یا سند پیام را برمی‌دارند. اگر پیام رسانهٔ موردنظر را نداشته باشد، متد مربوط به آن `ValueError` می‌دهد.

هر سه میان‌بر `max_size=` را برحسب بایت می‌پذیرند. مثلاً `await message.download_photo("downloads/photo.jpg", max_size=5_000_000)` سقف ۵ مگابایت را حین دانلود اعمال می‌کند. اگر حجم از سقف عبور کند، دانلود متوقف می‌شود و فایل ناقص باقی نمی‌ماند.

پوشهٔ مقصد در صورت نیاز ساخته می‌شود. در صورت وجود فایل مقصد، `FileExistsError` دریافت می‌کنید. دانلود ناقص با نام مقصد ظاهر نمی‌شود. در سیستم‌های غیر ویندوزی، فایل‌سیستم مقصد باید از hard link پشتیبانی کند.

## ربات ارسال فایل با لینک شروع

برای اجرای کد کامل، [نمونهٔ ربات مدیریت و اشتراک فایل](examples/file-links.md) را ببینید.

۱. مدیر فایل را در گفتگوی بازو می‌فرستد. هندلر رسانه بعد از بررسی شناسهٔ عددی مدیر، نوع فایل و `file_id` را همراه یک کد در دیتابیس ثبت می‌کند. اگر نسخهٔ محلی هم می‌خواهید، همان‌جا فایل را دانلود کنید.
۲. بازو لینک شروعی مثل `https://ble.ir/my_file_bot?start=f_a81q` به مدیر می‌دهد تا آن را به اشتراک بگذارد.
۳. بله پارامتر لینک را در پیام `/start f_a81q` به بازو می‌دهد. هندلر `@router.command("start")` کد را از `message.text` می‌خواند، رکورد را پیدا می‌کند و با متد ارسال همان نوع، فایل را با `file_id` به کاربر می‌فرستد.

این لینک گفتگو با بازو را باز می‌کند و فایل به‌صورت پیام در همان گفتگو می‌رسد. برای فایل خصوصی، هندلر `/start` می‌تواند شناسهٔ گیرنده را هم با دسترسی ثبت‌شده مقایسه کند. لینک شروع نیازی به قراردادن توکن بازو یا آدرس دانلود API در پیام ندارد. [پیوند شروع بازو در بله](https://docs.bale.ai/links)
