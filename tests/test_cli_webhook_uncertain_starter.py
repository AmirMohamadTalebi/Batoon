"""Generated webhook test catches unsafe re-execution after uncertainty."""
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


class WebhookUncertainStarterTests(unittest.TestCase):
    def invoke(self, *args):
        with contextlib.redirect_stdout(StringIO()), contextlib.redirect_stderr(StringIO()):
            return cli.main(args)

    def run_generated(self, file, adapter):
        module = ModuleType("webhook_example")
        module.handle_authenticated_body = adapter
        with block_external_network(), patch.dict(sys.modules, {"webhook_example": module}):
            scope = runpy.run_path(str(file), run_name="webhook_test_probe")
            output = StringIO()
            result = unittest.TextTestRunner(stream=output).run(
                unittest.defaultTestLoader.loadTestsFromTestCase(scope["WebhookExampleTests"])
            )
        return result, output.getvalue()

    def test_generated_example_protects_uncertain_receipt_and_detects_replay_mutation(self):
        for platform in ("bale", "telegram"):
            with self.subTest(platform=platform), TemporaryDirectory() as directory:
                project = Path(directory) / "starter project"
                flags = ("--platform", platform, "--with-test", "--with-webhook-example")
                self.assertEqual(self.invoke("init", str(project), *flags), 0)
                tester = project / "test_webhook_example.py"
                text = tester.read_text(encoding="utf-8")
                self.assertIn(f"bt.OfflineBotScenario(platform={platform!r})", text)
                self.assertIn("test_authenticated_adapter_dispatches_once_locally", text)
                self.assertIn("test_uncertain_receipt_is_not_replayed_after_reopen", text)
                adapter = runpy.run_path(str(project / "webhook_example.py"),
                                         run_name="actual_webhook_example")["handle_authenticated_body"]
                originals = {p.name: p.read_bytes() for p in project.iterdir()}
                actual, detail = self.run_generated(tester, adapter)
                self.assertTrue(actual.wasSuccessful(), detail)
                self.assertEqual(actual.testsRun, 2)
                replay_attempts = []

                async def unsafe_retry(app, *, body, receipts, username=None):
                    outcome = await adapter(app, body=body, receipts=receipts, username=username)
                    if outcome == "uncertain":
                        replay_attempts.append(True)
                        await app.dispatch(bt.parse_webhook_body(body), username=username)
                    return outcome

                mutated, detail = self.run_generated(tester, unsafe_retry)
                self.assertEqual(replay_attempts, [True])
                self.assertEqual(mutated.testsRun, 2)
                self.assertEqual(len(mutated.failures), 1, detail)
                self.assertEqual(len(mutated.errors), 0, detail)
                self.assertIn("test_uncertain_receipt_is_not_replayed_after_reopen", detail)
                self.assertIn("[6, 6] != [6]", detail)
                self.assertEqual({p.name: p.read_bytes() for p in project.iterdir()}, originals)
                self.assertEqual(self.invoke("init", str(project), *flags), 1)
                self.assertEqual({p.name: p.read_bytes() for p in project.iterdir()}, originals)

    def test_new_generated_guide_only_opt_in_webhook_test_combo(self):
        for platform in ("bale", "telegram"):
            with TemporaryDirectory() as directory:
                root = Path(directory)
                for with_test in (False, True):
                    for webhook in (False, True):
                        project = root / f"starter-{with_test}-{webhook}"
                        args = ("--platform", platform,
                                *(("--with-test",) if with_test else ()),
                                *(("--with-webhook-example",) if webhook else ()))
                        self.assertEqual(self.invoke("init", str(project), *args), 0)
                        guide = (project / "README.md").read_text(encoding="utf-8")
                        # The new test and its wording are not added to other starters.
                        self.assertEqual("آزمون دوم خطای ساختگی هندلر" in guide, with_test and webhook)
                        self.assertEqual((project / "test_webhook_example.py").exists(), with_test and webhook)
                        self.assertFalse(any(project.glob("*.sqlite*")))
