"""Build and verify the offline ZIP, then install it without socket or DNS access."""
import argparse
from hashlib import file_digest, sha256
from io import BytesIO
import json
import os
import re
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from zipfile import BadZipFile, ZipFile

import build_offline_bundle as builder
from wheel_smoke import (clean_environment, offline_install_args, readme_command,
                         safe_smoke_failure, verify_environment_doctor, verify_generated_project_layout)


_RETENTION_CLEANUP_NOTE = "Could not remove the temporary offline ZIP file."

_SAFE_OFFLINE_SMOKE_VALUES = frozenset({
    "The offline ZIP SHA-256 does not match the builder output.",
    "Expected wheel SHA-256 must be 64 lowercase hexadecimal characters.",
    "The Batoon wheel does not match the accepted SHA-256.",
    "Expected unique safe offline wheel filenames.",
    "The offline ZIP does not contain exactly the permitted regular files.",
    "The offline ZIP internal SHA256SUMS does not match.",
    "An offline wheel does not match the original Batoon wheel or runtime lock.",
    "The offline ZIP LICENSE does not match the Batoon wheel license.",
    "The offline ZIP README does not match the approved install instructions.",
    "The offline requirements are not the exact expected wheel pins.",
    "The offline builder did not report a SHA-256 digest.",
    "Offline installed Batoon returned the wrong version.",
    "Offline installed doctor did not report the expected local state.",
    "The generated offline starter command ran no tests.",
    "Source ZIP changed after the offline smoke verification.",
    "Retained ZIP did not match the verified smoke artifact.",
    "Choose a new --keep-zip filename ending in .zip.",
    "Choose an existing directory for --keep-zip.",
    # The offline verifier also invokes these exact, path-free builder checks.
    "Choose a regular, non-symlink input wheel file.",
    "Invalid runtime wheel lock entry.",
    "Runtime lock must contain unique, hash-pinned universal PyPI wheels.",
    "Wheel contains an unsafe path or nonregular member.",
    "Wheel member paths collide on a supported filesystem.",
    "Wheel contains duplicate member paths.",
    "Wheel metadata is not a small regular file.",
    "Wheel metadata contains malformed headers.",
    "Wheel dist-info directory must match its filename.",
    "Wheel dist-info must contain a nonempty regular RECORD file.",
    "Wheel identity and Python metadata must have unambiguous headers.",
    "Expected a safe wheel filename.",
    "Cannot read expected wheel metadata.",
    "Cannot read expected wheel contents.",
    "Wheel metadata must match its universal pure-Python filename.",
    "Expected exactly one wheel per project, including Batoon.",
    "A runtime marker needs a more specific target matrix.",
    "Runtime URLs or extras need explicit offline bundle support.",
    "The same runtime wheel set must apply to every supported target.",
})
_OFFLINE_SMOKE_PATTERNS = (r"Offline ZIP builder stopped with exit status -?[0-9]{1,10}\.",)


def _validate_expected_wheel_sha256(expected):
    if type(expected) is not str or re.fullmatch(r"[0-9a-f]{64}", expected) is None:
        raise ValueError("Expected wheel SHA-256 must be 64 lowercase hexadecimal characters.")


def _require_pinned_wheel(wheel_path, expected):
    _validate_expected_wheel_sha256(expected)
    builder.require_regular_wheel(wheel_path)
    if sha256(wheel_path.read_bytes()).hexdigest() != expected:
        raise ValueError("The Batoon wheel does not match the accepted SHA-256.")


