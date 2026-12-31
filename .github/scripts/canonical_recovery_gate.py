"""One held-release verification: consume the original official artifact, never rebuild."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile
import tempfile
from urllib.request import HTTPRedirectHandler, Request, build_opener

from canonical_candidate_gate import handoff
from sdist_smoke import regular_files

ROOT = Path(__file__).resolve().parents[2]
REPO = "AmirMohamadTalebi/Batoon"
REPO_ID = 1506919109
OWNER = "amirmohamadtalebi"
WORKFLOW = ".github/workflows/canonical-candidate.yml"
BRANCH = "release-verification/1.0.0-run52980489645-r3"
SOURCE = "b71d9a70eede68198ad33ddbc9720efdc776f0dd"
TREE = "c42c8d396cbabe2ba89b534d8d37f998d9b5824e"
TAG = "v1.0.0"
RUN = 52980489645
WORKFLOW_ID = 475731090
ARTIFACT = 18336885139
ARTIFACT_NAME = "canonical-batoon-52980489645-1"
ARTIFACT_BYTES = 7144229
ARTIFACT_SHA = "eea4770981f5823f3fd295dafe7da22e15fc3258e60470eb1a890b4adf0eeb67"
MANIFEST_SHA = "6062e4ca0c37833efe977ef011a03fb5eac9c93b5bad771b3b6ecc398b62e323"
TRACKED_SHA = "ffb23b82260e8f9e413074cc3a358fcbcaf0258057f1216c2e020e3361ad0487"
TRACKED_BYTES = 5079040
EXPECTED = {"repo": REPO, "ref": "refs/heads/main", "sha": SOURCE, "tree": TREE,
            "tag": TAG, "version": "1.0.0", "run_id": str(RUN), "attempt": 1}
JOBS = {
    164038194531: ("canonical", "success"),
    164038461906: ("Exact retained artifacts / ubuntu-latest / CPython 3.11", "success"),
    164038461909: ("Exact retained artifacts / windows-latest / CPython 3.12", "failure"),
    164038461949: ("Exact retained artifacts / ubuntu-latest / CPython 3.13", "success"),
    164038461978: ("Exact retained artifacts / ubuntu-latest / CPython 3.12", "success"),
}
CHANGED = {
    WORKFLOW, ".github/scripts/canonical_recovery_gate.py",
    ".github/scripts/test_canonical_recovery_gate.py",
}
MAX_RESPONSE = 4 * 1024 * 1024


class RecoveryError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise RecoveryError(message)


def git(*args):
    return subprocess.check_output(
        ["git", "--no-replace-objects", *args], cwd=ROOT, text=True,
        encoding="ascii", timeout=30,
    ).strip()


def verify_dispatch(env):
    sha = env.get("GITHUB_SHA", "")
    run = env.get("GITHUB_RUN_ID", "")
    require(
        env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
        and env.get("GITHUB_REPOSITORY") == REPO
        and env.get("GITHUB_REF") == "refs/heads/" + BRANCH
        and env.get("GITHUB_WORKFLOW_REF") == f"{REPO}/{WORKFLOW}@refs/heads/{BRANCH}"
        and env.get("GITHUB_ACTOR", "").casefold() == OWNER
        and env.get("GITHUB_RUN_ATTEMPT") == "1"
        and re.fullmatch(r"[0-9a-f]{40}", sha)
        and re.fullmatch(r"[1-9][0-9]{0,19}", run) and run != str(RUN),
        "Expected fresh owner-manual verification on the exact recovery branch.",
    )
    require(git("rev-parse", "--verify", "HEAD") == sha
            and git("rev-list", "--parents", "-n", "1", "HEAD").split() == [sha, SOURCE]
            and git("rev-parse", "--verify", SOURCE + "^{tree}") == TREE
            and git("rev-parse", "--verify", "refs/tags/" + TAG + "^{commit}") == SOURCE,
            "Recovery branch does not preserve the exact accepted source/tag.")
    require(set(git("diff", "--name-only", SOURCE, sha).splitlines()) == CHANGED,
            "Recovery branch must change only its exact verification workflow and scripts.")
    require(not git("status", "--porcelain=v1", "--untracked-files=all", "--ignored=matching",
                    "--ignore-submodules=none"), "Recovery checkout must be clean.")
    return sha, run


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def api_get(path):
    # Credentials belong only to the same official GitHub API origin; no
    # redirects or user-selected endpoints. Never print response bodies.
    request = Request("https://api.github.com/repos/" + REPO + path, headers={
        "Authorization": "Bearer " + os.environ["GH_TOKEN"],
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "Batoon-retained-recovery",
    })
    with build_opener(NoRedirect()).open(request, timeout=30) as response:
        require(response.status == 200, "Could not verify original official Actions evidence.")
        data = response.read(MAX_RESPONSE + 1)
    require(len(data) <= MAX_RESPONSE, "Original Actions evidence exceeds bounded metadata size.")
    return json.loads(data)


def verify_origin(get=api_get):
    main = get("/git/ref/heads/main").get("object", {})
    tag = get("/git/ref/tags/" + TAG).get("object", {})
    require(main.get("sha") == SOURCE and main.get("type") == "commit"
            and tag.get("type") == "commit" and tag.get("sha") == SOURCE,
            "Official main or the original lightweight tag changed.")
    run = get(f"/actions/runs/{RUN}")
    require(
        run.get("id") == RUN and run.get("workflow_id") == WORKFLOW_ID
        and run.get("path") == WORKFLOW
        and run.get("run_attempt") == 1 and run.get("event") == "workflow_dispatch"
        and run.get("head_sha") == SOURCE and run.get("head_branch") == "main"
        and run.get("repository", {}).get("id") == REPO_ID
        and run.get("head_repository", {}).get("id") == REPO_ID
        and run.get("actor", {}).get("login", "").casefold() == OWNER
        and run.get("status") == "completed" and run.get("conclusion") == "failure",
        "Original canonical run identity or known failed result differs.",
    )
    records = get(f"/actions/runs/{RUN}/attempts/1/jobs?per_page=100")
    jobs = records.get("jobs")
    require(type(jobs) is list and records.get("total_count") == len(JOBS)
            and len(jobs) == len(JOBS), "Original job inventory differs.")
    seen = {}
    for job in jobs:
        job_id = job.get("id")
        require(type(job_id) is int and job_id not in seen
                and job.get("status") == "completed"
                and job.get("run_id") == RUN and job.get("run_attempt") == 1
                and job.get("head_sha") == SOURCE,
                "Original job identity or completion differs.")
        seen[job_id] = (job.get("name"), job.get("conclusion"))
    require(seen == JOBS, "Original builder/Linux outcomes or held Windows result differs.")
    artifact = get(f"/actions/artifacts/{ARTIFACT}")
    source = artifact.get("workflow_run", {})
    require(
        artifact.get("id") == ARTIFACT and artifact.get("name") == ARTIFACT_NAME
        and artifact.get("size_in_bytes") == ARTIFACT_BYTES
        and artifact.get("digest") == "sha256:" + ARTIFACT_SHA
        and artifact.get("expired") is False and source.get("id") == RUN
        and source.get("repository_id") == REPO_ID and source.get("head_repository_id") == REPO_ID
        and source.get("head_branch") == "main" and source.get("head_sha") == SOURCE,
        "Original canonical artifact evidence differs or expired.",
    )


def verify_retained(out, *, wheelhouse=None):
    # The original inventory rejects a symlink artifact root. Preserve that
    # check before resolving aliases for the child's working paths.
    require(out.is_dir() and not out.is_symlink(), "Expected one regular artifact directory.")
    out = out.resolve(strict=True)
    # Windows TEMP may use an 8.3 alias (e.g. RUNNER~1). Canonicalize the
    # existing root before creating either the archived verifier or child
    # checker scratch. Otherwise the exact original source-containment check
    # compares a resolved import against an aliased cwd. Do not modify the
    # original checker or weaken its source-path assertion.
    canonical_temp = Path(tempfile.gettempdir()).resolve(strict=True)
    require(canonical_temp.is_dir(), "Expected a canonical existing temporary directory.")
    records = handoff(out, MANIFEST_SHA, EXPECTED)
    require(records["tracked.tar"] == {"size": TRACKED_BYTES, "sha256": TRACKED_SHA},
            "Original tracked archive differs.")
    # Import all original checker modules from the authenticated archive, not
    # a Windows text-converted checkout. No normalization or relaxed license
    # comparison, and no new package build is performed.
    with tempfile.TemporaryDirectory(prefix="Batoon original verifier ", dir=canonical_temp) as directory:
        source = Path(directory).resolve(strict=True)
        with tarfile.open(out / "tracked.tar") as archive:
            regular_files(archive)
            require(archive.pax_headers.get("comment") == SOURCE,
                    "Tracked source archive identifies another commit.")
            archive.extractall(source, filter="data")
        checker = source / ".github" / "scripts"
        code = (
            "from pathlib import Path; import json,sys; "
            "sys.path.insert(0,sys.argv[1]); "
            "from canonical_candidate_gate import check; "
            "extra={'wheelhouse':Path(sys.argv[5])} if len(sys.argv)>5 else {}; "
            "check(Path(sys.argv[2]),sys.argv[3],json.loads(sys.argv[4]),**extra)"
        )
        command = [sys.executable, "-I", "-B", "-c", code, str(checker),
                   str(out), MANIFEST_SHA, json.dumps(EXPECTED)]
        if wheelhouse is not None:
            # Local offline QA uses the approved cached wheels; the hosted
            # CLI deliberately does not expose this override.
            command.append(str(wheelhouse.resolve(strict=True)))
        clean = {name: value for name, value in os.environ.items()
                 if name.upper() not in {"GH_TOKEN", "GITHUB_TOKEN", "ACTIONS_RUNTIME_TOKEN",
                                        "ACTIONS_ID_TOKEN_REQUEST_TOKEN", "ACTIONS_ID_TOKEN_REQUEST_URL",
                                        "TEMP", "TMP", "TMPDIR"}}
        clean.update(TEMP=str(canonical_temp), TMP=str(canonical_temp), TMPDIR=str(canonical_temp))
        # The branch-only workflow intentionally differs from the original
        # workflow contract. Run all original helper tests from the exact
        # archived source, where that original workflow is also unchanged.
        subprocess.run([sys.executable, "-I", "-B", "-m", "unittest", "discover",
                        "-s", str(checker), "-q"], cwd=source, env=clean, check=True, timeout=120)
        subprocess.run(command, cwd=source, env=clean, check=True, timeout=1200)
    handoff(out, MANIFEST_SHA, EXPECTED)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("preflight", "verify"))
    parser.add_argument("--artifact-dir", type=Path)
    args = parser.parse_args(argv)
    sha, run = verify_dispatch(os.environ)
    verify_origin()
    if args.operation == "verify":
        require(args.artifact_dir is not None, "Expected retained artifact directory.")
        verify_retained(args.artifact_dir.absolute())
        verify_origin()
        print(f"Exact held source {SOURCE}; recovery {sha}; run {run}; original artifact {ARTIFACT}; manifest {MANIFEST_SHA} verified.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except RecoveryError as error:
        raise SystemExit(str(error)) from None
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError, tarfile.TarError):
        raise SystemExit("Retained recovery verification could not be completed safely.") from None
