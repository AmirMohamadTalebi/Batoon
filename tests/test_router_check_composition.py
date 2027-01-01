"""Local developer router composition preview using only synthetic registrations."""
from dataclasses import FrozenInstanceError
from itertools import combinations
import unittest

import batoon as bt
from test_offline_network import block_external_network


class RouterCompositionCheckTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(block_external_network())

    def test_multifile_practical_example(self):
        shop, support, admin = bt.Router(), bt.Router(), bt.Router()
        calls = []

        async def handler(message):
            calls.append("handler")

        def predicate(message):
            calls.append("predicate")
            return True

        shop.command("help", aliases="guide", description="Help")(handler)
        support.command("HELP", filter=bt.filters.MessageFilter(predicate))(handler)
        admin.command("guide")(handler)
        support.on_message(handler)
        admin.on_message(handler)
        sections = (shop, support, admin)
        before = tuple(r.describe_routes(include_callback_data=True) for r in sections)

        report = bt.Router.check_composition(*sections)
        self.assertEqual(report, (
            bt.RouterCompositionConflict(1, 2, bt.RouterIncludeConflict("command")),
            bt.RouterCompositionConflict(1, 3, bt.RouterIncludeConflict("command")),
            bt.RouterCompositionConflict(2, 3, bt.RouterIncludeConflict("on_message")),
        ))
        named = bt.Router.check_composition(*sections, include_command_names=True)
        self.assertEqual(tuple((i.left_section, i.right_section, i.conflict.command_names) for i in named),
                         ((1, 2, ("help",)), (1, 3, ("guide",)), (2, 3, None)))
        self.assertEqual(tuple(r.describe_routes(include_callback_data=True) for r in sections), before)
        self.assertEqual(calls, [])
        with self.assertRaises(FrozenInstanceError):
            report[0].left_section = 3
        with self.assertRaises(ValueError):
            bt.Router.compose(*sections)

    def test_all_lanes_nested_sources_and_identical_input(self):
        shared, left, right, extra = (bt.Router() for _ in range(4))

        async def handler(update, value=None):
            pass

        shared.command("shared")(handler)
        left.include_router(shared)
        right.include_router(shared)
        for router in (left, right):
            router.command("example", aliases="alias")(handler)
            router.callback("example-exact")(handler)
            router.callback("example-second")(handler)
            router.callback_group("example-group")(handler)
            router.on_pre_checkout_query(handler)
            router.on_message(handler)
            router.on_edited_message(handler)
            router.on_callback(handler)
            router.on_unknown_update(handler)
        sections = (left, extra, right, left)
        snapshots = tuple(r.describe_routes(include_callback_data=True) for r in sections)
        for include_names in (False, True):
            expected = tuple(
                bt.RouterCompositionConflict(i, j, conflict)
                for (i, a), (j, b) in combinations(enumerate(sections, 1), 2)
                for conflict in a.include_conflicts(b, include_command_names=include_names)
            )
            actual = bt.Router.check_composition(*sections, include_command_names=include_names)
            self.assertEqual(actual, expected)
            self.assertEqual([x.conflict.kind for x in actual if (x.left_section, x.right_section) == (1, 3)],
                             ["source", "command", "callback", "callback_group",
                              "on_pre_checkout_query", "on_message", "on_edited_message",
                              "on_callback", "on_unknown_update"])
            self.assertEqual([x.conflict.kind for x in actual if (x.left_section, x.right_section) == (1, 4)],
                             ["self"])
            for value in ("example-exact", "example-second", "example-group", "shared"):
                self.assertNotIn(value, repr(actual))
        self.assertEqual(tuple(r.describe_routes(include_callback_data=True) for r in sections), snapshots)

    def test_existing_nonconflicts_and_snapshot(self):
        exact, grouped, unrelated = (bt.Router() for _ in range(3))

        async def handler(update, value=None):
            pass

        exact.callback("item:7")(handler)
        grouped.callback_group("item")(handler)
        unrelated.command("different")(handler)
        before = bt.Router.check_composition(exact, grouped, unrelated)
        self.assertEqual(before, ())
        composed = bt.Router.compose(exact, grouped, unrelated)
        self.assertEqual(composed.route_summary().callback_keys, 1)
        self.assertEqual(composed.route_summary().callback_groups, 1)
        grouped.command("different")(handler)
        self.assertEqual(before, ())
        self.assertEqual(bt.Router.check_composition(exact, grouped, unrelated), (
            bt.RouterCompositionConflict(2, 3, bt.RouterIncludeConflict("command")),
        ))

    def test_input_bounds_and_pair_order(self):
        router = bt.Router()
        self.assertEqual(bt.Router.check_composition(), ())
        self.assertEqual(bt.Router.check_composition(router), ())
        same = (router,) * 32
        actual = bt.Router.check_composition(*same)
        self.assertEqual(len(actual), 496)
        self.assertEqual(tuple((i.left_section, i.right_section) for i in actual),
                         tuple(combinations(range(1, 33), 2)))
        self.assertTrue(all(i.conflict == bt.RouterIncludeConflict("self") for i in actual))
        with self.assertRaises(ValueError):
            bt.Router.check_composition(*((router,) * 33))
        with self.assertRaises(TypeError):
            bt.Router.check_composition(router, None)
        with self.assertRaises(TypeError):
            bt.Router.check_composition(router, include_command_names=1)


if __name__ == "__main__":
    unittest.main()
