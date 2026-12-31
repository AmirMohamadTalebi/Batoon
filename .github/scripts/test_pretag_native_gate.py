"""Synthetic, offline checks for the explicitly nonrelease admission."""
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import canonical_candidate_gate as canonical
import pretag_native_gate as preflight


_SHA = "a" * 40
_PARENT = "b" * 40
_TREE = "c" * 40
_PARENT_TREE = "d" * 40
_VERSION = "1.0.2"
_ENV = {
    "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REPOSITORY": canonical.REPO,
    "GITHUB_REPOSITORY_ID": preflight.REPOSITORY_ID, "GITHUB_REF": preflight.REF,
    "GITHUB_WORKFLOW_REF": f"{canonical.REPO}/{preflight.WORKFLOW}@{preflight.REF}",
    "GITHUB_RUN_ATTEMPT": "1", "GITHUB_RUN_ID": "7", "GITHUB_SHA": _SHA,
    "GITHUB_WORKFLOW_SHA": _SHA, "GITHUB_ACTOR": "AmirMohamadTalebi",
    "GITHUB_TRIGGERING_ACTOR": "AmirMohamadTalebi",
}
_IDENTITY = {
    "purpose": "pretag-only", "repo": canonical.REPO, "ref": preflight.REF,
    "sha": _SHA, "tree": _TREE, "tag": None, "version": _VERSION, "run_id": "7",
    "attempt": 1, "prospective_sha": _PARENT, "prospective_tree": _PARENT_TREE,
    "held_tags": dict(preflight.HELD_TAGS),
}


