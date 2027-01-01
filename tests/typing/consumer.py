"""Strict mypy contract for a consumer of the installed Batoon wheel; do not run."""
import asyncio
from collections.abc import Awaitable
from pathlib import Path
from typing import Any, assert_type

import batoon as bt


async def use_handlers(
    app: bt.App, router: bt.Router, message: bt.Message, callback: bt.CallbackQuery,
) -> None:
    assert_type(app.parse_update({"update_id": 1}), bt.Update)
    assert_type(message.command_int_arg(minimum=1, maximum=100), int | None)
    assert_type(message.caption_command_int_arg(minimum=1, maximum=100), int | None)
    assert_type(message.command_target, tuple[str, str | None] | None)
    assert_type(message.caption_command_target, tuple[str, str | None] | None)
    message.command_int_arg(minimum="1")  # type: ignore[arg-type]
    assert_type(message.choose_photo(max_width=320), bt.PhotoSize | None)
    assert_type(message.choose_photo(), bt.PhotoSize | None)
    assert_type(message.text_or_caption, str | None)
    assert_type(message.chat_id, int | None)
    assert_type(callback.chat_id, int | None)
    assert_type(message.sender_id, int | None)
    assert_type(message.sender_chat_id, int | None)
    assert_type(bt.filters.unthreaded, bt.filters.MessageFilter)
    assert_type(bt.filters.chat_threads((42, 7), (43, 8)), bt.filters.MessageFilter)
    bt.filters.chat_threads((42, "7"))  # type: ignore[arg-type]
    assert_type(callback.sender_id, int | None)
    assert_type(await message.download_media("received.bin"), Path)
    assert_type(await message.download_photo("photo.jpg", max_size=1000000, fit_max_size=True), Path)
    await message.download_photo("photo.jpg", max_size=1000000, fit_max_size="yes")  # type: ignore[arg-type]
    assert_type(await message.download_media("received.bin", kind="document"), Path)
    assert_type(message.media_file_id(), str | None)
    assert_type(message.media_file_id("document"), str | None)
    assert_type(message.media_unique_id(), str | None)
    assert_type(message.media_unique_id("document"), str | None)
    for kind in message.media_types:
        assert_type(await message.download_media("received.bin", kind=kind), Path)

    # Strict mypy must reject unsupported kind literals rather than allow Any.
    await message.download_media("received.bin", kind="unsupported")  # type: ignore[arg-type]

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


async def use_project_ergonomics(
    app: bt.App, first: bt.Router, second: bt.Router, message: bt.Message,
) -> None:
    assert_type(await message.get_chat_administrators(), list[bt.ChatMember])
    assert_type(await message.get_chat_administrators(return_bots=True), list[bt.ChatMember])
    assert_type(await app.bot.get_chat_administrators(-42, return_bots=False), list[bt.ChatMember])
    assert_type(await app.bot.get_chat_administrators(-42, return_bots=None), list[bt.ChatMember])
    await message.get_chat_administrators(return_bots="true")  # type: ignore[arg-type]
    await app.bot.get_chat_administrators(-42, return_bots=1)  # type: ignore[arg-type]
    assert_type(await message.get_chat_member(7), bt.ChatMember)
    assert_type(bt.filters.regex(r"\d+", source="text_or_caption", fullmatch=True), bt.filters.MessageFilter)
    assert_type(bt.filters.text_or_caption(contains="order"), bt.filters.MessageFilter)
    assert_type(bt.filters.text.one_of("Help", "راهنما"), bt.filters.MessageFilter)
    assert_type(bt.filters.caption.one_of("Help", ignore_case=True), bt.filters.MessageFilter)
    assert_type(bt.filters.text_or_caption.one_of("Help"), bt.filters.MessageFilter)
    assert_type(bt.filters.text_or_caption & bt.filters.private, bt.filters.MessageFilter)
    combined = assert_type(bt.Router.compose(first, second), bt.Router)
    assert_type(bt.Router.compose(), bt.Router)
    assert_type(bt.App(app.bot, router=combined), bt.App)

    buttons = (bt.InlineButton.callback("شروع", "start"), bt.InlineButton.callback("راهنما", "help"))
    assert_type(bt.InlineKeyboard.from_buttons(buttons, columns=2), bt.InlineKeyboard)

    class CustomKeyboard(bt.InlineKeyboard):
        pass

    assert_type(CustomKeyboard.from_buttons(buttons), CustomKeyboard)
    assert_type(CustomKeyboard.from_buttons(buttons).copy(), CustomKeyboard)
    assert_type(bt.ReplyKeyboardMarkup(["Help"]).copy(), bt.ReplyKeyboardMarkup)

    async with app as managed:
        assert_type(managed, bt.App)
        bound = assert_type(managed.state_for_ids(-42, 7), bt.BoundState)
        assert_type(await bound.get(), bt.ConversationState | None)
        assert_type(await bound.peek(), bt.ConversationState | None)
        assert_type(await bound.current_stage(), str | None)
        assert_type(await bound.is_any_stage("waiting", "confirm"), bool)
        assert_type(await bound.start_if_missing("waiting"), bool)
        assert_type(await bound.transition(None, "waiting"), bool)
        assert_type(await bound.transition_merge("waiting", "confirm", data={"rating": 5}), bool)

        payload = {"update_id": 17}
        assert_type(managed.validate_update_payload(payload), int)
        assert_type(managed.parse_update(payload), bt.Update)

    class CustomApp(bt.App):
        pass

    async with CustomApp(app.bot, router=combined) as custom:
        assert_type(custom, CustomApp)

    # Targeted errors must remain detectable by an installed strict consumer.
    bt.Router.compose(first, "section")  # type: ignore[arg-type]
    rows = (bt.InlineRow(buttons[0]),)
    bt.InlineKeyboard.from_buttons(rows)  # type: ignore[arg-type]
    bt.InlineKeyboard.from_buttons(buttons, columns="2")  # type: ignore[arg-type]
    app.state_for_ids("42", 7)  # type: ignore[arg-type]
    app.validate_update_payload("not a decoded payload")  # type: ignore[arg-type]
    bt.filters.regex("x", fullmatch="true")  # type: ignore[arg-type]
    bt.filters.regex("x", source="file")  # type: ignore[arg-type]
    await message.get_chat_member("7")  # type: ignore[arg-type]


def use_locale_catalog(user: bt.User) -> None:
    catalog = bt.LocaleCatalog({"en": {"welcome": "Hi"}, "fa": {"welcome": "سلام"}}, default="en")
    assert_type(catalog.default, str)
    assert_type(catalog.text("welcome", language_code=user.language_code), str)
    assert_type(catalog.text("welcome"), str)
    from batoon.state import _JSONValue
    snapshot = assert_type(catalog.to_dict(), dict[str, _JSONValue])
    assert_type(bt.LocaleCatalog.from_dict(snapshot), bt.LocaleCatalog)


def use_form_inputs(message: bt.Message) -> None:
    quantity = assert_type(bt.FormField.integer(minimum=0, maximum=10), bt.FormField[int])
    result = assert_type(quantity.parse(message.text), bt.FormResult[int])
    assert_type(result.value, int | None)
    assert_type(result.ok, bool)
    free_text = assert_type(bt.FormField.text(min_length=0), bt.FormField[str])
    assert_type(free_text.parse(message.text).value, str | None)
    choices = assert_type(bt.FormField.choice(("yes", "no")), bt.FormField[str])
    assert_type(choices.parse(message.text), bt.FormResult[str])


def use_fixed_decimal_field(message: bt.Message) -> None:
    field = assert_type(bt.FormField.fixed_decimal(scale=2, minimum="-1", maximum="1.25", trim=True),
                        bt.FormField[str])
    parsed = assert_type(field.parse(message.text), bt.FormResult[str])
    assert_type(parsed.value, str | None)
    fields: dict[str, bt.FormField[str]] = {"amount": field}
    assert_type(bt.FormSchema(fields).validate({"amount": "۱.۲۵"}), bt.FormSchemaResult)
    bt.FormField.fixed_decimal(scale="2", minimum="-1", maximum="1")  # type: ignore[arg-type]
    bt.FormField.fixed_decimal(scale=2, minimum=-1, maximum="1")  # type: ignore[arg-type]
    bt.FormField.fixed_decimal(scale=2, minimum="-1")  # type: ignore[call-arg]


def use_persian_choice_equivalence(message: bt.Message) -> None:
    field = assert_type(bt.FormField.choice(("كيك", "كتاب"), trim=True, persian_letters=True),
                        bt.FormField[str])
    parsed = assert_type(field.parse(message.text), bt.FormResult[str])
    assert_type(parsed.value, str | None)
    fields: dict[str, bt.FormField[str]] = {"item": field}
    assert_type(bt.FormSchema(fields).validate({"item": "کیک"}), bt.FormSchemaResult)
    bt.FormField.choice(("کی",), persian_letters="yes")  # type: ignore[arg-type]


def use_iso_date_field(message: bt.Message) -> None:
    field = assert_type(bt.FormField.iso_date(minimum="2024-01-01", trim=True), bt.FormField[str])
    parsed = assert_type(field.parse(message.text), bt.FormResult[str])
    assert_type(parsed.value, str | None)
    assert_type(parsed.ok, bool)
    fields: dict[str, bt.FormField[str]] = {"day": field}
    schema = bt.FormSchema(fields)
    assert_type(schema.validate({"day": "2024-02-29"}), bt.FormSchemaResult)
    assert_type(schema.validate({"day": "2024-02-29"}).values, dict[str, int | str])
    bt.FormField.iso_date(minimum=2024)  # type: ignore[arg-type]
    bt.FormField.iso_date(trim="true")  # type: ignore[arg-type]
    bt.FormField.iso_date("2024-01-01")  # type: ignore[call-arg]


def use_clock_time_field(message: bt.Message) -> None:
    rule = assert_type(bt.FormField.clock_time(minimum="09:00", maximum="17:00", trim=True),
                       bt.FormField[str])
    result = assert_type(rule.parse(message.text), bt.FormResult[str])
    assert_type(result.value, str | None)
    assert_type(bt.FormSchema({"at": rule}).validate({"at": "12:30"}), bt.FormSchemaResult)
    bt.FormField.clock_time(minimum=900)  # type: ignore[arg-type]
    bt.FormField.clock_time(trim="yes")  # type: ignore[arg-type]
    bt.FormField.clock_time("09:00")  # type: ignore[call-arg]


def use_date_range(message: bt.Message) -> None:
    result = assert_type(bt.validate_date_range(message.text, "2024-03-01", maximum_days=30),
                         bt.DateRangeResult)
    assert_type(result.ok, bool)
    assert_type(result.start, str | None)
    assert_type(result.end, str | None)
    assert_type(result.days, int | None)
    bt.validate_date_range("2024-01-01", "2024-01-02", minimum_days="1")  # type: ignore[arg-type]
    bt.validate_date_range("2024-01-01", "2024-01-02", maximum_days="2")  # type: ignore[arg-type]
    bt.validate_date_range("2024-01-01", "2024-01-02", 1)  # type: ignore[call-arg]


def use_time_range(message: bt.Message) -> None:
    result = assert_type(bt.validate_time_range(message.text, "11:30", maximum_minutes=180),
                         bt.TimeRangeResult)
    assert_type(result.ok, bool)
    assert_type(result.start, str | None)
    assert_type(result.end, str | None)
    assert_type(result.minutes, int | None)
    assert_type(result.overnight, bool | None)
    booked = bt.validate_time_range("09:00", "11:30")
    assert_type(bt.clock_ranges_overlap(booked, result), bool)
    bt.clock_ranges_overlap(booked, "11:30")  # type: ignore[arg-type]
    bt.clock_ranges_overlap(None, result)  # type: ignore[arg-type]
    bt.validate_time_range("09:00", "12:30", minimum_minutes="1")  # type: ignore[arg-type]
    bt.validate_time_range("09:00", "12:30", maximum_minutes="2")  # type: ignore[arg-type]
    bt.validate_time_range("22:00", "02:00", allow_overnight=1)  # type: ignore[arg-type]
    bt.validate_time_range("09:00", "12:30", 1)  # type: ignore[call-arg]