def verify_bundle(archive_path, digest, wheel_path, locks, expected_license=None, *,
                  expected_wheel_sha256=None):
    if expected_wheel_sha256 is not None:
        _validate_expected_wheel_sha256(expected_wheel_sha256)
    # Open and inspect the same bytes rather than re-opening a path after hashing.
    data = archive_path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError("The offline ZIP SHA-256 does not match the builder output.")

    locks = tuple(locks)
    filenames = [wheel_path.name, *(lock.filename for lock in locks)]
    if (len({filename.casefold() for filename in filenames}) != len(filenames)
            or any(not builder.WHEEL_FILENAME.fullmatch(filename) for filename in filenames)):
        raise ValueError("Expected unique safe offline wheel filenames.")
    builder.require_regular_wheel(wheel_path)
    observed_wheel_sha256 = sha256(wheel_path.read_bytes()).hexdigest()
    if expected_wheel_sha256 is not None and observed_wheel_sha256 != expected_wheel_sha256:
        raise ValueError("The Batoon wheel does not match the accepted SHA-256.")
    # The embedded wheel must match both the current input and, when supplied,
    # the previously accepted artifact digest. This is not a filesystem sandbox.
    wheel_digests = {wheel_path.name: observed_wheel_sha256,
                     **{lock.filename: lock.digest for lock in locks}}
    expected = {"LICENSE", "README-offline.txt", "requirements-offline.txt", "SHA256SUMS"}
    expected.update(f"wheelhouse/{filename}" for filename in wheel_digests)
    with ZipFile(BytesIO(data)) as archive:
        members = archive.infolist()
        if (len(members) != len(expected) or {member.filename for member in members} != expected
                or any(member.is_dir() or member.orig_filename != member.filename or member.flag_bits & 1
                       or stat.S_IFMT(member.external_attr >> 16) not in (0, stat.S_IFREG)
                       for member in members)):
            raise ValueError("The offline ZIP does not contain exactly the permitted regular files.")
        files = {name: archive.read(name) for name in expected}
    manifest = files.pop("SHA256SUMS")
    checksums = {name: sha256(content).hexdigest() for name, content in files.items()}
    wanted = "".join(f"{value}  {name}\n" for name, value in sorted(checksums.items())).encode("ascii")
    if manifest != wanted:
        raise ValueError("The offline ZIP internal SHA256SUMS does not match.")
    for filename, expected_digest in wheel_digests.items():
        if checksums[f"wheelhouse/{filename}"] != expected_digest:
            raise ValueError("An offline wheel does not match the original Batoon wheel or runtime lock.")

    wheels = sorted((builder.inspect_wheel(name, files[f"wheelhouse/{name}"], expected_license)
                     for name in wheel_digests),
                    key=lambda wheel: wheel.name)
    builder.validate_targets(wheels)
    batoon = next(item for item in wheels if item.filename == wheel_path.name)
    if not batoon.license_bytes or files["LICENSE"] != batoon.license_bytes:
        raise ValueError("The offline ZIP LICENSE does not match the Batoon wheel license.")
    if files["README-offline.txt"] != builder.README.format(version=batoon.version).encode("utf-8"):
        raise ValueError("The offline ZIP README does not match the approved install instructions.")
    requirements = "".join(f"{wheel.name}=={wheel.version} --hash=sha256:{wheel.digest}\n" for wheel in wheels)
    if files["requirements-offline.txt"] != requirements.encode("ascii"):
        raise ValueError("The offline requirements are not the exact expected wheel pins.")
    return files


def smoke(scratch, wheel_path, wheelhouse, *, expected_wheel_sha256=None):
    if expected_wheel_sha256 is not None:
        _require_pinned_wheel(wheel_path, expected_wheel_sha256)
    env = clean_environment()
    archive = scratch / "batoon-offline.zip"
    build = [sys.executable, str(Path(builder.__file__)), str(wheel_path), "--output", str(archive)]
    if wheelhouse is not None:
        build += ["--wheelhouse", str(wheelhouse)]
    # Stdout is the machine-readable receipt. Leave stderr attached so the
    # builder's explanation is not discarded when it cannot produce a ZIP.
    result = subprocess.run(build, cwd=scratch, env=env, stdout=subprocess.PIPE,
                            text=True, encoding="utf-8", timeout=240)
    if result.returncode:
        raise ValueError(f"Offline ZIP builder stopped with exit status {result.returncode}.")
    match = re.fullmatch(r"Offline ZIP SHA-256: ([0-9a-f]{64})\s*", result.stdout)
    if match is None:
        raise ValueError("The offline builder did not report a SHA-256 digest.")
    smoke_retained_zip(scratch, archive, match[1], wheel_path, expected_wheel_sha256=expected_wheel_sha256)
    return archive, match[1]


