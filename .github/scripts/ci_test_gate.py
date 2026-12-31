"""Fail closed before any hosted SDK or release checks."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib


def validate_dispatch(environment, expected_sha, *, release=False):
    # The maintainer authorizes each new release after the accepted milestone.
    # This gate verifies the dispatch; it cannot infer the private QA ledger.
    # There is intentionally no calendar or catch-up release schedule.
    if (environment.get("GITHUB_EVENT_NAME") != "workflow_dispatch"
            or environment.get("GITHUB_REPOSITORY") != "AmirMohamadTalebi/Batoon"
            or not environment.get("GITHUB_REF", "").startswith("refs/heads/")):
        raise SystemExit("Only a manual branch dispatch in the official repository may run these checks.")
    if release and (
        environment.get("GITHUB_REF") != "refs/heads/main"
        or environment.get("GITHUB_ACTOR", "").casefold() != "amirmohamadtalebi"
    ):
        raise SystemExit("Canonical release admission requires the repository owner's manual main dispatch.")
    if environment.get("GITHUB_RUN_ATTEMPT") != "1":
        raise SystemExit("Start a fresh candidate dispatch; rerunning an earlier run is not allowed.")
    if not re.fullmatch(r"[0-9a-f]{40}", expected_sha) or expected_sha != environment.get("GITHUB_SHA"):
        raise SystemExit("The required full candidate SHA must exactly match the workflow dispatch commit.")


def validate_checkout(head, project, expected_sha, expected_version):
    if head != expected_sha:
        raise SystemExit("The checkout is not the exact candidate commit.")
    if not expected_version or (project.get("name"), project.get("version")) != ("batoon", expected_version):
        raise SystemExit("The expected package version does not match the candidate checkout.")


def require_clean_worktree():
    # HEAD alone does not establish that the source/packaging steps will see
    # the candidate's bytes. Ignored build output and bytecode can affect them
    # too; a fresh hosted checkout must not contain either kind of residue.
    status = subprocess.check_output([
        "git", "--no-optional-locks", "status", "--porcelain=v1", "-z",
        "--untracked-files=all", "--ignored=matching", "--ignore-submodules=none",
    ])
    if status:
        raise SystemExit("The candidate checkout has local changes or leftover files; use a clean checkout.")


def main(expected_sha, expected_version):
    validate_dispatch(os.environ, expected_sha)
    head = subprocess.check_output(["git", "rev-parse", "--verify", "HEAD"], text=True).strip()
    require_clean_worktree()
    project = tomllib.loads(Path("pyproject.toml").read_text(encoding="utf-8"))["project"]
    validate_checkout(head, project, expected_sha, expected_version)
    print(f"Admitted exact candidate {expected_sha} for the authorized candidate check.", flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Expected full candidate SHA and exact package version.")
    main(sys.argv[1], sys.argv[2])