def use_form_schema() -> None:
    schema = bt.FormSchema({
        "quantity": bt.FormField.integer(minimum=0, maximum=10),
        "note": bt.FormField.text(min_length=0),
    })
    result = assert_type(schema.validate({"quantity": "1", "note": ""}), bt.FormSchemaResult)
    assert_type(result.ok, bool)
    assert_type(result.results, dict[str, bt.FormResult[int] | bt.FormResult[str]])
    assert_type(result.missing_keys, tuple[str, ...])
    assert_type(result.invalid_keys, tuple[str, ...])
    assert_type(result.unknown_keys, tuple[str, ...])
    assert_type(result.values, dict[str, int | str])


def use_predeclared_form_schema_mappings() -> None:
    text_fields: dict[str, bt.FormField[str]] = {"note": bt.FormField.text(min_length=0)}
    integer_fields: dict[str, bt.FormField[int]] = {
        "quantity": bt.FormField.integer(minimum=0, maximum=10),
    }
    mixed_fields: dict[str, bt.FormField[str] | bt.FormField[int]] = {
        "note": bt.FormField.text(min_length=0),
        "quantity": bt.FormField.integer(minimum=0, maximum=10),
    }
    text_values: dict[str, str] = {"note": ""}
    integer_values: dict[str, str] = {"quantity": "1"}
    mixed_values: dict[str, str] = {"note": "", "quantity": "1"}
    assert_type(bt.FormSchema(text_fields).validate(text_values), bt.FormSchemaResult)
    assert_type(bt.FormSchema(integer_fields).validate(integer_values), bt.FormSchemaResult)
    assert_type(bt.FormSchema(mixed_fields).validate(mixed_values), bt.FormSchemaResult)
    invalid_fields: dict[str, int] = {"quantity": 3}
    bt.FormSchema(invalid_fields)  # type: ignore[arg-type]


def use_callback_revision(query: bt.CallbackQuery) -> None:
    codec = bt.CallbackRevision("catalog", revision=2, minimum=1, maximum=10)
    data = assert_type(codec.encode(1), str)
    assert_type(bt.InlineButton.callback("one", data), bt.InlineButton)
    result = assert_type(codec.decode(query.data), bt.CallbackRevisionResult)
    assert_type(result.ok, bool)
    assert_type(result.value, int | None)


def use_command_alias_replacement(app: bt.App, router: bt.Router) -> None:
    @app.command("support", aliases=("help",), replace_aliases=True)
    async def registered(message: bt.Message) -> None:
        await message.reply("ok")

    @router.command("guide", replace_aliases=True, description="Guide")
    async def routed(message: bt.Message) -> None:
        await message.reply("ok")

    app.command("support", replace_aliases="true")  # type: ignore[arg-type]
    router.command("guide", replace_aliases="true")  # type: ignore[arg-type]


def use_typed_media_filters() -> None:
    assert_type(bt.filters.document(require_typed=True, mime_type="application/pdf"), bt.filters.MessageFilter)
    assert_type(bt.filters.photo(require_typed=False, max_width=640), bt.filters.MessageFilter)
    bt.filters.video(require_typed=1)  # type: ignore[arg-type]


def use_passive_payment_filters(app: bt.App) -> None:
    assert_type(bt.filters.invoice, bt.filters.MessageFilter)
    assert_type(bt.filters.successful_payment & bt.filters.chat_id(82), bt.filters.MessageFilter)
    app.on_message(bt.filters.successful_payment)


def use_same_thread_reply_filter() -> None:
    assert_type(bt.filters.reply_to(bt.filters.text, same_thread=True), bt.filters.MessageFilter)
    assert_type(bt.filters.reply_to(bt.filters.photo, same_chat=True), bt.filters.MessageFilter)
    assert_type(bt.filters.reply_to_id(71, chat_id=42, thread_id=7), bt.filters.MessageFilter)
    assert_type(bt.filters.reply_to_current_sender(same_thread=True), bt.filters.MessageFilter)
    assert_type(bt.filters.sender_username("Support", ignore_case=True), bt.filters.MessageFilter)
    assert_type(bt.filters.no_forward_metadata, bt.filters.MessageFilter)
    assert_type(bt.filters.media_types("document", "video", exact=True), bt.filters.MessageFilter)
    bt.filters.reply_to(bt.filters.text, same_thread=1)  # type: ignore[arg-type]


def use_sender_contact_filter(app: bt.App) -> None:
    assert_type(bt.filters.sender_contact, bt.filters.MessageFilter)
    assert_type(bt.filters.sender_contact & bt.filters.private, bt.filters.MessageFilter)
    app.on_message(bt.filters.sender_contact)


def use_membership_id_filters() -> None:
    assert_type(bt.filters.joined_member_ids(7, 8), bt.filters.MessageFilter)
    assert_type(bt.filters.left_member_ids(7) & bt.filters.group, bt.filters.MessageFilter)
    bt.filters.joined_member_ids("7")  # type: ignore[arg-type]
    bt.filters.left_member_ids("8")  # type: ignore[arg-type]


def use_webapp_data_patterns(app: bt.App) -> None:
    assert_type(bt.filters.web_app_data("preview"), bt.filters.MessageFilter)
    assert_type(bt.filters.web_app_data(starts_with="step:", ignore_case=True), bt.filters.MessageFilter)
    app.on_message(bt.filters.web_app_data)
    bt.filters.web_app_data(1)  # type: ignore[arg-type]


def use_media_filename_patterns() -> None:
    assert_type(bt.filters.document(file_name_ends_with=".pdf", ignore_file_name_case=True), bt.filters.MessageFilter)
    assert_type(bt.filters.audio(file_name="sample.mp3", require_typed=True), bt.filters.MessageFilter)
    bt.filters.document(file_name_ends_with=1)  # type: ignore[arg-type]
    bt.filters.document(ignore_file_name_case=1)  # type: ignore[arg-type]


def use_caption_commands(message: bt.Message) -> None:
    assert_type(bt.filters.caption_command("upload", username="MyBot"), bt.filters.MessageFilter)
    assert_type(message.caption_command_args, str)
    bt.filters.caption_command(1)  # type: ignore[arg-type]
    bt.filters.caption_command("upload", username=1)  # type: ignore[arg-type]


def use_sender_chat_type() -> None:
    assert_type(bt.filters.sender_chat_type("channel"), bt.filters.MessageFilter)
    assert_type(bt.filters.group & bt.filters.sender_chat_type("channel"), bt.filters.MessageFilter)
    bt.filters.sender_chat_type(7)  # type: ignore[arg-type]


def use_media_group_id(message: bt.Message) -> None:
    assert_type(message.media_group_id, str | None)
    assert_type(bt.filters.has_media_group, bt.filters.MessageFilter)
    assert_type(bt.filters.media_group_id("group-id"), bt.filters.MessageFilter)
    bt.filters.media_group_id(7)  # type: ignore[arg-type]


def use_message_timestamps(message: bt.Message) -> None:
    assert_type(message.date, int | None)
    assert_type(message.edit_date, int | None)
    assert_type(message.forward_date, int | None)


def use_route_command_diff(current: bt.RouteManifest, previous: bt.RouteManifest) -> None:
    diff = assert_type(current.diff_commands(previous), bt.RouteCommandDiff)
    assert_type(diff.added, tuple[bt.CommandRoute, ...])
    assert_type(diff.removed, tuple[bt.CommandRoute, ...])
    assert_type(diff.changed, tuple[bt.RouteCommandChange, ...])
    assert_type(diff.has_changes, bool)
    assert_type(diff.order_changed, bool)
    for change in diff.changed:
        assert_type(change.before, bt.CommandRoute)
        assert_type(change.after, bt.CommandRoute)
    current.diff_commands([])  # type: ignore[arg-type]


def use_command_route_explanation(app: bt.App, router: bt.Router, message: bt.Message) -> None:
    report = assert_type(app.explain_command_route(message, username="MyBot"), bt.CommandRouteExplanation)
    assert_type(router.explain_command_route(message, edited=True), bt.CommandRouteExplanation)
    assert_type(report.command, bt.CommandRoute | None)
    assert_type(report.message_filter_count, int)
    assert_type(report.has_message_fallback, bool)
    if report.command is not None:
        assert_type(report.command.has_filter, bool)
    app.explain_command_route(message, edited="true")  # type: ignore[arg-type]
    router.explain_command_route(message, username=3)  # type: ignore[arg-type]


def use_command_tokens(message: bt.Message) -> None:
    result = assert_type(message.command_tokens(), bt.CommandTokens)
    assert_type(result.tokens, tuple[str, ...] | None)
    assert_type(result.ok, bool)
    if result.tokens is not None:
        for token in result.tokens:
            assert_type(token, str)
    assert_type(message.command_args, str)
    assert_type(message.command_int_arg(), int | None)


def use_persian_text_filter(router: bt.Router, message: bt.Message) -> None:
    condition = assert_type(bt.filters.persian_text("کتاب خوبی"), bt.filters.MessageFilter)
    assert_type(condition.matches(message), bool)
    assert_type(condition & bt.filters.private, bt.filters.MessageFilter)

    @router.on_message(condition)
    async def selected(event: bt.Message) -> None:
        await event.reply("درست")

    bt.filters.persian_text(None)  # type: ignore[arg-type]
    caption = assert_type(bt.filters.persian_caption("کد پیگیری"), bt.filters.MessageFilter)
    assert_type(caption.matches(message), bool)
    assert_type(caption & bt.filters.photo, bt.filters.MessageFilter)
    bt.filters.persian_caption(None)  # type: ignore[arg-type]


def use_immutable_helper_constructor_signatures() -> None:
    result = assert_type(bt.CallbackRevisionResult(value=3, reason=None), bt.CallbackRevisionResult)
    assert_type(result.value, int | None)
    integer_result: bt.FormResult[int] = bt.FormResult(0, None)
    text_result: bt.FormResult[str] = bt.FormResult(value="", reason=None)
    assert_type(integer_result.value, int | None)
    assert_type(text_result.value, str | None)
    codec = assert_type(bt.CallbackRevision("menu", revision=1, minimum=0, maximum=9), bt.CallbackRevision)
    assert_type(codec.decode(codec.encode(0)), bt.CallbackRevisionResult)


def use_formatted_text_join() -> None:
    title = bt.FormattedText(bt.TextPart.bold("عنوان"))
    content = bt.FormattedText(bt.TextPart.code("شماره"))
    assert_type(bt.FormattedText.join([title, content], separator="\n"), bt.FormattedText)
    assert_type(bt.FormattedText.join((title, content), separator=""), bt.FormattedText)
    bt.FormattedText.join(["text"])  # type: ignore[list-item]
    assert_type(title.split(max_utf16_units=3), tuple[bt.FormattedText, ...])
    assert_type(content.split(max_chars=3, max_utf8_bytes=10), tuple[bt.FormattedText, ...])
    title.split(max_utf16_units="3")  # type: ignore[arg-type]
    assert_type(title.truncate(max_utf16_units=3, suffix="."), bt.FormattedText)
    assert_type(content.truncate(max_utf16_units=10, max_chars=4, max_utf8_bytes=8), bt.FormattedText)
    title.truncate(max_utf16_units="3")  # type: ignore[arg-type]
    title.truncate(max_utf16_units=3, suffix=1)  # type: ignore[arg-type]


