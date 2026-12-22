# نمونهٔ آفلاین: پرسش دو مرحله‌ای پشتیبانی

دو کاربر ساختگی در **یک گفت‌وگو** از بازو می‌پرسند: اول موضوع، بعد اولویت. بازو مرحلهٔ هر کاربر را جدا نگه می‌دارد و پس از پایان آن را پاک می‌کند. این تمرین به حساب بله، توکن واقعی یا اینترنت نیاز ندارد.

پس از [نصب Batoon](../quickstart.md)، کد را با نام `survey_demo.py` در پوشهٔ پروژه ذخیره کنید. در PowerShell با `.\.venv\Scripts\python.exe survey_demo.py` و در Bash با `./.venv/bin/python survey_demo.py` اجرا کنید. برای دیدن ماندگاری وضعیت، همان دستور را با `--sqlite` در انتها اجرا کنید.

```python
import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import batoon as bt
import httpx


def build_app(http, db_path):
    store = None if db_path is None else bt.SQLiteStateStore(db_path, project_key="support-demo")
    app = bt.App(bt.Bot("SYNTHETIC_ONLY", http_client=http), state_store=store)

    @app.command("start")
    async def start(message):
        if message.sender is None:
            return
        await app.state.set(message.chat.id, message.sender.id, "topic")
        await message.reply("موضوع را انتخاب کنید: نصب یا اجرا.")

    @app.on_message(bt.filters.text)
    async def answer(message):
        if message.sender is None:
            return
        key = (message.chat.id, message.sender.id)
        current = await app.state.get(*key)
        if current is None:
            await message.reply("اول /start را بفرستید.")
        elif current.state == "topic" and message.text in {"نصب", "اجرا"}:
            await app.state.set(*key, "priority", data={"topic": message.text})
            await message.reply("اولویت را انتخاب کنید: عادی یا فوری.")
        elif current.state == "priority" and message.text in {"عادی", "فوری"}:
            await app.state.clear(*key)
            await message.reply(f"پایان نمونه: {current.data['topic']} / {message.text}")
        else:
            await message.reply("یکی از گزینه‌های همین مرحله را بفرستید.")

    return app


async def send(app, update_id, chat_id, user_id, text):
    await app.dispatch({"update_id": update_id, "message": {
        "message_id": update_id, "chat": {"id": chat_id, "type": "group"},
        "from": {"id": user_id, "first_name": "کاربر آزمایشی"}, "text": text,
    }})


async def demo(db_path):
    def fake_bale(request):
        assert request.url.path.endswith("/sendMessage")
        data = json.loads(request.content)
        print(data["text"])
        return httpx.Response(200, json={"ok": True, "result": {
            "message_id": 100, "chat": {"id": data["chat_id"], "type": "group"}, "text": data["text"],
        }})

    async with httpx.AsyncClient(transport=httpx.MockTransport(fake_bale), trust_env=False) as http:
        app = build_app(http, db_path)
        events = [(-42, 7, "/start"), (-42, 7, "نصب"), (-42, 8, "فوری"),
                  (-42, 8, "/start"), (-42, 8, "اجرا"), (-43, 7, "فوری"), (-42, 7, "فوری")]
        for update_id, (chat, user, text) in enumerate(events, 1):
            await send(app, update_id, chat, user, text)

        assert await app.state.get(-42, 7) is None
        assert (await app.state.get(-42, 8)).data == {"topic": "اجرا"}

        print("راه‌اندازی دوبارهٔ ساختگی:")
        restarted = build_app(http, db_path)
        await send(restarted, 8, -42, 8, "عادی")
        assert await restarted.state.get(-42, 8) is None


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        path = Path(temp) / "survey.sqlite3" if "--sqlite" in sys.argv[1:] else None
        asyncio.run(demo(path))
```

**چه باید ببینید؟** کاربر دوم پیش از فرستادن `/start`، با وجود پیشرفت کاربر اول، «اول /start را بفرستید» می‌گیرد. همان کاربر اول هم در گفت‌وگوی دوم مرحله‌ای ندارد. «پایان نمونه: نصب / فوری» فقط وضعیت کاربر اول را پاک می‌کند.

در پایان برنامه یک App تازه می‌سازد تا راه‌اندازی دوباره را شبیه‌سازی کند:

| حالت | پاسخ کاربر دوم پس از شروع دوباره |
| --- | --- |
| پیش‌فرض، حافظه | «اول /start را بفرستید.» |
| `--sqlite` | «پایان نمونه: اجرا / عادی»؛ وضعیت ذخیره‌شده خوانده و سپس پاک می‌شود. |

`MockTransport` پاسخ ساختگی را چاپ می‌کند و هیچ درخواستی به بله نمی‌رود. فایل SQLite این تمرین موقت است و در پایان حذف می‌شود. در پروژهٔ خودتان، برای ماندن وضعیت پس از توقف واقعی، **مسیر ثابت و `project_key` ثابت برای همان بازو** بدهید و فقط دادهٔ غیرحساس را ذخیره کنید. [جزئیات حافظه و SQLite](../app.md#conversation-state)
