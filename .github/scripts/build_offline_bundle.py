"""Build a hash-pinned offline Batoon ZIP from an exact local wheel.

The maintainer interpreter needs PyPA packaging; it is not a Batoon runtime dependency.
"""
import argparse
from dataclasses import dataclass, field
from email import message_from_bytes
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import sys
import tomllib
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.tags import Tag
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version


ROOT = Path(__file__).resolve().parents[2]
LOCK = Path(__file__).with_name("offline-runtime.lock")
TARGETS = (
    ("Linux", "linux", "posix", "x86_64"),
    ("Windows", "win32", "nt", "AMD64"),
)
PYTHONS = ("3.11", "3.12", "3.13")
UNIVERSAL = {Tag("py3", "none", "any")}
UNMODELED_MARKERS = re.compile(
    r"\b(?:python_full_version|implementation_version|platform_machine|platform_release|platform_version)\b"
)

README = r"""Batoon {version}: offline install (CPython 3.11, 3.12 or 3.13; Linux or Windows)

You need a supported Python interpreter with working venv and pip already
installed. This ZIP does not contain Python, pip, or a Bale token. Check the
ZIP's SHA-256 against the value supplied through a trusted channel before
extracting it. SHA256SUMS checks the extracted files; it is not a signature.

Extract into a fresh folder, open a new terminal there, and create a new,
empty .venv. Commands below use Python 3.12 as an example; select your
preinstalled 3.11 or 3.13 explicitly if needed. If python3.12 is not named
that way on your Linux system, first verify your python3 version. No venv
activation is needed. PIP_CONFIG_FILE excludes ambient pip configuration
for this terminal; close the terminal when done.

Windows PowerShell:
py -3.12 -m venv .venv
$env:PIP_CONFIG_FILE = 'nul'
& '.\.venv\Scripts\python.exe' -m pip --isolated install --disable-pip-version-check --no-cache-dir --no-index --only-binary=:all: --require-hashes --find-links wheelhouse -r requirements-offline.txt
& '.\.venv\Scripts\python.exe' -m batoon --version
& '.\.venv\Scripts\python.exe' -m batoon doctor

Linux Bash:
python3.12 -m venv .venv
export PIP_CONFIG_FILE=/dev/null
./.venv/bin/python -m pip --isolated install --disable-pip-version-check --no-cache-dir --no-index --only-binary=:all: --require-hashes --find-links wheelhouse -r requirements-offline.txt
./.venv/bin/python -m batoon --version
./.venv/bin/python -m batoon doctor

Doctor checks local setup only. A missing token is normal before setup.
No network is needed to install or run doctor. A real bot needs a Bale token
and network access when you choose to run it.
"""


@dataclass(frozen=True)
class LockedWheel:
    filename: str
    digest: str
    url: str


@dataclass(frozen=True)
class Wheel:
    filename: str
    name: str
    version: Version
    python: SpecifierSet
    dependencies: tuple[Requirement, ...]
    data: bytes = field(repr=False)

    @property
    def digest(self):
        return sha256(self.data).hexdigest()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def parse_lock(text):
    locks = []
    names = set()
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            filename, digest, url = line.split()
            name, _, _, tags = parse_wheel_filename(filename)
            parsed = urlsplit(url)
        except ValueError:
            raise ValueError("Invalid runtime wheel lock entry.") from None
        if (not re.fullmatch(r"[A-Za-z0-9_.-]+\.whl", filename) or tags != UNIVERSAL
                or name == "batoon" or name in names or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or parsed.scheme != "https" or parsed.netloc != "files.pythonhosted.org"
                or parsed.query or parsed.fragment or not parsed.path.startswith("/packages/")
                or not parsed.path.endswith("/" + filename)):
            raise ValueError("Runtime lock must contain unique, hash-pinned universal PyPI wheels.")
        names.add(name)
        locks.append(LockedWheel(filename, digest, url))
    return locks


def inspect_wheel(filename, data):
    try:
        name, version, _, tags = parse_wheel_filename(filename)
        with ZipFile(BytesIO(data)) as archive:
            metadata_path, = (path for path in archive.namelist() if path.endswith(".dist-info/METADATA"))
            info = message_from_bytes(archive.read(metadata_path))
            wheel_info = message_from_bytes(archive.read(metadata_path.removesuffix("METADATA") + "WHEEL"))
        metadata_name = canonicalize_name(info["Name"] or "")
        metadata_version = Version(info["Version"] or "")
        python = SpecifierSet(info["Requires-Python"] or "")
        dependencies = tuple(Requirement(requirement) for requirement in info.get_all("Requires-Dist", []))
    except (BadZipFile, KeyError, ValueError):
        raise ValueError("Cannot read expected wheel metadata.") from None
    if (tags != UNIVERSAL or wheel_info.get_all("Tag") != ["py3-none-any"]
            or wheel_info["Root-Is-Purelib"] != "true" or metadata_name != name or metadata_version != version):
        raise ValueError("Wheel metadata must match its universal pure-Python filename.")
    return Wheel(filename, name, version, python, dependencies, data)