async def use_formatted_text(bot: bt.Bot) -> None:
    segment = assert_type(bt.TextPart.bold("Synthetic"), bt.TextPart)
    formatted = assert_type(bt.FormattedText("Hello ", segment, bt.TextPart.code("x*y")), bt.FormattedText)
    assert_type(formatted.text, str)
    assert_type(formatted.utf16_units, int)
    assert_type(formatted.entities, list[dict[str, str | int]])
    assert_type(await bot.send_text(42, formatted.text, entities=formatted.entities), bt.Message)
    bt.TextPart("x", style="link")  # type: ignore[arg-type]
    bt.FormattedText(7)  # type: ignore[arg-type]

def use_text_metrics() -> None:
    report = assert_type(bt.measure_text("متن 😀"), bt.TextMetrics)
    assert_type(report.codepoints, int)
    assert_type(report.utf8_bytes, int)
    assert_type(report.utf16_units, int)
    assert_type(report.fits(max_codepoints=10, max_utf8_bytes=20), bool)
    assert_type(report.fits(max_utf16_units=10), bool)
    bt.measure_text(12)  # type: ignore[arg-type]
    report.fits(max_codepoints="10")  # type: ignore[arg-type]
    report.fits(10)  # type: ignore[call-arg]


def use_text_preview() -> None:
    assert_type(bt.truncate_text("سلام 😀 فروشگاه", max_chars=7), str)
    assert_type(bt.truncate_text("سلام 😀 فروشگاه", max_chars=7, max_utf8_bytes=16,
                                 max_utf16_units=8, suffix="…"), str)
    assert_type(bt.truncate_text("preview", max_chars=0, suffix=""), str)
    bt.truncate_text("text")  # type: ignore[call-arg]
    bt.truncate_text("text", max_chars="4")  # type: ignore[arg-type]
    bt.truncate_text("text", max_chars=4, suffix=1)  # type: ignore[arg-type]


def use_split_text_budgets() -> None:
    assert_type(bt.split_text("متن 😀", max_chars=4, max_utf8_bytes=12), tuple[str, ...])
    assert_type(bt.split_text("متن 😀", max_chars=4, max_utf16_units=5), tuple[str, ...])
    assert_type(bt.split_text("text", max_chars=4, max_utf8_bytes=None, max_utf16_units=4),
                tuple[str, ...])
    bt.split_text("text", max_chars=4, max_utf8_bytes="4")  # type: ignore[arg-type]
    bt.split_text("text", max_chars=4, max_utf16_units="4")  # type: ignore[arg-type]
    bt.split_text("text", max_utf8_bytes=4)  # type: ignore[call-arg]


def use_split_text() -> None:
    parts = assert_type(bt.split_text("متن بلند", max_chars=3), tuple[str, ...])
    assert_type("".join(parts), str)
    bt.split_text("text", max_chars="3")  # type: ignore[arg-type]
    bt.split_text("text", 3)  # type: ignore[call-arg]


def use_sender_language_filter(router: bt.Router, message: bt.Message) -> None:
    exact = assert_type(bt.filters.sender_language("fa-IR"), bt.filters.MessageFilter)
    primary = assert_type(bt.filters.sender_language("fa", primary=True), bt.filters.MessageFilter)
    assert_type(exact.matches(message), bool)
    assert_type(primary & bt.filters.private, bt.filters.MessageFilter)

    @router.on_message(primary)
    async def selected(event: bt.Message) -> None:
        await event.reply("سلام")

    bt.filters.sender_language(None)  # type: ignore[arg-type]
    bt.filters.sender_language("fa", primary="yes")  # type: ignore[arg-type]


def use_location_point_ranking(origin: bt.Location) -> None:
    result = assert_type(origin.rank_points([(0.0, 0.1), (0.0, 0.2)], limit=1),
                         tuple[bt.LocationPointDistance, ...])
    assert_type(result[0].index, int)
    assert_type(result[0].distance_meters, float)
    origin.rank_points([(0.0, 0.1)], limit="2")  # type: ignore[arg-type]


def use_invoice_price_plan() -> None:
    plan = assert_type(bt.InvoicePricePlan([("book", 2, 15000)]), bt.InvoicePricePlan)
    assert_type(plan.items, tuple[tuple[str, int, int], ...])
    assert_type(plan.line_count, int)
    assert_type(plan.total_rials, int)
    assert_type(plan.prices(), tuple[bt.LabeledPrice, ...])
    bt.InvoicePricePlan([("book", 2, 1.5)])  # type: ignore[list-item]


def use_date_range_union() -> None:
    first = bt.validate_date_range("2027-02-01", "2027-02-04")
    merged = assert_type(bt.merge_date_ranges([first]), tuple[bt.DateRangeResult, ...])
    assert_type(bt.merge_date_ranges((first,)), tuple[bt.DateRangeResult, ...])
    assert_type(merged[0].days, int | None)
    bt.merge_date_ranges(["2027-02-01"])  # type: ignore[list-item]


def use_date_range_intersection() -> None:
    first = bt.validate_date_range("2027-02-01", "2027-02-04")
    second = bt.validate_date_range("2027-02-03", "2027-02-05")
    result = assert_type(bt.intersect_date_ranges([first], (second,)), tuple[bt.DateRangeResult, ...])
    assert_type(result[0].days, int | None)
    bt.intersect_date_ranges([first], ["2027-02-01"])  # type: ignore[list-item]


def use_poll_tally(poll: bt.Poll) -> None:
    tally = assert_type(poll.reported_tally(), bt.PollTally)
    assert_type(tally.reported_option_counts, tuple[int, ...])
    assert_type(tally.reported_total_voter_count, int)
    assert_type(tally.reported_selection_count, int)
    assert_type(tally.leading_option_indices, tuple[int, ...])


def use_polling_retry_explanation(error: bt.NetworkError | bt.APIError) -> None:
    decision = assert_type(bt.explain_polling_retry(error, failures=1, max_rate_limit_wait=5),
                           bt.PollingRetryDecision)
    assert_type(decision.delay_seconds, int | None)
    assert_type(decision.will_retry, bool)
    bt.explain_polling_retry(error, failures="1")  # type: ignore[arg-type]
    bt.explain_polling_retry(error, failures=1, max_rate_limit_wait="5")  # type: ignore[arg-type]


async def use_state_record_counts(memory: bt.MemoryStateStore, sqlite: bt.SQLiteStateStore) -> None:
    assert_type(await memory.count_records(), int)
    assert_type(await memory.count_records(state="waiting"), int)
    assert_type(await sqlite.count_records(), int)
    assert_type(await sqlite.count_records(state="waiting"), int)
    await sqlite.count_records("waiting")  # type: ignore[call-arg]
    await memory.count_records(state=1)  # type: ignore[arg-type]


async def use_direct_form_values_in_bound_state(app: bt.App) -> None:
    from batoon.state import _JSONValue

    state = app.state_for_ids(42, 7)
    schema = bt.FormSchema({
        "quantity": bt.FormField.integer(minimum=1, maximum=9),
        "note": bt.FormField.text(min_length=0),
    })
    result = schema.validate({"quantity": "۲", "note": "sample"})
    if result.ok:
        values = assert_type(result.values, dict[str, int | str])
        assert_type(await state.start_if_missing("collect", data=values), bool)
        assert_type(await state.transition("collect", "review", data=values), bool)
        assert_type(await state.transition_merge("review", "confirm", data=values), bool)
        await state.set("ready", data=values)
        assert_type(await state.update_data(values, expected="ready"), bt.ConversationState | None)

    numbers: dict[str, int] = {"count": 1}
    strings: dict[str, str] = {"title": "sample"}
    mixed: dict[str, _JSONValue] = {"nested": ["value", {"enabled": True}], "empty": None, "count": 1}
    await state.set("numbers", data=numbers)
    assert_type(await state.start_if_missing("strings", data=strings), bool)
    assert_type(await state.transition("strings", "nested", data=mixed), bool)
    assert_type(await state.transition_merge("nested", "numbers", data=numbers), bool)
    assert_type(await state.update_data(strings), bt.ConversationState | None)
    assert_type(await state.transition("a", "b", data={"count": 1, "list": ["x", {"ok": True}], "empty": None}), bool)
    await state.set("empty")
    assert_type(await state.start_if_missing("empty", data=None), bool)

    invalid: dict[str, object] = {"not_json": object()}
    await state.set("invalid", data=invalid)  # type: ignore[arg-type]
    await state.start_if_missing("invalid", data=invalid)  # type: ignore[arg-type]
    await state.transition("a", "b", data=invalid)  # type: ignore[arg-type]
    await state.transition_merge("a", "b", data=invalid)  # type: ignore[arg-type]
    await state.update_data(invalid)  # type: ignore[arg-type]


def use_ordered_form_issues() -> None:
    from typing import Literal
    from batoon.forms import FormReason

    schema = bt.FormSchema({"count": bt.FormField.integer(minimum=1, maximum=9)})
    report = schema.validate({"count": "bad"})
    issues = assert_type(report.issues, tuple[bt.FormIssue, ...])
    for issue in issues:
        assert_type(issue.key, str)
        assert_type(issue.kind, Literal["missing", "invalid", "unknown"])
        assert_type(issue.reason, FormReason | None)
    assert_type(report.ok, bool)
    assert_type(report.results, dict[str, bt.FormResult[int] | bt.FormResult[str]])


def use_caption_command_tokens(message: bt.Message) -> None:
    assert_type(message.caption_command_tokens(), bt.CommandTokens)


def use_disable_callbacks(menu: bt.InlineKeyboard) -> None:
    assert_type(menu.disable_callbacks("confirm"), bt.InlineKeyboard)


def use_callback_group_helpers(callback: bt.CallbackQuery) -> None:
    assert_type(callback.group_value("cat"), str | None)
    assert_type(callback.message_thread_id, int | None)
    assert_type(callback.is_for_message(71, chat_id=42, thread_id=7), bool)
    assert_type(callback.group_int("cat", minimum=1, maximum=3), int | None)


def use_rename_callbacks(menu: bt.InlineKeyboard, labels: dict[str, str]) -> None:
    assert_type(menu.rename_callbacks(labels), bt.InlineKeyboard)


async def use_form_schema_snapshot(schema: bt.FormSchema, state: bt.BoundState) -> None:
    from batoon.state import _JSONValue
    saved = assert_type(schema.to_dict(), dict[str, _JSONValue])
    restored = assert_type(bt.FormSchema.from_dict(saved), bt.FormSchema)
    assert_type(bt.FormDraft(restored), bt.FormDraft)
    await state.set("collect", data={"schema": saved})
    class CustomSchema(bt.FormSchema):
        pass
    assert_type(CustomSchema.from_dict(saved), CustomSchema)

def use_partial_form(schema: bt.FormSchema, patch: dict[str, str]) -> None:
    result = schema.validate_partial(patch)
    assert_type(result, bt.FormSchemaResult)
    if result.ok:
        assert_type(result.values, dict[str, int | str])


async def use_get_if_stage(bound: bt.BoundState) -> None:
    assert_type(await bound.get_if_stage("review"), bt.ConversationState | None)


def use_message_rate_gate(message: bt.Message) -> None:
    from typing import Literal

    gate = bt.MessageRateGate(max_events=3, window_seconds=30, max_keys=128)
    decision = assert_type(gate.admit(message), bt.MessageRateDecision)
    assert_type(decision.status, Literal["permitted", "limited", "no_current_actor", "capacity"])
    assert_type(decision.retry_after_seconds, int | None)
    assert_type(gate.prune(), int)
    assert_type(gate.forget(chat_id=42, user_id=71), bool)


