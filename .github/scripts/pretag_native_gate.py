"""Run the original exact-byte matrix on an isolated, untagged diagnostic branch.

A successful preflight is not an admission to publish. Its manifest deliberately
cannot satisfy the official canonical/main/tag release identity.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tomllib

import canonical_candidate_gate as canonical
from ci_test_gate import require_clean_worktree, validate_checkout, validate_dispatch

VERSION = "1.0.2"
REF = "refs/heads/release-preflight/after-held-v1.0.1"
WORKFLOW = ".github/workflows/tests.yml"
OWNER = "amirmohamadtalebi"
REPOSITORY_ID = "1506919109"
HELD_TAGS = {
    "v1.0.0": "b71d9a70eede68198ad33ddbc9720efdc776f0dd",
    "v1.0.1": "03baefc86c87580ef98bd1b82dade2518febe651",
}
PROSPECTIVE_TREE = "167a9ca7674049643ef9964f2daa0cba736fa4b7"
TYPING_FIX_TREE = "b6876468ecc67da736a1318477e664c82f4de46b"
PREFLIGHT_PATHS = {
    ".github/workflows/tests.yml",
    ".github/scripts/pretag_native_gate.py",
    ".github/scripts/test_pretag_native_gate.py",
}


def git_output(*args):
    return subprocess.check_output(
        ["git", "--no-replace-objects", *args],
        cwd=canonical.ROOT, timeout=30,
    )


def identity(environment, sha, version):
    """Bind only an exact, owner-dispatched, fresh branch-only child."""
    require = canonical.require
    require(type(version) is str and version == VERSION,
            "Only the exact prospective diagnostic version is admitted.")
    canonical.exact_candidate_version(version)
    require(type(sha) is str and canonical.SHA.fullmatch(sha)
            and canonical.SHA.fullmatch(PROSPECTIVE_TREE)
            and sha not in HELD_TAGS.values(),
            "Expected an exact diagnostic child of the reviewed prospective source.")
    validate_dispatch(environment, sha)
    require(
        environment.get("GITHUB_REF") == REF
        and environment.get("GITHUB_WORKFLOW_REF") == f"{canonical.REPO}/{WORKFLOW}@{REF}"
        and environment.get("GITHUB_WORKFLOW_SHA") == sha
        and environment.get("GITHUB_REPOSITORY_ID") == REPOSITORY_ID
        and environment.get("GITHUB_ACTOR", "").casefold() == OWNER
        and environment.get("GITHUB_TRIGGERING_ACTOR", "").casefold() == OWNER,
        "Pre-tag diagnosis requires the owner's exact fresh isolated branch dispatch.",
    )
    run = environment.get("GITHUB_RUN_ID", "")
    require(re.fullmatch(r"[1-9][0-9]{0,19}", run), "Missing pre-tag workflow run ID.")
    project = tomllib.loads((canonical.ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    validate_checkout(canonical.git("HEAD"), project, sha, version)
    # A connector-created Git commit may have different metadata from its
    # reviewed local twin. Bind the entire exact prospective tree, require
    # one actual parent, and retain that parent's actual SHA in the receipt.
    parent = git_output("show", "-s", "--format=%P", sha).strip().decode("ascii")
    require(canonical.SHA.fullmatch(parent) and parent != sha and parent not in HELD_TAGS.values(),
            "The preflight commit must have a single prospective source parent.")
    require(canonical.git(f"{parent}^{{tree}}") == PROSPECTIVE_TREE,
            "The prospective parent tree differs from the reviewed source.")
    # A connector may combine the approved typing fix and version-only
    # changes into one content-identical child of the held source. The
    # original local development history may retain the exact intermediate
    # typing-fix tree. No other parent/merge/history shape is admissible.
    previous = git_output("show", "-s", "--format=%P", parent).strip().decode("ascii")
    held = HELD_TAGS["v1.0.1"]
    require(canonical.SHA.fullmatch(previous),
            "The prospective source must also have a single parent.")
    if previous != held:
        require(previous not in HELD_TAGS.values()
                and canonical.git(f"{previous}^{{tree}}") == TYPING_FIX_TREE
                and git_output("show", "-s", "--format=%P", previous).strip() == held.encode("ascii"),
                "The prospective source does not have the exact reviewed two-commit or direct lineage.")
    changed = git_output("diff", "--name-only", "--no-renames", "-z", parent, sha, "--")
    require(changed.endswith(b"\0")
            and set(changed[:-1].decode("ascii").split("\0")) == PREFLIGHT_PATHS,
            "The diagnostic child contains changes outside the exact preflight tooling.")
    for tag, expected_sha in HELD_TAGS.items():
        require(canonical.git(f"refs/tags/{tag}^{{commit}}") == expected_sha,
                "An existing held tag no longer identifies its original source.")
    require(not git_output("tag", "--points-at", sha).strip()
            and not git_output("tag", "--points-at", parent).strip(),
            "Neither a pre-tag diagnostic commit nor its prospective parent may bear a release tag.")
    require(subprocess.run(
        ["git", "--no-replace-objects", "merge-base", "--is-ancestor",
         HELD_TAGS["v1.0.1"], parent],
        cwd=canonical.ROOT, timeout=30, check=False,
    ).returncode == 0, "The prospective source does not descend from the held prior version.")
    return {
        "purpose": "pretag-only", "repo": canonical.REPO, "ref": REF,
        "sha": sha, "tree": canonical.git("HEAD^{tree}"), "tag": None,
        "version": version, "run_id": run, "attempt": 1,
        "prospective_sha": parent,
        "prospective_tree": PROSPECTIVE_TREE,
        "held_tags": dict(HELD_TAGS),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("admit", "build", "check"))
    parser.add_argument("--gate-dir", type=Path, required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--manifest-sha")
    parser.add_argument("--wheelhouse", type=Path, help="use a reviewed local wheel cache if supplied")
    args = parser.parse_args(argv)
    expected = identity(os.environ, args.sha, args.version)
    gate = args.gate_dir.absolute()
    if args.operation == "admit":
        require_clean_worktree()
        # No publication admission or public-version reservation occurs here.
        gate.mkdir()
        with (gate / "admission.json").open("xb") as file:
            file.write(canonical.encode(expected))
    elif args.operation == "build":
        canonical.require((gate / "admission.json").read_bytes() == canonical.encode(expected),
                          "Diagnostic build has no matching owner admission receipt.")
        digest = canonical.freeze(gate / "artifact", expected, wheelhouse=args.wheelhouse)
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            output.write(f"manifest_sha={digest}\n")
    else:
        canonical.check(gate / "artifact", args.manifest_sha, expected, wheelhouse=args.wheelhouse)
        print(f"Nonpublishing pre-tag diagnostic only: {args.manifest_sha}.", flush=True)


if __name__ == "__main__":
    try:
        main()
    except canonical.CandidateGateError as error:
        raise SystemExit(str(error)) from None
    except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError):
        raise SystemExit("Pre-tag diagnostic failed; inspect the failed step and artifact receipts.") from None
