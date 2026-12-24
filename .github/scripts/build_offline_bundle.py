"""Build a hash-pinned offline Batoon ZIP from an exact local wheel.

The maintainer interpreter needs PyPA packaging; it is not a Batoon runtime dependency.
"""
import argparse
from collections import Counter
from dataclasses import dataclass, field
from email import message_from_bytes
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import stat
import sys
import tomllib
import unicodedata
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener
from zipfile import BadZipFile, ZIP_DEFLATED, ZipFile, ZipInfo

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import SpecifierSet
from packaging.tags import Tag
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging.version import Version

from wheel_smoke import verify_batoon_wheel_license, verify_wheel_artifact


ROOT = Path(__file__).resolve().parents[2]
LOCK = Path(__file__).with_name("offline-runtime.lock")
TARGETS = (
    ("Linux", "linux", "posix", "x86_64"),
    ("Windows", "win32", "nt", "AMD64"),
)
PYTHONS = ("3.11", "3.12", "3.13")
UNIVERSAL = {Tag("py3", "none", "any")}
WHEEL_FILENAME = re.compile(r"[A-Za-z0-9_.!+-]+\.whl")
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{prefix}{suffix}" for prefix in ("COM", "LPT") for suffix in "123456789¹²³"
}
MAX_METADATA_BYTES = 2 * 1024 * 1024
UNMODELED_MARKERS = re.compile(
    r"\b(?:python_full_version|implementation_version|platform_machine|platform_release|platform_version)\b"
)