def use_reply_choice_menu(catalog: bt.LocaleCatalog, data: bt.ConversationState) -> None:
    menu = assert_type(bt.ReplyChoiceMenu.from_catalog(catalog, ["help", "cancel"], language_code="fa"),
                       bt.ReplyChoiceMenu)
    assert_type(menu.labels, dict[str, str])
    assert_type(menu.keyboard(), bt.ReplyKeyboardMarkup)
    assert_type(menu.with_rows(["help"], ("cancel",)), bt.ReplyChoiceMenu)
    menu.with_rows("help")  # type: ignore[arg-type]
    assert_type(menu.relabel({"help": "Help", "cancel": "Cancel"}), bt.ReplyChoiceMenu)
    assert_type(menu.relabel_from_catalog(catalog, language_code="en"), bt.ReplyChoiceMenu)
    menu.relabel({"help": 7})  # type: ignore[dict-item]
    menu.relabel_from_catalog("en")  # type: ignore[arg-type]
    result = assert_type(menu.parse("راهنما"), bt.FormResult[str])
    assert_type(result.value, str | None)
    saved = data.data.get("displayed_labels")
    if type(saved) is dict:
        restored = bt.ReplyChoiceMenu(saved)
        assert_type(restored.parse("لغو"), bt.FormResult[str])


def use_message_revision_tracker(message: bt.Message) -> None:
    from typing import Literal

    tracker = bt.MessageRevisionTracker(max_messages=64)
    tracker.remember(message)
    observation = assert_type(tracker.compare(message), bt.MessageRevisionObservation)
    assert_type(observation.status, Literal["unknown", "unchanged", "changed"])
    assert_type(observation.changed_fields, tuple[Literal["text", "caption"], ...])
    assert_type(tracker.forget(chat_id=42, message_id=71), bool)
    assert_type(tracker.clear(), int)


async def use_file_download_batch(bot: bt.Bot, destination: Path) -> None:
    plan: list[tuple[str, Path, int]] = [("file-id", destination, 100)]
    batch = bt.FileDownloadBatch(bot, plan, max_total_size=100)
    assert_type(batch.phase, bt.FileDownloadBatchPhase)
    assert_type(batch.attempted_count, int)
    receipts = assert_type(await batch.save(), tuple[bt.FileDownloadReceipt, ...])
    assert_type(batch.receipts, tuple[bt.FileDownloadReceipt, ...])
    for receipt in receipts:
        assert_type(receipt.file_index, int)
        assert_type(receipt.path, Path)
        assert_type(receipt.reserved_max_size, int)


def use_file_download_preview(batch: bt.FileDownloadBatch) -> None:
    preview = assert_type(batch.preview(), bt.FileDownloadPreview)
    assert_type(preview.targets, tuple[tuple[Path, int], ...])
    assert_type(preview.file_count, int)
    assert_type(preview.reserved_total_max_size, int)


def use_webhook_body(app: bt.App, body: bytes) -> bt.Update:
    from typing import Any

    payload = assert_type(bt.parse_webhook_body(body, max_bytes=65536), dict[str, Any])
    assert_type(app.validate_update_payload(payload), int)
    return assert_type(app.parse_update(payload), bt.Update)


def use_media_group_buffer(message: bt.Message) -> None:
    from typing import Literal

    buffer = bt.MediaGroupBuffer(max_groups=32, max_items_per_group=10, max_utf8_bytes=65536)
    selected = message.choose_photo(max_width=800)
    if selected is not None:
        assert_type(buffer.collect(message, attachment=selected), Literal["added", "duplicate"])
    selected_video = message.video
    if selected_video is not None:
        assert_type(buffer.collect(message, attachment=selected_video), Literal["added", "duplicate"])
    items = assert_type(buffer.take(chat_id=42, media_group_id="example"), tuple[bt.MediaGroupItem, ...])
    for item in items:
        assert_type(item.file_id, str)
        assert_type(item.kind, Literal["photo", "video"])
        assert_type(item.message_id, int)
    assert_type(buffer.clear(chat_id=42, media_group_id="example"), int)


def use_quiet_album_groups(buffer: bt.MediaGroupBuffer, message: bt.Message, photo: bt.PhotoSize) -> None:
    from typing import Literal
    assert_type(buffer.collect(message, attachment=photo, received_at_ms=100), Literal["added", "duplicate"])
    assert_type(buffer.quiet_groups(now_ms=1000, quiet_ms=750, minimum_items=2), tuple[bt.MediaGroupSummary, ...])
    buffer.quiet_groups(now_ms="1000", quiet_ms=750)  # type: ignore[arg-type]

def use_pending_album_groups(buffer: bt.MediaGroupBuffer) -> None:
    summaries = assert_type(buffer.pending_groups(), tuple[bt.MediaGroupSummary, ...])
    for group in summaries:
        assert_type(group.chat_id, int)
        assert_type(group.media_group_id, str)
        assert_type(group.item_count, int)
        assert_type(group.photo_count, int)
        assert_type(group.video_count, int)
        assert_type(buffer.peek(chat_id=group.chat_id, media_group_id=group.media_group_id),
                    tuple[bt.MediaGroupItem, ...])


def use_web_app_json(data: bt.WebAppData) -> None:
    from typing import Literal
    from batoon.state import _JSONValue

    result = assert_type(data.parse_json(), bt.WebAppJSONResult)
    assert_type(result.ok, bool)
    assert_type(result.reason, Literal["invalid_json", "not_object", "input_too_large", "invalid_unicode",
                                      "duplicate_key", "too_deep", "too_many_values", "invalid_number"] | None)
    assert_type(result.payload, dict[str, _JSONValue] | None)


async def use_text_send_batch(bot: bt.Bot) -> None:
    parts = bt.split_text("sample", max_chars=8)
    batch = bt.TextSendBatch(bot, chat_id=42, texts=parts, thread_id=7)
    assert_type(batch.phase, bt.TextSendBatchPhase)
    assert_type(batch.attempted_count, int)
    receipts = assert_type(await batch.send(), tuple[bt.TextSendReceipt, ...])
    assert_type(batch.receipts, tuple[bt.TextSendReceipt, ...])
    for receipt in receipts:
        assert_type(receipt.part_index, int)
        assert_type(receipt.chat_id, int)
        assert_type(receipt.message_id, int)


def use_text_send_preview(batch: bt.TextSendBatch) -> None:
    preview = assert_type(batch.preview(), bt.TextSendPreview)
    assert_type(preview.parts, tuple[str, ...])
    assert_type(preview.part_count, int)
    assert_type(preview.final_inline_keyboard_part_index, int | None)


async def use_webhook_orchestration(app: bt.App, receipts: bt.SQLiteWebhookReceiptStore) -> None:
    report = await app.dispatch_with_receipt({"update_id": 1}, receipts=receipts)
    assert_type(report, bt.WebhookDispatchOutcome)
    await app.dispatch_with_receipt({}, receipts="wrong")  # type: ignore[arg-type]


async def use_callback_acknowledgement(callback: bt.CallbackQuery) -> None:
    tracker = bt.CallbackAcknowledgement(callback)
    assert_type(tracker.phase, bt.CallbackAcknowledgementPhase)
    assert_type(await tracker.answer("ok", show_alert=True), bool)
    await tracker.answer(show_alert=1)  # type: ignore[arg-type]


def use_web_app_filter_spec(message: bt.Message) -> None:
    condition = assert_type(bt.FilterSpec.web_app_data_exact("preview", ignore_case=True), bt.FilterSpec)
    restored = bt.FilterSpec.from_json(condition.to_json())
    assert_type(restored.compile().matches(message), bool)
    plan = bt.WorkflowSpec.from_rules((restored, bt.ActionSpec.reply_text("preview")))
    assert_type(plan.matching_rules({"text": None, "chat_type": "private", "web_app_data": "PREVIEW"}), tuple[int, ...])


def use_caption_filter_spec(message: bt.Message) -> None:
    for condition in (
        assert_type(bt.FilterSpec.caption_exact("رسید"), bt.FilterSpec),
        assert_type(bt.FilterSpec.caption_contains("رسید"), bt.FilterSpec),
        assert_type(bt.FilterSpec.caption_starts_with("رسید", ignore_case=True), bt.FilterSpec),
        assert_type(bt.FilterSpec.caption_ends_with(".PDF", ignore_case=True), bt.FilterSpec),
        assert_type(bt.FilterSpec.persian_text_exact("کد"), bt.FilterSpec),
        assert_type(bt.FilterSpec.persian_caption_exact("کد"), bt.FilterSpec),
    ):
        restored = bt.FilterSpec.from_json(condition.to_json())
        assert_type(restored.compile().matches(message), bool)
        plan = bt.WorkflowSpec.from_rules((restored, bt.ActionSpec.reply_text("preview")))
        assert_type(plan.matching_rules({"text": None, "chat_type": "private", "caption": "رسید"}), tuple[int, ...])


def use_inline_keyboard_restore(record: bt.ConversationState) -> None:
    class CustomKeyboard(bt.InlineKeyboard):
        pass

    keyboard = assert_type(bt.InlineKeyboard.from_dict(record.data.get("markup")), bt.InlineKeyboard)
    custom = assert_type(CustomKeyboard.from_dict(keyboard.to_dict()), CustomKeyboard)
    assert_type(custom.row(bt.InlineButton.disabled("done")), CustomKeyboard)


def use_reply_keyboard_restore(record: bt.ConversationState) -> None:
    class CustomKeyboard(bt.ReplyKeyboardMarkup):
        pass

    keyboard = assert_type(bt.ReplyKeyboardMarkup.from_dict(record.data.get("keyboard")), bt.ReplyKeyboardMarkup)
    custom = assert_type(CustomKeyboard.from_dict(keyboard.to_dict()), CustomKeyboard)
    assert_type(custom.row(bt.KeyboardButton.contact("contact")), CustomKeyboard)
    assert_type(CustomKeyboard.compose(custom, keyboard), CustomKeyboard)


async def use_message_handle(bot: bt.Bot, message: bt.Message) -> None:
    from typing import Any

    handle = assert_type(bt.MessageHandle.from_message(message), bt.MessageHandle)
    assert_type(handle.chat_id, int)
    assert_type(handle.message_id, int)
    assert_type(handle.thread_id, int | None)
    saved = bt.MessageHandle(bot, chat_id=handle.chat_id, message_id=handle.message_id, thread_id=handle.thread_id)
    assert_type(await saved.edit_text("updated"), dict[str, Any] | bool)
    assert_type(await saved.edit_caption("expired", reply_markup=None), dict[str, Any] | bool)
    assert_type(await saved.edit_reply_markup(None), dict[str, Any] | bool)
    assert_type(await saved.delete(), bool)


def use_reply_sender_ids(message: bt.Message) -> None:
    assert_type(message.reply_sender_id, int | None)
    assert_type(message.reply_sender_chat_id, int | None)


def use_remove_callbacks(menu: bt.InlineKeyboard) -> None:
    assert_type(menu.remove_callbacks("confirm"), bt.InlineKeyboard)


def use_media_file_size(message: bt.Message) -> None:
    assert_type(message.media_file_size(), int | None)
    assert_type(message.media_file_size("document"), int | None)


async def use_callback_attached_actions(callback: bt.CallbackQuery) -> None:
    assert_type(await callback.delete_attached_message(), bool)
    assert_type(await callback.pin_attached_message(), bool)
    assert_type(await callback.unpin_attached_message(), bool)


def use_form_email_address() -> None:
    field = assert_type(bt.FormField.email_address(trim=True), bt.FormField[str])
    result = assert_type(field.parse("Ali@EXAMPLE.COM"), bt.FormResult[str])
    assert_type(result.value, str | None)
    bt.FormField.email_address(trim=1)  # type: ignore[arg-type]
    assert_type(bt.FormSchema({"email": field}), bt.FormSchema)

def use_command_options_snapshot() -> None:
    config = bt.CommandOptions({"limit": bt.FormField.integer(minimum=1, maximum=10)},
                               defaults={"limit": 2}, flags=("brief",))
    snapshot = config.to_dict()
    restored = assert_type(bt.CommandOptions.from_dict(snapshot), bt.CommandOptions)
    assert_type(restored.parse(bt.CommandTokens(("--brief",), None)), bt.CommandOptionsResult)


