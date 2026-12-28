"""Contradictory reported message content must not advance a plain-text prompt."""
import unittest
from dataclasses import replace
from unittest.mock import patch

import httpx
import batoon as bt

COMMON = ('caption', 'caption_entities', 'photo', 'animation', 'audio', 'document',
          'sticker', 'video', 'voice', 'rich_message', 'rich_texts', 'contact', 'location',
          'new_chat_members', 'left_chat_member', 'invoice', 'successful_payment',
          'web_app_data', 'forum_topic_created')
TELEGRAM = ('live_photo', 'paid_media', 'story', 'video_note', 'widget', 'checklist',
            'dice', 'game', 'poll', 'venue', 'chat_owner_left', 'chat_owner_changed',
            'new_chat_title', 'new_chat_photo', 'delete_chat_photo', 'group_chat_created',
            'supergroup_chat_created', 'channel_chat_created', 'message_auto_delete_timer_changed',
            'migrate_to_chat_id', 'migrate_from_chat_id', 'pinned_message', 'refunded_payment',
            'users_shared', 'chat_shared', 'gift', 'unique_gift', 'gift_upgrade_sent',
            'connected_website', 'write_access_allowed', 'passport_data',
            'proximity_alert_triggered', 'boost_added', 'chat_background_set',
            'checklist_tasks_done', 'checklist_tasks_added', 'community_chat_added',
            'community_chat_joined', 'community_chat_removed', 'direct_message_price_changed',
            'forum_topic_edited', 'forum_topic_closed', 'forum_topic_reopened',
            'general_forum_topic_hidden', 'general_forum_topic_unhidden', 'giveaway_created',
            'giveaway', 'giveaway_winners', 'giveaway_completed', 'managed_bot_created',
            'paid_message_price_changed', 'paid_messages_waived', 'poll_option_added',
            'poll_option_deleted', 'suggested_post_approved', 'suggested_post_approval_failed',
            'suggested_post_declined', 'suggested_post_paid', 'suggested_post_refunded',
            'ton_wallet_transfer', 'video_chat_scheduled', 'video_chat_started',
            'video_chat_ended', 'video_chat_participants_invited')


def raw(text='۲', **extras):
    return {'message_id': 10, 'date': 1, 'chat': {'id': 42, 'type': 'private'},
            'from': {'id': 7, 'first_name': 'Mock', 'is_bot': False}, 'text': text,
            'reply_to_message': {'message_id': 8, 'date': 1,
                                 'chat': {'id': 42, 'type': 'private'}, 'text': 'quantity?'},
            **extras}


class PromptBindingContentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def forbidden(_):
            self.fail('local matching must not send network requests')
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(forbidden), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bots = (bt.Bot('synthetic', http_client=self.http),
                     bt.Bot('1:synthetic', platform='telegram', http_client=self.http))
        self.field = bt.FormField.integer(minimum=1, maximum=10)

    def binding(self, bot):
        return bt.PromptBinding(bot, chat_id=42, prompt_id=8, user_id=7, field=self.field)

    def test_conflict_precedes_rule(self):
        for i, bot in enumerate(self.bots):
            binding = self.binding(bot)
            for key in COMMON + (TELEGRAM if i else ()):
                for value in (None, False, {}, 'synthetic'):
                    with self.subTest(platform=i, key=key, value=value):
                        msg = bt.Message.from_dict(bot, raw(**{key: value}))
                        with patch.object(bt.FormField, 'parse', side_effect=AssertionError('must not parse conflicting text')):
                            result = binding.decode(msg)
                        self.assertEqual((result.reason, result.field_reason, result.value),
                                         ('invalid_input', None, None))

    def test_valid_metadata_and_caption_only(self):
        for bot in self.bots:
            binding = self.binding(bot)
            for extras in ({'forward_from': {'id': 99}}, {'forward_origin': {'type': 'hidden_user', 'date': 1, 'sender_user_name': 'Mock'}},
                           {'entities': []}, {'reply_markup': {'inline_keyboard': []}},
                           {'future_metadata': True}):
                self.assertEqual(binding.decode(bt.Message.from_dict(bot, raw(**extras))).value, 2)
            result = binding.decode(bt.Message.from_dict(bot, raw(None, caption='۲', photo=[])))
            self.assertEqual((result.reason, result.field_reason), ('invalid_input', 'missing'))

    def test_absent_reported_text_cannot_be_invented_by_typed_value(self):
        for bot in self.bots:
            binding = self.binding(bot)
            source = raw()
            del source['text']
            message = bt.Message.from_dict(bot, source)
            missing = binding.decode(message)
            self.assertEqual((missing.reason, missing.field_reason, missing.value),
                             ('invalid_input', 'missing', None))
            invented = replace(message, text='۲')
            with patch.object(bt.FormField, 'parse', side_effect=AssertionError('must not parse invented text')):
                result = binding.decode(invented)
            self.assertEqual((result.reason, result.field_reason, result.value),
                             ('invalid_input', None, None))
            for changed, expected in ((raw(caption='۲', photo=[]), 'wrong_actor'),
                                      (raw(caption='۲', photo=[]), 'wrong_target')):
                if expected == 'wrong_actor':
                    changed['from']['id'] = 99
                else:
                    changed['reply_to_message']['message_id'] = 999
                del changed['text']
                target = replace(bt.Message.from_dict(bot, changed), text='۲')
                with patch.object(bt.FormField, 'parse', side_effect=AssertionError('must reject target/actor first')):
                    outcome = binding.decode(target)
                self.assertEqual((outcome.reason, outcome.field_reason, outcome.value),
                                 (expected, None, None))

    async def test_real_form_handler_no_advance(self):
        for bot in self.bots:
            app = bt.App(bot)
            state = app.state_for_ids(42, 7)
            await state.set('quantity')
            draft = bt.FormDraft(bt.FormSchema({'quantity': self.field}))
            rejected = []

            @app.on_message(bt.filters.text)
            async def submit(message):
                step = draft.submit_reply(message, bot=bot, chat_id=42, prompt_id=8, user_id=7)
                if step.ok:
                    self.assertIsNotNone(step.draft)
                    await app.state_for(message).transition('quantity', 'review', data=step.draft.values)
                else:
                    rejected.append(step.reason)
                    self.assertIsNone(step.draft)

            with patch.object(bt.FormField, 'parse', side_effect=AssertionError('must not parse conflicting text')):
                await app.dispatch({'update_id': 1, 'message': raw(caption='۲', photo=[])})
            self.assertEqual(rejected, ['invalid_input'])
            self.assertEqual(draft.values, {})
            self.assertEqual(await state.get(), bt.ConversationState('quantity', {}))
            await app.dispatch({'update_id': 2, 'message': raw()})
            self.assertEqual(await state.get(), bt.ConversationState('review', {'quantity': 2}))
