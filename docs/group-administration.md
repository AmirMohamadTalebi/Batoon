# مدیریت گفتگو: اول مشاهده، بعد تغییر مشخص

برای مدیریت گروه، خواندن وضعیت و تغییر دادن آن را از هم جدا کنید. مثلاً برای فهمیدن اینکه کاربری اجازهٔ سنجاق دارد، نقش او را بخوانید؛ یک پیام آزمایشی را برای «امتحان دسترسی» سنجاق نکنید. برای هر تغییر، مقصد، پیام یا تاپیک و **نوع عمل** را به مدیر مجاز نشان دهید و تأیید همان عمل را بگیرید.

## نمونهٔ فقط‌خواندنی، بدون اتصال به بله

این مثال از یک گروه، تعداد اعضا و تعداد مدیران را می‌خواند و نقش **فرستندهٔ فعلی** یک پیام فورواردی را جداگانه بررسی می‌کند. پاسخ‌ها همه ساختگی‌اند و هیچ تغییری انجام نمی‌شود. پس از [نصب Batoon](quickstart.md)، کد را با نام `group_demo.py` کنار `.venv` ذخیره کنید و با پایتون همان محیط اجرا کنید؛ PowerShell: `.\.venv\Scripts\python.exe group_demo.py`، Bash: `./.venv/bin/python group_demo.py`.

```python
import asyncio
import json

import batoon as bt
import httpx

GROUP_ID = -42
SENDER_ID = 7
ORIGINAL_AUTHOR_ID = 8


async def run_demo():
    calls = []

    def fake_bale(request):
        method = request.url.path.rsplit("/", 1)[-1]
        params = json.loads(request.content)
        assert params["chat_id"] == GROUP_ID
        calls.append((method, params))
        if method == "getChat":
            result = {"id": GROUP_ID, "title": "گروه نمایشی", "type": "group"}
        elif method == "getChatMembersCount":
            result = 5
        elif method == "getChatAdministrators":
            result = [{"status": "administrator", "user": {
                "id": ORIGINAL_AUTHOR_ID, "is_bot": False,
            }, "can_pin_messages": True}]
        elif method == "getChatMember":
            assert params["user_id"] == SENDER_ID
            result = {"status": "member", "user": {"id": SENDER_ID, "is_bot": False}}
        else:
            raise AssertionError(f"Unexpected read-only request: {method}")
        return httpx.Response(200, json={"ok": True, "result": result})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(fake_bale), trust_env=False,
    ) as http:
        bot = bt.Bot("SYNTHETIC_ONLY", http_client=http)
        message = bt.Message.from_dict(bot, {
            "message_id": 25, "chat": {"id": GROUP_ID, "type": "group"},
            "from": {"id": SENDER_ID, "is_bot": False},
            "forward_from": {"id": ORIGINAL_AUTHOR_ID, "is_bot": False},
        })

        info = await bot.get_chat(message.chat.id)
        member_count = await bot.get_chat_members_count(info.id)
        admins = await bot.get_chat_administrators(info.id)
        actor = await message.get_sender_member()

        role = actor.status if actor is not None else "نامشخص"
        report = f"{info.title}: {member_count} عضو، {len(admins)} مدیر؛ نقش فرستنده: {role}"
    return report, calls


if __name__ == "__main__":
    report, _ = asyncio.run(run_demo())
    print(report)
```

خروجی باید «۵ عضو، ۱ مدیر» را نشان دهد، ولی نقش فرستنده `member` است. این غیرمتناقض است: نویسندهٔ اصلی پیام در نمونه مدیر است، اما شخص دیگری آن را فرستاده. `message.forward_origin` فقط مبدأ گزارش‌شده است، نه هویت درخواست‌کننده. `message.get_sender_member()` از **گفتگوی فعلی و فرستندهٔ کاربرِ غیررباتِ مشخص** استفاده می‌کند؛ اگر چنین فرستنده‌ای نداشته باشید، درخواست نمی‌زند. نتیجهٔ `None` یا مجوز گزارش‌نشده، اجازه نیست. برای خواندن صریح وضعیت یک عضو با شناسهٔ معلوم، `bot.get_chat_member(chat_id, user_id)` را انتخاب کنید.

## سه سؤال قبل از هر عمل مدیریتی