def use_command_options(message: bt.Message) -> None:
    parser = bt.CommandOptions({"limit": bt.FormField.integer(minimum=1, maximum=10)}, required=("limit",))
    defaults: dict[str, int] = {"limit": 3}
    optional = bt.CommandOptions({"limit": bt.FormField.integer(minimum=1, maximum=10)}, defaults=defaults)
    assert_type(optional.parse(message.command_tokens()), bt.CommandOptionsResult)
    mixed = bt.CommandOptions({"limit": bt.FormField.integer(minimum=1, maximum=10), "city": bt.FormField.text()},
                              defaults={"limit": 2, "city": "Tehran"})
    assert_type(mixed.parse(message.command_tokens()), bt.CommandOptionsResult)
    result = assert_type(parser.parse(message.command_tokens()), bt.CommandOptionsResult)
    from batoon.forms import FormReason
    assert_type(result.option, str | None)
    assert_type(result.field_reason, FormReason | None)
    assert_type(result.values, dict[str, int | str] | None)
    assert_type(result.positionals, tuple[str, ...] | None)
    assert_type(result.flags, tuple[str, ...] | None)
    flagged = bt.CommandOptions({"limit": bt.FormField.integer(minimum=1, maximum=10)}, flags=("brief",), defaults={"limit": 1})
    assert_type(flagged.parse(message.command_tokens()).flags, tuple[str, ...] | None)
    assert_type(bt.CommandOptions({}, flags=("brief",)), bt.CommandOptions)
    bt.CommandOptions({}, flags=["brief"])  # type: ignore[call-overload]
    assert_type(result.ok, bool)


def use_callback_rate_gate(gate: bt.MessageRateGate, callback: bt.CallbackQuery) -> None:
    assert_type(gate.admit_callback(callback), bt.MessageRateDecision)


def use_replace_callbacks(menu: bt.InlineKeyboard) -> None:
    assert_type(menu.replace_callbacks({"old": bt.InlineButton.disabled("done")}), bt.InlineKeyboard)


def use_callback_route_explanation(app: bt.App, callback: bt.CallbackQuery) -> None:
    from typing import Literal
    result = assert_type(app.explain_callback_route(callback.data), bt.CallbackRouteExplanation)
    assert_type(result.route, Literal["exact", "group", "fallback"] | None)
    assert_type(result.reason, Literal["missing_data", "invalid_data", "unregistered", "exact", "group"])
    assert_type(result.has_fallback, bool)


async def use_transition_prune(state: bt.BoundState, store: bt.PruningTransitionStateStore) -> None:
    data: dict[str, int | str] = {"count": 2, "summary": "sample"}
    assert_type(await state.transition_prune("collect", "review", remove=("temp",), data=data), bool)
    assert_type(await state.transition_prune("review", "done", remove=("summary",)), bool)
    assert_type(await store.transition_prune(42, 7, "collect", "review", remove=("temp",), data={"summary": "sample"}), bool)
    await state.transition_prune("collect", "review", remove=["temp"])  # type: ignore[call-overload]


def use_media_type_filter_spec() -> None:
    spec = assert_type(bt.FilterSpec.media_types("document", "photo", exact=True), bt.FilterSpec)
    assert_type(spec.compile(), bt.filters.MessageFilter)


async def use_transition_take(state: bt.BoundState, store: bt.TakingTransitionStateStore) -> None:
    from batoon.state import _JSONValue

    data: dict[str, int | str] = {"count": 2, "summary": "sample"}
    taken = assert_type(await state.transition_take("review", "done", remove=("temp",), data=data),
                        bt.TakenStateData | None)
    if taken is not None:
        assert_type(taken.values, dict[str, _JSONValue])
    assert_type(await store.transition_take(42, 7, "review", "done", remove=("temp",)), bt.TakenStateData | None)
    await state.transition_take("review", "done", remove=["temp"])  # type: ignore[call-overload]


def use_album_download_prepare(buffer: bt.MediaGroupBuffer, bot: bt.Bot, destination: Path) -> None:
    items = assert_type(buffer.peek(chat_id=42, media_group_id="album"), tuple[bt.MediaGroupItem, ...])
    targets: dict[int, tuple[Path, int]] = {item.message_id: (destination, 100) for item in items}
    assert_type(buffer.prepare_download_batch(bot, chat_id=42, media_group_id="album", targets=targets, max_total_size=3200), bt.FileDownloadBatch)


def use_revision_observe(tracker: bt.MessageRevisionTracker, message: bt.Message) -> None:
    assert_type(tracker.observe(message), bt.MessageRevisionObservation)


def use_update_payload_info(payload: dict[str, Any]) -> None:
    from typing import Literal
    info = assert_type(bt.inspect_update_payload(payload), bt.UpdatePayloadInfo)
    assert_type(info.update_id, int)
    assert_type(info.kind, Literal["message", "edited_message", "callback_query", "pre_checkout_query", "unknown"])


def use_inline_menu_binding(bot: bt.Bot, callback: bt.CallbackQuery) -> None:
    codec = bt.CallbackRevision("catalog", revision=2, minimum=0, maximum=3)
    binding = bt.InlineMenuBinding(bot, chat_id=42, message_id=8, user_id=7, codec=codec)
    result = assert_type(binding.decode(callback), bt.InlineMenuResult)
    assert_type(result.value, int | None)
    assert_type(result.ok, bool)


def use_workflow_cases(spec: bt.WorkflowSpec) -> None:
    from typing import Literal
    report = assert_type(spec.check_cases(({"text": "سلام", "chat_type": "private"}, 1, bt.ActionSpec.reply_text("سلام"))), bt.WorkflowCaseReport)
    assert_type(report.total, int)
    assert_type(report.passed, int)
    assert_type(report.ok, bool)
    assert_type(report.mismatches, tuple[tuple[int, Literal["rule", "action"]], ...])


def use_prompt_binding(bot: bt.Bot, message: bt.Message) -> None:
    numeric = bt.PromptBinding(bot, chat_id=42, prompt_id=8, user_id=7, field=bt.FormField.integer(minimum=1, maximum=9))
    result = assert_type(numeric.decode(message), bt.PromptResult[int])
    assert_type(result.value, int | None)
    text = bt.PromptBinding(bot, chat_id=42, prompt_id=8, user_id=7, field=bt.FormField.text())
    assert_type(text.decode(message), bt.PromptResult[str])


def use_text_send_batch_from_text(bot: bt.Bot) -> None:
    class CustomBatch(bt.TextSendBatch):
        pass
    assert_type(bt.TextSendBatch.from_text(bot, chat_id=42, text="hello", max_chars=3), bt.TextSendBatch)
    assert_type(CustomBatch.from_text(bot, chat_id=42, text="hello", max_chars=3), CustomBatch)


def use_chat_permission_report(member: bt.ChatMember) -> None:
    name: bt.ChatPermissionName = "can_delete_messages"
    report = assert_type(member.check_permissions(name), bt.ChatPermissionReport)
    assert_type(report.granted, tuple[bt.ChatPermissionName, ...])
    assert_type(report.denied, tuple[bt.ChatPermissionName, ...])
    assert_type(report.unknown, tuple[bt.ChatPermissionName, ...])
    assert_type(report.all_granted, bool)


def use_command_menu_diff(app: bt.App, current: list[bt.BotCommand]) -> None:
    report = assert_type(app.command_menu_diff(current), bt.CommandMenuDiff)
    assert_type(report.added, tuple[str, ...])
    assert_type(report.changed, tuple[str, ...])
    assert_type(report.order_changed, bool)
    assert_type(report.has_changes, bool)


def use_unknown_update_lane(app: bt.App, router: bt.Router) -> None:
    @app.on_unknown_update
    async def receive(update: bt.Update) -> None:
        assert_type(update.update_id, int)
    router.on_unknown_update(receive)
    assert_type(app.route_summary().unknown_update_handler, bool)
    assert_type(app.describe_routes().unknown_update_registered, bool)
    app.on_unknown_update(bt.filters.text)  # type: ignore[type-var]


def use_reply_choice_snapshot(menu: bt.ReplyChoiceMenu, record: bt.ConversationState) -> None:
    from batoon.state import _JSONValue
    assert_type(menu.to_dict(), dict[str, _JSONValue])
    assert_type(bt.ReplyChoiceMenu.from_dict(record.data.get("displayed_menu")), bt.ReplyChoiceMenu)


async def use_message_handle_transfer(handle: bt.MessageHandle) -> None:
    assert_type(await handle.forward_to(43), bt.Message)
    assert_type(await handle.copy_to("43"), int)


def use_locale_coverage(catalog: bt.LocaleCatalog, user: bt.User) -> None:
    report = assert_type(catalog.coverage(language_code=user.language_code), bt.LocaleCoverage)
    assert_type(report.exact, int)
    assert_type(report.primary, int)
    assert_type(report.default, int)
    assert_type(report.total, int)


def use_revisioned_pagination(items: list[bt.InlineButton], codec: bt.CallbackRevision) -> None:
    assert_type(bt.InlineKeyboard.paginate_revisioned(items, codec=codec), bt.InlineKeyboard)

    class CustomKeyboard(bt.InlineKeyboard):
        pass
    assert_type(CustomKeyboard.paginate_revisioned(tuple(items), codec=codec), CustomKeyboard)


def use_polling_configuration(app: bt.App, store: bt.SQLiteOffsetStore) -> None:
    async def report(update_id: int, error: Exception) -> None:
        pass
    app.validate_polling_configuration()
    app.validate_polling_configuration(offset_store=store, timeout=30, on_error=report, max_rate_limit_wait=15)


def use_bot_profile_snapshot(profile: bt.BotProfileSnapshot) -> None:
    from typing import Literal
    assert_type(profile.name, str)
    assert_type(profile.platform, Literal["bale", "telegram"])
    assert_type(bt.BotProfileSnapshot(name="", description="", short_description="", platform="telegram"), bt.BotProfileSnapshot)
    bt.BotProfileSnapshot(name="bot", description="", short_description="", platform="unknown")  # type: ignore[arg-type]
    assert_type(profile.diff(name="new"), tuple[Literal["name", "description", "short_description"], ...])


def use_bot_setup_report(user: bt.User) -> None:
    report = assert_type(user.check_bot_setup(expected_id=71, can_join_groups=False), bt.BotSetupReport)
    assert_type(report.matched, tuple[bt.BotSetupField, ...])
    assert_type(report.mismatched, tuple[bt.BotSetupField, ...])
    assert_type(report.unknown, tuple[bt.BotSetupField, ...])
    assert_type(report.ok, bool)
    user.check_bot_setup(expected_id="71")  # type: ignore[arg-type]


def use_webhook_delivery_report(info: bt.WebhookInfo) -> None:
    assert_type(info.pending_update_count, int | None)
    assert_type(info.last_error_date, int | None)
    assert_type(info.last_synchronization_error_date, int | None)
    from typing import Literal
    report = assert_type(info.check_delivery(), bt.WebhookDeliveryReport)
    assert_type(report.status, Literal["no_webhook_matches", "webhook_matches", "unexpected_webhook",
                                       "webhook_missing", "webhook_mismatch", "reported_invalid"])
    assert_type(report.matches, bool)


def use_text_send_batch_reply(bot: bt.Bot) -> None:
    assert_type(bt.TextSendBatch(bot, chat_id=42, texts=["hello"], reply_to_message_id=7), bt.TextSendBatch)
    assert_type(bt.TextSendBatch.from_text(bot, chat_id=42, text="hello", max_chars=3, reply_to_message_id=7),
                bt.TextSendBatch)


def use_update_context(update: bt.Update) -> None:
    from typing import Literal
    context = assert_type(update.context(), bt.UpdateContext | None)
    if context is not None:
        assert_type(context.kind, Literal["message", "edited_message", "callback_query", "pre_checkout_query"])
        assert_type(context.sender_id, int | None)
        assert_type(context.sender_chat_id, int | None)
        assert_type(context.chat_id, int | None)
        assert_type(context.message_id, int | None)
        assert_type(context.thread_id, int | None)