README = r"""Batoon {version}: offline install (Linux or Windows, x86-64 only; CPython 3.11, 3.12 or 3.13)

You need a supported Python interpreter with working venv and pip already
installed. This ZIP does not contain Python, pip, or a Bale token. Check the
ZIP's SHA-256 against the value supplied through a trusted channel before
extracting it. SHA256SUMS checks the extracted files; it is not a signature.

Before extracting: open a terminal in the folder containing the downloaded
ZIP. Use the actual filename if it differs from the example below.

Windows PowerShell (ZIP hash):
(Get-FileHash -Algorithm SHA256 -LiteralPath '.\batoon-{version}-offline.zip').Hash

Linux Bash (ZIP hash):
sha256sum -- 'batoon-{version}-offline.zip'

Compare all 64 hexadecimal digits (case does not matter) with the trusted
SHA-256 for this exact version and file. Stop if the hash differs, is missing,
or the command fails. Do not treat the ZIP's own SHA256SUMS as independent
proof of its origin.

Extract into a fresh folder, open a new terminal there, and create a new,
empty .venv. Commands below use Python 3.12 as an example; select your
preinstalled 3.11 or 3.13 explicitly if needed. If python3.12 is not named
that way on your Linux system, first verify your python3 version. No venv
activation is needed. PIP_CONFIG_FILE excludes ambient pip configuration
for this terminal; close the terminal when done. Python's -I keeps these
commands on the selected interpreter's packages, ignoring PYTHONPATH and
modules in the current folder.

Windows PowerShell:
py -3.12 -I -m venv .venv
$env:PIP_CONFIG_FILE = 'nul'
& '.\.venv\Scripts\python.exe' -I -m pip --isolated install --disable-pip-version-check --no-cache-dir --no-index --only-binary=:all: --require-hashes --find-links wheelhouse -r requirements-offline.txt
& '.\.venv\Scripts\python.exe' -I -m batoon --version
& '.\.venv\Scripts\python.exe' -I -m batoon doctor --environment-only

Linux Bash:
python3.12 -I -m venv .venv
export PIP_CONFIG_FILE=/dev/null
./.venv/bin/python -I -m pip --isolated install --disable-pip-version-check --no-cache-dir --no-index --only-binary=:all: --require-hashes --find-links wheelhouse -r requirements-offline.txt
./.venv/bin/python -I -m batoon --version
./.venv/bin/python -I -m batoon doctor --environment-only

The environment-only doctor checks installed package metadata and Python
without looking up a token; exit 0 means those local metadata checks passed.
No network is needed to install or run doctor. A real bot needs a Bale token
and network access when you choose to run it. LICENSE applies to Batoon;
dependency wheels retain their own licenses.

Optional: create and test a first bot while still offline. From the same
extracted folder, choose a new project directory (offline-bot must not yet
exist), then run its synthetic starter test. No token, Internet or different
Python environment is needed.
Enter each line separately; stop if a command fails. The local exercise uses
-E instead of -I so it can import the project from the current folder while
still ignoring PYTHONPATH.

Windows PowerShell:
& '.\.venv\Scripts\python.exe' -I -m batoon init offline-bot --with-test
Set-Location offline-bot
& '..\.venv\Scripts\python.exe' -E -m unittest -v test_bot

Linux Bash:
./.venv/bin/python -I -m batoon init offline-bot --with-test
cd offline-bot
../.venv/bin/python -E -m unittest -v test_bot

OK means the synthetic /start exercise passed, not that Bale was contacted.
See the generated bot.py and README.md to continue learning offline.

راهنمای فارسی نصب آفلاین
-----------------------
این بسته برای ویندوز و لینوکس با معماری x86-64 و CPython نسخهٔ 3.11، 3.12 یا 3.13 تهیه می‌شود. نصب بودن پایتون همراه venv و pip از قبل لازم است؛ خود پایتون و توکن بله در ZIP نیستند.
۱. پیش از استخراج، SHA-256 خود ZIP را با مقدار دریافتی از منبع مورداعتماد مقایسه کنید. SHA256SUMS فقط برای بررسی فایل‌های استخراج‌شده است و امضای دیجیتال نیست. ترمینال را در پوشهٔ خود ZIP باز کنید و فرمان Get-FileHash (ویندوز) یا sha256sum (لینوکس) در بخش Before extracting بالا را با نام واقعی فایل اجرا کنید. هر ۶۴ رقم هگزادسیمال را با هش مورداعتماد همان فایل مقایسه کنید؛ حروف بزرگ و کوچک تفاوتی ندارند. اگر هش ندارید، یکسان نیست یا فرمان خطا داد، ادامه ندهید.
۲. ZIP را در پوشه‌ای تازه استخراج کنید و ترمینال جدیدی در همان پوشه باز کنید. دستورهای بخش Windows PowerShell یا Linux Bash در بالا را به‌ترتیب وارد کنید. نمونه از پایتون 3.12 استفاده می‌کند؛ اگر 3.11 یا 3.13 دارید، همان نسخه را صریحاً انتخاب کنید. اگر در لینوکس python3.12 وجود ندارد اول نسخهٔ python3 را بررسی کنید.
۳. دستور اول یک محیط مجازی تازه به نام .venv می‌سازد. خط تنظیم PIP_CONFIG_FILE را نیز اجرا کنید تا تنظیمات نصب قبلی وارد این نصب نشوند. دستور طولانی pip همهٔ وابستگی‌ها را از wheelhouse با بررسی هش نصب می‌کند؛ نیازی به فعال‌سازی محیط یا اینترنت نیست. گزینهٔ -I مانع استفاده از PYTHONPATH و ماژول‌های پوشهٔ جاری در دستورهای نصب و بررسی می‌شود؛ آزمون پروژه از -E استفاده می‌کند تا بتواند فایل‌های همان پوشه را بخواند.
۴. دستور --version نسخهٔ نصب‌شده را نشان می‌دهد. doctor --environment-only نسخهٔ پایتون و فرادادهٔ نصب را بدون خواندن توکن بررسی می‌کند؛ کد خروج صفر یعنی همین بررسی محلی موفق بوده، نه اینکه ارتباط با بله بررسی شده است. برای اجرای واقعی بازو، توکن بله و دسترسی شبکه لازم خواهد بود.
۵. برای ساخت و آزمون اولین بازو بدون توکن یا اینترنت، دستورهای بخش Optional بالا را از همان پوشهٔ استخراج‌شده اجرا کنید. نام offline-bot نباید قبلاً وجود داشته باشد. دستورها را جداگانه وارد کنید و اگر خطایی دیدید ادامه ندهید. نتیجهٔ OK یعنی تمرین ساختگی /start موفق بوده، نه اینکه اتصال به بله بررسی شده است. سپس فایل‌های bot.py و README.md همان پروژه را بخوانید؛ اجرای واقعی بازو برای این تمرین لازم نیست. پس از پایان کار ترمینال را ببندید.
فایل LICENSE مجوز Batoon است و هر بستهٔ وابسته مجوز مستقل خودش را دارد.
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
    license_bytes: bytes | None = field(default=None, repr=False)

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
        components = parsed.path.split("/")[2:]
        if (not WHEEL_FILENAME.fullmatch(filename) or tags != UNIVERSAL
                or name == "batoon" or name in names or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or parsed.scheme != "https" or parsed.netloc != "files.pythonhosted.org"
                or parsed.query or parsed.fragment or not parsed.path.startswith("/packages/")
                or not components or components[-1] != filename
                or any(not re.fullmatch(r"[A-Za-z0-9_.!+-]+", part) or part in {".", ".."}
                       for part in components)):
            raise ValueError("Runtime lock must contain unique, hash-pinned universal PyPI wheels.")
        names.add(name)
        locks.append(LockedWheel(filename, digest, url))
    return locks


def _validate_wheel_members(archive):
    """Reject unsafe names and ambiguous filesystem layouts before inspecting a wheel."""
    nodes = {}
    members = {}
    for member in archive.infolist():
        directory = member.is_dir()
        name = member.filename[:-1] if directory else member.filename
        parts = name.split("/")
        file_type = stat.S_IFMT(member.external_attr >> 16)
        if (member.orig_filename != member.filename or member.flag_bits & 1
                or file_type not in (0, stat.S_IFDIR if directory else stat.S_IFREG)
                or any(part in {"", ".", ".."} or part.endswith((".", " "))
                       or part.partition(".")[0].rstrip(" ").upper() in WINDOWS_RESERVED
                       or any(char in '<>:"\\|?*' or ord(char) < 32 or ord(char) == 127 for char in part)
                       for part in parts)):
            raise ValueError("Wheel contains an unsafe path or nonregular member.")
        for index in range(1, len(parts) + 1):
            prefix = "/".join(parts[:index])
            key = unicodedata.normalize("NFC", prefix).casefold()
            node = (prefix, directory or index < len(parts))
            if nodes.setdefault(key, node) != node:
                raise ValueError("Wheel member paths collide on a supported filesystem.")
        if name in members:
            raise ValueError("Wheel contains duplicate member paths.")
        members[name] = member
    return members


def _read_metadata(archive, member):
    if member.is_dir() or member.file_size > MAX_METADATA_BYTES:
        raise ValueError("Wheel metadata is not a small regular file.")
    parsed = message_from_bytes(archive.read(member))
    if parsed.defects:
        raise ValueError("Wheel metadata contains malformed headers.")
    return parsed


def _wheel_headers(archive, dist_info):
    members = _validate_wheel_members(archive)
    metadata_path, wheel_path = f"{dist_info}/METADATA", f"{dist_info}/WHEEL"
    roots = {path.partition("/")[0] for path in members}
    if ({root for root in roots if root.casefold().endswith(".dist-info")} != {dist_info}
            or metadata_path not in members or wheel_path not in members):
        raise ValueError("Wheel dist-info directory must match its filename.")
    # pip needs RECORD when installing any dependency, not only Batoon.
    # Exact wheel bytes are separately pinned; this is a structural preflight.
    record = members.get(f"{dist_info}/RECORD")
    if record is None or record.is_dir() or record.file_size == 0:
        raise ValueError("Wheel dist-info must contain a nonempty regular RECORD file.")
    info = _read_metadata(archive, members[metadata_path])
    wheel_info = _read_metadata(archive, members[wheel_path])
    if (len(info.get_all("Name", [])) != 1 or len(info.get_all("Version", [])) != 1
            or len(info.get_all("Requires-Python", [])) > 1):
        raise ValueError("Wheel identity and Python metadata must have unambiguous headers.")
    return info, wheel_info


def inspect_wheel(filename, data, expected_license=None):
    if not WHEEL_FILENAME.fullmatch(filename):
        raise ValueError("Expected a safe wheel filename.")
    try:
        name, version, _, tags = parse_wheel_filename(filename)
    except ValueError:
        raise ValueError("Cannot read expected wheel metadata.") from None
    distribution, wheel_version, *_ = filename.split("-")
    dist_info = f"{distribution}-{wheel_version}.dist-info"
    license_bytes = None
    try:
        with ZipFile(BytesIO(data)) as archive:
            info, wheel_info = _wheel_headers(archive, dist_info)
            if name == "batoon":
                license_bytes = verify_batoon_wheel_license(archive, f"{dist_info}/METADATA", expected_license)
    except (BadZipFile, NotImplementedError):
        raise ValueError("Cannot read expected wheel contents.") from None
    try:
        metadata_name = canonicalize_name(info["Name"] or "")
        metadata_version = Version(info["Version"] or "")
        python = SpecifierSet(info["Requires-Python"] or "")
        dependencies = tuple(Requirement(requirement) for requirement in info.get_all("Requires-Dist", []))
    except (KeyError, ValueError):
        raise ValueError("Cannot read expected wheel metadata.") from None
    if (tags != UNIVERSAL or wheel_info.get_all("Tag") != ["py3-none-any"]
            or wheel_info.get_all("Root-Is-Purelib") != ["true"]
            or wheel_info.get_all("Wheel-Version") != ["1.0"]
            or metadata_name != name or metadata_version != version):
        raise ValueError("Wheel metadata must match its universal pure-Python filename.")
    return Wheel(filename, name, version, python, dependencies, data, license_bytes)


def verify_source_dependencies(wheel, declared):
    """Check this wheel advertises the same direct dependencies as the Batoon source."""
    if not isinstance(declared, list) or not all(isinstance(item, str) for item in declared):
        raise ValueError("Invalid direct dependency declarations in the source metadata.")
    try:
        expected = Counter(Requirement(item) for item in declared)
    except InvalidRequirement:
        raise ValueError("Invalid direct dependency declarations in the source metadata.") from None
    # Requirement equality accounts for distribution-name normalization and specifier order.
    # Count entries too, so a duplicated Requires-Dist header cannot pass as a single one.
    if Counter(wheel.dependencies) != expected:
        raise ValueError("Batoon wheel direct dependencies do not match the source metadata.")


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
        filename = lock.filename
        if not WHEEL_FILENAME.fullmatch(filename):
            raise ValueError("Invalid locked runtime wheel filename.")
        try:
            if wheelhouse is None:
                assert opener is not None
                with opener.open(lock.url, timeout=30) as stream:
                    data = stream.read()
            else:
                path = wheelhouse / filename
                if path.is_symlink() or not path.is_file():
                    raise ValueError(f"Local wheelhouse is missing a regular runtime wheel: {filename}.")
                data = path.read_bytes()
        except OSError:
            # Identify the public lock entry, not the local path, URL, or nested error.
            data = None
        if data is None:
            action = "download" if wheelhouse is None else "read"
            raise ValueError(f"Could not {action} the locked runtime wheel: {filename}.")
        if sha256(data).hexdigest() != lock.digest:
            raise ValueError(f"Runtime wheel failed its pinned SHA-256 check: {filename}.")
        wheels.append(inspect_wheel(filename, data))
    return wheels


def zip_bundle(wheels):
    validate_targets(wheels)
    ordered = sorted(wheels, key=lambda wheel: wheel.name)
    batoon = next(wheel for wheel in ordered if wheel.name == "batoon")
    if not batoon.license_bytes:
        raise ValueError("The Batoon wheel is missing its verified license.")
    files = {
        "LICENSE": batoon.license_bytes,
        "README-offline.txt": README.format(version=batoon.version).encode("utf-8"),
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
            # Keep the ZIP hash independent of builder time, timezone and host permissions.
            member = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            member.create_system = 3  # Interpret the documented permission bits as Unix modes.
            member.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(member, content, compress_type=ZIP_DEFLATED)
    return output.getvalue()


def write_bundle(destination, bundle):
    """Write a new ZIP only, removing partial content on failure or interruption."""
    created = complete = False
    original_error = None
    try:
        with destination.open("xb") as stream:
            created = True
            stream.write(bundle)
        complete = True
    except BaseException as error:
        original_error = error
        raise
    finally:
        if created and not complete:
            try:
                destination.unlink(missing_ok=True)
            except OSError:
                if original_error is None:
                    raise
                original_error.add_note("Could not remove the incomplete offline ZIP file.")


def require_regular_wheel(path):
    """Reject nonfiles before a local read, including FIFOs and leaf symlinks."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("Choose a regular, non-symlink input wheel file.")


