import unittest
from unittest.mock import AsyncMock, call
import batoon as bt

class GetIfStageTests(unittest.IsolatedAsyncioTestCase):
    async def test_one_read_exact_match_and_original_valid_receipt(self):
        store = AsyncMock(spec=bt.StateStore)
        state = bt.BoundState(store, (-42, 7))
        store.get.return_value = None
        self.assertIsNone(await state.get_if_stage('review'))
        receipt = bt.ConversationState('review ', {'priority': 0, 'note': None})
        store.get.return_value = receipt
        self.assertIsNone(await state.get_if_stage('review'))
        self.assertIsNone(await state.get_if_stage('Review '))
        self.assertIs(await state.get_if_stage('review '), receipt)
        self.assertEqual(store.mock_calls, [call.get(-42, 7)] * 4)

    async def test_invalid_name_before_read_and_bad_receipt_not_absence(self):
        store = AsyncMock(spec=bt.StateStore)
        state = bt.BoundState(store, (42, 7))
        class Name(str):
            pass
        for name, error in ((None, TypeError), (False, TypeError), (Name('review'), TypeError),
                            (' ', ValueError), ('PRIVATE\ud800', ValueError)):
            with self.assertRaises(error) as caught:
                await state.get_if_stage(name)
            self.assertNotIn('PRIVATE', str(caught.exception))
        self.assertEqual(store.mock_calls, [])
        for receipt, error in (([], TypeError), (bt.ConversationState('', {}), ValueError),
                               (bt.ConversationState('other', {'private': float('nan')}), ValueError)):
            store.get.return_value = receipt
            with self.assertRaises(error):
                await state.get_if_stage('review')
        marker = RuntimeError('synthetic store unavailable')
        store.get.side_effect = marker
        with self.assertRaises(RuntimeError) as caught:
            await state.get_if_stage('review')
        self.assertIs(caught.exception, marker)
        self.assertEqual(store.mock_calls, [call.get(42, 7)] * 4)

    async def test_memory_snapshot_not_reservation_for_later_transition(self):
        store = bt.MemoryStateStore()
        review = bt.BoundState(store, (-42, 7))
        other = bt.BoundState(store, (-42, 8))
        await review.set('review', data={'priority': 0, 'nested': {'approved': False}})
        await other.set('other', data={'priority': 9})
        self.assertIsNone(await other.get_if_stage('review'))
        receipt = await review.get_if_stage('review')
        self.assertIsNotNone(receipt)
        assert receipt is not None
        receipt.data['priority'] = 999
        self.assertEqual((await review.get_if_stage('review')).data['priority'], 0)
        await review.set('cancelled')
        self.assertFalse(await review.transition('review', 'done'))
        self.assertIsNone(await review.get_if_stage('review'))
        self.assertEqual(receipt.state, 'review')