async def use_form_draft(schema: bt.FormSchema, state: bt.BoundState) -> None:
    values: dict[str, int | str] = {"category": "help"}
    draft = bt.FormDraft(schema, values=values)
    assert_type(draft.values, dict[str, int | str])
    assert_type(draft.next_key, str | None)
    assert_type(draft.complete, bool)
    step = assert_type(draft.submit("message"), bt.FormDraftStep)
    answers: dict[str, str] = {"quantity": "2", "date": "2027-01-02"}
    batch = assert_type(draft.submit_many(answers), bt.FormDraftStep)
    assert_type(batch.draft, bt.FormDraft | None)
    assert_type(step.draft, bt.FormDraft | None)
    if step.draft is not None:
        await state.update_data(step.draft.values, expected="collect")


def use_command_for_filter(message: bt.Message) -> None:
    condition = assert_type(bt.filters.command_for("MyBot", include_unaddressed=False), bt.filters.MessageFilter)
    assert_type(condition.matches(message), bool)
    bt.filters.command_for("MyBot", include_unaddressed=1)  # type: ignore[arg-type]


def use_form_rewind(draft: bt.FormDraft) -> None:
    assert_type(draft.rewind("category"), bt.FormDraft)


def use_album_take_items(buffer: bt.MediaGroupBuffer) -> None:
    assert_type(buffer.take_items(1, 2, chat_id=42, media_group_id="album"), tuple[bt.MediaGroupItem, ...])


def use_update_admission(gate: bt.MessageRateGate, update: bt.Update) -> None:
    assert_type(gate.admit_update(update), bt.MessageRateDecision)


async def use_message_handle_reply(handle: bt.MessageHandle) -> None:
    assert_type(await handle.reply_text("sample", reply_markup=bt.ReplyKeyboardMarkup(["next"])), bt.Message)


def use_bound_reply_text_batch(message: bt.Message, handle: bt.MessageHandle) -> None:
    keyboard = bt.InlineKeyboard().row(bt.InlineButton.callback("Next", "next"))
    assert_type(message.prepare_reply_text_batch(
        "review details", max_chars=4, final_inline_keyboard=keyboard,
    ), bt.TextSendBatch)
    assert_type(handle.prepare_reply_text_batch(
        "review details", max_chars=4, final_inline_keyboard=keyboard,
    ), bt.TextSendBatch)


def use_state_for_update(app: bt.App, update: bt.Update) -> None:
    assert_type(app.state_for_update(update), bt.BoundState)


def use_saved_command_for(message: bt.Message) -> None:
    spec = assert_type(bt.FilterSpec.command_for("MyBot", include_unaddressed=False), bt.FilterSpec)
    assert_type(spec.compile().matches(message), bool)


def use_media_inventory_report(message: bt.Message) -> None:
    from typing import Literal
    inventory = assert_type(message.inspect_media(), tuple[bt.MediaAttachmentInfo, ...])
    for item in inventory:
        assert_type(item.kind, Literal["photo", "video", "document", "audio", "voice", "animation", "sticker"])
        assert_type(item.file_id, str)
        assert_type(item.file_unique_id, str | None)
        assert_type(item.file_size, int | None)


def use_form_reply(draft: bt.FormDraft, message: bt.Message, bot: bt.Bot) -> None:
    step = assert_type(draft.submit_reply(message, bot=bot, chat_id=42, prompt_id=8, user_id=7),
                       bt.FormDraftReplyStep)
    assert_type(step.draft, bt.FormDraft | None)
    assert_type(step.ok, bool)


async def use_handle_media_reply(handle: bt.MessageHandle, path: Path) -> None:
    assert_type(await handle.reply_media("document", path, caption="sample"), bt.Message)
    assert_type(await handle.reply_media("photo", "file_id"), bt.Message)


def use_keyboard_route_inspection(router: bt.Router, app: bt.App, keyboard: bt.InlineKeyboard) -> None:
    from typing import Literal
    report = assert_type(router.inspect_inline_keyboard(keyboard), bt.KeyboardRouteReport)
    assert_type(app.inspect_inline_keyboard(keyboard), bt.KeyboardRouteReport)
    assert_type(report.total, int)
    assert_type(report.issues, tuple[bt.KeyboardRouteIssue, ...])
    for issue in report.issues:
        assert_type(issue.row, int)
        assert_type(issue.column, int)
        assert_type(issue.route, Literal["fallback"] | None)


def use_media_download_plan(message: bt.Message, path: Path) -> None:
    assert_type(message.prepare_media_downloads({"photo": (path, 8), "document": ("doc", 10)},
                                               max_total_size=18), bt.FileDownloadBatch)


def use_reply_choice_correlated(menu: bt.ReplyChoiceMenu, message: bt.Message, bot: bt.Bot) -> None:
    report = assert_type(menu.parse_reply(message, bot=bot, chat_id=42, prompt_id=8, user_id=7),
                         bt.PromptResult[str])
    assert_type(report.value, str | None)


def use_rate_gate_inspection(gate: bt.MessageRateGate) -> None:
    assert_type(gate.inspect(chat_id=42, user_id=7), bt.MessageRateDecision)


def use_inline_multi_select(menu: bt.InlineMultiSelect) -> None:
    assert_type(menu.labels, dict[int, str])
    assert_type(menu.selected, tuple[int, ...])
    assert_type(menu.ready, bool)
    assert_type(menu.keyboard(), bt.InlineKeyboard)
    step = assert_type(menu.toggle("choose:1:5", next_revision=2), bt.InlineMultiSelectStep)
    assert_type(step.menu, bt.InlineMultiSelect | None)


def use_localized_multi_select(catalog: bt.LocaleCatalog) -> None:
    keys: dict[int, str] = {3: "fruit", 8: "tea"}
    menu = assert_type(bt.InlineMultiSelect.from_catalog(
        catalog, keys, namespace="shop", revision=1, language_code="fa",
    ), bt.InlineMultiSelect)
    assert_type(menu.replace_catalog_items(catalog, keys, next_revision=2, language_code="en"),
                bt.InlineMultiSelect)


def use_inline_multi_select_pages(menu: bt.InlineMultiSelect) -> None:
    pages = assert_type(menu.pages(navigation_namespace="pages", page_size=2), bt.InlineMultiSelectPages)
    page = assert_type(pages.page(1), bt.InlineMultiSelectPage)
    assert_type(page.item_ids, tuple[int, ...])
    assert_type(page.selected_ids, tuple[int, ...])
    assert_type(page.keyboard(), bt.InlineKeyboard)
    assert_type(pages.decode_navigation("pages:1:2"), bt.CallbackRevisionResult)
    menu.pages(navigation_namespace="pages", page_size="2")  # type: ignore[arg-type]

def use_inline_choice_pager_replace(pager: bt.InlineChoicePager) -> None:
    refreshed = assert_type(pager.replace_choices({"book": "کتاب"}, next_revision=2), bt.InlineChoicePager)
    assert_type(refreshed.replace_choices([("pencil", "مداد")], next_revision=3), bt.InlineChoicePager)
    assert_type(refreshed.revision, int)
    pager.replace_choices({"book": "کتاب"}, next_revision="2")  # type: ignore[arg-type]


def use_inline_choice_pager(data: str) -> None:
    choices: list[tuple[str, str]] = [("tea", "Tea"), ("coffee", "Coffee")]
    pager = assert_type(bt.InlineChoicePager(
        choices, item_namespace="product", navigation_namespace="pages", revision=1,
    ), bt.InlineChoicePager)
    page = assert_type(pager.page(1), bt.InlineChoicePage)
    assert_type(pager.page_for_key("item-1"), bt.InlineChoicePage | None)
    pager.page_for_key(1)  # type: ignore[arg-type]
    assert_type(page.number, int)
    assert_type(page.item_keys, tuple[str, ...])
    assert_type(page.keyboard(), bt.InlineKeyboard)
    assert_type(pager.decode_navigation(data), bt.CallbackRevisionResult)
    assert_type(pager.decode_item(data), str | None)
    pager.page("1")  # type: ignore[arg-type]


def use_update_batch_parser(app: bt.App) -> None:
    updates = assert_type(app.parse_update_batch([{"update_id": 1}]), tuple[bt.Update, ...])
    assert_type(updates[0].update_id, int)
    app.parse_update_batch(({"update_id": 1},))  # type: ignore[arg-type]


def use_multi_select_callback(menu: bt.InlineMultiSelect, callback: bt.CallbackQuery, bot: bt.Bot) -> None:
    step = assert_type(menu.toggle_callback(callback, bot=bot, chat_id=42, message_id=8, user_id=7,
                                            next_revision=2), bt.InlineMultiSelectCallbackStep)
    assert_type(step.menu, bt.InlineMultiSelect | None)


def use_pack_photo_video_albums() -> None:
    photos = [bt.AlbumPhoto("synthetic-photo")] * 11
    assert_type(bt.pack_photo_video_albums(photos), tuple[tuple[bt.AlbumPhoto, ...], ...])
    mixed: list[bt.AlbumPhoto | bt.AlbumVideo] = [bt.AlbumPhoto("synthetic-photo"), bt.AlbumVideo("synthetic-video")]
    assert_type(bt.pack_photo_video_albums(mixed, max_items=3), tuple[tuple[bt.AlbumPhoto | bt.AlbumVideo, ...], ...])
    bt.pack_photo_video_albums(["synthetic-photo"])  # type: ignore[type-var]
    bt.pack_photo_video_albums(mixed, max_items="3")  # type: ignore[arg-type]


async def use_saved_album_reply(handle: bt.MessageHandle) -> None:
    assert_type(await handle.reply_media_group([bt.AlbumPhoto("file_id"), bt.AlbumVideo("video_id")]),
                list[bt.Message])


def use_multi_select_snapshot(menu: bt.InlineMultiSelect, record: bt.ConversationState) -> None:
    from batoon.state import _JSONValue
    assert_type(menu.to_dict(), dict[str, _JSONValue])
    assert_type(bt.InlineMultiSelect.from_dict(record.data.get("menu")), bt.InlineMultiSelect)


def use_current_message_id_filter(message: bt.Message) -> None:
    condition = assert_type(bt.filters.message_ids(71, 72, chat_id=42, thread_id=3), bt.filters.MessageFilter)
    assert_type(condition.matches(message), bool)
    bt.filters.message_ids("71", chat_id=42)  # type: ignore[arg-type]


async def use_quote_workflow(message: bt.Message) -> None:
    assert_type(await message.reply_quote("reply", quote="word", start=0), bt.Message)
    info = assert_type(message.reply_quote_info, bt.ReplyQuoteInfo | None)
    if info is not None:
        assert_type(info.text, str)
        assert_type(info.position_utf16, int)
        assert_type(info.matches_reported_original, bool | None)
    assert_type(bt.filters.reply_quote("word", require_original_match=True), bt.filters.MessageFilter)


async def use_transition_match(state: bt.BoundState, store: bt.MatchingTransitionStateStore) -> None:
    revision: dict[str, int] = {"revision": 2}
    patch: dict[str, int | str] = {"revision": 3, "note": "confirmed"}
    assert_type(await state.transition_match("confirm", "done", expected_data=revision, data=patch), bool)
    assert_type(await state.transition_match("done", "closed", expected_data={"approved": True, "note": None}), bool)
    assert_type(await store.transition_match(42, 7, "confirm", "done",
                                            expected_data={"revision": 2}, data={"revision": 3}),
                bt.ConversationState | None)


async def use_update_match(state: bt.BoundState, store: bt.MatchingUpdateStateStore) -> None:
    revision: dict[str, int] = {"revision": 2}
    patch: dict[str, int | str] = {"revision": 3, "note": "new"}
    assert_type(await state.update_match("draft", expected_data=revision, data=patch),
                bt.ConversationState | None)
    assert_type(await store.update_match(42, 7, "draft", expected_data={"revision": 2},
                                        data={"revision": 3}), bt.ConversationState | None)