def require_wheelhouse_directory(path):
    """Diagnose a bad local wheelhouse before inspecting any candidate wheel."""
    if path is not None:
        try:
            if path.is_dir():
                return
        except OSError:
            pass
        raise ValueError("Choose an existing, accessible directory for --wheelhouse.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path, help="exact built Batoon wheel")
    parser.add_argument("--output", required=True, type=Path, help="new output ZIP in an existing directory (never overwritten)")
    parser.add_argument("--wheelhouse", type=Path, help="reuse hash-verified runtime wheels from a local directory")
    args = parser.parse_args(argv)
    try:
        if args.output.suffix != ".zip" or args.output.exists() or args.output.is_symlink():
            raise ValueError("Choose a new output filename ending in .zip.")
        if not args.output.parent.is_dir():
            raise ValueError("Choose an existing directory for the output ZIP.")
        require_wheelhouse_directory(args.wheelhouse)
        require_regular_wheel(args.wheel)
        approved_license = (ROOT / "LICENSE").read_bytes()
        source = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        if source["name"] != "batoon":
            raise ValueError("The source tree must declare the Batoon package.")
        data = args.wheel.read_bytes()
        verify_wheel_artifact(args.wheel.name, data, source["version"], approved_license,
                              source["requires-python"], source_root=ROOT)
        wheel = inspect_wheel(args.wheel.name, data, approved_license)
        verify_source_dependencies(wheel, source.get("dependencies", []))
        runtime = load_locked_wheels(parse_lock(LOCK.read_text(encoding="utf-8")), args.wheelhouse)
        bundle = zip_bundle([wheel, *runtime])
        write_bundle(args.output, bundle)
    except KeyboardInterrupt as error:
        print("Offline bundle creation interrupted.", file=sys.stderr)
        if "Could not remove the incomplete offline ZIP file." in getattr(error, "__notes__", ()):
            print("Could not remove the incomplete offline ZIP file.", file=sys.stderr)
        return 130
    except OSError as error:
        print("Offline bundle failed: could not read, download, or write the expected files.", file=sys.stderr)
        if "Could not remove the incomplete offline ZIP file." in getattr(error, "__notes__", ()):
            print("Could not remove the incomplete offline ZIP file.", file=sys.stderr)
        return 1
    except (ValueError, BadZipFile) as error:
        print(f"Offline bundle failed: {error}", file=sys.stderr)
        return 1
    print(f"Offline ZIP SHA-256: {sha256(bundle).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
