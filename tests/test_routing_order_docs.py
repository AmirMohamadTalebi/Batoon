"""Run the exact offline routing tutorial and check its priority and chat scope."""
from guide_fixture import read_guide

import asyncio
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import re
import unittest
from unittest.mock import patch

from test_offline_network import block_external_network


class RoutingOrderDocumentationTests(unittest.TestCase):
    def test_exact_tutorial_uses_command_then_first_matching_filter_then_fallback(self):
        guide = Path(__file__).resolve().parents[1] / "docs" / "routing.md"
        section = read_guide(guide).split('<a id="routing-order-demo"></a>', 1)[1]
        source, expected = [match[2] for match in re.finditer(
            r"^```(python|text)[ \t]*\n(.*?)^```[ \t]*$", section, re.M | re.S,
        )][:2]
        namespace = {"__name__": "routing_order_example"}
        output = io.StringIO()
        with patch.dict(os.environ, {}, clear=True), block_external_network(), redirect_stdout(output):
            exec(compile(source, str(guide), "exec"), namespace)
            sent = asyncio.run(namespace["demo"]())

        self.assertEqual(output.getvalue(), expected)
        self.assertEqual([reply["reply_to_message_id"] for reply in sent], list(range(1, 7)))
        self.assertEqual([reply["chat_id"] for reply in sent], [42, -42, 42, 42, -42, -42])
