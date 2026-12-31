"""Offline exact held-artifact recovery contracts; no network or credentials."""
from io import BytesIO
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import canonical_recovery_gate as gate


SHA = "a" * 40
ENV = {
    "GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_REPOSITORY": gate.REPO,
    "GITHUB_REF": "refs/heads/" + gate.BRANCH,
    "GITHUB_WORKFLOW_REF": f"{gate.REPO}/{gate.WORKFLOW}@refs/heads/{gate.BRANCH}",
    "GITHUB_ACTOR": "AmirMohamadTalebi", "GITHUB_RUN_ATTEMPT": "1",
    "GITHUB_SHA": SHA, "GITHUB_RUN_ID": "7",
}


def original():
    return {
        "/git/ref/heads/main": {"object": {"sha": gate.SOURCE, "type": "commit"}},
        "/git/ref/tags/" + gate.TAG: {"object": {"sha": gate.SOURCE, "type": "commit"}},
        f"/actions/runs/{gate.RUN}": {
            "id": gate.RUN, "workflow_id": gate.WORKFLOW_ID, "path": gate.WORKFLOW, "run_attempt": 1,
            "event": "workflow_dispatch", "head_sha": gate.SOURCE, "head_branch": "main",
            "repository": {"id": gate.REPO_ID}, "head_repository": {"id": gate.REPO_ID},
            "actor": {"login": "AmirMohamadTalebi"}, "status": "completed", "conclusion": "failure",
        },
        f"/actions/runs/{gate.RUN}/attempts/1/jobs?per_page=100": {
            "total_count": len(gate.JOBS),
            "jobs": [{"id": jid, "name": name, "conclusion": conclusion, "status": "completed",
                      "run_id": gate.RUN, "run_attempt": 1, "head_sha": gate.SOURCE}
                     for jid, (name, conclusion) in gate.JOBS.items()],
        },
        f"/actions/artifacts/{gate.ARTIFACT}": {
            "id": gate.ARTIFACT, "name": gate.ARTIFACT_NAME, "size_in_bytes": gate.ARTIFACT_BYTES,
            "digest": "sha256:" + gate.ARTIFACT_SHA, "expired": False,
            "workflow_run": {"id": gate.RUN, "repository_id": gate.REPO_ID,
                             "head_repository_id": gate.REPO_ID, "head_branch": "main",
                             "head_sha": gate.SOURCE},
        },
    }


