import pickle
import unittest
from dataclasses import FrozenInstanceError, replace
import httpx
import batoon as bt


def raw(data='catalog:2:1', *, chat=-42, mid=8, user=7, topic=3):
    return {'id': 'click', 'data': data, 'from': {'id': user}, 'message': {
        'message_id': mid, 'chat': {'id': chat}, 'message_thread_id': topic,
        'from': {'id': 7},
    }}


class InlineMenuBindingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def deny(request):
            self.fail('unexpected network in local menu matching')
        http = httpx.AsyncClient(transport=httpx.MockTransport(deny), trust_env=False)
        self.addAsyncCleanup(http.aclose)
        self.bot = bt.Bot('SYNTHETIC_BINDING', http_client=http)
        self.other = bt.Bot('SYNTHETIC_OTHER', http_client=http)
        self.codec = bt.CallbackRevision('catalog', revision=2, minimum=0, maximum=3)
        self.binding = bt.InlineMenuBinding(self.bot, chat_id=-42, message_id=8, user_id=7,
                                            codec=self.codec, thread_id=3)

    def decode(self, value, *, bot=None):
        return self.binding.decode(bt.CallbackQuery.from_dict(self.bot if bot is None else bot, value))

    async def test_reported_target_and_actor_then_revision(self):
        result = self.decode(raw('catalog:2:0'))
        self.assertTrue(result.ok)
        self.assertIsNone(result.reason)
        self.assertEqual(result.value, 0)
        for value, reason in ((raw('catalog:1:99'), 'stale'), (raw('catalog:2:9'), 'out_of_range'),
                              (raw('catalog:02:1'), 'malformed'), (raw('catalog:2:۱'), 'malformed'),
                              (raw(chat=-43), 'wrong_target'), (raw(mid=True), 'wrong_target'),
                              (raw(topic=None), 'wrong_target'), (raw(topic=False), 'wrong_target'),
                              (raw(user=8), 'wrong_actor'), (raw(user=True), 'wrong_actor')):
            rejected = self.decode(value)
            self.assertEqual(rejected.reason, reason)
            self.assertIsNone(rejected.value)
        self.assertEqual(self.decode(raw(), bot=self.other).reason, 'wrong_target')
        wrong_actor = raw()
        del wrong_actor['from']
        self.assertEqual(self.decode(wrong_actor).reason, 'wrong_actor')
        wrong_actor = raw()
        wrong_actor['sender_chat'] = {'id': -42}
        self.assertEqual(self.decode(wrong_actor).reason, 'wrong_actor')
        self.assertEqual(self.decode(raw('catalog:1:1', chat=-43, user=8)).reason, 'wrong_target')
        self.assertEqual(self.decode(raw('catalog:1:1', user=8)).reason, 'wrong_actor')

    async def test_plain_metadata_and_typed_raw_contradictions(self):
        class CustomDict(dict):
            pass
        for value in (None, '', 'PRIVATE\ud800', 'x' * 65, True):
            result = self.decode(raw(value))
            self.assertEqual(result.reason, 'malformed')
            self.assertNotIn('PRIVATE', repr(result))
        valid = bt.CallbackQuery.from_dict(self.bot, raw())
        self.assertEqual(self.binding.decode(replace(valid, data='catalog:2:2')).reason, 'malformed')
        self.assertEqual(self.binding.decode(replace(valid, id='other')).reason, 'malformed')
        self.assertEqual(self.binding.decode(replace(valid, raw=CustomDict(valid.raw))).reason, 'malformed')
        malformed = raw()
        malformed['message'] = CustomDict(malformed['message'])
        self.assertEqual(self.decode(malformed).reason, 'wrong_target')
        malformed = raw()
        malformed['message']['chat'] = CustomDict(malformed['message']['chat'])
        self.assertEqual(self.decode(malformed).reason, 'wrong_target')
        missing = raw()
        del missing['id'], missing['data']
        self.assertTrue(self.binding.decode(bt.CallbackQuery('click', 'catalog:2:1', missing, self.bot)).ok)
        self.assertEqual(self.binding.decode(object.__new__(bt.CallbackQuery)).reason, 'malformed')
        self.assertEqual(self.binding.decode(None).reason, 'malformed')

    async def test_detached_config_wildcard_topic_lifecycle_and_neutral_repr(self):
        wildcard = bt.InlineMenuBinding(self.bot, chat_id=-42, message_id=8, user_id=7, codec=self.codec)
        self.assertTrue(wildcard.decode(bt.CallbackQuery.from_dict(self.bot, raw(topic=None))).ok)
        self.assertTrue(wildcard.decode(bt.CallbackQuery.from_dict(self.bot, raw(topic=99))).ok)
        self.assertEqual(wildcard.decode(bt.CallbackQuery.from_dict(self.bot, raw(topic=True))).reason, 'wrong_target')
        object.__setattr__(self.codec, 'revision', 3)
        self.assertTrue(self.decode(raw()).ok)
        for field in ('chat_id', 'message_id', 'user_id', 'thread_id'):
            args = {'chat_id': -42, 'message_id': 8, 'user_id': 7, 'thread_id': 3, 'codec': self.codec}
            args[field] = True
            with self.assertRaises(TypeError):
                bt.InlineMenuBinding(self.bot, **args)
        with self.assertRaises(ValueError):
            bt.InlineMenuBinding(self.bot, chat_id=2**63, message_id=8, user_id=7, codec=self.codec)
        with self.assertRaises(ValueError):
            bt.InlineMenuBinding(self.bot, chat_id=-42, message_id=8, user_id=7,
                                 codec=object.__new__(bt.CallbackRevision))
        with self.assertRaises(TypeError):
            self.binding.__init__(self.bot, chat_id=-42, message_id=8, user_id=7, codec=self.codec)
        with self.assertRaises(TypeError):
            pickle.dumps(self.binding)
        result = self.decode(raw())
        with self.assertRaises(FrozenInstanceError):
            result.value = 2
        with self.assertRaises(TypeError):
            result.__init__()
        self.assertNotIn('catalog', repr(self.binding))
        self.assertNotIn('SYNTHETIC_BINDING', repr(self.binding))
