"""Public routing parity across native immutable and subclass legacy filter lanes."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import unittest

import httpx
import batoon as bt


class LegacyLaneRouter(bt.Router):
    pass


class RouterFilterSnapshotTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        def forbidden(_request):
            self.fail("routing fixtures must not access the network")
        self.http = httpx.AsyncClient(transport=httpx.MockTransport(forbidden), trust_env=False)
        self.addAsyncCleanup(self.http.aclose)
        self.bot = bt.Bot("synthetic", http_client=self.http)

    def raw(self, text, *, edited=False, index=1):
        return {"update_id": index, "edited_message" if edited else "message": {
            "message_id": 7, "chat": {"id": 42, "type": "private"}, "text": text,
        }}

    def typed(self, text):
        return bt.Message.from_dict(self.bot, self.raw(text)["message"])

    def handler(self, outcomes, name):
        async def record(_):
            outcomes.append(name)
        return record

    async def test_native_first_late_miss_and_edited_count_parity(self):
        all_outcomes = []
        for cls in (bt.Router, LegacyLaneRouter):
            router, outcomes = cls(), []
            for n in range(180):
                router.on_message(bt.filters.text(f"route-{n}"))(self.handler(outcomes, f"m{n}"))
                router.on_edited_message(bt.filters.text(f"route-{n}"))(self.handler(outcomes, f"e{n}"))
            router.on_message(self.handler(outcomes, "fallback"))
            router.on_edited_message(self.handler(outcomes, "edited-fallback"))
            for edited in (False, True):
                for i, text in enumerate(("route-0", "route-179", "missing")):
                    route = router.message_route_for(self.typed(text), edited=edited)
                    self.assertEqual(route.filter_position, (1, 180, None)[i])
                    await router.dispatch(self.bot, self.raw(text, edited=edited, index=i+1))
            self.assertEqual(router.route_summary().message_filters, 180)
            self.assertEqual(router.route_summary().edited_message_filters, 180)
            all_outcomes.append(outcomes)
        self.assertEqual(all_outcomes, [
            ["m0", "m179", "fallback", "e0", "e179", "edited-fallback"],
            ["m0", "m179", "fallback", "e0", "e179", "edited-fallback"],
        ])

    async def test_predicate_registration_and_fallback_change_use_captured_snapshot(self):
        for cls in (bt.Router, LegacyLaneRouter):
            for edited in (False, True):
                router, outcomes = cls(), []
                register = router.on_edited_message if edited else router.on_message
                updated = False

                def reconfigure(_):
                    nonlocal updated
                    if not updated:
                        updated = True
                        register(bt.filters.text("target"))(self.handler(outcomes, "new-filter"))
                        register(self.handler(outcomes, "new-fallback"))
                    return False

                register(bt.filters.MessageFilter(reconfigure))(self.handler(outcomes, "never"))
                register(self.handler(outcomes, "old-fallback"))
                await router.dispatch(self.bot, self.raw("target", edited=edited))
                await router.dispatch(self.bot, self.raw("target", edited=edited, index=2))
                await router.dispatch(self.bot, self.raw("other", edited=edited, index=3))
                self.assertEqual(outcomes, ["old-fallback", "new-filter", "new-fallback"])

    async def test_command_predicate_registration_before_fallthrough_is_visible_same_event(self):
        for cls in (bt.Router, LegacyLaneRouter):
            router, outcomes = cls(), []
            added = False
            def command_guard(_):
                nonlocal added
                if not added:
                    added = True
                    router.on_message(bt.filters.text("/start"))(self.handler(outcomes, "added"))
                return False
            router.command("start", filter=bt.filters.MessageFilter(command_guard))(self.handler(outcomes, "never"))
            router.on_message(self.handler(outcomes, "fallback"))
            await router.dispatch(self.bot, self.raw("/start"))
            self.assertEqual(outcomes, ["added"])

    async def test_inclusion_copies_order_and_duplicates_without_mutating_previous_source(self):
        for source_cls in (bt.Router, LegacyLaneRouter):
            for target_cls in (bt.Router, LegacyLaneRouter):
                source, target, outcomes = source_cls(), target_cls(), []
                repeated = bt.filters.text("later")
                target.on_message(bt.filters.text("same"))(self.handler(outcomes, "target-first"))
                source.on_message(bt.filters.text("same"))(self.handler(outcomes, "source-second"))
                source.on_message(repeated)(self.handler(outcomes, "source-later-first"))
                source.on_message(repeated)(self.handler(outcomes, "source-later-second"))
                target.include_router(source)
                source.on_message(bt.filters.text("new"))(self.handler(outcomes, "source-new"))
                target.on_message(self.handler(outcomes, "target-fallback"))
                self.assertEqual(target.route_summary().message_filters, 4)
                self.assertEqual(source.route_summary().message_filters, 4)
                for i,text in enumerate(("same","later","new")):
                    await target.dispatch(self.bot, self.raw(text,index=i+1))
                self.assertEqual(outcomes, ["target-first", "source-later-first", "target-fallback"])

    async def test_subclass_private_list_and_explicit_replacement_remain_legacy(self):
        for router in (LegacyLaneRouter(), bt.Router()):
            outcomes = []
            if type(router) is bt.Router:
                # A native private lane is immutable by default, but an
                # explicitly supplied legacy list still follows old semantics.
                router._filtered_messages = []
            self.assertIsInstance(router._filtered_messages, list)
            private = router._filtered_messages
            private.append((bt.filters.text("a"), self.handler(outcomes,"direct")))
            router.on_message(bt.filters.text("b"))(self.handler(outcomes,"public"))
            self.assertIs(router._filtered_messages, private)
            await router.dispatch(self.bot,self.raw("a"))
            await router.dispatch(self.bot,self.raw("b",index=2))
            private[:] = [(bt.filters.text("a"), self.handler(outcomes,"replacement"))]
            await router.dispatch(self.bot,self.raw("a",index=3))
            self.assertEqual(outcomes, ["direct","public","replacement"])

    async def test_callback_priority_and_empty_key_unaffected(self):
        for cls in (bt.Router, LegacyLaneRouter):
            router, outcomes = cls(), []
            router.on_message(bt.filters.text("x"))(self.handler(outcomes,"message"))
            router.callback("grp:exact")(self.handler(outcomes,"exact"))
            router.callback("")(self.handler(outcomes,"empty"))
            @router.callback_group("grp")
            async def group(_callback, value):
                outcomes.append("group:"+value)
            router.on_callback(self.handler(outcomes,"fallback"))
            for i,data in enumerate(("grp:exact","grp:value","","other")):
                await router.dispatch(self.bot,{"update_id":i+1,"callback_query":{
                    "id":f"click-{i}", "data":data,
                }})
            self.assertEqual(outcomes, ["exact","group:value","empty","fallback"])

    def test_native_concurrent_route_registration_does_not_lose_lane_entries(self):
        router = bt.Router()
        async def h(_): pass
        def register(i):
            router.on_message(bt.filters.text(str(i)))(h)
        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(register,range(300)))
        self.assertEqual(router.route_summary().message_filters,300)
        snapshot = router._filtered_messages.snapshot()
        self.assertIsInstance(snapshot,tuple)
        self.assertEqual(len(snapshot),300)
        self.assertIs(snapshot,router._filtered_messages.snapshot())
        for i in range(300):
            self.assertIsNotNone(router.message_route_for(self.typed(str(i))))

    def test_adapter_append_extend_and_source_iteration_can_register_other_router(self):
        # Reproduces a legacy list adapter that waits for another thread to
        # register on a different native router. Holding a global lane lock
        # around user-controlled methods or iteration deadlocks that worker.
        other = bt.Router()
        async def handler(_): pass

        with ThreadPoolExecutor(max_workers=1) as pool:
            def register_other(value):
                other.on_message(bt.filters.text(value))(handler)

            class ReentrantList(list):
                def append(self, value):
                    pool.submit(register_other,"nested-append").result(timeout=2)
                    super().append(value)
                def extend(self, values):
                    pool.submit(register_other,"nested-extend").result(timeout=2)
                    super().extend(values)

            for target in (LegacyLaneRouter(), bt.Router()):
                legacy = ReentrantList()
                target._filtered_messages = legacy
                target.on_message(bt.filters.text("first"))(handler)
                source = bt.Router()
                source.on_message(bt.filters.text("second"))(handler)
                target.include_router(source)
                self.assertIs(target._filtered_messages,legacy)
                self.assertEqual(target.route_summary().message_filters,2)
                self.assertEqual(target.message_route_for(self.typed("first")).filter_position,1)
                self.assertEqual(target.message_route_for(self.typed("second")).filter_position,2)

            class ReentrantIterable(list):
                def __iter__(self):
                    pool.submit(register_other,"nested-iteration").result(timeout=2)
                    return super().__iter__()

            source = LegacyLaneRouter()
            source._filtered_messages = ReentrantIterable([(bt.filters.text("source"),handler)])
            destination = bt.Router()
            destination.include_router(source)
            self.assertEqual(destination.route_summary().message_filters,1)
            self.assertEqual(destination.message_route_for(self.typed("source")).filter_position,1)

        self.assertEqual(other.route_summary().message_filters,5)
        for value in ("nested-append","nested-extend","nested-iteration"):
            self.assertIsNotNone(other.message_route_for(self.typed(value)))

    def test_native_target_private_replacement_during_source_snapshot_is_not_lost(self):
        destination, source = bt.Router(), LegacyLaneRouter()
        async def handler(_): pass
        replacement = [(bt.filters.text("replacement"),handler)]
        class ReplacingIterable(list):
            def __iter__(self):
                destination._filtered_messages = replacement
                return super().__iter__()
        source._filtered_messages = ReplacingIterable([(bt.filters.text("included"),handler)])
        destination.include_router(source)
        self.assertIs(destination._filtered_messages,replacement)
        self.assertEqual(destination.route_summary().message_filters,2)
        self.assertEqual(destination.message_route_for(self.typed("replacement")).filter_position,1)
        self.assertEqual(destination.message_route_for(self.typed("included")).filter_position,2)


    def test_native_lazy_snapshot_rebuilt_once_and_private_append_cannot_bypass_cache(self):
        router = bt.Router()
        async def handler(_): pass
        lane = router._filtered_messages
        initial = lane.snapshot()
        self.assertEqual(initial,())
        for i in range(150):
            router.on_message(bt.filters.text(f"r{i}"))(handler)
        snapshot = lane.snapshot()
        self.assertEqual(len(snapshot),150)
        self.assertIs(snapshot,lane.snapshot())
        self.assertEqual(initial,())
        # Normal direct private append remains visible to the next dispatch.
        entry = (bt.filters.text("private"),handler)
        lane.append(entry)
        self.assertEqual(len(snapshot),150)
        self.assertEqual(len(lane.snapshot()),151)
        self.assertIsNot(snapshot,lane.snapshot())
        self.assertIs(lane.snapshot(),lane.snapshot())
        self.assertEqual(router.message_route_for(self.typed("private")).filter_position,151)
        # Composition, not list inheritance: an unbound list call cannot
        # silently modify the backing storage without snapshot invalidation.
        with self.assertRaises(TypeError):
            list.append(lane,entry)
        self.assertEqual(len(lane.snapshot()),151)

    def test_concurrent_cached_snapshot_is_stable_while_registering(self):
        router = bt.Router()
        async def handler(_): pass
        router.on_message(bt.filters.text("initial"))(handler)
        lane = router._filtered_messages
        captured = lane.snapshot()
        def register(i):
            router.on_message(bt.filters.text(f"r{i}"))(handler)
            current = lane.snapshot()
            self.assertGreaterEqual(len(current),2)
            self.assertEqual(current[0],captured[0])
            return current
        with ThreadPoolExecutor(max_workers=8) as pool:
            snapshots = list(pool.map(register,range(300)))
        self.assertEqual(len(captured),1)
        final = lane.snapshot()
        self.assertEqual(len(final),301)
        self.assertTrue(all(final[:len(s)] == s for s in snapshots))
        self.assertIs(final,lane.snapshot())


def _picklable_predicate(message):
    return message.text == "fixture"


async def _picklable_handler(_message):
    pass


class RouterFilterCopyTests(unittest.TestCase):
    def register(self, router):
        router.on_message(bt.filters.MessageFilter(_picklable_predicate))(_picklable_handler)
        router.on_edited_message(bt.filters.MessageFilter(_picklable_predicate))(_picklable_handler)

    def test_empty_and_registered_router_copy_pickle_parity(self):
        import copy
        import pickle
        for cls in (bt.Router, LegacyLaneRouter):
            for populated in (False, True):
                router = cls()
                if populated:
                    self.register(router)
                n = int(populated)
                for clone in (copy.deepcopy(router), pickle.loads(pickle.dumps(router))):
                    self.assertIsNot(clone, router)
                    self.assertEqual(clone.route_summary().message_filters, n)
                    self.assertEqual(clone.route_summary().edited_message_filters, n)
                    self.assertIsNot(clone._filtered_messages, router._filtered_messages)
                    self.assertIsNot(clone._filtered_edited_messages, router._filtered_edited_messages)
                    if populated:
                        self.assertIs(clone._filtered_messages[0][1], _picklable_handler)
                    self.register(clone)
                    self.assertEqual(clone.route_summary().message_filters, n + 1)
                    self.assertEqual(router.route_summary().message_filters, n)
                shallow = copy.copy(router)
                self.assertIs(shallow._filtered_messages, router._filtered_messages)
                self.register(shallow)
                self.assertEqual(router.route_summary().message_filters, n + 1)

    def test_private_lane_copy_independence_and_snapshot_stability(self):
        import copy
        import pickle
        router = bt.Router()
        self.register(router)
        lane = router._filtered_messages
        initial = lane.snapshot()
        for clone in (copy.copy(lane), copy.deepcopy(lane), pickle.loads(pickle.dumps(lane))):
            self.assertIsNot(clone, lane)
            self.assertEqual(len(clone.snapshot()), 1)
            clone.append(initial[0])
            self.assertEqual(len(clone.snapshot()), 2)
            self.assertIs(initial, lane.snapshot())
            self.assertEqual(len(initial), 1)

    def test_inherently_unpicklable_predicate_still_fails_for_same_reason(self):
        import pickle
        for cls in (bt.Router, LegacyLaneRouter):
            router = cls()
            router.on_message(bt.filters.MessageFilter(lambda _: True))(_picklable_handler)
            with self.assertRaises((AttributeError, pickle.PicklingError)) as error:
                pickle.dumps(router)
            self.assertNotIn("lock", str(error.exception).lower())

    def test_deepcopy_hook_can_register_same_router_without_lock(self):
        import copy
        router = bt.Router()
        with ThreadPoolExecutor(max_workers=1) as pool:
            class Predicate:
                def __call__(self, _): return True
                def __deepcopy__(self, memo):
                    pool.submit(self_register).result(timeout=2)
                    return self
            def self_register():
                router.on_message(bt.filters.MessageFilter(_picklable_predicate))(_picklable_handler)
            router.on_message(bt.filters.MessageFilter(Predicate()))(_picklable_handler)
            clone = copy.deepcopy(router)
            self.assertEqual(clone.route_summary().message_filters, 1)
            self.assertEqual(router.route_summary().message_filters, 2)

    def test_deepcopy_preserves_cycle_from_predicate_to_router(self):
        import copy
        router = bt.Router()
        class Predicate:
            def __init__(self, owner): self.owner = owner
            def __call__(self, _): return True
        router.on_message(bt.filters.MessageFilter(Predicate(router)))(_picklable_handler)
        clone = copy.deepcopy(router)
        self.assertIs(clone._filtered_messages[0][0]._predicate.owner, clone)
