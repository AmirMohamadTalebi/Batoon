"""Smoke-test the exact Batoon wheel outside the checkout, with no live bot."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib


REPO = Path(__file__).resolve().parents[2]
WINDOWS_SOURCE_SMOKE = (
    "test_cli.py", "test_setup.py", "test_first_project_docs.py", "test_state_survey_docs.py",
    "test_file_download.py", "test_callback_state.py", "test_offline_network.py",
    "test_send_text.py", "test_workflow_capabilities.py",
    "test_state_transition.py", "test_service_messages.py", "test_incoming_data.py",
)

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


def clean_environment():
    env = {name: value for name, value in os.environ.items()
           if not name.upper().startswith(("PYTHON", "PIP_", "MYPY"))
           and name.upper() not in ("BALE_BOT_TOKEN", "VIRTUAL_ENV", "__PYVENV_LAUNCHER__",
                                    "BASH_ENV", "ENV")}
    env.update(PYTHONUTF8="1", PYTHONNOUSERSITE="1", PIP_CONFIG_FILE=os.devnull)
    return env


def select_wheel(wheelhouse):
    wheels = [wheel for wheel in wheelhouse.glob("batoon-*.whl") if wheel.is_file()]
    if len(wheels) != 1:
        raise ValueError(f"Expected one Batoon wheel in the wheelhouse; found {len(wheels)}.")
    return wheels[0]


def readme_command(project):
    readme = (project / "README.md").read_text(encoding="utf-8")
    if os.name == "nt":
        language = "powershell"
        expected = r"& '..\.venv\Scripts\python.exe' -m unittest -v test_bot"
        shell = shutil.which("pwsh") or shutil.which("powershell")
    else:
        language = "bash"
        expected = "'../.venv/bin/python' -m unittest -v test_bot"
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


def smoke(scratch, wheelhouse, with_windows_source_smoke, with_type_smoke, with_offline_bundle_smoke):
    env = clean_environment()
    local_wheelhouse = wheelhouse
    if wheelhouse is None:
        wheelhouse = scratch / "wheelhouse"
        wheelhouse.mkdir()
        # This preparation may use the normal package index. The smoke installation
        # below needs only the files produced here (or in a caller's wheelhouse).
        build_env = dict(os.environ)
        build_env.pop("BALE_BOT_TOKEN", None)
        wheel_command = [
            sys.executable, "-I", "-m", "pip", "wheel", "--disable-pip-version-check",
            "--wheel-dir", str(wheelhouse), str(REPO),
        ]
        if with_type_smoke:
            wheel_command += ["--requirement", str(REPO / "requirements-types.txt")]
        subprocess.run(wheel_command, cwd=scratch, env=build_env, check=True, timeout=240)
    wheel = select_wheel(wheelhouse)
    with wheel.open("rb") as package:
        wheel_digest = hashlib.file_digest(package, "sha256").hexdigest()
    expected_version = tomllib.loads(
        (REPO / "pyproject.toml").read_text(encoding="utf-8")
    )["project"]["version"]

    venv = scratch / ".venv"
    subprocess.run([sys.executable, "-I", "-m", "venv", str(venv)],
                   cwd=scratch, env=env, check=True, timeout=90)
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")

    def run(*args, cwd=scratch, capture=False, timeout=90):
        return subprocess.run([str(python), "-I", "-X", "utf8", *args],
                              cwd=cwd, env=env, check=True, timeout=timeout,
                              capture_output=capture, text=True, encoding="utf-8")

    run("-m", "pip", "install", "--disable-pip-version-check", "--no-index", "--only-binary=:all:",
        "--find-links", str(wheelhouse), str(wheel))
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
    verify_doctor(python, scratch, env, expected_version)

    project = scratch / "starter bot with spaces"
    run("-m", "batoon", "init", str(project), "--with-test")
    command = readme_command(project)
    no_default_python = scratch / "empty PATH"
    no_default_python.mkdir()
    # The README invokes the explicit parent venv, not a Python found in PATH.
    # Do not add -I to this exact command: unittest must import generated bot.py.
    tested = subprocess.run(command, cwd=project, env={**env, "PATH": str(no_default_python)},
                            capture_output=True, text=True, encoding="utf-8", errors="replace",
                            timeout=45)
    report = tested.stdout + tested.stderr
    print(report, end="", flush=True)
    tested.check_returncode()
    if not re.search(r"\bRan [1-9]\d* tests?\b", report):
        raise ValueError("The generated unittest command did not run any tests.")

    if with_type_smoke:
        run("-m", "pip", "install", "--disable-pip-version-check", "--no-index", "--only-binary=:all:",
            "--find-links", str(wheelhouse), "--requirement", str(REPO / "requirements-types.txt"))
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

    if with_windows_source_smoke:
        # These are the existing repository tests, separate from the wheel probe.
        for test_file in WINDOWS_SOURCE_SMOKE:
            run("-m", "unittest", "discover", "-s", str(REPO / "tests"), "-p", test_file, "-v")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", type=Path,
                        help="use local wheels instead of building and downloading dependencies")
    parser.add_argument("--windows-source-smoke", action="store_true",
                        help="also run the existing Windows source smoke tests")
    parser.add_argument("--type-smoke", action="store_true",
                        help="check the installed wheel's consumer typing using the pinned mypy")
    parser.add_argument("--offline-bundle-smoke", action="store_true",
                        help="also smoke-test a transfer ZIP from the exact built wheel")
    args = parser.parse_args(argv)
    wheelhouse = args.wheelhouse.resolve() if args.wheelhouse is not None else None
    try:
        with tempfile.TemporaryDirectory(prefix="Batoon wheel smoke ") as directory:
            smoke(Path(directory), wheelhouse, args.windows_source_smoke, args.type_smoke, args.offline_bundle_smoke)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Batoon wheel smoke failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
