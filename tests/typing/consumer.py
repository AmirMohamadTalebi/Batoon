"""Strict mypy contract for a consumer of the installed Batoon wheel; do not run."""
import asyncio
from collections.abc import Awaitable
from typing import assert_type

import batoon as bt


async def use_handlers(
    app: bt.App, router: bt.Router, message: bt.Message, callback: bt.CallbackQuery,
) -> None:
    assert_type(app.parse_update({"update_id": 1}), bt.Update)
    assert_type(message.choose_photo(max_width=320), bt.PhotoSize | None)
    assert_type(message.choose_photo(), bt.PhotoSize | None)

    @app.command("start")
    async def start(msg: bt.Message, *, greeting: str = "سلام") -> None:
        assert_type(msg, bt.Message)
        await msg.reply(greeting)

    @router.command("help")
    async def help_user(msg: bt.Message, *, detailed: bool = False) -> None:
        await msg.reply("راهنما" if detailed else "کمک")

    @app.callback_group("item")
    async def item(query: bt.CallbackQuery, value: str, *, quiet: bool = False) -> None:
        assert_type(query, bt.CallbackQuery)
        assert_type(value, str)
        if not quiet:
            await query.answer(value)

    @router.callback_group("page")
    async def page(query: bt.CallbackQuery, value: str, *, title: str = "صفحه") -> None:
        await query.answer(f"{title}: {value}")

    await assert_type(asyncio.create_task(start(message, greeting="درود")), asyncio.Task[None])
    await assert_type(asyncio.create_task(help_user(message, detailed=True)), asyncio.Task[None])
    await assert_type(asyncio.create_task(item(callback, "42", quiet=True)), asyncio.Task[None])
    await assert_type(asyncio.create_task(page(callback, "1", title="بعدی")), asyncio.Task[None])

    # --strict warns about unused targeted ignores if a decorated handler becomes Any.
    await start(message, greeting=123)  # type: ignore[arg-type]
    await help_user(message, detail=True)  # type: ignore[call-arg]
    await item(callback, 42)  # type: ignore[arg-type]
    await page(callback)  # type: ignore[call-arg]

    async def missing_group_value(query: bt.CallbackQuery) -> None:
        await query.answer()

    app.command("wrong-message")(missing_group_value)  # type: ignore[type-var]
    router.callback_group("wrong-group")(missing_group_value)  # type: ignore[type-var]


async def use_other_handlers(
    app: bt.App, router: bt.Router, message: bt.Message, callback: bt.CallbackQuery,
    pre_checkout: bt.PreCheckoutQuery,
) -> None:
    async def message_handler(msg: bt.Message, *, caption: str = "خبر") -> None:
        await msg.reply(caption)

    message_handlers = (
        app.on_message(message_handler),
        router.on_message(message_handler),
        app.on_message()(message_handler),
        router.on_message()(message_handler),
        app.on_message(bt.filters.text("جدید"))(message_handler),
        router.on_message(bt.filters.text("جدید"))(message_handler),
        app.on_edited_message(message_handler),
        router.on_edited_message(message_handler),
        app.on_edited_message()(message_handler),
        router.on_edited_message()(message_handler),
        app.on_edited_message(bt.filters.text("ویرایش"))(message_handler),
        router.on_edited_message(bt.filters.text("ویرایش"))(message_handler),
    )
    for handler in message_handlers:
        await assert_type(asyncio.create_task(handler(message, caption="اطلاعیه")), asyncio.Task[None])

    async def callback_handler(query: bt.CallbackQuery, *, show: bool = False) -> None:
        await query.answer(show_alert=show)

    callback_handlers = (
        app.on_callback(callback_handler),
        router.on_callback(callback_handler),
        app.on_callback()(callback_handler),
        router.on_callback()(callback_handler),
        app.callback("confirm")(callback_handler),
        router.callback("confirm")(callback_handler),
    )
    for on_callback in callback_handlers:
        await assert_type(asyncio.create_task(on_callback(callback, show=True)), asyncio.Task[None])

    async def checkout_handler(query: bt.PreCheckoutQuery, *, reason: str = "نه") -> None:
        assert_type(query, bt.PreCheckoutQuery)
        assert_type(reason, str)
        # No automatic answer or payment action is implied by the annotation.

    for on_checkout in (app.on_pre_checkout_query(checkout_handler), router.on_pre_checkout_query(checkout_handler),
                        app.on_pre_checkout_query()(checkout_handler), router.on_pre_checkout_query()(checkout_handler)):
        await assert_type(asyncio.create_task(on_checkout(pre_checkout, reason="نمونه")), asyncio.Task[None])

    def awaitable_wrapper(msg: bt.Message) -> Awaitable[None]:
        return message_handler(msg)

    await app.on_message(awaitable_wrapper)(message)

    # Keep checking wrong event types, missing arguments, and non-awaitable handlers.
    await app.on_edited_message(message_handler)(callback)  # type: ignore[arg-type]
    await router.on_message(bt.filters.text)(message_handler)()  # type: ignore[call-arg]
    await app.on_callback(callback_handler)(callback, show="yes")  # type: ignore[arg-type]
    await router.callback("example")(callback_handler)(message)  # type: ignore[arg-type]
    router.on_pre_checkout_query(callback_handler)  # type: ignore[type-var]

    def sync_handler(msg: bt.Message) -> None:
        pass

    app.on_edited_message(bt.filters.text)(sync_handler)  # type: ignore[type-var]


async def use_callable_filter(app: bt.App, router: bt.Router, message: bt.Message) -> None:
    class CallableFilter(bt.filters.MessageFilter):
        async def __call__(self, msg: bt.Message) -> None:
            await msg.reply("not a fallback")

    condition = CallableFilter(lambda msg: msg.text == "نمونه")

    async def handle(msg: bt.Message, *, caption: str = "خبر") -> None:
        await msg.reply(caption)

    handlers = (
        app.on_message(condition)(handle),
        router.on_message(condition)(handle),
        app.on_edited_message(condition)(handle),
        router.on_edited_message(condition)(handle),
    )
    for selected in handlers:
        await assert_type(asyncio.create_task(selected(message, caption="نمونه")), asyncio.Task[None])
