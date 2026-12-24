"""Build and smoke-test an sdist made only from the tracked HEAD export."""
import argparse
from collections import Counter
from email import message_from_bytes
import hashlib
from io import BytesIO
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import tomllib
import unicodedata


REPO = Path(__file__).resolve().parents[2]
_RETENTION_CLEANUP_NOTE = "Could not remove the incomplete local retention directory."
_COMMIT_FIELD = re.compile(r"[0-9a-f]{40}")
_VERSION_FIELD = re.compile(r"[0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?(?:\.post[0-9]+)?(?:\.dev[0-9]+)?")
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{prefix}{digit}" for prefix in ("COM", "LPT") for digit in "123456789¹²³"
}
SOURCE_ROOT_FILES = {
    "LICENSE", "MANIFEST.in", "README.md", "pyproject.toml",
    "requirements-types.txt",
}
BACKEND_FILES = {
    "PKG-INFO", "setup.cfg", "batoon.egg-info/PKG-INFO", "batoon.egg-info/SOURCES.txt",
    "batoon.egg-info/dependency_links.txt", "batoon.egg-info/requires.txt",
    "batoon.egg-info/top_level.txt",
}


def regular_files(archive):
    files = {}
    seen = set()
    nodes = {}
    for member in archive.getmembers():
        name = member.name.rstrip("/") if member.isdir() else member.name
        parts = name.split("/")
        if any(part in {"", ".", ".."} or part.endswith((".", " "))
               or part.partition(".")[0].rstrip(" ").upper() in _WINDOWS_RESERVED
               or any(char in '<>:"\\|?*' or ord(char) < 32 or ord(char) == 127 for char in part)
               for part in parts):
            raise ValueError("Source archive contains an unsafe path.")
        if name in seen or not (member.isfile() or member.isdir()):
            raise ValueError("Source archive contains duplicate or nonregular entries.")
        for index in range(1, len(parts) + 1):
            prefix = "/".join(parts[:index])
            key = unicodedata.normalize("NFC", prefix).casefold()
            node = (prefix, member.isdir() or index < len(parts))
            if nodes.setdefault(key, node) != node:
                raise ValueError("Source archive paths collide on a supported filesystem.")
        seen.add(name)
        if member.isfile():
            files[name] = member
    return files


def tracked_source_digests(archive):
    sources = {}
    for name, member in regular_files(archive).items():
        if name in SOURCE_ROOT_FILES or PurePosixPath(name).parts[0] in {"batoon", "tests"}:
            sources[name] = member_digest(archive, member)
    return sources


def member_digest(archive, member):
    stream = archive.extractfile(member)
    if stream is None:
        raise ValueError("Source archive file could not be read.")
    with stream:
        return hashlib.file_digest(stream, "sha256").digest()


def _check_sdist_metadata(archive, member, expected_version, expected_python, expected_dependencies):
    if member.size > 2 * 1024 * 1024:
        raise ValueError("The sdist metadata is unexpectedly large.")
    stream = archive.extractfile(member)
    if stream is None:
        raise ValueError("The sdist metadata could not be read.")
    with stream:
        metadata = message_from_bytes(stream.read())
    if (metadata.get_all("License-Expression") != ["LicenseRef-Batoon-Use-1.0"]
            or metadata.get_all("License-File") != ["LICENSE"]):
        raise ValueError("The sdist must declare the exact Batoon license expression and file.")
    if (metadata.defects or (expected_version is not None and (
            metadata.get_all("Name") != ["batoon"] or metadata.get_all("Version") != [expected_version]))
            or (expected_python is not None and metadata.get_all("Requires-Python") != [expected_python])):
        raise ValueError("The sdist metadata identity does not match the tracked release.")
    if expected_dependencies is not None:
        # Import only for dependency verification; archive inventory can be read
        # before the rehearsal installs its maintainer tooling.
        from packaging.requirements import InvalidRequirement, Requirement

        try:
            declared = Counter(Requirement(value) for value in expected_dependencies)
            actual = Counter(Requirement(value) for value in metadata.get_all("Requires-Dist", []))
        except (InvalidRequirement, TypeError):
            raise ValueError("The sdist has invalid dependency metadata.") from None
        dynamic = {value.strip().casefold() for value in metadata.get_all("Dynamic", [])}
        if actual != declared or "requires-dist" in dynamic:
            raise ValueError("The sdist direct dependencies do not match the tracked project metadata.")


