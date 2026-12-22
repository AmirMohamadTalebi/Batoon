"""Run the documented two-step survey in memory and SQLite without networking."""

from contextlib import ExitStack, redirect_stdout
import io
from pathlib import Path
import re
import socket
import sys
import unittest
from unittest.mock import patch


class StateSurveyDocsTest(unittest.TestCase):
    def run_example(self, *flags):
        path = Path(__file__).resolve().parents[1] / "docs" / "examples" / "state-survey.md"
        source, = re.findall(
            r"^```python[ \t]*\n(.*?)^```[ \t]*$", path.read_text(encoding="utf-8"), re.M | re.S,
        )
        output = io.StringIO()
        with ExitStack() as guards:
            guards.enter_context(redirect_stdout(output))
            guards.enter_context(patch.object(sys, "argv", ["survey_demo.py", *flags]))
            for owner, name in (
                (socket, "getaddrinfo"), (socket, "gethostbyname"),
                (socket, "create_connection"), (socket.socket, "connect"),
                (socket.socket, "connect_ex"), (socket.socket, "sendto"),
            ):
                guards.enter_context(patch.object(
                    owner, name, side_effect=AssertionError(f"No network in the state demo: {name}"),
                ))
            exec(compile(source, str(path), "exec"), {"__name__": "__main__"})
        lines = output.getvalue().splitlines()
        self.assertEqual(lines[:-1], [
            "موضوع را انتخاب کنید: نصب یا اجرا.",
            "اولویت را انتخاب کنید: عادی یا فوری.",
            "اول /start را بفرستید.",
            "موضوع را انتخاب کنید: نصب یا اجرا.",
            "اولویت را انتخاب کنید: عادی یا فوری.",
            "اول /start را بفرستید.",
            "پایان نمونه: نصب / فوری",
            "راه‌اندازی دوبارهٔ ساختگی:",
        ])
        return lines[-1]

    def test_memory_is_separate_by_user_and_chat_but_does_not_survive_restart(self):
        self.assertEqual(self.run_example(), "اول /start را بفرستید.")

    def test_sqlite_recovers_waiting_user_after_restart(self):
        self.assertEqual(self.run_example("--sqlite"), "پایان نمونه: اجرا / عادی")
