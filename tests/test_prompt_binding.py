import pickle
import unittest
from dataclasses import FrozenInstanceError, replace
import httpx
import batoon as bt


def raw(text='۲', *, mid=10, chat=-42, user=7, prompt=8, topic=3, prompt_topic=3):
    return {'message_id': mid, 'chat': {'id': chat}, 'from': {'id': user}, 'text': text,
            'message_thread_id': topic, 'reply_to_message': {'message_id': prompt,
                'chat': {'id': -42}, 'message_thread_id': prompt_topic, 'from': {'id': 7}}}


class PromptBindingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def deny(request):
            self.fail('unexpected network in local prompt binding')
        http = httpx.AsyncClient(transport=httpx.MockTransport(deny), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot('SYNTHETIC_PROMPT', http_client=http)
        self.other = bt.Bot('SYNTHETIC_OTHER', http_client=http)
        self.rule = bt.FormField.integer(minimum=0, maximum=3)
        self.binding = bt.PromptBinding(self.bot, chat_id=-42, prompt_id=8, user_id=7,
                                        field=self.rule, thread_id=3)

    def decode(self, value, *, bot=None):
        return self.binding.decode(bt.Message.from_dict(self.bot if bot is None else bot, value))

    async def test_reported_target_actor_and_canonical_input(self):
        result = self.decode(raw('۰'))
        self.assertTrue(result.ok)
        self.assertEqual(result.value, 0)
        self.assertIsNone(result.reason)
        self.assertIsNone(result.field_reason)
        for value, reason, field_reason in (
            (raw('۴'), 'invalid_input', 'out_of_range'), (raw('PRIVATE'), 'invalid_input', 'invalid_integer'),
            (raw(None), 'invalid_input', 'missing'), (raw(prompt=9), 'wrong_target', None),
            (raw(chat=-43), 'wrong_target', None), (raw(mid=True), 'wrong_target', None),
            (raw(topic=None), 'wrong_target', None), (raw(prompt_topic=None), 'wrong_target', None),
            (raw(topic=False), 'wrong_target', None), (raw(user=8), 'wrong_actor', None),
            (raw(user=True), 'wrong_actor', None),
        ):
            rejected = self.decode(value)
            self.assertEqual((rejected.reason, rejected.field_reason), (reason, field_reason))
            self.assertIsNone(rejected.value)
            self.assertNotIn('PRIVATE', repr(rejected))
        self.assertEqual(self.decode(raw(), bot=self.other).reason, 'wrong_target')
        wrong_actor = raw()
        del wrong_actor['from']
        wrong_actor['forward_from'] = {'id': 7}
        self.assertEqual(self.decode(wrong_actor).reason, 'wrong_actor')
        forwarded = raw('۲')
        forwarded['forward_from'] = {'id': 99}
        self.assertEqual(self.decode(forwarded).value, 2)
        wrong_actor = raw()
        wrong_actor['sender_chat'] = {'id': -42}
        self.assertEqual(self.decode(wrong_actor).reason, 'wrong_actor')
        target = raw('PRIVATE', user=8, prompt=9)
        self.assertEqual(self.decode(target).reason, 'wrong_target')
        self.assertEqual(self.decode(raw('PRIVATE', user=8)).reason, 'wrong_actor')

    async def test_raw_consistency_no_caption_and_wildcard_semantics(self):
        class CustomDict(dict):
            pass
        message = bt.Message.from_dict(self.bot, raw())
        result = self.binding.decode(replace(message, text='1'))
        self.assertEqual(result.reason, 'invalid_input')
        self.assertIsNone(result.field_reason)
        self.assertEqual(self.binding.decode(replace(message, message_id=11)).reason, 'wrong_target')
        self.assertEqual(self.binding.decode(replace(message, raw=CustomDict(message.raw))).reason, 'wrong_target')
        missing = raw(None)
        missing['caption'] = '2'
        self.assertEqual(self.decode(missing).field_reason, 'missing')
        wrong = raw()
        wrong['reply_to_message'] = CustomDict(wrong['reply_to_message'])
        self.assertEqual(self.decode(wrong).reason, 'wrong_target')
        wildcard = bt.PromptBinding(self.bot, chat_id=-42, prompt_id=8, user_id=7, field=self.rule)
        self.assertTrue(wildcard.decode(bt.Message.from_dict(self.bot, raw(topic=None, prompt_topic=99))).ok)
        self.assertEqual(wildcard.decode(bt.Message.from_dict(self.bot, raw(topic=None, prompt_topic=True))).reason,
                         'wrong_target')
        self.assertEqual(self.binding.decode(object.__new__(bt.Message)).reason, 'wrong_target')

    async def test_detached_rules_configuration_and_explicit_guarded_state_update(self):
        object.__setattr__(self.rule, '_minimum', 3)
        self.assertEqual(self.decode(raw('1')).value, 1)
        for key in ('chat_id', 'prompt_id', 'user_id', 'thread_id'):
            config = {'chat_id': -42, 'prompt_id': 8, 'user_id': 7, 'thread_id': 3,
                      'field': bt.FormField.text()}
            config[key] = True
            with self.assertRaises(TypeError):
                bt.PromptBinding(self.bot, **config)
        with self.assertRaises(ValueError):
            bt.PromptBinding(self.bot, chat_id=2**63, prompt_id=8, user_id=7, field=bt.FormField.text())
        with self.assertRaises(TypeError):
            self.binding.__init__(self.bot, chat_id=-42, prompt_id=8, user_id=7, field=self.rule)
        with self.assertRaises(TypeError):
            pickle.dumps(self.binding)
        result = self.decode(raw())
        with self.assertRaises(FrozenInstanceError):
            result.value = 9
        with self.assertRaises(TypeError):
            result.__init__()
        self.assertNotIn('SYNTHETIC_PROMPT', repr(self.binding))
        app = bt.App(self.bot)
        state = app.state_for_ids(-42, 7)
        await state.set('quantity')
        outcomes = []
        @app.on_message(bt.filters.text)
        async def handler(message):
            result = self.binding.decode(message)
            if result.ok:
                outcomes.append(await app.state_for(message).transition('quantity', 'review',
                                                                         data={'quantity': result.value}))
        await app.dispatch({'update_id': 1, 'message': raw('۲', mid=10)})
        await app.dispatch({'update_id': 2, 'message': raw('۳', mid=11)})
        self.assertEqual(outcomes, [True, False])
        self.assertEqual(await state.get(), bt.ConversationState('review', {'quantity': 2}))