class PreflightTests(unittest.TestCase):
    def git_fixture(self, stack):
        stack.enter_context(patch.object(preflight, "PROSPECTIVE_TREE", _PARENT_TREE))
        git = stack.enter_context(patch.object(canonical, "git"))
        git.side_effect = [_SHA, _PARENT_TREE, *preflight.HELD_TAGS.values(), _TREE]
        root = stack.enter_context(patch.object(canonical, "ROOT"))
        root.__truediv__.return_value.read_text.return_value = (
            '[project]\nname="batoon"\nversion="1.0.2"\n'
        )
        output = stack.enter_context(patch.object(preflight, "git_output"))
        output.side_effect = [
            (_PARENT + "\n").encode("ascii"),
            (preflight.HELD_TAGS["v1.0.1"] + "\n").encode("ascii"),
            ("\0".join(sorted(preflight.PREFLIGHT_PATHS)) + "\0").encode("ascii"),
            b"", b"",
        ]
        ancestor = stack.enter_context(patch.object(preflight.subprocess, "run", return_value=Mock(returncode=0)))
        return git, root, output, ancestor

    def test_fresh_owner_only_exact_dispatch_gates(self):
        with ExitStack() as stack:
            self.git_fixture(stack)
            self.assertEqual(preflight.identity(_ENV, _SHA, _VERSION), _IDENTITY)
        for key, wrong in (
            ("GITHUB_EVENT_NAME", "schedule"), ("GITHUB_REPOSITORY", "fork/Batoon"),
            ("GITHUB_REPOSITORY_ID", "0"), ("GITHUB_REF", "refs/heads/main"),
            ("GITHUB_WORKFLOW_REF", f"{canonical.REPO}/{canonical.WORKFLOW}@{preflight.REF}"),
            ("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_RUN_ID", "-1"),
            ("GITHUB_SHA", _PARENT), ("GITHUB_WORKFLOW_SHA", _PARENT),
            ("GITHUB_ACTOR", "someone-else"), ("GITHUB_TRIGGERING_ACTOR", "someone-else"),
        ):
            with self.subTest(key=key), ExitStack() as stack:
                self.git_fixture(stack)
                with self.assertRaises((ValueError, SystemExit)):
                    preflight.identity({**_ENV, key: wrong}, _SHA, _VERSION)
        for sha, version in ((None, _VERSION), (_SHA, "1.0.1"),
                             (_SHA, "1.0.3"), (_SHA, "1.0.2b1"), (_SHA, "v1.0.2"),
                             (preflight.HELD_TAGS["v1.0.1"], _VERSION)):
            with self.subTest(sha=sha, version=version), ExitStack() as stack:
                self.git_fixture(stack)
                with self.assertRaises(ValueError):
                    preflight.identity(_ENV, sha, version)

    def test_exact_child_scope_held_tag_ancestry_and_no_tag_at_child(self):
        paths = ("\0".join(sorted(preflight.PREFLIGHT_PATHS)) + "\0").encode("ascii")
        held = (preflight.HELD_TAGS["v1.0.1"] + "\n").encode("ascii")
        for wrong in (
            [b"not-a-sha\n", held, paths, b"", b""],
            [_PARENT.encode() + b" " + b"9" * 40 + b"\n", held, paths, b"", b""],
            [_PARENT.encode() + b"\n", b"invalid-parent\n", paths, b"", b""],
            [_PARENT.encode() + b"\n", held, paths + b"batoon/client.py\0", b"", b""],
            [_PARENT.encode() + b"\n", held, paths[:-1], b"", b""],
            [_PARENT.encode() + b"\n", held, paths, b"v1.0.2\n", b""],
            [_PARENT.encode() + b"\n", held, paths, b"", b"v1.0.2\n"],
        ):
            with self.subTest(wrong=wrong), ExitStack() as stack:
                _, _, output, _ = self.git_fixture(stack)
                output.side_effect = wrong
                with self.assertRaises(ValueError):
                    preflight.identity(_ENV, _SHA, _VERSION)
        with ExitStack() as stack:
            git, _, _, _ = self.git_fixture(stack)
            git.side_effect = [_SHA, _PARENT_TREE, "9" * 40]
            with self.assertRaisesRegex(ValueError, "held tag"):
                preflight.identity(_ENV, _SHA, _VERSION)
        with ExitStack() as stack:
            git, _, _, _ = self.git_fixture(stack)
            git.side_effect = [_SHA, "9" * 40]
            with self.assertRaisesRegex(ValueError, "parent tree"):
                preflight.identity(_ENV, _SHA, _VERSION)
        with ExitStack() as stack:
            git, _, output, _ = self.git_fixture(stack)
            different_parent = "e" * 40
            output.side_effect = [(different_parent + "\n").encode("ascii"), held, paths, b"", b""]
            result = preflight.identity(_ENV, _SHA, _VERSION)
            self.assertEqual(result["prospective_sha"], different_parent)
            self.assertEqual(result["prospective_tree"], _PARENT_TREE)
            self.assertEqual(git.call_args_list[1].args, (f"{different_parent}^{{tree}}",))
        fix_parent = "e" * 40
        with ExitStack() as stack:
            git, _, output, _ = self.git_fixture(stack)
            git.side_effect = [_SHA, _PARENT_TREE, preflight.TYPING_FIX_TREE,
                               *preflight.HELD_TAGS.values(), _TREE]
            output.side_effect = [(_PARENT + "\n").encode("ascii"),
                                  (fix_parent + "\n").encode("ascii"), held, paths, b"", b""]
            self.assertEqual(preflight.identity(_ENV, _SHA, _VERSION), _IDENTITY)
        for fix_tree, fix_previous in (("9" * 40, held), (preflight.TYPING_FIX_TREE, b"9"*40 + b"\n")):
            with ExitStack() as stack:
                git, _, output, _ = self.git_fixture(stack)
                git.side_effect = [_SHA, _PARENT_TREE, fix_tree]
                output.side_effect = [(_PARENT + "\n").encode("ascii"),
                                      (fix_parent + "\n").encode("ascii"), fix_previous, paths, b"", b""]
                with self.assertRaisesRegex(ValueError, "lineage"):
                    preflight.identity(_ENV, _SHA, _VERSION)
        with ExitStack() as stack:
            _, _, _, ancestor = self.git_fixture(stack)
            ancestor.return_value.returncode = 1
            with self.assertRaisesRegex(ValueError, "descend"):
                preflight.identity(_ENV, _SHA, _VERSION)
        with ExitStack() as stack:
            git, _, _, _ = self.git_fixture(stack)
            git.side_effect = [_PARENT]
            with self.assertRaises(SystemExit):
                preflight.identity(_ENV, _SHA, _VERSION)
        with ExitStack() as stack:
            _, root, _, _ = self.git_fixture(stack)
            root.__truediv__.return_value.read_text.return_value = (
                '[project]\nname="batoon"\nversion="1.0.1"\n'
            )
            with self.assertRaises(SystemExit):
                preflight.identity(_ENV, _SHA, _VERSION)

    def test_diagnostic_manifest_never_matches_official_release(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            files = {}
            for name in canonical.names(_VERSION):
                (out / name).write_bytes(name.encode("ascii"))
                files[name] = canonical.file_record(out / name)
            payload = canonical.encode({"identity": _IDENTITY, "files": files})
            (out / canonical.MANIFEST).write_bytes(payload)
            digest = sha256(payload).hexdigest()
            self.assertEqual(canonical.handoff(out, digest, _IDENTITY), files)
            official = {k: _IDENTITY[k] for k in ("repo", "sha", "tree", "version", "run_id", "attempt")}
            official.update(ref="refs/heads/main", tag="v1.0.2")
            for wrong in (official, {**_IDENTITY, "purpose": "release"},
                          {**_IDENTITY, "prospective_sha": "9"*40},
                          {**_IDENTITY, "run_id": "8"},
                          {**_IDENTITY, "tag": "v1.0.2"}):
                with self.assertRaisesRegex(ValueError, "another dispatch"):
                    canonical.handoff(out, digest, wrong)

    def test_separate_admission_reuses_original_freeze_and_check_without_release_probe(self):
        with tempfile.TemporaryDirectory() as d, ExitStack() as stack:
            path = Path(d)
            gate = path / "gate"
            output = path / "output.txt"
            args = ["--gate-dir", str(gate), "--sha", _SHA, "--version", _VERSION]
            stack.enter_context(patch.object(preflight, "identity", return_value=_IDENTITY))
            stack.enter_context(patch.dict(preflight.os.environ, {"GITHUB_OUTPUT": str(output)}, clear=True))
            clean = stack.enter_context(patch.object(preflight, "require_clean_worktree"))
            release = stack.enter_context(patch.object(canonical, "require_unpublished"))
            freeze = stack.enter_context(patch.object(canonical, "freeze", return_value="f"*64))
            check = stack.enter_context(patch.object(canonical, "check"))
            with self.assertRaises(FileNotFoundError):
                preflight.main(["build", *args])
            freeze.assert_not_called()
            preflight.main(["admit", *args])
            self.assertEqual((gate/"admission.json").read_bytes(), canonical.encode(_IDENTITY))
            clean.assert_called_once_with()
            release.assert_not_called()
            preflight.main(["build", *args])
            freeze.assert_called_once_with(gate/"artifact", _IDENTITY, wheelhouse=None)
            self.assertEqual(output.read_text(), f"manifest_sha={'f'*64}\n")
            preflight.main(["check", *args, "--manifest-sha", "f"*64])
            check.assert_called_once_with(gate/"artifact", "f"*64, _IDENTITY, wheelhouse=None)
            (gate/"admission.json").write_bytes(b"other")
            with self.assertRaisesRegex(ValueError, "no matching"):
                preflight.main(["build", *args])

    def test_same_matrix_read_only_never_publisher(self):
        text = (canonical.ROOT / preflight.WORKFLOW).read_text(encoding="utf-8")
        self.assertIn("permissions:\n  contents: read\n", text)
        for forbidden in ("id-token:", "contents: write", "actions: write", "environment:",
                          "publish-pypi", "schedule:", "push:", "canonical-batoon-", "secrets."):
            self.assertNotIn(forbidden, text)
        for operation in ("admit", "build", "check"):
            self.assertEqual(text.count(f"pretag_native_gate.py {operation} "), 1)
        self.assertIn("pretag-preview-batoon-", text)
        self.assertIn("persist-credentials: false", text)
        self.assertIn("artifact-ids: ${{ needs.canonical.outputs.artifact_id }}", text)
        self.assertIn("digest-mismatch: error", text)
        self.assertIn("unittest discover -s .github/scripts -q", text)
        for os_name, version in (("ubuntu-latest", "3.11"), ("ubuntu-latest", "3.12"),
                                 ("ubuntu-latest", "3.13"), ("windows-latest", "3.12")):
            self.assertIn(f"{{os: {os_name}, python: '{version}'}}", text)