async def use_clear_match(state: bt.BoundState, store: bt.MatchingClearStateStore) -> None:
    revision: dict[str, int] = {"revision": 2}
    assert_type(await state.clear_match("draft", expected_data=revision), bool)
    assert_type(await store.clear_match(42, 7, "draft", expected_data={"revision": 2}), bool)


def use_revision_inspect(callback: bt.CallbackQuery) -> None:
    token = assert_type(bt.CallbackRevision.inspect(callback.data, namespace="order", minimum=0, maximum=1),
                        bt.CallbackRevisionToken | None)
    if token is not None:
        assert_type(token.revision, int)
        assert_type(token.value, int)


async def use_open_revisioned(state: bt.BoundState, store: bt.RevisionedDraftStateStore) -> None:
    initial: dict[str, int | str] = {"quantity": 1, "label": "order"}
    opened = assert_type(await state.open_revisioned("draft", data=initial), bt.RevisionedDraft | None)
    if opened is not None:
        assert_type(opened.revision, int)
        assert_type(opened.created, bool)
        assert_type(opened.snapshot, bt.ConversationState)
    assert_type(await store.open_revisioned(42, 7, "draft", revision_key="v",
                                            data={"quantity": 1}), bt.RevisionedDraft | None)


async def use_revise_draft(state: bt.BoundState, store: bt.RevisingDraftStateStore) -> None:
    data: dict[str, int | str] = {"quantity": 5, "note": "new"}
    result = assert_type(await state.revise_draft("draft", revision=2, data=data), bt.RevisionedDraft | None)
    if result is not None:
        assert_type(result.revision, int)
    assert_type(await store.revise_draft(42, 7, "draft", revision=2, data={"quantity": 5}),
                bt.RevisionedDraft | None)


def use_caption_command_filter_spec() -> None:
    spec = assert_type(bt.FilterSpec.caption_command("upload", username="MyBot"), bt.FilterSpec)
    assert_type(spec.compile(), bt.filters.MessageFilter)
    assert_type(bt.FilterSpec.caption_command("upload"), bt.FilterSpec)


async def use_telegram_extended_album(bot: bt.Bot, message: bt.Message, handle: bt.MessageHandle, path: Path) -> None:
    document = assert_type(bt.AlbumDocument(path, caption="first"), bt.AlbumDocument)
    audio = assert_type(bt.AlbumAudio("synthetic-id"), bt.AlbumAudio)
    assert_type(document.media, str | Path)
    assert_type(audio.caption, str | None)
    assert_type(await bot.send_media_group(42, [document, bt.AlbumDocument("second")]), list[bt.Message])
    assert_type(await message.answer_media_group([audio, bt.AlbumAudio(path)]), list[bt.Message])
    assert_type(await message.reply_media_group([document, bt.AlbumDocument("second")]), list[bt.Message])
    assert_type(await handle.reply_media_group([audio, bt.AlbumAudio(path)]), list[bt.Message])
    bt.AlbumDocument(42)  # type: ignore[arg-type]
    bt.AlbumAudio(path, caption=42)  # type: ignore[arg-type]
    await bot.send_media_group(42, ["raw"])  # type: ignore[list-item]


async def use_typed_sticker_receipt(bot: bt.Bot, path: Path) -> None:
    receipt = assert_type(await bot.upload_sticker_file_info(42, path), bt.File)
    assert_type(receipt.file_id, str)
    assert_type(receipt.file_unique_id, str)
    assert_type(receipt.file_size, int | None)
    assert_type(receipt.file_path, str | None)
    assert_type(await bot.upload_sticker_file(42, path), Any)
    await bot.upload_sticker_file_info("42", path)  # type: ignore[arg-type]
    await bot.upload_sticker_file_info(42, "path")  # type: ignore[arg-type]


async def use_telegram_sticker_set(bot: bt.Bot) -> None:
    pack = assert_type(await bot.get_sticker_set("sample_pack"), bt.TelegramStickerSet)
    assert_type(pack.name, str)
    assert_type(pack.title, str)
    assert_type(pack.sticker_type, str)
    assert_type(pack.stickers, tuple[bt.Sticker, ...])
    assert_type(pack.thumbnail, bt.PhotoSize | None)
    await bot.get_sticker_set(42)  # type: ignore[arg-type]


async def use_telegram_user_profile_photos(bot: bt.Bot) -> None:
    page = assert_type(await bot.get_user_profile_photos(42, offset=0, limit=10), bt.UserProfilePhotos)
    assert_type(page.total_count, int)
    assert_type(page.photos, tuple[tuple[bt.PhotoSize, ...], ...])
    for group in page.photos:
        if group:
            assert_type(group[0].file_id, str)
            assert_type(group[0].file_size, int | None)


async def use_telegram_chat_menu_button(bot: bt.Bot) -> None:
    from typing import Literal

    menu = assert_type(await bot.get_chat_menu_button(), bt.ChatMenuButton)
    assert_type(menu.type, Literal["commands", "web_app", "default"])
    assert_type(menu.text, str | None)
    assert_type(menu.web_app_url, str | None)
    button = assert_type(bt.ChatMenuButton.web_app("فروشگاه", "https://example.com/shop"), bt.ChatMenuButton)
    assert_type(button.to_dict(), dict[str, str | dict[str, str]])
    assert_type(await bot.set_chat_menu_button(button), bool)
    assert_type(await bot.set_chat_menu_button(bt.ChatMenuButton.default(), chat_id=42), bool)
    assert_type(await bot.set_chat_menu_button(None, chat_id=42), bool)
    await bot.get_chat_menu_button("42")  # type: ignore[arg-type]
    await bot.set_chat_menu_button({"type": "commands"})  # type: ignore[arg-type]
    await bot.set_chat_menu_button()  # type: ignore[call-arg]


async def use_bale_wallet_balance(bot: bt.Bot) -> None:
    from typing import Literal

    snapshot = assert_type(await bot.get_wallet_balance("synthetic"), bt.WalletBalance)
    assert_type(snapshot.balance, int)
    assert_type(snapshot.currency, Literal["IRR"])
    assert_type(snapshot.daily_cashout_enabled, bool)
    assert_type(snapshot.iban, str | None)


def use_telegram_migration_error(error: bt.APIError) -> None:
    assert_type(error.http_retry_after_seconds, int | None)
    assert_type(bt.APIError(429, None, "gateway", http_retry_after_seconds=10), bt.APIError)
    bt.APIError(429, None, "gateway", http_retry_after_seconds="10")  # type: ignore[arg-type]
    assert_type(error.migrate_to_chat_id, int | None)
    assert_type(error.retry_after, int | None)
    assert_type(bt.APIError(400, 400, "migration reported", migrate_to_chat_id=-1000000000042), bt.APIError)
    bt.APIError(400, 400, "invalid", migrate_to_chat_id="42")  # type: ignore[arg-type]



async def use_telegram_delete_messages(bot: bt.Bot) -> None:
    assert_type(await bot.delete_messages(-43, [8, 3, 8]), bool)
    assert_type(await bot.delete_messages("@synthetic_chat", range(1, 101)), bool)
    await bot.delete_messages(-43, ["8"])  # type: ignore[list-item]
    await bot.delete_messages(-43, "123")  # type: ignore[arg-type]


def use_offline_text_revision_updates() -> None:
    scene = bt.OfflineBotScenario()
    updates = assert_type(scene.text_revision_updates("initial", update_id=1, message_id=2,
        chat_id=42, user_id=7, edits=[(2, 2, "revised")]), tuple[dict[str, Any], ...])
    assert_type(updates[0], dict[str, Any])
    scene.text_revision_updates("initial", update_id=1, message_id=2, chat_id=42,
                                user_id=7, edits=[(2, "2", "revised")])  # type: ignore[list-item]


def use_offline_text_update() -> None:
    scene = bt.OfflineBotScenario()
    assert_type(scene.text_update("/start", update_id=1, message_id=2, chat_id=42, user_id=7), dict[str, Any])
    assert_type(bt.OfflineBotScenario.text_update(
        "yes", update_id=2, message_id=3, chat_id=42, user_id=7, reply_to_message_id=2,
    ), dict[str, Any])
    scene.text_update("x", update_id="1", message_id=2, chat_id=42, user_id=7)  # type: ignore[arg-type]
    variants = [bt.PhotoSize("synthetic-p", "synthetic-u", 320, 240)]
    assert_type(scene.photo_update(variants, update_id=1, message_id=2, chat_id=42,
                                   user_id=7, caption="Synthetic"), dict[str, Any])
    scene.photo_update(["synthetic-p"], update_id=1, message_id=2,  # type: ignore[list-item]
                       chat_id=42, user_id=7)


def use_offline_network_error() -> None:
    script = bt.OfflineBotScenario()
    assert_type(script.expect_network_error("getMe", {}), bt.OfflineBotScenario)
    assert_type(script.expect_network_error("getMe", {}, kind="connect"), bt.OfflineBotScenario)
    assert_type(script.expect_network_error("getMe", {}, kind="timeout"), bt.OfflineBotScenario)
    script.expect_network_error("getMe", {}, kind="write")  # type: ignore[arg-type]



def use_webhook_diagnostics() -> None:
    info = bt.WebhookInfo("", platform="telegram", pending_update_count=0, last_error_date=123)
    assert_type(info.pending_update_count, int | None)
    bt.WebhookInfo("", platform="telegram", last_error_date="123")  # type: ignore[arg-type]


def use_offline_file_upload(scenario: bt.OfflineBotScenario) -> None:
    result = assert_type(scenario.expect_file_upload(
        "sendDocument", {"chat_id": "42"}, filename="receipt.pdf", content=b"fixture",
        response={"ok": True, "result": {"message_id": 7, "chat": {"id": 42}}},
    ), bt.OfflineBotScenario)
    assert_type(result, bt.OfflineBotScenario)
    assert_type(scenario.expect_file_upload("sendVideo", {"chat_id": "42"}, filename="x.mp4",
                                            content=b"video", response={}), bt.OfflineBotScenario)
    assert_type(scenario.expect_file_upload("sendAudio", {"chat_id": "42"}, filename="x.mp3",
                                            content=b"audio", response={}), bt.OfflineBotScenario)
    assert_type(scenario.expect_file_upload("sendVoice", {"chat_id": "42"}, filename="x.ogg",
                                            content=b"voice", response={}), bt.OfflineBotScenario)
    assert_type(scenario.expect_file_upload("sendAnimation", {"chat_id": "42"}, filename="x.gif",
                                            content=b"animation", response={}), bt.OfflineBotScenario)
    assert_type(scenario.expect_file_upload("sendSticker", {"chat_id": "42"}, filename="x.webp",
                                            content=b"sticker", response={}), bt.OfflineBotScenario)
    scenario.expect_file_upload("sendMediaGroup", {}, filename="x", content=b"", response={})  # type: ignore[arg-type]
    scenario.expect_file_upload("uploadStickerFile", {}, filename="x", content=b"", response={})  # type: ignore[arg-type]
    scenario.expect_file_upload("sendPhoto", {"chat_id": 42}, filename="x", content=b"", response={})  # type: ignore[dict-item]


def use_offline_retry_header() -> None:
    script = bt.OfflineBotScenario()
    assert_type(script.expect_response("getMe", {}, response={"ok": False}, status_code=503,
                                      headers=(("Retry-After", "17"),)), bt.OfflineBotScenario)
    script.expect_response("getMe", {}, response={}, headers=[("Retry-After", "17")])  # type: ignore[arg-type]

def use_offline_file_response() -> None:
    script = bt.OfflineBotScenario()
    assert_type(script.expect_file_response("media/example", content=b"test"), bt.OfflineBotScenario)
    assert_type(script.expect_file_response("media/example", content=b"", status_code=404), bt.OfflineBotScenario)
    script.expect_file_response("media/example", content="wrong")  # type: ignore[arg-type]

