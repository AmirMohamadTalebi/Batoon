"""Deferred offline checks of the exact candidate gate (no GitHub calls)."""
import unittest
from unittest.mock import patch

from ci_test_gate import main, require_clean_worktree, validate_checkout, validate_dispatch


SHA = "a" * 40
ENV = {
    "GITHUB_EVENT_NAME": "workflow_dispatch",
    "GITHUB_REPOSITORY": "AmirMohamadTalebi/Batoon",
    "GITHUB_REF": "refs/heads/main",
    "GITHUB_RUN_ATTEMPT": "1",
    "GITHUB_SHA": SHA,
}


class CandidateGateTests(unittest.TestCase):
    def test_regular_checks_still_allow_fresh_manual_official_branch_dispatch(self):
        validate_dispatch(ENV, SHA)
        validate_dispatch({**ENV, "GITHUB_REF": "refs/heads/review"}, SHA)

    def test_release_admission_requires_explicit_owner_main_dispatch(self):
        owner = {**ENV, "GITHUB_ACTOR": "AmirMohamadTalebi"}
        validate_dispatch(owner, SHA, release=True)
        validate_dispatch({**owner, "GITHUB_ACTOR": "amirmohamadtalebi"}, SHA, release=True)
        for env in (ENV, {**owner, "GITHUB_ACTOR": "other"}, {**owner, "GITHUB_ACTOR": ""},
                    {**owner, "GITHUB_REF": "refs/heads/review"}):
            with self.subTest(env=env), self.assertRaisesRegex(SystemExit, "owner"):
                validate_dispatch(env, SHA, release=True)
        with self.assertRaisesRegex(SystemExit, "fresh candidate dispatch"):
            validate_dispatch({**owner, "GITHUB_RUN_ATTEMPT": "2"}, SHA, release=True)
        with self.assertRaisesRegex(SystemExit, "full candidate SHA"):
            validate_dispatch(owner, "b" * 40, release=True)

    def test_rejects_wrong_event_repository_ref_or_existing_run_attempt(self):
        for field, value in (
            ("GITHUB_EVENT_NAME", "schedule"), ("GITHUB_REPOSITORY", "someone/Batoon"),
            ("GITHUB_REF", "refs/tags/v1.0.0b1"), ("GITHUB_RUN_ATTEMPT", "2"),
            ("GITHUB_RUN_ATTEMPT", ""),
        ):
            with self.subTest(field=field, value=value), self.assertRaises(SystemExit):
                validate_dispatch({**ENV, field: value}, SHA)
        missing_attempt = {key: value for key, value in ENV.items() if key != "GITHUB_RUN_ATTEMPT"}
        with self.assertRaisesRegex(SystemExit, "fresh candidate dispatch"):
            validate_dispatch(missing_attempt, SHA)

    def test_requires_the_exact_full_sha_and_case(self):
        for candidate in (SHA[:8], SHA.upper(), "b" * 40, SHA + " "):
            with self.subTest(sha=candidate), self.assertRaisesRegex(SystemExit, "full candidate SHA"):
                validate_dispatch(ENV, candidate)

    def test_rejects_old_preview_version_even_for_matching_commit(self):
        project = {"name": "batoon", "version": "1.0.0b1"}
        validate_checkout(SHA, project, SHA, "1.0.0b1")
        for candidate in ("0.2.2.0", "1.0.0", ""):
            with self.subTest(version=candidate), self.assertRaisesRegex(SystemExit, "package version"):
                validate_checkout(SHA, project, SHA, candidate)
        with self.assertRaisesRegex(SystemExit, "checkout"):
            validate_checkout("b" * 40, project, SHA, "1.0.0b1")
        with self.assertRaisesRegex(SystemExit, "package version"):
            validate_checkout(SHA, {**project, "name": "other"}, SHA, "1.0.0b1")

    def test_requires_clean_worktree_including_ignored_build_residue(self):
        with patch("ci_test_gate.subprocess.check_output", return_value=b"") as status:
            require_clean_worktree()
        status.assert_called_once_with([
            "git", "--no-optional-locks", "status", "--porcelain=v1", "-z",
            "--untracked-files=all", "--ignored=matching", "--ignore-submodules=none",
        ])

        for record in (b" M batoon/client.py", b"M  batoon/client.py",
                       b"?? synthetic-private-test.py", b"!! synthetic-private-build/"):
            with (
                self.subTest(kind=record[:2]),
                patch("ci_test_gate.validate_dispatch"),
                patch("ci_test_gate.subprocess.check_output", side_effect=[SHA, record + b"\0"]),
                patch("ci_test_gate.Path.read_text", side_effect=AssertionError("must reject before metadata")),
            ):
                with self.assertRaisesRegex(SystemExit, "use a clean checkout") as error:
                    main(SHA, "1.0.0b1")
                self.assertNotIn("synthetic-private", str(error.exception))
