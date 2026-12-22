"""Build and verify the offline ZIP, then install it without socket or DNS access."""
import argparse
from hashlib import sha256
import json
import re
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from zipfile import BadZipFile, ZipFile

import build_offline_bundle as builder
from wheel_smoke import clean_environment, readme_command


NETWORK_GUARD = """\
import sys

def deny_network_or_child(event, arguments):
    message = "Network and child processes are disabled during the offline ZIP install."
    if event == "subprocess.Popen":
        # pip probes optional OS tools. Report them as unavailable without executing any child.
        raise FileNotFoundError(message)
    if event == "socket.gethostname":
        # Windows pip truststore reads the local hostname via platform.uname(); no DNS.
        return
    if event.startswith("socket.") or event in {"os.system", "os.exec", "os.posix_spawn", "os.spawn"}:
        raise RuntimeError(message)

sys.addaudithook(deny_network_or_child)
"""

INSTALL_WITHOUT_NETWORK = NETWORK_GUARD + """\
import runpy

sys.argv[0] = "pip"
runpy.run_module("pip", run_name="__main__")
"""


def verify_bundle(archive_path, digest, wheel_path, locks):
    with archive_path.open("rb") as stream:
        if sha256(stream.read()).hexdigest() != digest:
            raise ValueError("The offline ZIP SHA-256 does not match the builder output.")

    wheel_digests = {
        wheel_path.name: sha256(wheel_path.read_bytes()).hexdigest(),
        **{lock.filename: lock.digest for lock in locks},
    }
    expected = {"README-offline.txt", "requirements-offline.txt", "SHA256SUMS"}
    expected.update(f"wheelhouse/{filename}" for filename in wheel_digests)
    with ZipFile(archive_path) as archive:
        members = archive.infolist()
        if (len(members) != len(expected) or {member.filename for member in members} != expected
                or any(member.is_dir() or stat.S_IFMT(member.external_attr >> 16) not in (0, stat.S_IFREG)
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

    wheels = sorted((builder.inspect_wheel(name, files[f"wheelhouse/{name}"]) for name in wheel_digests),
                    key=lambda wheel: wheel.name)
    requirements = "".join(f"{wheel.name}=={wheel.version} --hash=sha256:{wheel.digest}\n" for wheel in wheels)
    if files["requirements-offline.txt"] != requirements.encode("ascii"):
        raise ValueError("The offline requirements are not the exact expected wheel pins.")
    return files


def smoke(scratch, wheel_path, wheelhouse):
    env = clean_environment()
    archive = scratch / "batoon-offline.zip"
    build = [sys.executable, str(Path(builder.__file__)), str(wheel_path), "--output", str(archive)]
    if wheelhouse is not None:
        build += ["--wheelhouse", str(wheelhouse)]
    result = subprocess.run(build, cwd=scratch, env=env, check=True, capture_output=True,
                            text=True, encoding="utf-8", timeout=240)
    match = re.fullmatch(r"Offline ZIP SHA-256: ([0-9a-f]{64})\s*", result.stdout)
    if match is None:
        raise ValueError("The offline builder did not report a SHA-256 digest.")
    locks = builder.parse_lock(builder.LOCK.read_text(encoding="utf-8"))
    files = verify_bundle(archive, match[1], wheel_path, locks)
    print(f"Verified offline ZIP SHA-256: {match[1]}", flush=True)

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

    def run(*args, capture=False, check=True):
        return subprocess.run([str(python), "-I", "-X", "utf8", *args],
                              cwd=unpacked, env=env, check=check, timeout=90,
                              capture_output=capture, text=True, encoding="utf-8")

    run("-c", INSTALL_WITHOUT_NETWORK, "--isolated", "install", "--disable-pip-version-check",
        "--no-cache-dir", "--no-index", "--only-binary=:all:", "--require-hashes",
        "--find-links", "wheelhouse", "-r", "requirements-offline.txt")
    run("-m", "pip", "--isolated", "check", "--disable-pip-version-check")
    version = builder.inspect_wheel(wheel_path.name, wheel_path.read_bytes()).version
    if run("-m", "batoon", "--version", capture=True).stdout.strip() != f"Batoon {version}":
        raise ValueError("Offline installed Batoon returned the wrong version.")
    doctor = run("-m", "batoon", "doctor", "--json", capture=True, check=False)
    status = json.loads(doctor.stdout)
    if (doctor.returncode != 1 or doctor.stderr or not isinstance(status, dict)
            or status.get("batoon_version") != str(version)
            or status.get("token_configured") is not False or status.get("online_validation_performed") is not False):
        raise ValueError("Offline installed doctor did not report the expected local state.")
    starter = unpacked / "starter with spaces"
    run("-m", "batoon", "init", str(starter), "--with-test")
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path, help="exact Batoon wheel already built by this CI job")
    parser.add_argument("--wheelhouse", type=Path, help="use verified local runtime files instead of public downloads")
    args = parser.parse_args(argv)
    try:
        with tempfile.TemporaryDirectory(prefix="Batoon offline ZIP smoke ") as directory:
            smoke(Path(directory), args.wheel.resolve(), args.wheelhouse.resolve() if args.wheelhouse else None)
    except (OSError, ValueError, BadZipFile, subprocess.SubprocessError) as error:
        print(f"Offline ZIP smoke failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