def use_inline_choice_pager_binding(pager: bt.InlineChoicePager, message: bt.Message,
                                    callback: bt.CallbackQuery) -> None:
    from typing import Literal
    binding = assert_type(pager.bind_message(message, user_id=7), bt.InlineChoicePagerBinding)
    result = assert_type(binding.decode(callback), bt.InlineChoiceClick)
    assert_type(result.kind, Literal["item", "navigation"] | None)
    assert_type(result.item_key, str | None)
    assert_type(result.page_number, int | None)
    assert_type(result.ok, bool)
    pager.bind_message(message, user_id="7")  # type: ignore[arg-type]

def use_form_draft_prompt_binding(draft: bt.FormDraft, prompt: bt.Message, message: bt.Message) -> None:
    bound = assert_type(draft.bind_prompt(prompt, user_id=7), bt.FormDraftPromptBinding)
    step = assert_type(bound.submit(message), bt.FormDraftReplyStep)
    assert_type(step.draft, bt.FormDraft | None)
    assert_type(step.key, str | None)
    assert_type(step.ok, bool)
    draft.bind_prompt(prompt, user_id="7")  # type: ignore[arg-type]


def use_locale_audit(catalog: bt.LocaleCatalog) -> None:
    from typing import Literal
    report = assert_type(catalog.audit(), bt.LocaleAudit)
    assert_type(report.missing_keys, tuple[bt.LocaleAuditMissingKeys, ...])
    assert_type(report.template_issues, tuple[bt.LocaleAuditTemplateIssue, ...])
    for missing in report.missing_keys:
        assert_type(missing.locale, str)
        assert_type(missing.keys, tuple[str, ...])
    for issue in report.template_issues:
        assert_type(issue.locale, str)
        assert_type(issue.key, str)
        assert_type(issue.reason, Literal["malformed", "placeholder_mismatch"])
        assert_type(issue.missing_names, tuple[str, ...])
        assert_type(issue.unexpected_names, tuple[str, ...])
    report.missing_keys = ()  # type: ignore[misc]
    catalog.audit(language_code="fa")  # type: ignore[call-arg]


def use_offline_album_upload(scenario: bt.OfflineBotScenario) -> None:
    fields = {"chat_id": "42", "media": '[{"type": "photo", "media": "attach://media_0"}, '
                                          '{"type": "photo", "media": "other-id"}]'}
    assert_type(scenario.expect_album_upload(fields, files={"media_0": ("photo.jpg", b"synthetic")},
                                             response={"ok": True, "result": []}), bt.OfflineBotScenario)


def use_keyboard_relayout(inline: bt.InlineKeyboard, reply: bt.ReplyKeyboardMarkup) -> None:
    assert_type(inline.relayout((2, 0), (1,)), bt.InlineKeyboard)
    assert_type(reply.relayout((2, 0), (1,)), bt.ReplyKeyboardMarkup)
    inline.relayout([0, 1])  # type: ignore[arg-type]
    reply.relayout(("0", "1"))  # type: ignore[arg-type]


def use_weekly_hours() -> None:
    hours = assert_type(bt.WeeklyHours({0: (("09:00", "17:00"),)}), bt.WeeklyHours)
    status = assert_type(hours.status(weekday=0, clock="10:00"), bt.WeeklyHoursStatus)
    assert_type(hours.open_windows(weekday=0), tuple[tuple[int, int], ...])
    hours.open_windows(weekday="Monday")  # type: ignore[arg-type]
    assert_type(status.is_open, bool)
    assert_type(status.minutes_until_change, int | None)
    hours.status(weekday="Monday", clock="10:00")  # type: ignore[arg-type]
    status.is_open = False  # type: ignore[misc]


def use_pack_text_blocks() -> None:
    assert_type(bt.pack_text_blocks(("item A", "item B"), max_chars=32), tuple[str, ...])
    assert_type(bt.pack_text_blocks(["item A"], max_chars=32, separator=" | ",
                                    max_utf8_bytes=32), tuple[str, ...])
    bt.pack_text_blocks("not a block list", max_chars=32)  # type: ignore[arg-type]
    bt.pack_text_blocks(["item A"], max_chars="32")  # type: ignore[arg-type]
    assert_type(bt.pack_text_blocks(["item A"], max_chars=32,
                                    prefix="List: ", suffix="!"), tuple[str, ...])
    bt.pack_text_blocks(["item A"], max_chars=32, prefix=3)  # type: ignore[arg-type]


def use_router_check_composition(first: bt.Router, second: bt.Router) -> None:
    report = assert_type(bt.Router.check_composition(first, second),
                         tuple[bt.RouterCompositionConflict, ...])
    for item in report:
        assert_type(item.left_section, int)
        assert_type(item.right_section, int)
        assert_type(item.conflict, bt.RouterIncludeConflict)
    bt.Router.check_composition(first, "other")  # type: ignore[arg-type]


def use_inline_article_catalog(article: bt.InlineArticle) -> None:
    catalog = assert_type(bt.InlineArticleCatalog((article,), keywords={"id": ("alias",)}),
                          bt.InlineArticleCatalog)
    assert_type(catalog.search("alias", limit=5), tuple[bt.InlineArticle, ...])
    page = assert_type(catalog.search_page("alias", offset=5, limit=5), bt.InlineArticleSearchPage)
    assert_type(page.articles, tuple[bt.InlineArticle, ...])
    assert_type(page.total_matches, int)
    assert_type(page.next_offset, int | None)
    catalog.search_page("alias", offset="5")  # type: ignore[arg-type]
    page.total_matches = 0  # type: ignore[misc]
    catalog.search(1)  # type: ignore[arg-type]
    bt.InlineArticleCatalog((article,), keywords={"id": ["alias"]})  # type: ignore[dict-item]


def use_photo_display_choice(first: bt.PhotoSize, second: bt.PhotoSize) -> None:
    assert_type(bt.PhotoSize.choose_for_display((first, second), min_width=320, min_height=240),
                bt.PhotoSize | None)
    assert_type(bt.PhotoSize.choose_for_display([first], min_width=320, min_height=240, max_size=1000),
                bt.PhotoSize | None)
    bt.PhotoSize.choose_for_display((first,), min_width="320", min_height=240)  # type: ignore[arg-type]


def use_offline_callback_update() -> None:
    from typing import Any
    assert_type(bt.OfflineBotScenario.callback_update(
        "help", update_id=1, callback_id="click", message_id=2, chat_id=42,
        user_id=7, bot_id=900), dict[str, Any])
    bt.OfflineBotScenario.callback_update("help", update_id=1, callback_id="click", message_id=2,
                                          chat_id=42, user_id=7, bot_id="bot")  # type: ignore[arg-type]


def use_form_schema_defaults(schema: bt.FormSchema) -> None:
    result = assert_type(schema.validate_with_defaults({"size": "medium"}, defaults={"quantity": "1"}),
                         bt.FormSchemaResult)
    assert_type(result.values, dict[str, int | str])
    schema.validate_with_defaults({"size": "medium"}, defaults={"quantity": 1})  # type: ignore[dict-item]


def use_bound_reply_text_blocks(message: bt.Message, handle: bt.MessageHandle,
                                keyboard: bt.InlineKeyboard) -> None:
    assert_type(message.prepare_reply_text_blocks(("record A", "record B"), max_chars=50,
                                                   final_inline_keyboard=keyboard), bt.TextSendBatch)
    assert_type(handle.prepare_reply_text_blocks(["record A"], max_chars=50, separator=" | ",
                                                 max_utf8_bytes=80, max_utf16_units=50),
                bt.TextSendBatch)
    message.prepare_reply_text_blocks("record", max_chars=50)  # type: ignore[arg-type]
    assert_type(message.prepare_reply_text_blocks(("record A",), max_chars=50,
                                                   prefix="Title: "), bt.TextSendBatch)
    assert_type(handle.prepare_reply_text_blocks(["record A"], max_chars=50,
                                                 suffix="!"), bt.TextSendBatch)
    handle.prepare_reply_text_blocks(["record"], max_chars=50, suffix=1)  # type: ignore[arg-type]


def use_command_option_aliases() -> None:
    options = assert_type(bt.CommandOptions({"quantity": bt.FormField.integer(minimum=1, maximum=5)},
                                           flags=("brief",), aliases={"q": "quantity", "b": "brief"}),
                          bt.CommandOptions)
    restored = assert_type(bt.CommandOptions.from_dict(options.to_dict()), bt.CommandOptions)
    assert_type(restored.parse(bt.CommandTokens(("--q=2", "--b"), None)), bt.CommandOptionsResult)
    bt.CommandOptions({}, flags=("brief",), aliases={"b": 1})  # type: ignore[dict-item]


def use_form_schema_rows(schema: bt.FormSchema) -> None:
    report = assert_type(schema.validate_rows([{"quantity": "2"}, {"quantity": "3"}]), bt.FormRowsResult)
    assert_type(report.row_count, int)
    assert_type(report.invalid_rows, tuple[int, ...])
    assert_type(report.issues, tuple[bt.FormRowIssue, ...])
    assert_type(report.values, tuple[dict[str, int | str], ...])
    for item in report.issues:
        assert_type(item.row_index, int)
        assert_type(item.issue, bt.FormIssue)
    schema.validate_rows({"quantity": "2"})  # type: ignore[arg-type]


def use_form_duration_minutes() -> None:
    field = assert_type(bt.FormField.duration_minutes(minimum=0, maximum=3000), bt.FormField[int])
    result = assert_type(field.parse("25:30"), bt.FormResult[int])
    assert_type(result.value, int | None)
    assert_type(bt.FormSchema({"duration": field}).validate({"duration": "1530"}), bt.FormSchemaResult)
    assert_type(bt.CommandOptions({"duration": field}, defaults={"duration": 90}), bt.CommandOptions)
    bt.FormField.duration_minutes(minimum="0", maximum=3000)  # type: ignore[arg-type]


def use_command_option_usage(options: bt.CommandOptions) -> None:
    assert_type(options.usage(), str)
    assert_type(bt.CommandOptions.from_dict(options.to_dict()).usage(), str)
    options.usage('order')  # type: ignore[call-arg]


def use_command_argument_snapshot(arguments: bt.CommandArguments) -> None:
    assert_type(arguments.usage(), str)
    arguments.usage("order")  # type: ignore[call-arg]
    snapshot = arguments.to_dict()
    assert_type(bt.CommandArguments.from_dict(snapshot), bt.CommandArguments)
    assert_type(bt.CommandArguments.from_dict(snapshot).parse(bt.CommandTokens(("lesson",), None)),
                bt.CommandArgumentsResult)


def use_form_schema_optional(schema: bt.FormSchema) -> None:
    result = assert_type(schema.validate_with_optional({"quantity": "2", "date": "2027-01-01"},
                                                       optional=("note",)), bt.FormSchemaResult)
    assert_type(result.values, dict[str, int | str])
    assert_type(result.is_partial, bool)
    schema.validate_with_optional({}, optional=["note"])  # type: ignore[arg-type]


def use_date_range_subtraction(base: bt.DateRangeResult, excluded: bt.DateRangeResult) -> None:
    assert_type(bt.subtract_date_ranges((base,), [excluded]), tuple[bt.DateRangeResult, ...])
    bt.subtract_date_ranges((base,), ["2027-01-01"])  # type: ignore[list-item]


def use_optional_form_rows(schema: bt.FormSchema) -> None:
    report = assert_type(schema.validate_rows([{"quantity": "2"}], optional=("note",)),
                         bt.FormRowsResult)
    assert_type(report.values, tuple[dict[str, int | str], ...])
    schema.validate_rows([{}], optional=["note"])  # type: ignore[arg-type]


def use_reply_choice_subset(menu: bt.ReplyChoiceMenu) -> None:
    assert_type(menu.keep_keys(("products", "help")), bt.ReplyChoiceMenu)
    assert_type(menu.keep_keys(["help"]).keyboard(), bt.ReplyKeyboardMarkup)
    menu.keep_keys("products")  # type: ignore[arg-type]
