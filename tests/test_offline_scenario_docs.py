"""Run the new exact public scenario guide without external network."""
from pathlib import Path
import re
import unittest
from contextlib import redirect_stdout
from io import StringIO
import asyncio

from guide_fixture import read_guide
from test_offline_network import block_external_network


class OfflineScenarioDocsTests(unittest.TestCase):
    def test_literal_guide_uses_real_app_and_synthetic_error_both_providers(self):
        path = Path(__file__).resolve().parents[1] / "docs" / "offline-scenario-preview.md"
        source, _, _ = re.findall(r"^```python\n(.*?)^```$", read_guide(path), re.M | re.S)
        scope = {"__name__": "offline_scenario_guide"}
        out = StringIO()
        with block_external_network(), redirect_stdout(out):
            exec(compile(source, str(path), "exec"), scope)
            asyncio.run(scope["main"]())
        self.assertEqual(out.getvalue().splitlines(), ["bale OK", "telegram OK"])

    def test_literal_network_error_example_keeps_partial_receipt(self):
        path = Path(__file__).resolve().parents[1] / "docs" / "offline-scenario-preview.md"
        _, source, _ = re.findall(r"^```python\n(.*?)^```$", read_guide(path), re.M | re.S)
        scope = {"__name__": "offline_network_error_guide"}
        out = StringIO()
        with block_external_network(), redirect_stdout(out):
            exec(compile(source, str(path), "exec"), scope)
            asyncio.run(scope["main"]())
        self.assertEqual(out.getvalue().splitlines(), [
            "bale one receipt, two attempts", "telegram one receipt, two attempts",
        ])

    def test_literal_retry_header_example_distinguishes_duplicate(self):
        path = Path(__file__).resolve().parents[1] / "docs" / "offline-scenario-preview.md"
        _, _, source = re.findall(r"^```python\n(.*?)^```$", read_guide(path), re.M | re.S)
        scope = {"__name__": "offline_retry_header_guide"}
        out = StringIO()
        with block_external_network(), redirect_stdout(out):
            exec(compile(source, str(path), "exec"), scope)
            asyncio.run(scope["main"]())
        self.assertEqual(out.getvalue().splitlines(), [
            "bale header diagnostics OK", "telegram header diagnostics OK",
        ])