def canonical_temp_environment(temp_root):
    """Keep every child scratch path anchored to the same canonical existing root."""
    root = Path(temp_root).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Expected an existing canonical temporary directory.")
    env = {name: value for name, value in clean_environment().items()
           if name.upper() not in {"TEMP", "TMP", "TMPDIR"}}
    env.update(TEMP=str(root), TMP=str(root), TMPDIR=str(root))
    return env


def smoke_retained_zip(scratch, archive, digest, wheel_path, *, expected_wheel_sha256=None,
                       expected_source_root=None, canonical_temp_root=None):
    """Verify and install already-retained ZIP bytes without invoking the builder."""
    env = (clean_environment() if canonical_temp_root is None
           else canonical_temp_environment(canonical_temp_root))
    if expected_source_root is None:
        locks = builder.parse_lock(builder.LOCK.read_text(encoding="utf-8"))
        license_bytes = (builder.ROOT / "LICENSE").read_bytes()
    else:
        # A canonical lane supplies only a verified tracked archive extraction.
        # A Windows checkout can transform LF into CRLF. Compare exact archived
        # LICENSE bytes and the archived runtime lock, not transformed checkout
        # bytes or normalized license text.
        root = Path(expected_source_root)
        license_path = root / "LICENSE"
        lock_path = root / ".github" / "scripts" / "offline-runtime.lock"
        if (root.is_symlink() or not root.is_dir()
                or any(path.is_symlink() or not path.is_file() for path in (license_path, lock_path))):
            raise ValueError("Expected regular archived license and runtime lock.")
        license_bytes = license_path.read_bytes()
        locks = builder.parse_lock(lock_path.read_bytes().decode("utf-8"))
    if expected_wheel_sha256 is None:
        files = verify_bundle(archive, digest, wheel_path, locks, license_bytes)
    else:
        files = verify_bundle(archive, digest, wheel_path, locks, license_bytes,
                              expected_wheel_sha256=expected_wheel_sha256)
    print(f"Verified offline ZIP SHA-256: {digest}", flush=True)

    unpacked = scratch / "extracted ZIP with spaces"
    unpacked.mkdir()
    for name, contents in files.items():
        # Only validated lock filenames are written, not arbitrary zip paths.
        target = unpacked / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(contents)
    venv = unpacked / ".venv"
    subprocess.run([sys.executable, "-I", "-m", "venv", str(venv)],
                   cwd=unpacked, env=env, check=True, timeout=90)
    python = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")

    def run(*args, capture=False, check=True, cwd=unpacked):
        return subprocess.run([str(python), "-I", "-X", "utf8", *args],
                              cwd=cwd, env=env, check=check, timeout=90,
                              capture_output=capture, text=True, encoding="utf-8")

    run(*offline_install_args("--require-hashes", "--find-links", "wheelhouse", "-r",
                              "requirements-offline.txt"))
    run("-m", "pip", "--isolated", "check", "--disable-pip-version-check")
    version = builder.inspect_wheel(wheel_path.name, files[f"wheelhouse/{wheel_path.name}"]).version
    if run("-m", "batoon", "--version", capture=True).stdout.strip() != f"Batoon {version}":
        raise ValueError("Offline installed Batoon returned the wrong version.")
    verify_environment_doctor(run, str(version))
    doctor = run("-m", "batoon", "doctor", "--json", capture=True, check=False)
    status = json.loads(doctor.stdout)
    if (doctor.returncode != 1 or doctor.stderr or not isinstance(status, dict)
            or status.get("batoon_version") != str(version)
            or status.get("token_configured") is not False or status.get("online_validation_performed") is not False):
        raise ValueError("Offline installed doctor did not report the expected local state.")
    starter = unpacked / "starter with spaces"
    run("-m", "batoon", "init", str(starter), "--with-test")
    verify_generated_project_layout(run, starter)
    empty_path = unpacked / "empty PATH"
    empty_path.mkdir()
    tested = subprocess.run(readme_command(starter), cwd=starter, env={**env, "PATH": str(empty_path)},
                            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=45)
    report = tested.stdout + tested.stderr
    print(report, end="", flush=True)
    tested.check_returncode()
    if not re.search(r"\bRan [1-9]\d* tests?\b", report):
        raise ValueError("The generated offline starter command ran no tests.")
    print("Verified offline ZIP installation, doctor, and generated starter.", flush=True)
    return unpacked


