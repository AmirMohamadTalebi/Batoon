"""Offline exact receipt-derived menu bindings without changing legacy wildcards."""
import json
import pickle
import unittest
from dataclasses import FrozenInstanceError, replace

import batoon as bt
import httpx
from test_offline_network import block_external_network


class InlineMenuReceiptTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())
        self.requests = []

        def respond(request):
            self.requests.append((request.url.path.rsplit('/', 1)[-1], json.loads(request.content)))
            params = self.requests[-1][1]
            result = self.message_raw(topic=params.get('message_thread_id'))
            result['text'] = params['text']
            return httpx.Response(200, json={'ok': True, 'result': result})

        self.http = httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bots = (
            bt.Bot('SYNTHETIC_BALE', http_client=self.http),
            bt.Bot('1:SYNTHETIC_TELEGRAM', platform='telegram', http_client=self.http),
        )
        self.codec = bt.CallbackRevision('catalog', revision=4, minimum=0, maximum=12)

    @staticmethod
    def message_raw(*, topic=None, kind='group'):
        raw = {'message_id': 8, 'chat': {'id': -42, 'type': kind}, 'date': 123,
               'from': {'id': 91, 'first_name': 'Bot', 'is_bot': True}}
        if topic is not None:
            raw['message_thread_id'] = topic
        return raw

    def callback(self, bot, *, target=None, actor=7, data='catalog:4:5', **fields):
        raw = {'id': 'synthetic', 'data': data,
               'message': self.message_raw() if target is None else target,
               'from': {'id': actor, 'first_name': 'Synthetic', 'is_bot': False}, **fields}
        return bt.CallbackQuery.from_dict(bot, raw)

    async def test_native_send_receipt_binds_exact_coordinates_without_more_requests(self):
        for bot in self.bots:
            for topic in (None, 3):
                keyboard = bt.InlineKeyboard().row(
                    bt.InlineButton.callback('First', self.codec.encode(5)),
                    bt.InlineButton.callback('Second', self.codec.encode(9)),
                )
                start = len(self.requests)
                sent = await bot.send_text(-42, 'Choose', reply_markup=keyboard, message_thread_id=topic)
                self.assertEqual(len(self.requests), start + 1)
                binding = bt.InlineMenuBinding.from_message(
                    sent, user_id=7, codec=self.codec, allowed_values=(5, 9),
                )
                valid = self.message_raw(topic=topic)
                self.assertEqual(binding.decode(self.callback(bot, target=valid)).value, 5)
                self.assertEqual(binding.decode(self.callback(bot, target=valid, data='catalog:4:9')).value, 9)
                for rejected, reason in (
                    (self.callback(bot, target=self.message_raw(topic=99)), 'wrong_target'),
                    (self.callback(bot, target={**valid, 'message_id': 99}), 'wrong_target'),
                    (self.callback(bot, target={**valid, 'chat': {'id': -43, 'type': 'group'}}), 'wrong_target'),
                    (self.callback(bot, target=valid, actor=91), 'wrong_actor'),
                    (self.callback(bot, target=valid, data='catalog:3:5'), 'stale'),
                    (self.callback(bot, target=valid, data='catalog:4:12'), 'unknown_item'),
                    (self.callback(bot, target=valid, data='catalog:4:99'), 'out_of_range'),
                    (self.callback(bot, target=valid, data='catalog:04:5'), 'malformed'),
                ):
                    result = binding.decode(rejected)
                    self.assertEqual(result.reason, reason)
                    self.assertIsNone(result.value)
                sent.raw['message_thread_id'] = 99
                sent.raw['message_id'] = 99
                sent.raw['chat']['id'] = -99
                self.assertEqual(binding.decode(self.callback(bot, target=valid)).value, 5)
                other = self.bots[1] if bot is self.bots[0] else self.bots[0]
                self.assertEqual(binding.decode(self.callback(other, target=valid)).reason, 'wrong_target')
                self.assertEqual(len(self.requests), start + 1)

    def test_exact_no_topic_vs_legacy_wildcard_and_type_metadata(self):
        for bot in self.bots:
            receipt = bt.Message.from_dict(bot, self.message_raw())
            factory = bt.InlineMenuBinding.from_message(receipt, user_id=7, codec=self.codec)
            legacy = bt.InlineMenuBinding(bot, chat_id=-42, message_id=8, user_id=7, codec=self.codec)
            for reported in (self.message_raw(), {**self.message_raw(), 'message_thread_id': None}):
                callback = self.callback(bot, target=reported)
                self.assertTrue(factory.decode(callback).ok)
                self.assertTrue(legacy.decode(callback).ok)
            callback = self.callback(bot, target=self.message_raw(topic=3))
            self.assertEqual(factory.decode(callback).reason, 'wrong_target')
            self.assertTrue(legacy.decode(callback).ok)
            callback = self.callback(bot, target=self.message_raw(kind='channel'))
            self.assertEqual(factory.decode(callback).reason, 'wrong_target')
            self.assertTrue(legacy.decode(callback).ok)
        bale = self.bots[0]
        missing = self.message_raw()
        del missing['chat']['type']
        known = bt.InlineMenuBinding.from_message(
            bt.Message.from_dict(bale, self.message_raw()), user_id=7, codec=self.codec)
        unknown = bt.InlineMenuBinding.from_message(
            bt.Message.from_dict(bale, missing), user_id=7, codec=self.codec)
        self.assertTrue(known.decode(self.callback(bale, target=missing)).ok)
        self.assertTrue(unknown.decode(self.callback(bale, target=self.message_raw(kind='channel'))).ok)
        for kind in (None, True, 'supergroup', 'unknown', ''):
            self.assertEqual(unknown.decode(self.callback(bale, target=self.message_raw(kind=kind))).reason,
                             'wrong_target')
        self.assertEqual(self.requests, [])

    def test_reject_malformed_receipts_native_context_and_inconsistent_ids(self):
        class Text(str):
            pass

        class Mapping(dict):
            pass

        class UnsafeChat:
            @property
            def id(self):
                raise AssertionError('must not inspect a nonnative chat')

        for bot in self.bots:
            message = bt.Message.from_dict(bot, self.message_raw())
            receipts = [
                replace(message, message_id=9), replace(message, chat=bt.Chat(-43, 'group')),
                replace(message, chat=bt.Chat(-42, 'channel')), replace(message, chat=UnsafeChat()),
                replace(message, chat=object.__new__(bt.Chat)), object.__new__(bt.Message),
                replace(message, raw={}), replace(message, raw=Mapping(message.raw)),
                replace(message, raw={**message.raw, 'chat': Mapping(message.raw['chat'])}),
                replace(message, raw={**message.raw, 'message_id': True}),
                replace(message, raw={**message.raw, 'chat': {'id': True, 'type': 'group'}}),
                replace(message, raw={**message.raw, 'message_thread_id': True}),
                replace(message, raw={**message.raw, 'message_thread_id': 2**63}),
                replace(message, raw={**message.raw, Text('extra'): None}),
            ]
            for kind in (None, False, Text('group'), 'unknown'):
                receipts.append(replace(message, raw={**message.raw, 'chat': {'id': -42, 'type': kind}}))
            for broken in receipts:
                with self.assertRaises((TypeError, ValueError)):
                    bt.InlineMenuBinding.from_message(broken, user_id=7, codec=self.codec)
        tg = self.bots[1]
        source = self.message_raw()
        for changes in ({'date': 0}, {'date': None}, {'date': True}, {'date': 2**63},
                        {'business_connection_id': 'special'}, {'guest_query_id': None},
                        {'direct_messages_topic': {}}, {'ephemeral_message_id': 8},
                        {'is_topic_message': True}, {'is_topic_message': False},
                        {'message_thread_id': -1}, {'chat': {'id': -42}}):
            msg = bt.Message.from_dict(tg, {**source, **changes})
            with self.assertRaises((TypeError, ValueError)):
                bt.InlineMenuBinding.from_message(msg, user_id=7, codec=self.codec)
        no_date = self.message_raw()
        del no_date['date']
        with self.assertRaises(ValueError):
            bt.InlineMenuBinding.from_message(bt.Message.from_dict(tg, no_date), user_id=7, codec=self.codec)
        with self.assertRaises(TypeError):
            bt.InlineMenuBinding.from_message(None, user_id=7, codec=self.codec)
        self.assertEqual(self.requests, [])

    def test_factory_validates_explicit_inputs_detaches_codec_and_remains_nonserializable(self):
        receipt = bt.Message.from_dict(self.bots[0], self.message_raw())
        for kwargs in (
            {'user_id': True}, {'user_id': 2**63},
            {'allowed_values': []}, {'allowed_values': ()}, {'allowed_values': (5, 5)},
            {'allowed_values': (True,)}, {'allowed_values': (99,)}, {'codec': None},
            {'codec': object.__new__(bt.CallbackRevision)},
        ):
            with self.assertRaises((TypeError, ValueError)):
                bt.InlineMenuBinding.from_message(receipt, **{'user_id': 7, 'codec': self.codec, **kwargs})
        binding = bt.InlineMenuBinding.from_message(receipt, user_id=7, codec=self.codec)
        object.__setattr__(self.codec, 'revision', 99)
        self.assertEqual(binding.decode(self.callback(self.bots[0])).value, 5)
        with self.assertRaises(FrozenInstanceError):
            binding._thread = 3
        with self.assertRaises(TypeError):
            pickle.dumps(binding)
        self.assertEqual(repr(binding), 'InlineMenuBinding()')
        self.assertEqual(self.requests, [])

    def test_factory_rejects_bad_target_and_actor_before_codec(self):
        class Text(str):
            pass

        for bot in self.bots:
            binding = bt.InlineMenuBinding.from_message(
                bt.Message.from_dict(bot, self.message_raw()), user_id=7, codec=self.codec)
            for target in (
                self.message_raw(topic=True), self.message_raw(topic=2**63),
                self.message_raw(kind=None), {**self.message_raw(), Text('extra'): 1},
                {**self.message_raw(), 'chat': {'id': -42, Text('type'): 'group'}},
            ):
                self.assertEqual(binding.decode(self.callback(bot, target=target, actor=9,
                                                               data='catalog:3:5')).reason, 'wrong_target')
            bad_actor = self.callback(bot, data='catalog:3:5', **{'from': {'id': 7, Text('extra'): 1}})
            self.assertEqual(binding.decode(bad_actor).reason, 'wrong_actor')
        self.assertEqual(self.requests, [])

    def test_legacy_subclass_keeps_old_layout_dynamic_access_and_equality(self):
        trace = []

        class LegacyBinding(bt.InlineMenuBinding):
            # These names were never part of the legacy class. An unrelated
            # subclass may already define descriptors for its own purposes.
            @property
            def _chat_type(self):
                raise AssertionError('must not inspect new receipt metadata')

            @property
            def _receipt_bound(self):
                raise AssertionError('must not inspect new receipt metadata')

            def __getattribute__(self, name):
                if name in ('_receipt_bound', '_chat_type'):
                    raise AssertionError('must not use new dynamic lookup')
                trace.append(name)
                return super().__getattribute__(name)

        from dataclasses import fields
        self.assertEqual(tuple(f.name for f in fields(bt.InlineMenuBinding)),
                         ('_bot', '_chat', '_message', '_user', '_thread', '_codec', '_allowed'))
        for bot in self.bots:
            args = dict(chat_id=-42, message_id=8, user_id=7, codec=self.codec)
            a = LegacyBinding(bot, **args)
            b = LegacyBinding(bot, **args)
            self.assertEqual(a, b)
            expected_hash = hash((bot, -42, 8, 7, None, self.codec, None))
            self.assertEqual(hash(a), expected_hash)
            trace.clear()
            self.assertEqual(a.decode(self.callback(bot, target=self.message_raw(topic=3))).value, 5)
            expected = ['decode', '_bot', '_chat', '_message']
            if bot is self.bots[0]:
                expected.append('_bot')
            expected.extend(('_message', '_chat', '_thread', '_user', '_codec', '_allowed'))
            self.assertEqual(trace, expected)
            trace.clear()
            self.assertEqual(a.decode(self.callback(bot, data='invalid')).reason, 'malformed')
            self.assertEqual(trace, ['decode', '_bot', '_chat', '_message'] +
                             (['_bot'] if bot is self.bots[0] else []) +
                             ['_message', '_chat', '_thread', '_user', '_codec'])
        self.assertEqual(self.requests, [])

    def test_receipt_factory_has_distinct_value_type_and_frozen_scope(self):
        for bot in self.bots:
            args = dict(user_id=7, codec=self.codec)
            receipt = bt.Message.from_dict(bot, self.message_raw())
            legacy = bt.InlineMenuBinding(bot, chat_id=-42, message_id=8, **args)
            bound = bt.InlineMenuBinding.from_message(receipt, **args)
            same = bt.InlineMenuBinding.from_message(receipt, **args)
            different = bt.InlineMenuBinding.from_message(
                bt.Message.from_dict(bot, self.message_raw(kind='channel')), **args)
            self.assertIsInstance(bound, bt.InlineMenuBinding)
            self.assertEqual(bound, same)
            self.assertEqual(hash(bound), hash(same))
            self.assertNotEqual(bound, legacy)
            self.assertNotEqual(legacy, bound)
            self.assertNotEqual(bound, different)
            self.assertTrue(bound.decode(self.callback(bot)).ok)
            self.assertEqual(bound.decode(self.callback(bot, target=self.message_raw(topic=3))).reason,
                             'wrong_target')
            with self.assertRaises(FrozenInstanceError):
                bound._chat_type = 'channel'
        self.assertEqual(self.requests, [])

    def test_public_decode_descriptor_preserves_factory_scope_in_generic_dispatch(self):
        for bot in self.bots:
            receipt = bt.Message.from_dict(bot, self.message_raw())
            args = dict(user_id=7, codec=self.codec)
            exact = bt.InlineMenuBinding.from_message(receipt, **args)
            wildcard = bt.InlineMenuBinding(bot, chat_id=-42, message_id=8, **args)
            callbacks = (
                self.callback(bot), self.callback(bot, target=self.message_raw(topic=3)),
                self.callback(bot, target=self.message_raw(kind='channel')),
                self.callback(bot, actor=9), self.callback(bot, data='catalog:3:5'),
            )
            for binding in (exact, wildcard):
                results = tuple(map(bt.InlineMenuBinding.decode, (binding,) * len(callbacks), callbacks))
                self.assertEqual(results, tuple(binding.decode(c) for c in callbacks))
            self.assertTrue(bt.InlineMenuBinding.decode(exact, callbacks[0]).ok)
            for callback in callbacks[1:3]:
                self.assertEqual(bt.InlineMenuBinding.decode(exact, callback).reason, 'wrong_target')
                self.assertTrue(bt.InlineMenuBinding.decode(wildcard, callback).ok)
        self.assertEqual(self.requests, [])