def validate_targets(wheels):
    by_name = {wheel.name: wheel for wheel in wheels}
    if len(by_name) != len(wheels) or "batoon" not in by_name:
        raise ValueError("Expected exactly one wheel per project, including Batoon.")

    for system, sys_platform, os_name, machine in TARGETS:
        for python in PYTHONS:
            full = python + ".0"
            target = {
                "implementation_name": "cpython", "implementation_version": full, "os_name": os_name,
                "platform_machine": machine, "platform_python_implementation": "CPython",
                "platform_release": "", "platform_system": system, "platform_version": "",
                "python_full_version": full, "python_version": python, "sys_platform": sys_platform, "extra": "",
            }
            pending = ["batoon"]
            used = set()
            while pending:
                name = pending.pop()
                if name in used:
                    continue
                wheel = by_name[name]
                # Allowed specifiers have no patch-specific operand; test both
                # the .0 equality boundary and later patch releases (e.g. <=3.13).
                if (any(not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:\.\*)?", spec.version)
                        for spec in wheel.python)
                        or not all(wheel.python.contains(python + patch) for patch in (".0", ".1"))):
                    raise ValueError(f"Wheel {name} does not establish support for {system} Python {python}.")
                used.add(name)
                for requirement in wheel.dependencies:
                    if requirement.marker is not None:
                        if UNMODELED_MARKERS.search(str(requirement.marker)):
                            raise ValueError("A runtime marker needs a more specific target matrix.")
                        if not requirement.marker.evaluate(target):
                            continue
                    if requirement.url or requirement.extras:
                        raise ValueError("Runtime URLs or extras need explicit offline bundle support.")
                    dependency = canonicalize_name(requirement.name)
                    available = by_name.get(dependency)
                    if available is None or not requirement.specifier.contains(available.version):
                        raise ValueError(f"Missing or incompatible wheel {dependency} for {system} Python {python}.")
                    pending.append(dependency)
            if used != by_name.keys():
                raise ValueError("The same runtime wheel set must apply to every supported target.")


def load_locked_wheels(locks, wheelhouse=None):
    # Only exact public, hash-pinned file URLs; no redirects or ambient proxy credentials.
    opener = build_opener(ProxyHandler({}), NoRedirect()) if wheelhouse is None else None
    wheels = []
    for lock in locks:
        if wheelhouse is None:
            assert opener is not None
            with opener.open(lock.url, timeout=30) as stream:
                data = stream.read()
        else:
            path = wheelhouse / lock.filename
            if path.is_symlink() or not path.is_file():
                raise ValueError("Local wheelhouse is missing an expected runtime wheel.")
            data = path.read_bytes()
        if sha256(data).hexdigest() != lock.digest:
            raise ValueError("Runtime wheel failed its pinned SHA-256 check.")
        wheels.append(inspect_wheel(lock.filename, data))
    return wheels


def zip_bundle(wheels):
    validate_targets(wheels)
    ordered = sorted(wheels, key=lambda wheel: wheel.name)
    bversion = next(wheel.version for wheel in ordered if wheel.name == "batoon")
    files = {
        "README-offline.txt": README.format(version=bversion).encode("utf-8"),
        "requirements-offline.txt": "".join(
            f"{wheel.name}=={wheel.version} --hash=sha256:{wheel.digest}\n" for wheel in ordered
        ).encode("ascii"),
        **{f"wheelhouse/{wheel.filename}": wheel.data for wheel in ordered},
    }
    files["SHA256SUMS"] = "".join(
        f"{sha256(content).hexdigest()}  {name}\n" for name, content in sorted(files.items())
    ).encode("ascii")
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for name, content in sorted(files.items()):
            archive.writestr(name, content)
    return output.getvalue()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path, help="exact built Batoon wheel")
    parser.add_argument("--output", required=True, type=Path, help="new output ZIP (never overwritten)")
    parser.add_argument("--wheelhouse", type=Path, help="reuse hash-verified runtime wheels from a local directory")
    args = parser.parse_args(argv)
    try:
        if args.output.suffix != ".zip" or args.output.exists() or args.output.is_symlink():
            raise ValueError("Choose a new output filename ending in .zip.")
        wheel = inspect_wheel(args.wheel.name, args.wheel.read_bytes())
        expected = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
        if wheel.name != "batoon" or str(wheel.version) != expected:
            raise ValueError("Batoon wheel version must match this source tree.")
        runtime = load_locked_wheels(parse_lock(LOCK.read_text(encoding="utf-8")), args.wheelhouse)
        bundle = zip_bundle([wheel, *runtime])
        created = False
        try:
            with args.output.open("xb") as stream:
                created = True
                stream.write(bundle)
        except OSError:
            if created:
                args.output.unlink(missing_ok=True)
            raise
    except OSError:
        print("Offline bundle failed: could not read, download, or write the expected files.", file=sys.stderr)
        return 1
    except ValueError as error:
        print(f"Offline bundle failed: {error}", file=sys.stderr)
        return 1
    print(f"Offline ZIP SHA-256: {sha256(bundle).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