def retain_verified_zip(archive, destination, digest):
    """Publish the exact smoke-verified bytes, but never replace an existing ZIP."""
    data = archive.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError("Source ZIP changed after the offline smoke verification.")
    temporary = None
    original_error = None
    try:
        with tempfile.NamedTemporaryFile(dir=destination.parent, suffix=".part", delete=False) as output:
            temporary = Path(output.name)
            output.write(data)
        with temporary.open("rb") as retained:
            if file_digest(retained, "sha256").hexdigest() != digest:
                raise ValueError("Retained ZIP did not match the verified smoke artifact.")
        if os.name == "nt":
            temporary.rename(destination)  # On Windows rename refuses an existing destination.
        else:
            os.link(temporary, destination)  # Atomic, no-overwrite publication on the same filesystem.
    except BaseException as error:
        original_error = error
        raise
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                if original_error is None:
                    raise
                original_error.add_note(_RETENTION_CLEANUP_NOTE)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path, help="exact Batoon wheel already built by this CI job")
    parser.add_argument("--wheelhouse", type=Path, help="use verified local runtime files instead of public downloads")
    parser.add_argument("--keep-zip", type=Path,
                        help="keep the verified ZIP in an existing directory only after successful smoke")
    parser.add_argument("--expected-wheel-sha256", metavar="SHA256",
                        help="require the exact previously accepted Batoon wheel digest")
    args = parser.parse_args(argv)
    try:
        if args.expected_wheel_sha256 is not None:
            _validate_expected_wheel_sha256(args.expected_wheel_sha256)
        if args.keep_zip is not None:
            if args.keep_zip.suffix != ".zip" or args.keep_zip.exists() or args.keep_zip.is_symlink():
                raise ValueError("Choose a new --keep-zip filename ending in .zip.")
            if not args.keep_zip.parent.is_dir():
                raise ValueError("Choose an existing directory for --keep-zip.")
        builder.require_wheelhouse_directory(args.wheelhouse)
        if args.expected_wheel_sha256 is None:
            builder.require_regular_wheel(args.wheel)
        else:
            _require_pinned_wheel(args.wheel, args.expected_wheel_sha256)
        with tempfile.TemporaryDirectory(prefix="Batoon offline ZIP smoke ") as directory:
            wheel = args.wheel.absolute()
            wheelhouse = args.wheelhouse.resolve() if args.wheelhouse else None
            if args.expected_wheel_sha256 is None:
                archive, digest = smoke(Path(directory), wheel, wheelhouse)
            else:
                archive, digest = smoke(Path(directory), wheel, wheelhouse,
                                        expected_wheel_sha256=args.expected_wheel_sha256)
            if args.keep_zip is not None:
                retain_verified_zip(archive, args.keep_zip, digest)
                print(f"Retained verified offline ZIP SHA-256: {digest}", flush=True)
    except KeyboardInterrupt as error:
        # A long verification can be interrupted while writing its retention
        # file. Do not claim that a destination was retained or left untouched.
        print("Offline ZIP smoke interrupted before completion was confirmed.", file=sys.stderr)
        if _RETENTION_CLEANUP_NOTE in getattr(error, "__notes__", ()):
            print(_RETENTION_CLEANUP_NOTE, file=sys.stderr)
        return 130
    except (OSError, ValueError, BadZipFile, subprocess.SubprocessError) as error:
        detail = safe_smoke_failure(error, extra_values=_SAFE_OFFLINE_SMOKE_VALUES,
                                    extra_patterns=_OFFLINE_SMOKE_PATTERNS)
        print(f"Offline ZIP smoke failed: {detail}", file=sys.stderr)
        if _RETENTION_CLEANUP_NOTE in getattr(error, "__notes__", ()):
            print(_RETENTION_CLEANUP_NOTE, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
