"""Caller-controlled quiet interval previews; no album completion inference."""
import unittest

import batoon as bt
from test_offline_network import block_external_network


def body(mid, *, chat_id=42, group="album", kind="photo"):
    media={"file_id":f"SYNTHETIC_{mid}_{kind}","file_unique_id":"synthetic","width":10,"height":20}
    return {"message_id":mid,"date":123,"chat":{"id":chat_id,"type":"private"},
            "from":{"id":7,"is_bot":False,"first_name":"Synthetic"},"media_group_id":group,
            **({"photo":[media]} if kind=="photo" else {"video":{**media,"duration":1}})}


def collect(buffer, bot, mid, *, at=None, **kwargs):
    message=bt.Message.from_dict(bot,body(mid,**kwargs))
    attachment=message.best_photo if message.best_photo is not None else message.video
    return buffer.collect(message,attachment=attachment,received_at_ms=at)


def describe(groups):
    return [(g.chat_id,g.media_group_id,g.item_count,g.photo_count,g.video_count) for g in groups]


class MediaGroupQuietTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(block_external_network())

    async def test_interleaved_groups_and_inclusive_quiet_interval(self):
        for provider in ("bale","telegram"):
            scenario=bt.OfflineBotScenario(platform=provider)
            async with scenario.bot() as bot:
                buffer=bt.MediaGroupBuffer()
                collect(buffer,bot,9,at=0)
                collect(buffer,bot,7,chat_id=43,at=100,kind="video")
                collect(buffer,bot,1,at=200,kind="video")
                collect(buffer,bot,2,chat_id=43,at=400)
                collect(buffer,bot,3,group="untimed")
                collect(buffer,bot,4,group="untimed")
                prior=buffer.pending_groups()
                self.assertEqual(buffer.quiet_groups(now_ms=949,quiet_ms=750),())
                first=buffer.quiet_groups(now_ms=950,quiet_ms=750)
                self.assertEqual(describe(first),[(42,"album",2,1,1)])
                self.assertEqual(describe(buffer.quiet_groups(now_ms=1150,quiet_ms=750)),
                                 [(42,"album",2,1,1),(43,"album",2,1,1)])
                # No timestamps are derived from message.date or from queries.
                self.assertEqual(buffer.pending_groups(),prior)
                self.assertEqual(buffer.quiet_groups(now_ms=950,quiet_ms=750),first)
                self.assertEqual(buffer.quiet_groups(now_ms=2000,quiet_ms=750,minimum_items=3),())
                self.assertEqual(describe(buffer.quiet_groups(now_ms=400,quiet_ms=0,minimum_items=1)),
                                 [(42,"album",2,1,1),(43,"album",2,1,1)])
            self.assertEqual(scenario.matched_count,0)

    async def test_duplicates_and_rejected_additions_do_not_reset_time(self):
        scenario=bt.OfflineBotScenario()
        async with scenario.bot() as bot:
            buffer=bt.MediaGroupBuffer(max_groups=2,max_items_per_group=2)
            collect(buffer,bot,1,at=10)
            collect(buffer,bot,2,at=20)
            self.assertEqual(collect(buffer,bot,1,at=500),"duplicate")
            with self.assertRaises(BufferError):
                collect(buffer,bot,3,at=900)
            with self.assertRaises(ValueError):
                collect(buffer,bot,4,group="",at=1000)
            self.assertEqual(describe(buffer.quiet_groups(now_ms=30,quiet_ms=10)),
                             [(42,"album",2,2,0)])
            # Rejected/duplicate timestamps did not advance the accepted clock floor.
            self.assertEqual(collect(buffer,bot,5,chat_id=43,at=30),"added")
            self.assertEqual(describe(buffer.quiet_groups(now_ms=30,quiet_ms=0,minimum_items=1)),
                             [(42,"album",2,2,0),(43,"album",1,1,0)])
            with self.assertRaises(ValueError):
                collect(buffer,bot,6,chat_id=43,at=29)
            with self.assertRaises(ValueError):
                buffer.quiet_groups(now_ms=29,quiet_ms=0)
            self.assertEqual(len(buffer.peek(chat_id=42,media_group_id="album")),2)

    async def test_untimed_partial_take_clear_and_reopen(self):
        scenario=bt.OfflineBotScenario()
        async with scenario.bot() as bot:
            buffer=bt.MediaGroupBuffer(max_groups=1,max_items_per_group=3)
            collect(buffer,bot,1,at=100)
            collect(buffer,bot,2)
            self.assertEqual(buffer.quiet_groups(now_ms=500,quiet_ms=0,minimum_items=1),())
            collect(buffer,bot,3,at=200)
            previous=buffer.quiet_groups(now_ms=300,quiet_ms=100,minimum_items=1)
            self.assertEqual(describe(previous),[(42,"album",3,3,0)])
            buffer.take_items(3,chat_id=42,media_group_id="album")
            # Removing the most recent item does not move arrival time backwards.
            self.assertEqual(buffer.quiet_groups(now_ms=299,quiet_ms=100,minimum_items=1),())
            self.assertEqual(describe(buffer.quiet_groups(now_ms=300,quiet_ms=100)),
                             [(42,"album",2,2,0)])
            buffer.take_items(1,2,chat_id=42,media_group_id="album")
            self.assertEqual(buffer.quiet_groups(now_ms=500,quiet_ms=0,minimum_items=1),())
            collect(buffer,bot,4)
            self.assertEqual(buffer.quiet_groups(now_ms=500,quiet_ms=0,minimum_items=1),())
            collect(buffer,bot,5,at=300)
            self.assertEqual(buffer.clear(chat_id=42,media_group_id="album"),2)
            collect(buffer,bot,6,group="fresh",at=400)
            self.assertEqual(describe(buffer.quiet_groups(now_ms=400,quiet_ms=0,minimum_items=1)),
                             [(42,"fresh",1,1,0)])
            self.assertEqual(describe(previous),[(42,"album",3,3,0)])
            buffer.take(chat_id=42,media_group_id="fresh")
            collect(buffer,bot,7,group="fresh")
            self.assertEqual(buffer.quiet_groups(now_ms=1000,quiet_ms=0,minimum_items=1),())

    async def test_exact_timing_types_and_boundaries(self):
        scenario=bt.OfflineBotScenario()
        async with scenario.bot() as bot:
            buffer=bt.MediaGroupBuffer()
            for value,error in ((True,TypeError),(1.0,TypeError),("1",TypeError),
                                (-1,ValueError),(2**63,ValueError)):
                with self.assertRaises(error):
                    collect(buffer,bot,1,at=value)
            self.assertEqual(buffer.pending_groups(),())
            for field,value,error in (
                ("now_ms",True,TypeError),("quiet_ms",1.5,TypeError),
                ("now_ms",-1,ValueError),("quiet_ms",2**63,ValueError),
                ("minimum_items",True,TypeError),("minimum_items",0,ValueError),
                ("minimum_items",129,ValueError),
            ):
                with self.assertRaises(error):
                    buffer.quiet_groups(**({"now_ms":0,"quiet_ms":0}|{field:value}))
            collect(buffer,bot,1,at=2**63-1)
            self.assertEqual(describe(buffer.quiet_groups(now_ms=2**63-1,quiet_ms=0,minimum_items=1)),
                             [(42,"album",1,1,0)])
            with self.assertRaises(ValueError):
                buffer.quiet_groups(now_ms=2**63-2,quiet_ms=0,minimum_items=1)

    async def test_actual_synthetic_native_dispatch_batches_caller_time(self):
        for provider in ("bale","telegram"):
            scenario=bt.OfflineBotScenario(platform=provider)
            async with scenario.bot() as bot:
                app=bt.App(bot)
                buffer=bt.MediaGroupBuffer()
                times={1:0,2:100,3:200,4:300}
                @app.on_message()
                async def intake(message):
                    selected=message.best_photo if message.best_photo is not None else message.video
                    if selected is not None:
                        buffer.collect(message,attachment=selected,received_at_ms=times[message.message_id])
                for i,group,kind in ((1,"one","photo"),(2,"two","video"),
                                     (3,"one","video"),(4,"two","photo")):
                    await app.dispatch({"update_id":i,"message":body(i,group=group,kind=kind)})
                self.assertEqual(describe(buffer.quiet_groups(now_ms=700,quiet_ms=500)),
                                 [(42,"one",2,1,1)])
                self.assertEqual(describe(buffer.quiet_groups(now_ms=800,quiet_ms=500)),
                                 [(42,"one",2,1,1),(42,"two",2,1,1)])
            self.assertEqual(scenario.matched_count,0)
