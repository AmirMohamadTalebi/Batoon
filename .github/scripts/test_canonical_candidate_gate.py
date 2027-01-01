"""Offline review of exact canonical artifact admission and receipt checks."""
from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError

import canonical_candidate_gate as gate


_IDENTITY = {"repo": gate.REPO, "ref": "refs/heads/main", "sha": "1" * 40,
             "tree": "2" * 40, "tag": "v1.0.0b3", "version": "1.0.0b3", "run_id": "7", "attempt": 1}
_ENV = {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REPOSITORY": gate.REPO,
        "GITHUB_REF": _IDENTITY["ref"], "GITHUB_WORKFLOW_REF": f"{gate.REPO}/{gate.WORKFLOW}@refs/heads/main",
        "GITHUB_RUN_ATTEMPT": "1", "GITHUB_RUN_ID": _IDENTITY["run_id"], "GITHUB_SHA": _IDENTITY["sha"]}


class CanonicalCandidateGateTests(unittest.TestCase):
    def canonical(self, out):
        candidate = gate.names(_IDENTITY["version"])
        for name in candidate:
            (out / name).write_bytes(name.encode("ascii"))
        files = {name: gate.file_record(out / name) for name in candidate}
        payload = gate.encode({"identity": _IDENTITY, "files": files})
        (out / gate.MANIFEST).write_bytes(payload)
        return files, sha256(payload).hexdigest()

    def test_exact_inventory_receipt_and_bound_hashes_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            files, digest = self.canonical(path)
            self.assertEqual(gate.handoff(path, digest, _IDENTITY), files)
            with self.assertRaisesRegex(ValueError, "another dispatch"):
                gate.handoff(path, digest, {**_IDENTITY, "run_id": "8"})
            with self.assertRaisesRegex(ValueError, "another dispatch"):
                gate.handoff(path, digest, {**_IDENTITY, "attempt": True})
            with self.assertRaisesRegex(ValueError, "manifest digest"):
                gate.handoff(path, "0" * 64, _IDENTITY)
            extra = path / "extra"
            extra.write_bytes(b"unexpected")
            with self.assertRaisesRegex(ValueError, "missing file"):
                gate.handoff(path, digest, _IDENTITY)
            extra.unlink()
            wheel = path / gate.names(_IDENTITY["version"])[2]
            wheel.write_bytes(b"x" * wheel.stat().st_size)
            with self.assertRaisesRegex(ValueError, "package changed"):
                gate.handoff(path, digest, _IDENTITY)
            files, digest = self.canonical(path)
            (path / gate.names(_IDENTITY["version"])[3]).unlink()
            with self.assertRaisesRegex(ValueError, "missing file"):
                gate.handoff(path, digest, _IDENTITY)

    def test_check_rejects_symlink_artifact_root_before_resolving(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            with (
                patch.object(Path, "is_symlink", return_value=True),
                patch.object(Path, "resolve", side_effect=AssertionError("must reject first")),
                self.assertRaisesRegex(ValueError, "regular artifact directory"),
            ):
                gate.check(root, "a"*64, _IDENTITY)

    def test_noncanonical_manifest_is_rejected_even_if_caller_passed_new_digest(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            self.canonical(path)
            source = path / gate.MANIFEST
            payload = source.read_bytes().replace(b'"attempt":1', b'"attempt":2,"attempt":1')
            source.write_bytes(payload)
            with self.assertRaisesRegex(ValueError, "manifest shape"):
                gate.handoff(path, sha256(payload).hexdigest(), _IDENTITY)

    def test_identity_requires_exact_main_tag_head_full_sha_first_attempt_and_version(self):
        for key, bad in (
            ("GITHUB_EVENT_NAME", "schedule"), ("GITHUB_REPOSITORY", "fork/project"),
            ("GITHUB_REF", "refs/heads/other"), ("GITHUB_RUN_ATTEMPT", "2"), ("GITHUB_RUN_ID", "-1"),
            ("GITHUB_WORKFLOW_REF", "other-workflow"), ("GITHUB_SHA", "9" * 40),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                gate.identity({**_ENV, key: bad}, _IDENTITY["sha"], "1.0.0b3")
        for version in ("1.0.0b03", "1.0.0", "v1.0.0b3", "1.0.0.1", "1.0.0b3/../"):
            with self.assertRaisesRegex(ValueError, "canonical beta"):
                gate.exact_candidate_version(version)
        with patch("canonical_candidate_gate.ROOT") as root, patch("canonical_candidate_gate.git") as git:
            root.__truediv__.return_value.read_text.return_value = '[project]\nname="batoon"\nversion="1.0.0b3"'
            git.side_effect = (_IDENTITY["sha"], _IDENTITY["sha"], _IDENTITY["tree"])
            self.assertEqual(gate.identity(_ENV, _IDENTITY["sha"], "1.0.0b3"), _IDENTITY)
            self.assertIn("refs/tags/v1.0.0b3^{commit}", git.call_args_list[1].args)
            git.side_effect = (_IDENTITY["sha"], "3" * 40)
            with self.assertRaisesRegex(ValueError, "tag"):
                gate.identity(_ENV, _IDENTITY["sha"], "1.0.0b3")

    def test_explicit_stable_versions_and_existing_exact_beta_spellings(self):
        class CustomText(str):
            pass
        for version in ("1.0.2", "1.0.3", "1.0.0b3", "0.1.2b1", "2.3.4b12"):
            self.assertEqual(gate.exact_candidate_version(version), version)
        for version in ("1.0", "1.0.01", "01.0.2", "1.0.0", "1.0.1", "1.0.4", "2.0.0", "1.1.0", "v1.0.2", "v1.0.3",
                        "1.0.03", "1.0.3rc1", "1.0.3.post1", "1.0.3+local", "1.0.3.dev1", "1.0.3 ",
                        " 1.0.3", "1.0.3/../", b"1.0.3", CustomText("1.0.3"),
                        "1.0.2rc1", "1.0.2.post1", "1.0.2+local", "1.0.2.dev1", "1.0.0B3",
                        "1.0.0b0", "1.0.0b03", "1.0.2 ", " 1.0.2", "1.0.2/../", b"1.0.2",
                        True, None, CustomText("1.0.2")):
            with self.subTest(version=version), self.assertRaises(ValueError):
                gate.exact_candidate_version(version)
        self.assertEqual(gate.names("1.0.2"), (
            "tracked.tar", "batoon-1.0.2.tar.gz", "batoon-1.0.2-py3-none-any.whl", "batoon-1.0.2-offline.zip",
        ))

    def test_stable_identity_requires_exact_metadata_source_and_tag(self):
        stable = {**_IDENTITY, "version": "1.0.2", "tag": "v1.0.2"}
        with patch("canonical_candidate_gate.ROOT") as root, patch("canonical_candidate_gate.git") as git:
            project = root.__truediv__.return_value.read_text
            project.return_value = '[project]\nname="batoon"\nversion="1.0.2"'
            git.side_effect = (stable["sha"], stable["sha"], stable["tree"])
            self.assertEqual(gate.identity(_ENV, stable["sha"], "1.0.2"), stable)
            self.assertEqual(git.call_args_list[1].args, ("refs/tags/v1.0.2^{commit}",))
            project.return_value = '[project]\nname="batoon"\nversion="1.0.0b3"'
            git.side_effect = (stable["sha"],)
            with self.assertRaises(SystemExit):
                gate.identity(_ENV, stable["sha"], "1.0.2")
            project.return_value = '[project]\nname="batoon"\nversion="1.0.2"'
            git.side_effect = (stable["sha"], "3" * 40)
            with self.assertRaisesRegex(ValueError, "tag"):
                gate.identity(_ENV, stable["sha"], "1.0.2")

    def test_stable_requires_both_exact_version_absences_and_same_manifest_identity(self):
        def reject(code):
            return HTTPError("https://example.invalid", code, "synthetic", {}, None)
        opener = Mock()
        opener.open.side_effect = [reject(404), reject(404)]
        gate.require_unpublished("1.0.2", opener)
        self.assertEqual([item.args[0].full_url for item in opener.open.call_args_list], [
            "https://pypi.org/pypi/batoon/1.0.2/json",
            f"https://api.github.com/repos/{gate.REPO}/releases/tags/v1.0.2",
        ])
        opener.open.reset_mock()
        opener.open.side_effect = [reject(404), reject(403)]
        with self.assertRaisesRegex(ValueError, "Could not confirm"):
            gate.require_unpublished("1.0.2", opener)
        opener.open = MagicMock()
        with self.assertRaisesRegex(ValueError, "already has a public release"):
            gate.require_unpublished("1.0.2", opener)
        stable = {**_IDENTITY, "version": "1.0.2", "tag": "v1.0.2"}
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            for name in gate.names(stable["version"]):
                (out / name).write_bytes(name.encode("ascii"))
            expected = {name: gate.file_record(out / name) for name in gate.names(stable["version"])}
            payload = gate.encode({"identity": stable, "files": expected})
            (out / gate.MANIFEST).write_bytes(payload)
            digest = sha256(payload).hexdigest()
            self.assertEqual(gate.handoff(out, digest, stable), expected)
            with self.assertRaises(ValueError):
                gate.handoff(out, digest, _IDENTITY)
            with self.assertRaisesRegex(ValueError, "another dispatch"):
                gate.handoff(out, digest, {**stable, "tag": _IDENTITY["tag"]})

    def test_next_stable_exact_identity_and_bound_artifacts(self):
        stable = {**_IDENTITY, "version": "1.0.3", "tag": "v1.0.3"}
        self.assertEqual(gate.names("1.0.3"), (
            "tracked.tar", "batoon-1.0.3.tar.gz", "batoon-1.0.3-py3-none-any.whl", "batoon-1.0.3-offline.zip",
        ))
        with patch("canonical_candidate_gate.ROOT") as root, patch("canonical_candidate_gate.git") as git:
            project = root.__truediv__.return_value.read_text
            project.return_value = '[project]\nname="batoon"\nversion="1.0.3"'
            git.side_effect = (stable["sha"], stable["sha"], stable["tree"])
            self.assertEqual(gate.identity(_ENV, stable["sha"], "1.0.3"), stable)
            self.assertEqual(git.call_args_list[1].args, ("refs/tags/v1.0.3^{commit}",))
            project.return_value = '[project]\nname="batoon"\nversion="1.0.2"'
            git.side_effect = (stable["sha"],)
            with self.assertRaises(SystemExit):
                gate.identity(_ENV, stable["sha"], "1.0.3")
            project.return_value = '[project]\nname="batoon"\nversion="1.0.3"'
            git.side_effect = (stable["sha"], "3" * 40)
            with self.assertRaisesRegex(ValueError, "tag"):
                gate.identity(_ENV, stable["sha"], "1.0.3")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)
            for name in gate.names(stable["version"]):
                (path / name).write_bytes(name.encode("ascii"))
            files = {name: gate.file_record(path / name) for name in gate.names(stable["version"])}
            payload = gate.encode({"identity": stable, "files": files})
            (path / gate.MANIFEST).write_bytes(payload)
            digest = sha256(payload).hexdigest()
            self.assertEqual(gate.handoff(path, digest, stable), files)
            with self.assertRaisesRegex(ValueError, "Unexpected or missing file"):
                gate.handoff(path, digest, {**stable, "version": "1.0.2", "tag": "v1.0.2"})
            with self.assertRaisesRegex(ValueError, "another dispatch"):
                gate.handoff(path, digest, {**stable, "tag": "v1.0.2"})

    def test_next_stable_requires_both_exact_registry_absences(self):
        def reject(code):
            return HTTPError("https://example.invalid", code, "synthetic", {}, None)

        opener = Mock()
        opener.open.side_effect = [reject(404), reject(404)]
        gate.require_unpublished("1.0.3", opener)
        self.assertEqual([item.args[0].full_url for item in opener.open.call_args_list], [
            "https://pypi.org/pypi/batoon/1.0.3/json",
            f"https://api.github.com/repos/{gate.REPO}/releases/tags/v1.0.3",
        ])
        self.assertTrue(all(item.args[0].get_header("Authorization") is None for item in opener.open.call_args_list))
        opener.open.reset_mock()
        opener.open.side_effect = [reject(404), reject(403)]
        with self.assertRaisesRegex(ValueError, "Could not confirm"):
            gate.require_unpublished("1.0.3", opener)
        opener.open = MagicMock()
        with self.assertRaisesRegex(ValueError, "already has a public release"):
            gate.require_unpublished("1.0.3", opener)

    def test_version_lookup_requires_explicit_404_in_both_public_registries(self):
        def reject(code):
            return HTTPError("https://example.invalid", code, "synthetic", {}, None)

        opener = Mock()
        opener.open.side_effect = [reject(404), reject(404)]
        gate.require_unpublished("1.0.0b3", opener)
        requests = [item.args[0] for item in opener.open.call_args_list]
        self.assertEqual([req.full_url for req in requests], [
            "https://pypi.org/pypi/batoon/1.0.0b3/json",
            f"https://api.github.com/repos/{gate.REPO}/releases/tags/v1.0.0b3",
        ])
        self.assertTrue(all(req.get_header("Authorization") is None for req in requests))
        for code in (302, 401, 403, 429, 500):
            opener.open.reset_mock()
            opener.open.side_effect = reject(code)
            with self.assertRaisesRegex(ValueError, "Could not confirm"):
                gate.require_unpublished("1.0.0b3", opener)
            opener.open.assert_called_once()
        opener.open = MagicMock()
        with self.assertRaisesRegex(ValueError, "already has a public release"):
            gate.require_unpublished("1.0.0b3", opener)

    def test_typing_wheelhouse_does_not_replace_pinned_runtime_projects(self):
        with tempfile.TemporaryDirectory() as d:
            runtime, typing = Path(d) / "runtime", Path(d) / "typing"
            runtime.mkdir()
            typing.mkdir()
            (runtime / "typing_extensions-4.16.0-py3-none-any.whl").touch()
            (typing / "typing_extensions-4.16.1-py3-none-any.whl").touch()
            (typing / "mypy-2.5.0-test-tag.whl").touch()
            gate.merge_typing_wheels(runtime, typing)
            self.assertEqual({path.name for path in runtime.iterdir()}, {
                "typing_extensions-4.16.0-py3-none-any.whl", "mypy-2.5.0-test-tag.whl",
            })

    def test_admit_enforces_owner_dispatch_before_receipt_or_external_lookup(self):
        stable = {**_IDENTITY, "version": "1.0.2", "tag": "v1.0.2"}
        with (
            tempfile.TemporaryDirectory() as d,
            patch.object(gate, "identity", return_value=stable),
            patch.object(gate, "require_clean_worktree") as clean,
            patch.object(gate, "require_unpublished") as unpublished,
            patch.dict(gate.os.environ, _ENV, clear=True),
        ):
            out = Path(d) / "admission"
            argv = ["admit", "--gate-dir", str(out), "--sha", stable["sha"], "--version", stable["version"]]
            with self.assertRaisesRegex(SystemExit, "owner"):
                gate.main(argv)
            self.assertFalse(out.exists())
            clean.assert_not_called()
            unpublished.assert_not_called()
            gate.os.environ["GITHUB_ACTOR"] = "AmirMohamadTalebi"
            gate.main(argv)
            self.assertEqual((out / "admission.json").read_bytes(), gate.encode(stable))
            clean.assert_called_once_with()
            unpublished.assert_called_once_with("1.0.2")

    def test_workflow_stages_only_once_and_checks_same_run_artifact_under_read_only_permissions(self):
        text = (gate.ROOT / gate.WORKFLOW).read_text(encoding="utf-8")
        self.assertIn("permissions:\n  contents: read", text)
        self.assertNotIn("id-token:", text)
        self.assertNotIn("publish-pypi", text)
        self.assertNotIn("environment: pypi", text)
        self.assertEqual(text.count("canonical_candidate_gate.py admit "), 1)
        self.assertEqual(text.count("canonical_candidate_gate.py build "), 1)
        self.assertEqual(text.count("canonical_candidate_gate.py check "), 1)
        self.assertIn("needs: canonical", text)
        self.assertIn("artifact-ids: ${{ needs.canonical.outputs.artifact_id }}", text)
        self.assertIn("digest-mismatch: error", text)
        self.assertIn("CANONICAL_MANIFEST_SHA: ${{ needs.canonical.outputs.manifest_sha }}", text)
        for os_name, version in (("ubuntu-latest", "3.11"), ("ubuntu-latest", "3.12"),
                                 ("ubuntu-latest", "3.13"), ("windows-latest", "3.12")):
            self.assertIn(f"{{os: {os_name}, python: '{version}'}}", text)