def verify_sdist(archive, root, tracked, *, expected_version=None, expected_python=None,
                 expected_dependencies=None):
    if expected_version is not None and (not _VERSION_FIELD.fullmatch(expected_version)
                                         or root != f"batoon-{expected_version}"):
        raise ValueError("The sdist root must match the exact expected Batoon version.")
    members = regular_files(archive)
    expected = tracked.keys()
    required = SOURCE_ROOT_FILES | {
        "batoon/__main__.py", "batoon/py.typed", "tests/guide_fixture.py", "tests/fixtures/guide_examples.json",
        "tests/test_cli.py", "tests/typing/consumer.py",
    }
    if not required <= expected:
        raise ValueError("Tracked sources are missing required package or test fixtures.")
    prefix = root + "/"
    if any(not name.startswith(prefix) for name in members):
        raise ValueError("The sdist must contain one named source root.")
    expected_dirs = {parent.as_posix() for name in members for parent in PurePosixPath(name).parents}
    if any(member.isdir() and member.name.rstrip("/") not in expected_dirs for member in archive.getmembers()):
        raise ValueError("The sdist contains an unexpected empty directory.")
    relative = {name.removeprefix(prefix): member for name, member in members.items()}
    if relative.keys() - expected - BACKEND_FILES:
        raise ValueError("The sdist contains unexpected files outside the tracked source allowlist.")
    if (expected | {"PKG-INFO"}) - relative.keys():
        raise ValueError("The sdist omitted required or tracked source files.")
    for name in expected:
        parts = PurePosixPath(name).parts
        if (any(part.startswith(".") for part in parts)
                or PurePosixPath(name).suffix.lower() in {".key", ".pem", ".p12", ".pfx", ".db", ".sqlite", ".sqlite3"}):
            raise ValueError("The sdist contains a forbidden hidden, credential or database file.")
        if member_digest(archive, relative[name]) != tracked[name]:
            raise ValueError("The sdist changed tracked source file contents.")
    _check_sdist_metadata(archive, relative["PKG-INFO"], expected_version, expected_python, expected_dependencies)
    generated = relative.get("batoon.egg-info/PKG-INFO")
    if generated is not None:
        _check_sdist_metadata(archive, generated, expected_version, expected_python, expected_dependencies)
    return len(expected)


def retain_artifacts(parent, artifacts):
    """Keep a new private set only if all three files still match known digests."""
    payloads = {}
    digests = {}
    for path, digest in artifacts:
        if path.is_symlink() or not path.is_file() or path.name in payloads:
            raise ValueError("Retained inputs must be unique regular source and package files.")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("A verified source or package file changed before retention.")
        payloads[path.name] = data
        digests[path.name] = digest
    manifest = "".join(f"{value}  {name}\n" for name, value in sorted(digests.items())).encode("ascii")
    destination = Path(tempfile.mkdtemp(prefix="batoon-verified-", dir=parent))
    try:
        for name, data in (*payloads.items(), ("SHA256SUMS", manifest)):
            path = destination / name
            with path.open("xb") as stream:
                stream.write(data)
            if path.read_bytes() != data:
                raise ValueError("A retained file did not match the exact verified bytes.")
    except BaseException as error:
        try:
            shutil.rmtree(destination)
        except OSError:
            error.add_note(_RETENTION_CLEANUP_NOTE)
        raise
    return destination


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _validate_expected_commit(expected_commit):
    if type(expected_commit) is not str or _COMMIT_FIELD.fullmatch(expected_commit) is None:
        raise ValueError("Expected commit must be a full lowercase 40-character Git SHA.")


def _archive_tracked_source(scratch, expected_commit=None):
    # The optional pin detects a checkout mismatch and never resolves HEAD
    # again when archiving. This is a maintainer provenance check, not a
    # sandbox against concurrent changes to the Git object store or config.
    command = ["git", "archive", "--format=tar", "HEAD"]
    options = {}
    if expected_commit is not None:
        _validate_expected_commit(expected_commit)
        head = subprocess.check_output(
            ["git", "--no-replace-objects", "rev-parse", "--verify", "HEAD"],
            cwd=REPO, stderr=subprocess.DEVNULL, timeout=60,
        ).strip()
        if head != expected_commit.encode("ascii"):
            raise ValueError("The checkout is not the expected source commit.")
        command = ["git", "--no-replace-objects", "archive", "--format=tar", expected_commit]
        options["stderr"] = subprocess.DEVNULL
    export = scratch / "tracked.tar"
    with export.open("wb") as stream:
        subprocess.run(command, cwd=REPO, stdout=stream, check=True, timeout=60, **options)
    return export


