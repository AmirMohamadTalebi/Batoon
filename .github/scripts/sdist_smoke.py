"""Build and smoke-test an sdist made only from the tracked HEAD export."""
import hashlib
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tarfile
import tempfile


REPO = Path(__file__).resolve().parents[2]
SOURCE_ROOT_FILES = {
    "MANIFEST.in", "README.md", "mkdocs.yml", "pyproject.toml",
    "requirements-docs.txt", "requirements-types.txt",
}
BACKEND_FILES = {
    "PKG-INFO", "setup.cfg", "batoon.egg-info/PKG-INFO", "batoon.egg-info/SOURCES.txt",
    "batoon.egg-info/dependency_links.txt", "batoon.egg-info/requires.txt",
    "batoon.egg-info/top_level.txt",
}


def regular_files(archive):
    files = {}
    seen = set()
    for member in archive.getmembers():
        name = member.name.rstrip("/") if member.isdir() else member.name
        if ("\\" in name or ":" in name
                or any(part in {"", ".", ".."} for part in name.split("/"))):
            raise ValueError("Source archive contains an unsafe path.")
        if name in seen or not (member.isfile() or member.isdir()):
            raise ValueError("Source archive contains duplicate or nonregular entries.")
        seen.add(name)
        if member.isfile():
            files[name] = member
    return files


def tracked_source_digests(archive):
    sources = {}
    for name, member in regular_files(archive).items():
        if name in SOURCE_ROOT_FILES or PurePosixPath(name).parts[0] in {"batoon", "docs", "tests"}:
            sources[name] = member_digest(archive, member)
    return sources


def member_digest(archive, member):
    stream = archive.extractfile(member)
    if stream is None:
        raise ValueError("Source archive file could not be read.")
    with stream:
        return hashlib.file_digest(stream, "sha256").digest()


def verify_sdist(archive, root, tracked):
    members = regular_files(archive)
    expected = tracked.keys()
    required = SOURCE_ROOT_FILES | {
        "batoon/__main__.py", "batoon/py.typed", "docs/stylesheets/batoon.css",
        "tests/test_cli.py", "tests/typing/consumer.py",
    }
    if not required <= expected:
        raise ValueError("Tracked sources are missing required package, docs or typing fixtures.")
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
    return len(expected)


def smoke(scratch):
    env = {name: value for name, value in os.environ.items()
           if name.upper() not in {"BALE_BOT_TOKEN", "PYTHONPATH", "PYTHONHOME"}}

    def run(*args):
        subprocess.run([sys.executable, "-I", "-m", *args], cwd=scratch, env=env,
                       check=True, timeout=240)

    export = scratch / "tracked.tar"
    with export.open("wb") as stream:
        subprocess.run(["git", "archive", "--format=tar", "HEAD"], cwd=REPO, stdout=stream,
                       check=True, timeout=60)
    checkout = scratch / "checkout"
    with tarfile.open(export) as archive:
        tracked = tracked_source_digests(archive)
        archive.extractall(checkout, filter="data")

    release = scratch / "source archive"
    run("build", "--sdist", "--outdir", str(release), str(checkout))
    sdists = list(release.glob("batoon-*.tar.gz"))
    if len(sdists) != 1:
        raise ValueError("Expected exactly one Batoon source distribution.")
    sdist = sdists[0]
    with sdist.open("rb") as package:
        sdist_digest = hashlib.file_digest(package, "sha256").hexdigest()
    print(f"Source distribution SHA-256: {sdist_digest}", flush=True)
    extracted = scratch / "extracted"
    root = sdist.name.removesuffix(".tar.gz")
    with tarfile.open(sdist) as archive:
        count = verify_sdist(archive, root, tracked)
        archive.extractall(extracted, filter="data")
    print(f"Verified tracked source distribution: {count} files plus backend metadata.", flush=True)

    source = extracted / root
    wheelhouse = scratch / "wheelhouse"
    run("pip", "wheel", "--disable-pip-version-check", "--wheel-dir", str(wheelhouse), str(sdist),
        "--requirement", str(source / "requirements-types.txt"))

    # The helper is CI-only, not in the sdist. Put it beside the unpacked sdist
    # fixtures *after* the wheel build, so its strict consumer comes from that sdist.
    helper = source / ".github" / "scripts" / "wheel_smoke.py"
    helper.parent.mkdir(parents=True)
    shutil.copyfile(REPO / ".github" / "scripts" / "wheel_smoke.py", helper)
    subprocess.run([sys.executable, "-I", str(helper), "--type-smoke", "--wheelhouse", str(wheelhouse)],
                   cwd=scratch, env=env, check=True, timeout=240)


if __name__ == "__main__":
    try:
        with tempfile.TemporaryDirectory(prefix="Batoon sdist smoke ") as directory:
            smoke(Path(directory))
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as error:
        raise SystemExit(f"Batoon sdist smoke failed: {error}") from None