1. **چه کسی خواسته؟** درخواست را به کاربر فعلی و مجازِ همان گفتگو نسبت دهید؛ به نام نمایشی، پیام فورواردی یا متن یک callback اعتماد نکنید. دریافت پیام و تأیید عمل از طرف مدیر دو موضوع جدا هستند.
2. **بازو چه اجازه‌ای دارد؟** نقش و اجازهٔ خودِ بازو را در بله برای همان عمل و همان مقصد بررسی کنید. اجازهٔ مدیرِ کاربر را به‌عنوان اجازهٔ بازو فرض نکنید. اگر اطلاعات لازم در دسترس نیست یا `APIError` دسترسی را رد می‌کند، متوقف شوید.
3. **اثر دقیق چیست؟** مقصد و نوع تغییر را پیش از اجرا تعیین کنید. سنجاق کردن، تغییر مجوز، خروج، لینک دعوت و مدیریت تاپیک را به startup، یک فیلتر عمومی یا پردازش خودکار پیام وصل نکنید. در [مرجع کلاینت](client.md) ورودی و اثر هر متد توضیح داده شده است.

## سنجاق‌کردن و سه نوع برداشتن سنجاق

جدول برای خواندن امضاهاست، نه چیزی که در این تمرین اجرا شود. برای همهٔ موارد از شناسه‌های همان گفتگوی مجاز استفاده کنید:

| اثر در بله | متد اختصاصی |
| --- | --- |
| سنجاق کردن همان پیامِ انتخاب‌شده | `await bot.pin_chat_message(chat_id, message_id)` |
| برداشتن سنجاق همان پیامِ معلوم | `await bot.unpin_chat_message(chat_id, message_id)` |
| برداشتن **یک** سنجاق با انتخاب بله بر اساس **زمان اصلی ارسال پیام** | `await bot.unpin_latest_chat_message(chat_id)`؛ تازه‌ترین زمان سنجاق‌کردن ملاک نیست. |
| برداشتن **همهٔ** سنجاق‌ها، بدون حذف پیام‌ها | `await bot.unpin_all_chat_messages(chat_id)`؛ عمل گسترده‌تر و نیازمند تأیید دقیق همان عمل است. |

مثلاً اگر پیام الف دیروز ارسال و امروز سنجاق شده، ولی پیام ب امروز ارسال و زودتر از الف سنجاق شده، «جدیدترین پیام بر اساس ارسال» ب است. اگر منظور مدیر الف است، شناسهٔ الف را بدهید، نه گزینهٔ «آخرین». اگر شناسه در دسترس نیست، گزینهٔ «همه» را جایگزین نکنید.

## تاپیک خصوصی از گفتگوی گروه جداست

رابط فعلی ساخت، تغییر نام و حذف تاپیک را برای **گفتگوی خصوصی با بازو** پوشش می‌دهد. از این متدها برای ساخت تاپیک در گروه عادی یا دست‌کاری یک شناسهٔ نامطمئن استفاده نکنید. قبل از تغییر، نوع گفتگو، فعال بودن قابلیت در بله و مقصد را بررسی کنید.

| اثر | شکل فراخوانی پس از تأیید |
| --- | --- |
| ساخت تاپیک تازه در گفتگوی خصوصی انتخاب‌شده | `await bot.create_forum_topic(chat_id, name)`؛ مدل `ForumTopic` و شناسهٔ تاپیک می‌دهد. |
| تغییر نام همان تاپیک | `await bot.edit_forum_topic(chat_id, message_thread_id, name)` |
| حذف همان تاپیک، عملی جدا و مخرب | `await bot.delete_forum_topic(chat_id, message_thread_id)`؛ فقط با تأیید جداگانه برای همین شناسه، نه برای بستن برنامه یا پاک‌کردن حالت محلی. |

`message_thread_id` شناسهٔ تاپیک است، نه شناسهٔ پیام. اگر مقدار غایب یا نامعتبر است، چیزی را حدس نزنید. ویرایش یا حذف یک تاپیک، مدیریت همهٔ تاپیک‌ها نیست. [متدهای خصوصی و محدودیت‌ها](client.md) · [پاسخ در همان تاپیک](media-routing-practice.md)

## وقتی پاسخ قطعی ندارید

نتیجهٔ `False` را موفقیت گزارش نکنید. اگر پس از فرستادن یک درخواست تغییردهنده، اتصال قطع شد یا پاسخ قابل‌خواندن نبود، اثر ممکن است در بله اعمال شده باشد. نتیجه را **نامشخص** ثبت کنید و وضعیت مقصد مجاز را جداگانه بررسی کنید؛ برای «مطمئن شدن» عمل را دوباره نفرستید یا به گزینه‌ای گسترده‌تر تبدیل نکنید. در لاگ، نتیجه و نوع عملیات کافی‌اند؛ لینک دعوت، متن خصوصی و URL حاوی توکن را ثبت نکنید. [خطاهای شبکه و نتیجهٔ نامشخص](operator-checklist.md)