def smoke(scratch, keep_artifacts=None, *, expected_commit=None):
    env = {name: value for name, value in os.environ.items()
           if name.upper() not in {"PYTHONPATH", "PYTHONHOME"} and not name.upper().endswith("_BOT_TOKEN")}

    def run(*args):
        subprocess.run([sys.executable, "-I", "-m", *args], cwd=scratch, env=env,
                       check=True, timeout=240)

    export = _archive_tracked_source(scratch, expected_commit)
    export_digest = _digest(export) if keep_artifacts is not None else None
    checkout = scratch / "checkout"
    with tarfile.open(export) as archive:
        tracked = tracked_source_digests(archive)
        # Git exports of commits carry the commit ID in a global PAX comment.
        # getmembers() above has consumed the headers. Check before extraction
        # or build, retaining the original archive bytes unchanged.
        if expected_commit is not None and archive.pax_headers.get("comment") != expected_commit:
            raise ValueError("The tracked source archive does not identify the expected commit.")
        archive.extractall(checkout, filter="data")
    wheel_smoke_source = (checkout / ".github" / "scripts" / "wheel_smoke.py").read_bytes()
    project_metadata = tomllib.loads((checkout / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    expected_version = project_metadata["version"]
    if project_metadata["name"] != "batoon" or not _VERSION_FIELD.fullmatch(expected_version):
        raise ValueError("Expected Batoon's canonical public package name and version.")

    release = scratch / "source archive"
    run("build", "--sdist", "--outdir", str(release), str(checkout))
    root = f"batoon-{expected_version}"
    candidate = release / f"{root}.tar.gz"
    if set(release.iterdir()) != {candidate} or candidate.is_symlink() or not candidate.is_file():
        raise ValueError("Expected only the exact regular Batoon source distribution for this version.")
    sdist_data = candidate.read_bytes()
    sdist_digest = hashlib.sha256(sdist_data).hexdigest()
    print(f"Source distribution SHA-256: {sdist_digest}", flush=True)
    extracted = scratch / "extracted"
    with tarfile.open(fileobj=BytesIO(sdist_data), mode="r:gz") as archive:
        count = verify_sdist(archive, root, tracked, expected_version=expected_version,
                             expected_python=project_metadata["requires-python"],
                             expected_dependencies=project_metadata.get("dependencies", []))
        archive.extractall(extracted, filter="data")
    print(f"Verified tracked source distribution: {count} files plus backend metadata.", flush=True)

    source = extracted / root
    verified = scratch / "verified source archive"
    verified.mkdir()
    sdist = verified / candidate.name
    sdist.write_bytes(sdist_data)
    del sdist_data
    wheelhouse = scratch / "wheelhouse"
    run("pip", "wheel", "--disable-pip-version-check", "--wheel-dir", str(wheelhouse), str(sdist),
        "--requirement", str(source / "requirements-types.txt"))

    if keep_artifacts is not None:
        wheel = wheelhouse / f"batoon-{expected_version}-py3-none-any.whl"
        if wheel.is_symlink() or not wheel.is_file():
            raise ValueError("Missing the exact regular Batoon wheel to smoke and retain.")
        wheel_digest = _digest(wheel)

    # The helper is CI-only, not in the sdist. Put it beside the unpacked sdist
    # fixtures *after* the wheel build, so its strict consumer comes from that sdist.
    # Take the helper itself from the frozen export, not the mutable worktree.
    helper = source / ".github" / "scripts" / "wheel_smoke.py"
    helper.parent.mkdir(parents=True)
    helper.write_bytes(wheel_smoke_source)
    subprocess.run([sys.executable, "-I", str(helper), "--type-smoke", "--wheelhouse", str(wheelhouse)],
                   cwd=scratch, env=env, check=True, timeout=240)
    if keep_artifacts is not None:
        assert export_digest is not None
        retained = retain_artifacts(keep_artifacts, (
            (export, export_digest), (sdist, sdist_digest), (wheel, wheel_digest),
        ))
        print(f"Retained verified source export, sdist and installed wheel: {retained}", flush=True)


# Only the authored, path-free validation messages may reach the CLI summary.
# This script is also loaded with runpy from arbitrary working directories,
# so keep the boundary independent of sibling-script imports.
_SAFE_SDIST_SMOKE_VALUES = frozenset({
    "Source archive contains an unsafe path.",
    "Source archive contains duplicate or nonregular entries.",
    "Source archive paths collide on a supported filesystem.",
    "Source archive file could not be read.",
    "The sdist metadata is unexpectedly large.",
    "The sdist metadata could not be read.",
    "The sdist must declare the exact Batoon license expression and file.",
    "The sdist metadata identity does not match the tracked release.",
    "The sdist has invalid dependency metadata.",
    "The sdist direct dependencies do not match the tracked project metadata.",
    "The sdist root must match the exact expected Batoon version.",
    "Tracked sources are missing required package or test fixtures.",
    "The sdist must contain one named source root.",
    "The sdist contains an unexpected empty directory.",
    "The sdist contains unexpected files outside the tracked source allowlist.",
    "The sdist omitted required or tracked source files.",
    "The sdist contains a forbidden hidden, credential or database file.",
    "The sdist changed tracked source file contents.",
    "Retained inputs must be unique regular source and package files.",
    "A verified source or package file changed before retention.",
    "A retained file did not match the exact verified bytes.",
    "Expected Batoon's canonical public package name and version.",
    "Expected only the exact regular Batoon source distribution for this version.",
    "Missing the exact regular Batoon wheel to smoke and retain.",
    "Expected commit must be a full lowercase 40-character Git SHA.",
    "The checkout is not the expected source commit.",
    "The tracked source archive does not identify the expected commit.",
})


def _safe_sdist_failure(error):
    if isinstance(error, subprocess.TimeoutExpired):
        return "A smoke subprocess timed out."
    if isinstance(error, subprocess.CalledProcessError):
        code = getattr(error, "returncode", None) if type(error) is subprocess.CalledProcessError else None
        if type(code) is int and -(2**31) <= code <= 2**31 - 1:
            return f"A smoke subprocess exited with status {code}."
        return "A smoke subprocess failed."
    if isinstance(error, subprocess.SubprocessError):
        return "A smoke subprocess failed."
    if isinstance(error, OSError):
        return "Could not access the expected local files or launch a smoke tool."
    if isinstance(error, tarfile.TarError):
        return "Could not read the expected source archive."
    if type(error) is ValueError and len(error.args) == 1 and type(error.args[0]) is str:
        value = error.args[0]
        if len(value) <= 512 and value in _SAFE_SDIST_SMOKE_VALUES:
            return value
    return "Package verification could not be completed safely."


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep-artifacts", type=Path,
                        help="after passing smoke, keep exact files in a new subdirectory of this private directory")
    parser.add_argument("--expected-commit", metavar="SHA",
                        help="require this exact full lowercase checkout commit and archive it by SHA")
    options = parser.parse_args(argv)
    keep = options.keep_artifacts
    failure = None
    try:
        if options.expected_commit is not None:
            _validate_expected_commit(options.expected_commit)
        if keep is not None and (keep.is_symlink() or not keep.is_dir()):
            parser.error("--keep-artifacts needs an existing regular directory, not a symlink")
        with tempfile.TemporaryDirectory(prefix="Batoon sdist smoke ") as directory:
            if options.expected_commit is None:
                smoke(Path(directory), keep)
            else:
                smoke(Path(directory), keep, expected_commit=options.expected_commit)
    except KeyboardInterrupt as error:
        print("Batoon sdist smoke interrupted before completion was confirmed.", file=sys.stderr)
        if _RETENTION_CLEANUP_NOTE in getattr(error, "__notes__", ()):
            print(_RETENTION_CLEANUP_NOTE, file=sys.stderr)
        failure = 130
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as error:
        failure = f"Batoon sdist smoke failed: {_safe_sdist_failure(error)}"
        if _RETENTION_CLEANUP_NOTE in getattr(error, "__notes__", ()):
            failure += f"\n{_RETENTION_CLEANUP_NOTE}"
    if failure is not None:
        # Do not keep the original private error in SystemExit's context.
        raise SystemExit(failure)


if __name__ == "__main__":
    main()
