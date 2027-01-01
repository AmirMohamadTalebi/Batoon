"""Build a release candidate once, then exercise those exact retained bytes."""
import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from ci_test_gate import require_clean_worktree, validate_checkout, validate_dispatch


ROOT = Path(__file__).resolve().parents[2]
REPO = "AmirMohamadTalebi/Batoon"
WORKFLOW = ".github/workflows/canonical-candidate.yml"
MANIFEST = "candidate.json"
MAX_BYTES = 64 * 1024 * 1024
SHA = re.compile(r"[0-9a-f]{40}")
DIGEST = re.compile(r"[0-9a-f]{64}")
BETA = re.compile(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}b[1-9][0-9]*")
FIRST_STABLE_VERSION = "1.0.2"
NEXT_STABLE_VERSION = "1.0.3"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class CandidateGateError(ValueError):
    """A path-free gate diagnostic authored by this script."""


def require(check, message):
    if not check:
        raise CandidateGateError(message)


def exact_candidate_version(version):
    # The operator must first approve the exact stable source at the
    # milestone; this syntactic guard does not count SDK changes or accept
    # arbitrary stable versions. The held 1.0.0 and 1.0.1 tags are not admitted here.
    # All existing canonical beta rules remain.
    require(type(version) is str and (BETA.fullmatch(version) or version in (FIRST_STABLE_VERSION, NEXT_STABLE_VERSION)),
            "Expected an exact canonical beta or explicitly approved stable 1.0.2 or 1.0.3 version.")
    return version


def require_unpublished(version, opener=None):
    """Read public exact-version metadata only; ambiguity is not absence."""
    exact_candidate_version(version)
    opener = build_opener(NoRedirect()) if opener is None else opener
    endpoints = (
        f"https://pypi.org/pypi/batoon/{version}/json",
        f"https://api.github.com/repos/{REPO}/releases/tags/v{version}",
    )
    for url in endpoints:
        request = Request(url, headers={"Accept": "application/json", "User-Agent": "Batoon-canonical-candidate"})
        try:
            with opener.open(request, timeout=20):
                raise CandidateGateError("The candidate version already has a public release; do not reuse it.")
        except HTTPError as error:
            status = error.code
            error.close()
            require(status == 404, "Could not confirm that the candidate version is unpublished.")


def git(*args):
    return subprocess.check_output(
        ["git", "--no-replace-objects", "rev-parse", "--verify", *args],
        cwd=ROOT, text=True, encoding="ascii", timeout=30,
    ).strip()


def identity(environment, sha, version):
    exact_candidate_version(version)
    require(
        environment.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
        and environment.get("GITHUB_REPOSITORY") == REPO
        and environment.get("GITHUB_REF") == "refs/heads/main"
        and environment.get("GITHUB_WORKFLOW_REF") == f"{REPO}/{WORKFLOW}@refs/heads/main"
        and environment.get("GITHUB_RUN_ATTEMPT") == "1"
        and environment.get("GITHUB_SHA") == sha and SHA.fullmatch(sha),
        "Canonical gate requires a fresh exact dispatch on official main.",
    )
    run = environment.get("GITHUB_RUN_ID", "")
    require(re.fullmatch(r"[1-9][0-9]{0,19}", run), "Missing canonical workflow run ID.")
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    validate_checkout(git("HEAD"), project, sha, version)
    tag = f"v{version}"
    require(git(f"refs/tags/{tag}^{{commit}}") == sha, "The release tag does not identify the exact candidate.")
    return {"repo": REPO, "ref": "refs/heads/main", "sha": sha, "tree": git("HEAD^{tree}"),
            "tag": tag, "version": version, "run_id": run, "attempt": 1}


def names(version):
    version = exact_candidate_version(version)
    return ("tracked.tar", f"batoon-{version}.tar.gz", f"batoon-{version}-py3-none-any.whl",
            f"batoon-{version}-offline.zip")


