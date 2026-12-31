"""Actual generated starter tests use the public scenario and detect bad handlers."""
import contextlib
from io import StringIO
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest
from unittest.mock import patch

import batoon as bt
from batoon import __main__ as cli
from test_offline_network import block_external_network


class ScenarioStarterTests(unittest.TestCase):
    def invoke(self, *args):
        with contextlib.redirect_stdout(StringIO()), contextlib.redirect_stderr(StringIO()):
            return cli.main(args)

    def run_generated(self, file, register):
        module = ModuleType("bot")
        module.register_handlers = register
        with block_external_network(), patch.dict(sys.modules, {"bot": module}):
            scope = runpy.run_path(str(file), run_name="starter_test_probe")
            output = StringIO()
            result = unittest.TextTestRunner(stream=output).run(
                unittest.defaultTestLoader.loadTestsFromTestCase(scope["StarterTests"])
            )
        return result, output.getvalue()

    def test_generated_public_scenarios_pass_and_fail_on_real_handler_regressions(self):
        for platform in ("bale", "telegram"):
            with self.subTest(platform=platform), TemporaryDirectory() as directory:
                root = Path(directory)
                project = root / "project with spaces"
                self.assertEqual(self.invoke("init", str(project), "--platform", platform, "--with-test"), 0)
                tester = project / "test_bot.py"
                text = tester.read_text(encoding="utf-8")
                self.assertIn("bt.OfflineBotScenario", text)
                self.assertNotIn("MockTransport", text)
                self.assertNotIn("import httpx", text)
                self.assertLess(len(text.splitlines()), 35)
                actual = runpy.run_path(str(project / "bot.py"), run_name="starter_actual")["register_handlers"]

                originals = {p.name:p.read_bytes() for p in project.iterdir()}
                with patch.object(bt.OfflineBotScenario, "expect", autospec=True,
                                  side_effect=bt.OfflineBotScenario.expect) as expect:
                    result, detail = self.run_generated(tester, actual)
                self.assertTrue(result.wasSuccessful(), detail)
                self.assertEqual(result.testsRun, 1)
                self.assertEqual(expect.call_count, 1)
                self.assertEqual(expect.call_args.args[1], "sendMessage")
                quote = ({"reply_to_message_id": 11} if platform == "bale"
                         else {"reply_parameters": {"message_id": 11}})
                self.assertEqual(expect.call_args.args[2], {"chat_id": 42, "text": "سلام!", **quote})
                self.assertEqual(expect.call_args.kwargs["result"]["message_id"], 12)

                def missing(app):
                    @app.command("start")
                    async def start(message):
                        return None

                def wrong(app):
                    @app.command("start")
                    async def start(message):
                        await message.reply("synthetic wrong answer")

                def extra(app):
                    actual(app)
                    @app.on_message(bt.filters.ordinary_text)
                    async def echo(message):
                        await message.reply("synthetic unwanted extra")

                for register, expected in (
                    (missing, "0 != 1"), (wrong, "request parameters differ"),
                    (extra, "unexpected extra request"),
                ):
                    result, detail = self.run_generated(tester, register)
                    with self.subTest(mutation=register.__name__):
                        self.assertFalse(result.wasSuccessful())
                        self.assertEqual(len(result.failures), 1, detail)
                        self.assertIn(expected, detail)
                # Testing did not modify generated files, nor can rerun init overwrite them.
                self.assertEqual({p.name:p.read_bytes() for p in project.iterdir()}, originals)
                self.assertEqual(self.invoke("init", str(project), "--platform", platform, "--with-test"), 1)
                self.assertEqual({p.name:p.read_bytes() for p in project.iterdir()}, originals)
