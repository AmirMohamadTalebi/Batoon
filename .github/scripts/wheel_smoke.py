"""Smoke-test the exact Batoon wheel outside the checkout, with no live bot."""
import argparse
from base64 import urlsafe_b64encode
from collections import Counter
import csv
from email import message_from_bytes
import hashlib
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import tomllib
import unicodedata
from zipfile import BadZipFile, ZipFile


REPO = Path(__file__).resolve().parents[2]
_VERSION_FIELD = re.compile(r"[0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?(?:\.post[0-9]+)?(?:\.dev[0-9]+)?")
_WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{prefix}{digit}" for prefix in ("COM", "LPT") for digit in "123456789¹²³"
}
_DIST_PAYLOADS = {"METADATA", "WHEEL", "RECORD", "top_level.txt", "licenses/LICENSE"}
PROBE = """\
from importlib.metadata import version
from pathlib import Path
import sys

import batoon

if not Path(batoon.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
    raise SystemExit("Batoon was not imported from the smoke venv.")
if version("batoon") != sys.argv[1]:
    raise SystemExit("Installed Batoon metadata does not match the checkout version.")
"""


NETWORK_GUARD = """\
import sys

def deny_network_or_child(event, arguments):
    message = "Network and child processes are disabled during the offline package install."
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


def offline_install_args(*arguments):
    # Pip's --no-index disables index lookup, but a direct URL requirement may
    # still trigger a fetch. Run local installation under the existing guard.
    return ("-c", INSTALL_WITHOUT_NETWORK, "--isolated", "install", "--disable-pip-version-check",
            "--no-cache-dir", "--no-index", "--only-binary=:all:", *arguments)


def clean_environment():
    env = {name: value for name, value in os.environ.items()
           if not name.upper().startswith(("PYTHON", "PIP_", "MYPY"))
           and not name.upper().endswith("_BOT_TOKEN")
           and name.upper() not in ("VIRTUAL_ENV", "__PYVENV_LAUNCHER__",
                                    "BASH_ENV", "ENV")}
    env.update(PYTHONUTF8="1", PYTHONNOUSERSITE="1", PIP_CONFIG_FILE=os.devnull)
    return env


def require_wheelhouse_directory(path):
    """Diagnose a bad local wheelhouse before inspecting any candidate wheel."""
    if path is not None:
        try:
            if path.is_dir():
                return
        except OSError:
            pass
        raise ValueError("Choose an existing, accessible directory for --wheelhouse.")


def select_wheel(wheelhouse, expected_version):
    wheels = list(wheelhouse.glob("batoon-*.whl"))
    if len(wheels) != 1:
        raise ValueError(f"Expected one Batoon wheel in the wheelhouse; found {len(wheels)}.")
    wheel = wheels[0]
    if (wheel.name != f"batoon-{expected_version}-py3-none-any.whl"
            or wheel.is_symlink() or not wheel.is_file()):
        raise ValueError("The wheelhouse must contain the exact regular Batoon wheel named for this version.")
    return wheel


def _package_sources(source_root):
    package = source_root / "batoon"
    if package.is_symlink() or not package.is_dir():
        raise ValueError("An exact Batoon package source tree is required for verification.")
    paths = {}
    for path in package.rglob("*"):
        if path.is_symlink():
            raise ValueError("Tracked package source must not contain symlinks.")
        if path.is_file() and (path.suffix in {".py", ".pyi"} or path.name == "py.typed"):
            with path.open("rb") as source:
                paths[path.relative_to(source_root).as_posix()] = hashlib.file_digest(source, "sha256").digest()
    if not {"batoon/__init__.py", "batoon/__main__.py", "batoon/py.typed"} <= paths.keys():
        raise ValueError("The source tree is missing required Batoon package files.")
    return paths


def _check_wheel_record(archive, files, record_path, digests):
    record = files[record_path]
    if record.file_size > 2 * 1024 * 1024:
        raise ValueError("The Batoon wheel RECORD is unexpectedly large.")
    seen = set()
    try:
        with StringIO(archive.read(record).decode("utf-8"), newline="") as manifest:
            for row in csv.reader(manifest, strict=True):
                if len(row) != 3 or row[0] not in files or row[0] in seen:
                    raise ValueError("Batoon wheel RECORD has invalid or duplicate member paths.")
                name, digest, size = row
                seen.add(name)
                if name == record_path:
                    if digest or size:
                        raise ValueError("Batoon wheel RECORD must not give itself a digest or size.")
                    continue
                wanted = "sha256=" + urlsafe_b64encode(digests[name]).decode("ascii").rstrip("=")
                if digest != wanted or size != str(files[name].file_size):
                    raise ValueError("Batoon wheel RECORD digest or size does not match the archive.")
    except (UnicodeError, csv.Error):
        raise ValueError("Batoon wheel RECORD must be readable UTF-8 CSV metadata.") from None
    if seen != files.keys():
        raise ValueError("Batoon wheel RECORD does not cover the complete archive inventory.")


def _check_wheel_dependencies(info, expected_dependencies):
    # Keep basic, source-only identity fixtures usable without maintainer tools.
    from packaging.requirements import InvalidRequirement, Requirement

    if not isinstance(expected_dependencies, list) or not all(
        isinstance(value, str) for value in expected_dependencies
    ):
        raise ValueError("Invalid direct dependency declarations in the source metadata.")
    declared = info.get_all("Requires-Dist", [])
    dynamic = info.get_all("Dynamic", [])
    if not all(isinstance(value, str) for value in (*declared, *dynamic)):
        raise ValueError("Batoon wheel has invalid direct dependencies.")
    try:
        expected = Counter(Requirement(value) for value in expected_dependencies)
        actual = Counter(Requirement(value) for value in declared)
    except InvalidRequirement:
        raise ValueError("Batoon wheel has invalid direct dependencies.") from None
    if actual != expected or any(value.strip().casefold() == "requires-dist" for value in dynamic):
        raise ValueError("Batoon wheel direct dependencies do not match the tracked project metadata.")


def verify_wheel_artifact(filename, data, expected_version, expected_license, expected_python=None, *,
                          source_root=REPO, expected_dependencies=None):
    if (not _VERSION_FIELD.fullmatch(expected_version)
            or filename != f"batoon-{expected_version}-py3-none-any.whl"):
        raise ValueError("Batoon wheel filename does not match the exact expected version and tag.")
    dist = f"batoon-{expected_version}.dist-info"
    metadata_path, wheel_path = f"{dist}/METADATA", f"{dist}/WHEEL"
    with ZipFile(BytesIO(data)) as archive:
        members, nodes = {}, {}
        for member in archive.infolist():
            directory = member.is_dir()
            path = member.filename[:-1] if directory else member.filename
            parts = path.split("/")
            if (member.orig_filename != member.filename or member.flag_bits & 1
                    or stat.S_IFMT(member.external_attr >> 16) not in (0, stat.S_IFDIR if directory else stat.S_IFREG)
                    or any(part in {"", ".", ".."} or part.endswith((".", " "))
                           or part.partition(".")[0].rstrip(" ").upper() in _WINDOWS_RESERVED
                           or any(char in '<>:"\\|?*' or ord(char) < 32 or ord(char) == 127 for char in part)
                           for part in parts)):
                raise ValueError("Batoon wheel contains an unsafe path or nonregular member.")
            for index in range(1, len(parts) + 1):
                prefix = "/".join(parts[:index])
                key = unicodedata.normalize("NFC", prefix).casefold()
                node = (prefix, directory or index < len(parts))
                if nodes.setdefault(key, node) != node:
                    raise ValueError("Batoon wheel member paths collide on a supported filesystem.")
            if path in members:
                raise ValueError("Batoon wheel contains duplicate archive members.")
            members[path] = member
        roots = {path.partition("/")[0] for path in members}
        if {root for root in roots if root.casefold().endswith(".dist-info")} != {dist}:
            raise ValueError("Batoon wheel must use the exact expected dist-info directory.")
        if any(path not in members or members[path].is_dir() or members[path].file_size > 2 * 1024 * 1024
               for path in (metadata_path, wheel_path)):
            raise ValueError("Batoon wheel must contain regular standard metadata files.")
        info = message_from_bytes(archive.read(members[metadata_path]))
        layout = message_from_bytes(archive.read(members[wheel_path]))
        if (info.defects or layout.defects or info.get_all("Name") != ["batoon"]
                or info.get_all("Version") != [expected_version]
                or (expected_python is not None and info.get_all("Requires-Python") != [expected_python])
                or layout.get_all("Wheel-Version") != ["1.0"]
                or layout.get_all("Root-Is-Purelib") != ["true"]
                or layout.get_all("Tag") != ["py3-none-any"]):
            raise ValueError("Batoon wheel metadata identity or pure-Python tag does not match the release.")
        if expected_dependencies is not None:
            _check_wheel_dependencies(info, expected_dependencies)
        verify_batoon_wheel_license(archive, metadata_path, expected_license)
        files = {path: member for path, member in members.items() if not member.is_dir()}
        package = _package_sources(source_root)
        record_path = f"{dist}/RECORD"
        if (set(files) - {f"{dist}/{name}" for name in _DIST_PAYLOADS} != package.keys()
                or record_path not in files):
            raise ValueError("Batoon wheel payload does not match the declared source files and metadata inventory.")
        digests = {}
        for path, member in files.items():
            if path == record_path:
                continue
            with archive.open(member) as payload:
                digest = hashlib.file_digest(payload, "sha256").digest()
            if path in package and digest != package[path]:
                raise ValueError("Batoon wheel package bytes do not match the exact source tree.")
            digests[path] = digest
        _check_wheel_record(archive, files, record_path, digests)


def verify_batoon_wheel_license(archive, metadata_path, expected_license=None):
    metadata = message_from_bytes(archive.read(metadata_path))
    if (metadata.get_all("License-Expression") != ["LicenseRef-Batoon-Use-1.0"]
            or metadata.get_all("License-File") != ["LICENSE"]):
        raise ValueError("The Batoon wheel must declare the exact license expression and file.")
    license_path = metadata_path.removesuffix("METADATA") + "licenses/LICENSE"
    license_files = [item for item in archive.infolist() if item.filename == license_path]
    if (len(license_files) != 1 or license_files[0].is_dir()
            or stat.S_IFMT(license_files[0].external_attr >> 16) not in (0, stat.S_IFREG)):
        raise ValueError("The Batoon wheel must contain one regular dist-info license file.")
    license_bytes = archive.read(license_files[0])
    if not license_bytes or (expected_license is not None and license_bytes != expected_license):
        raise ValueError("The Batoon wheel license does not match the tracked LICENSE file.")
    return license_bytes


def readme_command(project):
    readme = (project / "README.md").read_text(encoding="utf-8")
    if os.name == "nt":
        language = "powershell"
        expected = r"& '..\.venv\Scripts\python.exe' -E -m unittest -v test_bot"
        shell = shutil.which("pwsh") or shutil.which("powershell")
    else:
        language = "bash"
        expected = "'../.venv/bin/python' -E -m unittest -v test_bot"
        shell = shutil.which("bash")
    block = readme.partition(f"```{language}\n")[2].partition("```")[0].strip()
    if not shell:
        raise ValueError(f"Could not find {language} to verify the generated command.")
    if block != expected:
        raise ValueError(f"The first generated {language} block is not the expected offline test command.")
    if os.name == "nt":
        return [shell, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
                block + "; exit $LASTEXITCODE"]
    return [shell, "--noprofile", "--norc", "-c", block]


def verify_doctor(python, scratch, env, expected_version):
    key = "BATOON_SYNTHETIC_DOCTOR_SMOKE_KEY"
    value = "synthetic-doctor-smoke-value"
    doctor_env = {name: item for name, item in env.items() if name.upper() != key}
    python_version = ".".join(str(part) for part in sys.version_info[:3])
    for configured in (False, True):
        if configured:
            doctor_env[key] = value
        result = subprocess.run(
            [str(python), "-I", "-X", "utf8", "-m", "batoon", "doctor", "--json", "--env", key],
            cwd=scratch, env=doctor_env, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        if any(secret in result.stdout + result.stderr for secret in (key, value)):
            raise ValueError("Installed doctor printed its selected variable name or value.")
        if result.returncode != (0 if configured else 1) or result.stderr:
            raise ValueError("Installed doctor did not return the expected local check status.")
        report = json.loads(result.stdout)
        if report != {
            "schema_version": 1, "python_version": python_version, "batoon_version": expected_version,
            "virtual_environment": True, "token_configured": configured, "online_validation_performed": False,
        }:
            raise ValueError("Installed doctor returned unexpected JSON fields or values.")
    print("Verified installed doctor without Bale credentials or network requests.", flush=True)


def verify_environment_doctor(run, expected_version):
    """Check the documented metadata-only command in the installed environment."""
    result = run("-m", "batoon", "doctor", "--environment-only", "--json", capture=True)
    error = "Installed environment doctor did not confirm local package metadata."
    try:
        report = json.loads(result.stdout)
    except ValueError:
        pass
    else:
        if result.returncode == 0 and not result.stderr and isinstance(report, dict):
            packages = report.get("packages")
            httpx = packages.get("httpx") if isinstance(packages, dict) else None
            version = httpx.get("version") if isinstance(httpx, dict) else None
            if (isinstance(version, str)
                    and re.fullmatch(r"(?:[0-9]+!)?" + _VERSION_FIELD.pattern, version)
                    and report == {
                        "schema_version": 1,
                        "mode": "environment_only",
                        "python_version": ".".join(str(part) for part in sys.version_info[:3]),
                        "python_minimum": "3.11",
                        "python_meets_minimum": True,
                        "virtual_environment": True,
                        "packages": {
                            "batoon": {"status": "present", "version": expected_version},
                            "httpx": {"status": "present", "version": version},
                        },
                        "metadata_ok": True,
                        "token_checked": False,
                        "online_validation_performed": False,
                    }
                    and type(report["schema_version"]) is int
                    and all(type(report[key]) is bool for key in (
                        "python_meets_minimum", "virtual_environment", "metadata_ok",
                        "token_checked", "online_validation_performed",
                    ))):
                print("Verified installed environment doctor without checking a token.", flush=True)
                return
    raise ValueError(error)


def verify_generated_project_layout(run, project):
    """Check the installed command the README recommends for its starter."""
    result = run("-m", "batoon", "project-check", "--with-test", "--json",
                 cwd=project, capture=True)
    report = json.loads(result.stdout)
    expected = {
        "schema_version": 1,
        "directory": "present",
        "files": {name: "present" for name in ("bot.py", "README.md", ".gitignore", "test_bot.py")},
        "layout_ok": True,
        "project_code_executed": False,
    }
    if (result.stderr or report != expected or type(report["schema_version"]) is not int
            or report["layout_ok"] is not True or report["project_code_executed"] is not False):
        raise ValueError("Installed project-check did not confirm the generated starter layout.")
    print("Verified installed project-check against the generated starter.", flush=True)


def require_installed_unittest_report(result, *, expected_count=None):
    """Preserve diagnostics and require an actual nonempty installed-wheel run."""
    print(result.stdout, end="", flush=True)
    print(result.stderr, end="", file=sys.stderr, flush=True)
    result.check_returncode()
    # unittest's own runner reports to stderr; a printed message from a test
    # on stdout must not substitute for the runner's summary.
    counts = re.findall(r"^Ran ([0-9]+) tests? in [0-9.]+s\s*$", result.stderr, re.MULTILINE)
    if len(counts) != 1 or int(counts[0]) < 1:
        raise ValueError("The installed-wheel unittest run did not report a nonempty suite.")
    if expected_count is not None and int(counts[0]) != expected_count:
        raise ValueError("The installed-wheel documentation exercise did not run exactly one test.")


def smoke(scratch, wheelhouse, with_installed_full_suite, with_type_smoke, with_offline_bundle_smoke):
    env = clean_environment()
    project_metadata = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    expected_version = project_metadata["version"]
    if project_metadata["name"] != "batoon" or not _VERSION_FIELD.fullmatch(expected_version):
        raise ValueError("Expected Batoon's canonical public package name and version.")
    local_wheelhouse = wheelhouse
    if wheelhouse is None:
        wheelhouse = scratch / "wheelhouse"
        wheelhouse.mkdir()
        # This preparation may use the normal package index. The smoke installation
        # below needs only the files produced here (or in a caller's wheelhouse).
        build_env = {name: value for name, value in os.environ.items() if not name.upper().endswith("_BOT_TOKEN")}
        wheel_command = [
            sys.executable, "-I", "-m", "pip", "wheel", "--disable-pip-version-check",
            "--wheel-dir", str(wheelhouse), str(REPO),
        ]
        if with_type_smoke:
            wheel_command += ["--requirement", str(REPO / "requirements-types.txt")]
        subprocess.run(wheel_command, cwd=scratch, env=build_env, check=True, timeout=240)
    candidate = select_wheel(wheelhouse, expected_version)
    wheel_data = candidate.read_bytes()
    verify_wheel_artifact(candidate.name, wheel_data, expected_version, (REPO / "LICENSE").read_bytes(),
                          project_metadata["requires-python"],
                          expected_dependencies=project_metadata.get("dependencies", []))
    wheel_digest = hashlib.sha256(wheel_data).hexdigest()
    # Install and smoke the same bytes rather than re-opening the original candidate after validation.
    verified = scratch / "verified wheel"
    verified.mkdir()
    wheel = verified / candidate.name
    wheel.write_bytes(wheel_data)
    del wheel_data

    venv = scratch / ".venv"
    subprocess.run([sys.executable, "-I", "-m", "venv", str(venv)],
                   cwd=scratch, env=env, check=True, timeout=90)
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    def run(*args, cwd=scratch, capture=False, timeout=90, check=True):
        return subprocess.run([str(python), "-I", "-X", "utf8", *args],
                              cwd=cwd, env=env, check=check, timeout=timeout,
                              capture_output=capture, text=True, encoding="utf-8")

    run(*offline_install_args("--find-links", str(wheelhouse), str(wheel)))
    run("-m", "pip", "check", "--disable-pip-version-check")
    run("-c", PROBE, expected_version)
    shown_version = run("-m", "batoon", "--version", capture=True).stdout.strip()
    if shown_version != f"Batoon {expected_version}":
        raise ValueError("Installed CLI version does not match the checkout version.")
    help_text = run("-m", "batoon", "--help", capture=True).stdout
    if "python -m batoon" not in help_text or "init" not in help_text:
        raise ValueError("Installed CLI help is missing the init command.")
    print(f"Verified installed {wheel.name}: {shown_version}", flush=True)
    print(f"Wheel SHA-256: {wheel_digest}", flush=True)
    verify_environment_doctor(run, expected_version)
    verify_doctor(python, scratch, env, expected_version)

    project = scratch / "starter bot with spaces"
    run("-m", "batoon", "init", str(project), "--with-test")
    verify_generated_project_layout(run, project)
    command = readme_command(project)
    no_default_python = scratch / "empty PATH"
    no_default_python.mkdir()
    # Verify both the explicit interpreter and -E: an inherited PYTHONHOME
    # must not override its standard library. -I would hide generated bot.py.
    starter_env = {**env, "PATH": str(no_default_python),
                   "PYTHONHOME": str(scratch / "nonexistent Python home")}
    tested = subprocess.run(command, cwd=project, env=starter_env,
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            timeout=45)
    report = tested.stdout + tested.stderr
    print(report, end="", flush=True)
    tested.check_returncode()
    if not re.search(r"\bRan [1-9]\d* tests?\b", report):
        raise ValueError("The generated unittest command did not run any tests.")

    if not with_installed_full_suite:
        print("Running the documented offline echo exercise against the verified installed wheel.", flush=True)
        echoed = run("-m", "unittest", "discover", "-s", str(REPO / "tests"),
                     "-p", "test_docs_examples.py", "-k",
                     "test_documented_offline_echo_does_not_need_a_token_or_source_checkout", "-v",
                     capture=True, check=False)
        require_installed_unittest_report(echoed, expected_count=1)

    if with_type_smoke:
        run(*offline_install_args("--find-links", str(wheelhouse), "--requirement",
                                  str(REPO / "requirements-types.txt")))
        consumer = scratch / "typing consumer"
        consumer.mkdir()
        shutil.copyfile(REPO / "tests" / "typing" / "consumer.py", consumer / "consumer.py")
        config = consumer / "mypy.ini"
        config.write_text("[mypy]\n", encoding="utf-8")
        run("-m", "mypy", "--version", cwd=consumer)
        # Strict also checks that the sample's targeted negative ignores remain necessary.
        run("-m", "mypy", "--config-file", str(config), "--strict", "--no-incremental",
            "--disallow-any-unimported", "consumer.py", cwd=consumer)
        run("-m", "mypy", "--config-file", str(config), "--no-incremental", "-p", "batoon",
            cwd=consumer)

    if with_offline_bundle_smoke:
        bundle_command = [
            sys.executable, str(REPO / ".github" / "scripts" / "offline_bundle_smoke.py"), str(wheel),
        ]
        # A caller's local-only preparation mode must also apply to the ZIP builder.
        if local_wheelhouse is not None:
            bundle_command += ["--wheelhouse", str(local_wheelhouse)]
        subprocess.run(bundle_command, cwd=scratch, env=env, check=True, timeout=420)

    if with_installed_full_suite:
        # A single discovery includes every library module and preserves intentional skips.
        # Run from scratch with the same isolated interpreter as the verified wheel probe.
        print("Running the full library suite against the verified installed wheel.", flush=True)
        tested = run("-m", "unittest", "discover", "-s", str(REPO / "tests"), "-v",
                     timeout=240, capture=True, check=False)
        require_installed_unittest_report(tested)


# Only these locally authored, path-free validation messages may cross the
# CLI failure-summary boundary. External ValueErrors (including decoder
# subclasses) need not have sanitized text.
_SAFE_WHEEL_SMOKE_VALUES = frozenset({
    "Choose an existing, accessible directory for --wheelhouse.",
    "The wheelhouse must contain the exact regular Batoon wheel named for this version.",
    "An exact Batoon package source tree is required for verification.",
    "Tracked package source must not contain symlinks.",
    "The source tree is missing required Batoon package files.",
    "The Batoon wheel RECORD is unexpectedly large.",
    "Batoon wheel RECORD has invalid or duplicate member paths.",
    "Batoon wheel RECORD must not give itself a digest or size.",
    "Batoon wheel RECORD digest or size does not match the archive.",
    "Batoon wheel RECORD must be readable UTF-8 CSV metadata.",
    "Batoon wheel RECORD does not cover the complete archive inventory.",
    "Invalid direct dependency declarations in the source metadata.",
    "Batoon wheel has invalid direct dependencies.",
    "Batoon wheel direct dependencies do not match the tracked project metadata.",
    "Batoon wheel filename does not match the exact expected version and tag.",
    "Batoon wheel contains an unsafe path or nonregular member.",
    "Batoon wheel member paths collide on a supported filesystem.",
    "Batoon wheel contains duplicate archive members.",
    "Batoon wheel must use the exact expected dist-info directory.",
    "Batoon wheel must contain regular standard metadata files.",
    "Batoon wheel metadata identity or pure-Python tag does not match the release.",
    "Batoon wheel payload does not match the declared source files and metadata inventory.",
    "Batoon wheel package bytes do not match the exact source tree.",
    "The Batoon wheel must declare the exact license expression and file.",
    "The Batoon wheel must contain one regular dist-info license file.",
    "The Batoon wheel license does not match the tracked LICENSE file.",
    "Could not find bash to verify the generated command.",
    "Could not find powershell to verify the generated command.",
    "The first generated bash block is not the expected offline test command.",
    "The first generated powershell block is not the expected offline test command.",
    "Installed doctor printed its selected variable name or value.",
    "Installed doctor did not return the expected local check status.",
    "Installed doctor returned unexpected JSON fields or values.",
    "Installed environment doctor did not confirm local package metadata.",
    "Installed project-check did not confirm the generated starter layout.",
    "The installed-wheel unittest run did not report a nonempty suite.",
    "The installed-wheel documentation exercise did not run exactly one test.",
    "Expected Batoon's canonical public package name and version.",
    "Installed CLI version does not match the checkout version.",
    "Installed CLI help is missing the init command.",
    "The generated unittest command did not run any tests.",
})


def safe_smoke_failure(error, *, extra_values=(), extra_patterns=()):
    """Return a path-free wrapper summary; child process streams are unchanged.

    Remain self-contained: this script is also copied outside its checkout
    to verify an installed wheel derived from an sdist.
    """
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
    if isinstance(error, BadZipFile):
        return "Could not read the expected ZIP archive."
    if type(error) is ValueError and len(error.args) == 1 and type(error.args[0]) is str:
        value = error.args[0]
        if len(value) <= 512 and (
            value in _SAFE_WHEEL_SMOKE_VALUES or value in extra_values
            or re.fullmatch(r"Expected one Batoon wheel in the wheelhouse; found [0-9]{1,10}\.", value)
            or any(re.fullmatch(pattern, value) for pattern in extra_patterns)
        ):
            return value
    return "Package verification could not be completed safely."


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", type=Path,
                        help="use local wheels instead of building and downloading dependencies")
    parser.add_argument("--installed-full-suite", "--windows-full-suite", "--windows-source-smoke",
                        dest="installed_full_suite", action="store_true",
                        help="run the full library suite against the verified installed wheel")
    parser.add_argument("--type-smoke", action="store_true",
                        help="check the installed wheel's consumer typing using the pinned mypy")
    parser.add_argument("--offline-bundle-smoke", action="store_true",
                        help="also smoke-test a transfer ZIP from the exact built wheel")
    args = parser.parse_args(argv)
    try:
        require_wheelhouse_directory(args.wheelhouse)
        # Pass an absolute path to the smoke subprocesses without needing to
        # resolve symlinks before the wheelhouse diagnostics can run.
        wheelhouse = args.wheelhouse.absolute() if args.wheelhouse is not None else None
        with tempfile.TemporaryDirectory(prefix="Batoon wheel smoke ") as directory:
            smoke(Path(directory), wheelhouse, args.installed_full_suite, args.type_smoke, args.offline_bundle_smoke)
    except (OSError, ValueError, BadZipFile, subprocess.SubprocessError) as error:
        print(f"Batoon wheel smoke failed: {safe_smoke_failure(error)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