def file_record(path):
    require(not path.is_symlink() and path.is_file(), "Only regular retained files are accepted.")
    with path.open("rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        require(0 < size <= MAX_BYTES, "Retained file is outside the accepted size range.")
        digest = file_digest(stream, "sha256").hexdigest()
    return {"size": size, "sha256": digest}


def encode(value):
    return (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def require_inventory(root, expected_names):
    require(root.is_dir() and not root.is_symlink(), "Expected one regular artifact directory.")
    require({entry.name for entry in root.iterdir()} == set(expected_names),
            "Unexpected or missing file in the canonical artifact.")


def handoff(root, expected_digest, expected_identity):
    require(type(expected_digest) is str and DIGEST.fullmatch(expected_digest), "Missing canonical manifest hash.")
    expected_names = names(expected_identity["version"])
    require_inventory(root, (*expected_names, MANIFEST))
    manifest = root / MANIFEST
    require(not manifest.is_symlink() and manifest.is_file() and 0 < manifest.stat().st_size <= 4096,
            "Invalid canonical manifest size or file type.")
    data = manifest.read_bytes()
    require(sha256(data).hexdigest() == expected_digest, "Canonical manifest digest differs.")
    recorded = json.loads(data)
    require(type(recorded) is dict and set(recorded) == {"identity", "files"} and encode(recorded) == data,
            "Unexpected canonical manifest shape.")
    require(encode(recorded["identity"]) == encode(expected_identity),
            "Canonical artifact belongs to another dispatch or source.")
    observed = {name: file_record(root / name) for name in expected_names}
    require(encode(recorded["files"]) == encode(observed), "A retained package changed or is incomplete.")
    return observed


def freeze(out, expected_identity, *, wheelhouse=None):
    from offline_bundle_smoke import retain_verified_zip, smoke as offline_smoke
    from sdist_smoke import smoke as sdist_smoke
    from wheel_smoke import clean_environment

    tracked, sdist, wheel, offline = names(expected_identity["version"])
    out.mkdir()
    with tempfile.TemporaryDirectory(prefix="Batoon canonical build ") as directory:
        scratch = Path(directory)
        keep, work = scratch / "kept", scratch / "build"
        keep.mkdir()
        work.mkdir()
        sdist_smoke(work, keep, expected_commit=expected_identity["sha"])
        kept, = keep.iterdir()
        require_inventory(kept, (tracked, sdist, wheel, "SHA256SUMS"))
        staged = {name: file_record(kept / name) for name in (tracked, sdist, wheel)}
        manifest = kept / "SHA256SUMS"
        require(file_record(manifest)["size"] <= 4096 and manifest.read_bytes() == "".join(
            f"{record['sha256']}  {name}\n" for name, record in sorted(staged.items())
        ).encode("ascii"), "Tracked source or package differs from the official sdist smoke receipt.")
        for name in (tracked, sdist, wheel):
            recorded = staged[name]
            shutil.copyfile(kept / name, out / name)
            require(file_record(out / name) == recorded, "Package changed when copied into handoff.")
        subprocess.run(
            [sys.executable, "-I", "-m", "twine", "check", "--strict", str(out / sdist), str(out / wheel)],
            cwd=scratch, env=clean_environment(), check=True, timeout=120,
        )
        wheel_hash = staged[wheel]["sha256"]
        zip_scratch = scratch / "zip-smoke"
        zip_scratch.mkdir()
        built_zip, zip_hash = offline_smoke(zip_scratch, out / wheel, wheelhouse,
                                            expected_wheel_sha256=wheel_hash)
        retain_verified_zip(built_zip, out / offline, zip_hash)
        zip_record = file_record(out / offline)
        require(zip_record["sha256"] == zip_hash, "Retained ZIP hash differs from smoke proof.")
        require(all(file_record(out / name) == record for name, record in staged.items()),
                "A canonical file changed after the verified build.")
    payload = encode({"identity": expected_identity, "files": {**staged, offline: zip_record}})
    with (out / MANIFEST).open("xb") as receipt:
        receipt.write(payload)
    digest = sha256(payload).hexdigest()
    handoff(out, digest, expected_identity)
    return digest


def merge_typing_wheels(runtime, typing):
    """Do not let a type tool's transitives replace hash-locked runtime wheels."""
    present = {file.name.split("-", 1)[0].lower() for file in runtime.glob("*.whl")}
    for file in typing.iterdir():
        require(not file.is_symlink() and file.is_file() and file.suffix == ".whl", "Invalid typing wheel file.")
        if file.name.split("-", 1)[0].lower() not in present:
            shutil.copyfile(file, runtime / file.name)


def check(out, digest, expected_identity, *, wheelhouse=None):
    from offline_bundle_smoke import canonical_temp_environment, smoke_retained_zip
    from sdist_smoke import tracked_source_digests, verify_sdist
    from wheel_smoke import require_installed_unittest_report

    # The inventory rejects a symlink root before canonical path resolution.
    pinned = handoff(out, digest, expected_identity)
    out = out.resolve(strict=True)
    tracked, sdist, wheel, offline = names(expected_identity["version"])
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    # Windows TEMP can contain an 8.3 alias. Canonicalize every child scratch
    # root and compare resolved paths on both sides of the source import check.
    temp_root = Path(tempfile.gettempdir()).resolve(strict=True)
    env = canonical_temp_environment(temp_root)

    with tempfile.TemporaryDirectory(prefix="Batoon canonical lane ", dir=temp_root) as directory:
        scratch = Path(directory).resolve(strict=True)
        extracted, exact_source = scratch / "from sdist", scratch / "tracked source"
        extracted.mkdir()
        exact_source.mkdir()
        with tarfile.open(out / tracked) as exported, tarfile.open(out / sdist, mode="r:gz") as source:
            expected = tracked_source_digests(exported)
            require(exported.pax_headers.get("comment") == expected_identity["sha"],
                    "Source archive does not identify the admitted commit.")
            verify_sdist(source, sdist.removesuffix(".tar.gz"), expected, expected_version=project["version"],
                         expected_python=project["requires-python"],
                         expected_dependencies=project.get("dependencies", []))
            source.extractall(extracted, filter="data")
            exported.extractall(exact_source, filter="data")

        zip_root = scratch / "zip"
        zip_root.mkdir()
        unpacked = smoke_retained_zip(zip_root, out / offline, pinned[offline]["sha256"], out / wheel,
                                      expected_wheel_sha256=pinned[wheel]["sha256"],
                                      expected_source_root=exact_source,
                                      canonical_temp_root=temp_root)
        python = unpacked / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        source_root = extracted / sdist.removesuffix(".tar.gz")
        subprocess.run(
            [str(python), "-X", "utf8", "-c", "import batoon, pathlib; "
             "assert pathlib.Path(batoon.__file__).resolve().is_relative_to(pathlib.Path.cwd().resolve(strict=True))"],
            cwd=source_root, env=env, check=True, timeout=60,
        )
        result = subprocess.run(
            [str(python), "-X", "utf8", "-m", "unittest", "discover", "-s", "tests", "-q"],
            cwd=source_root, env=env, text=True, encoding="utf-8", capture_output=True, timeout=300,
        )
        require_installed_unittest_report(result)

        typing = scratch / "typing"
        typing.mkdir()
        download = [sys.executable, "-I", "-m", "pip", "download", "--only-binary=:all:", "--dest", str(typing),
                    "-r", str(exact_source / "requirements-types.txt")]
        if wheelhouse is not None:
            download += ["--no-index", "--find-links", str(wheelhouse.absolute())]
        subprocess.run(download, cwd=scratch, env=env, check=True, timeout=180)
        wheelhouse = unpacked / "wheelhouse"
        merge_typing_wheels(wheelhouse, typing)
        require(file_record(wheelhouse / wheel) == pinned[wheel], "Installed suite wheel digest differs.")
        subprocess.run(
            [sys.executable, "-I", str(exact_source / ".github/scripts/wheel_smoke.py"),
             "--type-smoke", "--installed-full-suite", "--wheelhouse", str(wheelhouse)],
            cwd=scratch, env=env, check=True, timeout=540,
        )
    handoff(out, digest, expected_identity)
    print(f"Retained canonical artifacts verified: {digest}; CPython {sys.version_info.major}.{sys.version_info.minor}.",
          flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("admit", "build", "check"))
    parser.add_argument("--gate-dir", type=Path, required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--manifest-sha")
    parser.add_argument("--wheelhouse", type=Path, help="use a reviewed local wheel cache if supplied")
    args = parser.parse_args(argv)
    gate = args.gate_dir.absolute()
    expected_identity = identity(os.environ, args.sha, args.version)
    if args.operation == "admit":
        validate_dispatch(os.environ, args.sha, release=True)
        require_clean_worktree()
        require_unpublished(args.version)
        gate.mkdir()
        with (gate / "admission.json").open("xb") as file:
            file.write(encode(expected_identity))
    elif args.operation == "build":
        require((gate / "admission.json").read_bytes() == encode(expected_identity),
                "Build has no matching authorized admission receipt.")
        digest = freeze(gate / "artifact", expected_identity, wheelhouse=args.wheelhouse)
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            output.write(f"manifest_sha={digest}\n")
    else:
        check(gate / "artifact", args.manifest_sha, expected_identity, wheelhouse=args.wheelhouse)


if __name__ == "__main__":
    try:
        main()
    except CandidateGateError as error:
        raise SystemExit(str(error)) from None
    except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError):
        # Avoid exposing HTTPS response bodies or runner paths as exception repr.
        raise SystemExit("Canonical candidate gate failed; inspect failed step and tested artifact receipts.") from None
