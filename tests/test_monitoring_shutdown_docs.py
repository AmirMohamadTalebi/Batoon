"""Deferred offline regression of the documentation's idle-poll shutdown example."""
from guide_fixture import read_guide

import asyncio
from pathlib import Path
import re
import unittest

from test_offline_network import block_external_network


class MonitoringShutdownDocsTest(unittest.TestCase):
    def test_idle_polling_stops_without_an_outbound_effect(self):
        path = Path(__file__).resolve().parents[1] / "docs" / "monitoring.md"
        source, = re.findall(
            r"^```python\n(.*?)^```$", read_guide(path), re.M | re.S,
        )
        scope = {"__name__": "monitoring_shutdown_docs"}
        with block_external_network():
            exec(compile(source, str(path), "exec"), scope)
            calls = asyncio.run(scope["run_demo"]())
        self.assertEqual(calls, ["getWebhookInfo", "getMe", "getUpdates"])
