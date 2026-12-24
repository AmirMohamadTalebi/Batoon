"""Deferred offline regressions for opt-in replacement of owned command aliases."""

import unittest
from unittest.mock import AsyncMock

import batoon as bt


def event(index, key):
    return {"update_id": index, "message": {
        "message_id": index, "chat": {"id": 42, "type": "private"}, "text": "/" + key,
    }}


class CommandAliasReplacementTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock(spec=bt.Bot)

    async def test_default_preserves_omitted_old_alias_then_opt_in_retires_it(self):
        app = bt.App(self.bot)
        old, middle, replacement, fallback = (AsyncMock() for _ in range(4))
        app.command("Support", aliases=("Contact", "Help"), description="Old")(old)
        app.command("SUPPORT", aliases="Help", description="Middle")(middle)
        app.on_message(fallback)
        # Default behavior is intentionally unchanged: the omitted alias
        # can still run the old handler while the primary was replaced.
        await app.dispatch(event(1, "CONTACT"))
        await app.dispatch(event(2, "help"))
        old.assert_awaited_once()
        middle.assert_awaited_once()
        before = app.describe_routes()
        self.assertEqual(before.commands, (
            bt.CommandRoute("support", None, False),
            bt.CommandRoute("contact", "support", False),
            bt.CommandRoute("help", "support", False),
        ))
        self.assertEqual(app.command_menu(), [bt.BotCommand("support", "Middle")])

        app.command("Support", aliases=("HELP", "New"), description="Replacement",
                    replace_aliases=True)(replacement)
        self.assertEqual(app.describe_routes().commands, (
            bt.CommandRoute("support", None, False),
            bt.CommandRoute("help", "support", False),
            bt.CommandRoute("new", "support", False),
        ))
        self.assertEqual(app.route_summary().command_aliases, 2)
        self.assertEqual(app.command_menu(), [bt.BotCommand("support", "Replacement")])
        self.assertEqual(len(before.commands), 3)  # Existing manifest is a detached snapshot.
        self.assertEqual(before.commands[1].name, "contact")
        for index, key in enumerate(("support", "HELP", "new", "contact"), 3):
            await app.dispatch(event(index, key))
        self.assertEqual(replacement.await_count, 3)
        fallback.assert_awaited_once()
        self.assertEqual(old.await_count, 1)
        self.assertEqual(middle.await_count, 1)
        self.assertIsNone(app.command_route_for(bt.Message(1, bt.Chat(42), "/contact", {}, self.bot)))
        self.assertFalse(self.bot.mock_calls)

    async def test_only_current_normalized_owner_removed_not_promoted_or_reassigned(self):
        router = bt.Router()
        old, direct, alternate, replacement = (AsyncMock() for _ in range(4))
        router.command("Straße", aliases=("Kontakt", "Info", "Guide", "Old"))(old)
        router.command("INFO", description="Independent primary")(direct)
        router.command("Lookup", aliases=("Guide",), description="Alternate")(alternate)
        router.command("STRASSE", aliases=("STRASSE", "KONTAKT", "kontakt"), replace_aliases=True)(replacement)

        self.assertEqual(router.describe_routes().commands, (
            bt.CommandRoute("strasse", None, False),
            bt.CommandRoute("kontakt", "strasse", False),
            bt.CommandRoute("info", None, False),
            bt.CommandRoute("guide", "lookup", False),
            bt.CommandRoute("lookup", None, False),
        ))
        self.assertEqual(router.command_menu(), [
            bt.BotCommand("info", "Independent primary"), bt.BotCommand("lookup", "Alternate"),
        ])
        for index, key in enumerate(("Straße", "kontakt", "INFO", "guide", "lookup", "old"), 1):
            await router.dispatch(self.bot, event(index, key))
        old.assert_not_awaited()
        self.assertEqual(replacement.await_count, 2)
        direct.assert_awaited_once()
        self.assertEqual(alternate.await_count, 2)
        incoming = bt.Router()
        incoming.command("OLD")(AsyncMock())
        self.assertEqual(router.include_conflicts(incoming, include_command_names=True), ())
        conflicting = bt.Router()
        conflicting.command("Info")(AsyncMock())
        self.assertEqual(router.include_conflicts(conflicting, include_command_names=True)[0].command_names, ("info",))
        self.assertFalse(self.bot.mock_calls)

    async def test_former_primary_alias_ownership_is_logical_and_nonrecursive(self):
        router = bt.Router()
        old, new, updated, restored = (AsyncMock() for _ in range(4))
        router.command("help", aliases="old-help")(old)
        router.command("new", aliases=("help", "newer"))(new)
        # The primary "help" became an alias owned by "new"; replacing
        # new's aliases does not recursively remove old-help owned by help.
        router.command("NEW", aliases="newer", replace_aliases=True)(updated)
        self.assertEqual(router.describe_routes().commands, (
            bt.CommandRoute("old-help", "help", False),
            bt.CommandRoute("new", None, False),
            bt.CommandRoute("newer", "new", False),
        ))
        await router.dispatch(self.bot, event(1, "old-help"))
        old.assert_awaited_once()
        # Re-registering the logical primary can retire its orphaned alias.
        router.command("HELP", replace_aliases=True)(restored)
        self.assertEqual(router.describe_routes().commands, (
            bt.CommandRoute("new", None, False),
            bt.CommandRoute("newer", "new", False),
            bt.CommandRoute("help", None, False),
        ))
        for index, key in enumerate(("old-help", "help", "new", "newer"), 2):
            await router.dispatch(self.bot, event(index, key))
        self.assertEqual(old.await_count, 1)
        restored.assert_awaited_once()
        self.assertEqual(updated.await_count, 2)
        new.assert_not_awaited()

    async def test_explicit_new_keys_still_follow_existing_overwrite_behavior(self):
        router = bt.Router()
        old, independent, replacement = (AsyncMock() for _ in range(3))
        router.command("support", aliases="contact")(old)
        router.command("claimed", description="Independent")(independent)
        # The caller explicitly requested claimed as a new alias; the
        # opt-in retirement flag does not change ordinary overwrite rules.
        router.command("support", aliases="claimed", replace_aliases=True)(replacement)
        self.assertEqual(router.describe_routes().commands, (
            bt.CommandRoute("support", None, False),
            bt.CommandRoute("claimed", "support", False),
        ))
        self.assertEqual(router.command_menu(), [])
        await router.dispatch(self.bot, event(1, "contact"))
        await router.dispatch(self.bot, event(2, "claimed"))
        old.assert_not_awaited()
        independent.assert_not_awaited()
        replacement.assert_awaited_once()

    async def test_composed_and_included_copies_keep_source_and_conflict_identity(self):
        child, unrelated = bt.Router(), bt.Router()
        old, replacement, side = (AsyncMock() for _ in range(3))
        child.command("support", aliases="contact", description="Child")(old)
        unrelated.command("other", aliases="other-alias")(side)
        before = child.describe_routes()
        combined = bt.Router.compose(child, unrelated)
        app = bt.App(self.bot)
        app.include_router(child)

        combined.command("support", replace_aliases=True, description="Combined")(replacement)
        app.command("support", replace_aliases=True)(replacement)
        self.assertEqual(child.describe_routes(), before)
        self.assertEqual(child.command_menu(), [bt.BotCommand("support", "Child")])
        self.assertEqual(combined.describe_routes().commands, (
            bt.CommandRoute("support", None, False),
            bt.CommandRoute("other", None, False),
            bt.CommandRoute("other-alias", "other", False),
        ))
        self.assertEqual(app.describe_routes().commands, (bt.CommandRoute("support", None, False),))
        self.assertEqual(combined.route_summary().included_routers, 2)
        self.assertEqual(app.route_summary().included_routers, 1)
        conflicts = combined.include_conflicts(child, include_command_names=True)
        self.assertEqual([conflict.kind for conflict in conflicts], ["source", "command"])
        self.assertEqual(conflicts[1].command_names, ("support",))
        fresh = bt.Router()
        fresh.command("contact")(AsyncMock())
        self.assertEqual(combined.include_conflicts(fresh), ())
        await child.dispatch(self.bot, event(1, "contact"))
        await combined.dispatch(self.bot, event(2, "contact"))
        await app.dispatch(event(3, "contact"))
        await combined.dispatch(self.bot, event(4, "support"))
        await app.dispatch(event(5, "support"))
        await combined.dispatch(self.bot, event(6, "other-alias"))
        old.assert_awaited_once()
        self.assertEqual(replacement.await_count, 2)
        side.assert_awaited_once()
        self.assertFalse(self.bot.mock_calls)

    async def test_all_ordinary_validation_precedes_alias_cleanup(self):
        app = bt.App(self.bot)
        old, replacement = AsyncMock(), AsyncMock()
        app.command("support", aliases=("contact", "help"), description="Old")(old)
        before, menu = app.describe_routes(), app.command_menu()

        def broken_aliases():
            yield "help"
            raise RuntimeError("synthetic iterable failure")

        for register in (
            lambda: app.command("support", aliases=("help", None), replace_aliases=True)(replacement),
            lambda: app.command("support", aliases=("help", ""), replace_aliases=True)(replacement),
            lambda: app.command("support", aliases=broken_aliases(), replace_aliases=True)(replacement),
            lambda: app.command("support", aliases="help", description=" ", replace_aliases=True)(replacement),
            lambda: app.command("support", aliases="help", filter=object(), replace_aliases=True)(replacement),
            lambda: app.command("support", aliases="help", replace_aliases=True)(None),
            lambda: app.command("support", replace_aliases=1),
            lambda: app.router.command("support", replace_aliases=None),
        ):
            with self.assertRaises((TypeError, ValueError, RuntimeError)):
                register()
            self.assertEqual(app.describe_routes(), before)
            self.assertEqual(app.command_menu(), menu)
        await app.dispatch(event(1, "contact"))
        await app.dispatch(event(2, "help"))
        self.assertEqual(old.await_count, 2)
        replacement.assert_not_awaited()
        self.assertFalse(self.bot.mock_calls)

    async def test_app_default_proxy_remains_compatible_and_true_is_forwarded(self):
        class LegacyRouter(bt.Router):
            def command(self, name, *, aliases=(), filter=None, description=None):
                return super().command(name, aliases=aliases, filter=filter, description=description)

        legacy = LegacyRouter()
        app = bt.App(self.bot, router=legacy)
        old, new = AsyncMock(), AsyncMock()
        app.command("support", aliases="contact")(old)
        app.command("support", description="Current", replace_aliases=False)(new)
        await app.dispatch(event(1, "contact"))
        old.assert_awaited_once()
        # An old custom override need not support the new opt-in keyword.
        with self.assertRaises(TypeError):
            app.command("support", replace_aliases=True)(new)
        self.assertEqual(app.command_menu(), [bt.BotCommand("support", "Current")])

        class RecordingRouter(bt.Router):
            def __init__(self):
                super().__init__()
                self.requests = []

            def command(self, name, **kwargs):
                self.requests.append(dict(kwargs))
                return super().command(name, **kwargs)

        router = RecordingRouter()
        recording = bt.App(self.bot, router=router)
        recording.command("support", aliases="contact")(old)
        recording.command("support", replace_aliases=True)(new)
        self.assertNotIn("replace_aliases", router.requests[0])
        self.assertNotIn("description", router.requests[0])
        self.assertIs(router.requests[1]["replace_aliases"], True)
        self.assertNotIn("description", router.requests[1])
        self.assertEqual(recording.describe_routes().commands, (bt.CommandRoute("support", None, False),))
        self.assertFalse(self.bot.mock_calls)
