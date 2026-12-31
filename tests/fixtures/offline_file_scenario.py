"""Runnable synthetic example: download a selected attachment without a live bot."""
import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

import batoon as bt


async def main():
    for platform in ("bale", "telegram"):
        scenario = bt.OfflineBotScenario(platform=platform)
        scenario.expect("getFile", {"file_id": "demo-receipt"},
                        result={"file_path": "samples/رسید 1.txt"})
        scenario.expect_file_response("samples/رسید 1.txt", content=b"receipt demo")
        with TemporaryDirectory() as folder:
            target = Path(folder) / "receipt.txt"
            async with scenario.bot() as bot:
                saved = await bot.download_file("demo-receipt", target, max_size=100)
                assert saved == target and target.read_bytes() == b"receipt demo"
            assert scenario.matched_count == 2


if __name__ == "__main__":
    asyncio.run(main())