class RecoveryContracts(unittest.TestCase):
    def test_fresh_owner_branch_exact_parent_tag_tree_and_paths(self):
        outputs = [SHA, SHA + " " + gate.SOURCE, gate.TREE, gate.SOURCE,
                   "\n".join(sorted(gate.CHANGED)), ""]
        with patch.object(gate, "git", side_effect=outputs):
            self.assertEqual(gate.verify_dispatch(ENV), (SHA, "7"))
        for field, bad in (
            ("GITHUB_EVENT_NAME", "schedule"), ("GITHUB_REPOSITORY", "other/Batoon"),
            ("GITHUB_REF", "refs/heads/main"), ("GITHUB_WORKFLOW_REF", "other"),
            ("GITHUB_ACTOR", "not-owner"), ("GITHUB_RUN_ATTEMPT", "2"),
            ("GITHUB_SHA", "a"), ("GITHUB_RUN_ID", str(gate.RUN)),
        ):
            with self.subTest(field=field), patch.object(gate, "git") as git:
                with self.assertRaises(gate.RecoveryError):
                    gate.verify_dispatch({**ENV, field: bad})
                git.assert_not_called()
        for index, bad in enumerate(("b"*40, SHA + " " + "b"*40, "c"*40, "d"*40,
                                     "batoon/client.py", "?? rogue")):
            altered = outputs.copy()
            altered[index] = bad
            with self.subTest(index=index), patch.object(gate, "git", side_effect=altered):
                with self.assertRaises(gate.RecoveryError):
                    gate.verify_dispatch(ENV)

    def test_authenticated_original_evidence_requires_exact_failure_and_successes(self):
        gate.verify_origin(original().__getitem__)
        for path, field, value in (
            ("/git/ref/heads/main", "object", {"type":"commit","sha":"a"*40}),
            ("/git/ref/tags/" + gate.TAG, "object", {"type":"tag","sha":gate.SOURCE}),
            (f"/actions/runs/{gate.RUN}", "run_attempt", 2),
            (f"/actions/runs/{gate.RUN}", "head_sha", "b"*40),
            (f"/actions/runs/{gate.RUN}", "workflow_id", 9),
            (f"/actions/runs/{gate.RUN}", "path", "wrong"),
            (f"/actions/runs/{gate.RUN}", "conclusion", "success"),
            (f"/actions/runs/{gate.RUN}", "actor", {"login":"other"}),
            (f"/actions/artifacts/{gate.ARTIFACT}", "id", 3),
            (f"/actions/artifacts/{gate.ARTIFACT}", "expired", True),
            (f"/actions/artifacts/{gate.ARTIFACT}", "digest", "sha256:"+"0"*64),
            (f"/actions/artifacts/{gate.ARTIFACT}", "size_in_bytes", 1),
        ):
            fixture = original()
            fixture[path][field] = value
            with self.subTest(path=path, field=field), self.assertRaises(gate.RecoveryError):
                gate.verify_origin(fixture.__getitem__)
        path=f"/actions/runs/{gate.RUN}/attempts/1/jobs?per_page=100"
        for mutate in (
            lambda j:j.pop(),
            lambda j:j[0].update(conclusion="failure"),
            lambda j:j[1].update(status="queued"),
            lambda j:j[1].update(id=j[0]["id"]),
            lambda j:j[1].update(head_sha="0"*40),
            lambda j:j[1].update(run_id=8),
            lambda j:j[1].update(run_attempt=2),
        ):
            fixture=original()
            mutate(fixture[path]["jobs"])
            with self.assertRaises(gate.RecoveryError):
                gate.verify_origin(fixture.__getitem__)

    def test_artifact_root_symlink_rejected_before_resolution(self):
        with tempfile.TemporaryDirectory() as d, (
            patch.object(Path, "is_symlink", return_value=True)
        ), patch.object(Path, "resolve", side_effect=AssertionError("must reject before resolution")), (
            patch.object(gate, "handoff")
        ) as handoff:
            with self.assertRaisesRegex(gate.RecoveryError, "regular artifact directory"):
                gate.verify_retained(Path(d))
            handoff.assert_not_called()

    def test_archived_verifier_uses_exact_original_source_and_strips_actions_tokens(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)
            archive=out/"tracked.tar"
            filename=".github/scripts/canonical_candidate_gate.py"
            with tarfile.open(archive, "w", format=tarfile.PAX_FORMAT,
                              pax_headers={"comment":gate.SOURCE}) as tar:
                data=b"# exact archived checker test fixture\n"
                member=tarfile.TarInfo(filename); member.size=len(data)
                tar.addfile(member,BytesIO(data))
            pinned={"tracked.tar":{"size":gate.TRACKED_BYTES,"sha256":gate.TRACKED_SHA}}
            component=out/"alias component"
            component.mkdir()
            alias=component/".."
            canonical_temp=alias.resolve(strict=True)
            self.assertEqual(canonical_temp,out.resolve(strict=True))
            commands = []
            def launch(args, **kwargs):
                commands.append(args)
                self.assertNotIn("GH_TOKEN",kwargs["env"])
                self.assertNotIn("GITHUB_TOKEN",kwargs["env"])
                for name in ("TEMP", "TMP", "TMPDIR"):
                    self.assertEqual(kwargs["env"][name],str(canonical_temp))
                self.assertNotIn("temp",kwargs["env"])
                self.assertEqual(kwargs["cwd"],kwargs["cwd"].resolve(strict=True))
                self.assertEqual(kwargs["cwd"].parent,canonical_temp)
                if "-m" in args:
                    self.assertEqual(args[3:7], ["-m", "unittest", "discover", "-s"])
                    checker = Path(args[7])
                else:
                    checker = Path(args[5])
                    self.assertEqual(args[6:8], [str(out.resolve(strict=True)), gate.MANIFEST_SHA])
                self.assertEqual((checker/"canonical_candidate_gate.py").read_bytes(), data)
                self.assertEqual(checker, kwargs["cwd"]/".github"/"scripts")
            with (
                patch.object(gate,"handoff",return_value=pinned) as handoff,
                patch.object(gate.subprocess,"run",side_effect=launch),
                patch.object(gate.tempfile,"gettempdir",return_value=str(alias)),
                patch.dict(gate.os.environ,{"GH_TOKEN":"synthetic", "GITHUB_TOKEN":"synthetic",
                                            "TEMP":"synthetic", "TMP":"old", "TMPDIR":"old",
                                            "temp":"alias"}),
            ):
                gate.verify_retained(alias)
                self.assertEqual(handoff.call_count,2)
                self.assertEqual(len(commands),2)
                self.assertIn("-m",commands[0])
                self.assertIn("-c",commands[1])
            with patch.object(gate,"handoff",return_value={"tracked.tar":{"size":1,"sha256":"0"*64}}):
                with self.assertRaises(gate.RecoveryError):
                    gate.verify_retained(out)


if __name__ == "__main__":
    unittest.main()
