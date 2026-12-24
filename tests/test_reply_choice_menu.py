"""Deferred, offline localized reply keyboard label snapshot acceptance fixtures."""
from dataclasses import FrozenInstanceError
import unittest

import httpx

import batoon as bt
from test_offline_network import block_external_network


_MARKER = "synthetic-private-choice-marker"


def catalog():
    return bt.LocaleCatalog({
        "fa": {"help": "راهنما", "cancel": "لغو", "count": "یک"},
        "fa-IR": {"help": "پشتیبانی"},
        "en": {"help": "Help", "cancel": "Cancel", "count": "One"},
    }, default="fa")


class ReplyChoiceMenuTests(unittest.TestCase):
    def test_exact_primary_default_fallback_and_stable_key(self):
        locale = catalog()
        keys = ["help", "cancel", "count"]
        shown = bt.ReplyChoiceMenu.from_catalog(locale, keys, language_code="FA-ir", columns=2)
        self.assertEqual(shown.labels, {"help": "پشتیبانی", "cancel": "لغو", "count": "یک"})
        self.assertEqual(shown.keyboard().to_dict(), {"keyboard": [["پشتیبانی", "لغو"], ["یک"]]})
        for label, key in (("پشتیبانی", "help"), ("لغو", "cancel"), ("یک", "count")):
            self.assertEqual(shown.parse(label), bt.FormResult(value=key, reason=None))
        # A later locale hint cannot change already displayed labels.
        changed = bt.ReplyChoiceMenu.from_catalog(locale, keys, language_code="en-US")
        self.assertEqual(changed.parse("Help").value, "help")
        self.assertEqual(shown.parse("Help").reason, "not_a_choice")
        self.assertEqual(shown.parse("پشتیبانی").value, "help")
        self.assertEqual(bt.ReplyChoiceMenu.from_catalog(locale, keys, language_code="fa_AF").labels,
                         {"help": "راهنما", "cancel": "لغو", "count": "یک"})
        self.assertEqual(bt.ReplyChoiceMenu.from_catalog(locale, keys, language_code="xx").labels,
                         {"help": "راهنما", "cancel": "لغو", "count": "یک"})
        restored = bt.ReplyChoiceMenu(shown.labels, columns=2)
        self.assertEqual(restored.parse("پشتیبانی").value, "help")
        self.assertEqual(restored.keyboard().to_dict(), shown.keyboard().to_dict())

    def test_exact_optional_persian_equivalence_and_trim_matching(self):
        labels = {"one": "یک", "two": "دو"}
        strict = bt.ReplyChoiceMenu(labels)
        self.assertEqual(strict.parse("يك").reason, "not_a_choice")
        self.assertEqual(strict.parse(" یک ").reason, "not_a_choice")
        flexible = bt.ReplyChoiceMenu(labels, trim=True, persian_letters=True)
        self.assertEqual(flexible.parse(" يك ").value, "one")
        self.assertEqual(flexible.keyboard().to_dict(), {"keyboard": [["یک", "دو"]]})
        for value, reason in ((None, "missing"), ({}, "not_text"), (_MARKER, "not_a_choice"),
                              (_MARKER+"\ud800", "invalid_unicode"), ("x" * 4097, "input_too_large")):
            result = flexible.parse(value)
            self.assertEqual(result.reason, reason)
            self.assertIsNone(result.value)
            self.assertNotIn(_MARKER, repr(result))
        with self.assertRaises(ValueError):
            bt.ReplyChoiceMenu({"one": " یک "}, trim=True)
        legacy = bt.ReplyChoiceMenu({"one": " یک "})
        self.assertEqual(legacy.parse(" یک ").value, "one")
        self.assertEqual(legacy.keyboard().to_dict(), {"keyboard": [[" یک "]]})

    def test_collision_detection_in_effective_locale_and_persian_labels(self):
        locale = bt.LocaleCatalog({
            "fa": {"help": "راهنما", "cancel": "لغو"},
            "en": {"help": "لغو"},  # The omitted cancel label falls back to the same text.
        }, default="fa")
        self.assertTrue(bt.ReplyChoiceMenu.from_catalog(locale, ["help", "cancel"], language_code="fa").parse("لغو").ok)
        with self.assertRaises(ValueError):
            bt.ReplyChoiceMenu.from_catalog(locale, ["help", "cancel"], language_code="en-US")
        with self.assertRaises(ValueError):
            bt.ReplyChoiceMenu({"one": "same", "two": "same"})
        with self.assertRaises(ValueError):
            bt.ReplyChoiceMenu({"one": "یک", "two": "يك"}, persian_letters=True)
        exact = bt.ReplyChoiceMenu({"one": "یک", "two": "يك"})
        self.assertEqual(exact.parse("يك").value, "two")
        with self.assertRaises(ValueError):
            bt.ReplyChoiceMenu.from_catalog(locale, ["help", "help"])
        with self.assertRaises(KeyError) as caught:
            bt.ReplyChoiceMenu.from_catalog(locale, [_MARKER])
        self.assertNotIn(_MARKER, str(caught.exception))

    def test_detached_label_snapshot_and_fresh_reply_rows(self):
        labels = {"help": "راهنما", "cancel": "لغو"}
        snapshot = bt.ReplyChoiceMenu(labels)
        before = snapshot.keyboard().to_dict()
        labels.clear()
        snapshot.labels.clear()
        snapshot.keyboard().row("extra")
        payload = snapshot.keyboard().to_dict()
        payload["keyboard"][0][0] = "changed"
        self.assertEqual(snapshot.keyboard().to_dict(), before)
        self.assertEqual(snapshot.parse("لغو").value, "cancel")
        locale = catalog()
        keys = ["help", "cancel"]
        rendered = bt.ReplyChoiceMenu.from_catalog(locale, keys, language_code="en")
        keys.clear()
        # A later caller catalog change cannot change the prior displayed snapshot.
        object.__setattr__(locale, "default", "fa-IR")
        self.assertEqual(rendered.parse("Help").value, "help")
        self.assertEqual(rendered.keyboard().to_dict(), {"keyboard": [["Help", "Cancel"]]})
        with self.assertRaises((FrozenInstanceError, AttributeError, TypeError)):
            rendered._columns = 1
        with self.assertRaises(TypeError):
            rendered.__init__({"new": "new"})
        with self.assertRaises(TypeError):
            rendered.__setstate__([])
        self.assertEqual(rendered.parse("Cancel").value, "cancel")

    def test_exact_types_and_bounded_config_neutral_errors(self):
        class CustomText(str):
            pass
        for options in ([], {1: "text"}, {"key": 1}, {"key": CustomText("text")}, {CustomText("key"): "value"}):
            with self.assertRaises(TypeError):
                bt.ReplyChoiceMenu(options)
        for options in ({}, {f"k{i}": str(i) for i in range(65)}, {" ": "text"}, {"k\n": "text"},
                        {"k" * 129: "text"}, {"😀" * 33: "text"}, {"key": ""}, {"key": " "},
                        {_MARKER + "\ud800": "text"}, {"key": _MARKER + "\ud800"}, {"key": "x" * 4097},
                        {f"k{i}": "😀" * 4095 + chr(65+i) for i in range(33)}):
            with self.assertRaises(ValueError) as caught:
                bt.ReplyChoiceMenu(options)
            self.assertNotIn(_MARKER, str(caught.exception))
            self.assertIsNone(caught.exception.__context__)
        for invalid in (True, 1.0, "2"):
            with self.assertRaises(TypeError):
                bt.ReplyChoiceMenu({"key": "text"}, columns=invalid)
        for invalid in (0, 65):
            with self.assertRaises(ValueError):
                bt.ReplyChoiceMenu({"key": "text"}, columns=invalid)
        with self.assertRaises(TypeError):
            bt.ReplyChoiceMenu({"key": "text"}, trim=1)
        with self.assertRaises(TypeError):
            bt.ReplyChoiceMenu.from_catalog(catalog(), "help")
        private = bt.ReplyChoiceMenu({_MARKER: _MARKER})
        self.assertNotIn(_MARKER, repr(private))
        self.assertNotIn(_MARKER, repr(private.parse(_MARKER)))


class ReplyChoiceMenuHandlerTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_handler_restores_displayed_labels_even_when_locale_changes(self):
        self.enterContext(block_external_network())
        def never_send(_):
            self.fail("Local reply-choice fixture must not send requests")
        http = httpx.AsyncClient(transport=httpx.MockTransport(never_send), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        app = bt.App(bt.Bot("SYNTHETIC_REPLY_MENU", http_client=http))
        shown = bt.ReplyChoiceMenu.from_catalog(catalog(), ["help", "cancel"], language_code="fa-IR")
        state = app.state_for_ids(-42, 7)
        await state.set("choose", data={"displayed_labels": shown.labels})
        outcomes = []

        @app.on_message(bt.filters.text)
        async def submit(message):
            if message.sender_id != 7 or message.chat_id != -42:
                return
            bound = app.state_for(message)
            record = await bound.get()
            if record is None or record.state != "choose":
                return
            labels = record.data.get("displayed_labels")
            if type(labels) is not dict:
                return
            # Restore the actual displayed labels, not the current language hint.
            restored = bt.ReplyChoiceMenu(labels)
            result = restored.parse(message.text)
            if not result.ok:
                outcomes.append(result.reason)
                return
            outcomes.append(await bound.transition("choose", "selected", data={"action": result.value}))

        async def dispatch(index, text, actor=7):
            await app.dispatch({"update_id": index, "message": {
                "message_id": index, "chat": {"id": -42}, "from": {"id": actor, "language_code": "en"}, "text": text,
            }})
        await dispatch(1, "پشتیبانی", actor=8)
        await dispatch(2, "Help")  # English hint changed, but that label was not shown.
        await dispatch(3, "پشتیبانی")
        await dispatch(4, "لغو")  # Already changed stage; no action from stale text.
        record = await state.get()
        self.assertEqual(record.state, "selected")
        self.assertEqual(record.data, {"action": "help"})
        self.assertEqual(outcomes, ["not_a_choice", True])
