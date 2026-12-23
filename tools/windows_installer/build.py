"""Wrap one independently verified full portable release in an unsigned NSIS setup."""
import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import tempfile
from pathlib import Path, PurePosixPath

TOOL = Path(__file__).resolve().parent
ROOT = TOOL.parents[1]
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
GIT_SHA = re.compile(r"[0-9a-f]{40}\Z")
DOS_DEVICE = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])\Z", re.I)


def digest(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def check_relative(name):
    rel = PurePosixPath(name)
    if (rel.is_absolute() or not rel.parts or str(rel) != name
            or any(p in {".", ".."} or p.endswith((".", " "))
                   or any(c in '<>:"\\|?*' or ord(c) < 32 for c in p)
                   or DOS_DEVICE.fullmatch(p.split(".")[0].rstrip()) for p in rel.parts)):
        raise ValueError(f"Not a safe Windows payload path: {name!r}")
    return rel


def inspect_payload(source, expected):
    names = set()
    actual = set()
    for base, dirs, files in os.walk(source):
        for name in dirs + files:
            entry = Path(base) / name
            attrs = entry.lstat()
            if entry.is_symlink() or getattr(attrs, "st_file_attributes", 0) & 0x400:
                raise ValueError(f"Refusing linked input: {entry}")
            if not (stat.S_ISREG(attrs.st_mode) or stat.S_ISDIR(attrs.st_mode)):
                raise ValueError(f"Refusing special input: {entry}")
            rel = check_relative(entry.relative_to(source).as_posix()).as_posix()
            if rel.casefold() in names:
                raise ValueError(f"Windows path collision: {rel}")
            names.add(rel.casefold())
            if name in files:
                actual.add(rel)
    manifest = source / "FILES.json"
    if digest(manifest) != expected:
        raise ValueError("FILES.json does not match the external SHA-256")
    listing = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(listing, dict) or actual != set(listing) | {"FILES.json"}:
        raise ValueError("Payload files don't match the manifest")
    for name, sha in listing.items():
        if (name in {"FILES.json", "Uninstall.exe"}
                or not isinstance(sha, str) or not SHA256.fullmatch(sha)
                or digest(source / name) != sha):
            raise ValueError(f"Unexpected path or invalid checksum: {name}")
    if names & {"uninstall.exe"}:
        raise ValueError("Reserved installer payload path")
    if not {"TideSeeker.exe", "DEPENDENCIES.json", "README.md", "resources/app/build/icon.ico"} <= actual:
        raise ValueError("Not a TideSeeker portable payload")
    with (source / "TideSeeker.exe").open("rb") as binary:
        header = binary.read(64)
        if len(header) != 64 or header[:2] != b"MZ":
            raise ValueError("TideSeeker.exe does not have a PE header")
        binary.seek(struct.unpack_from("<I", header, 60)[0])
        if binary.read(6) != b"PE\0\0d\x86":
            raise ValueError("TideSeeker.exe must be a Windows x64 executable")
    return listing


def nsis_path(path):
    return str(path).replace("$", "$$")


def generate_include(stage, files):
    paths = [PurePosixPath(name) for name in sorted(files)]
    dirs = sorted({d for p in paths for d in p.parents if d.parts},
                  key=lambda d: (len(d.parts), d))
    lines = ["!macro InstallPayload"]
    active = None
    for p in paths:
        if p.parent != active:
            dest = "\\".join(p.parent.parts)
            lines.append(f'  SetOutPath "$INSTDIR\\{nsis_path(dest)}"')
            lines.append("  IfErrors failed")
            active = p.parent
        lines.extend((f'  File "{nsis_path(stage.joinpath(*p.parts))}"', "  IfErrors failed"))
    lines += ["!macroend", "!macro ValidateDirectories"]
    for directory in dirs:
        path = nsis_path("\\".join(directory.parts))
        lines.append(f'  !insertmacro RejectReparse "$INSTDIR\\{path}"')
    lines += ["!macroend", "!macro DeletePayload"]
    for p in paths:
        path = nsis_path("\\".join(p.parts))
        lines.append(f'  Delete "$INSTDIR\\{path}"')
    lines += ["!macroend", "!macro RemoveDirectories"]
    for directory in reversed(dirs):
        path = nsis_path("\\".join(directory.parts))
        lines.append(f'  RMDir "$INSTDIR\\{path}"')
    lines.append("!macroend")
    return "\n".join(lines) + "\n"


def setup_filename(display_version, source_commit, *, include_commit=False):
    suffix = f"-{source_commit[:7]}" if include_commit else ""
    return f"TideSeeker-{display_version}{suffix}-x64-Setup.exe"


def build(
    source,
    output,
    expected,
    makensis,
    *,
    source_commit=None,
    expected_tree=None,
    portable_zip_sha256=None,
    include_commit=False,
):
    if not SHA256.fullmatch(expected):
        raise ValueError("Supply the lowercase external SHA-256 of FILES.json")
    if portable_zip_sha256 is not None and not SHA256.fullmatch(portable_zip_sha256):
        raise ValueError("Supply a lowercase SHA-256 for --portable-zip-sha256")
    if expected_tree is not None and not GIT_SHA.fullmatch(expected_tree):
        raise ValueError("Supply a lowercase 40-char Git tree hash for --expected-tree")
    if source_commit is None:
        source_commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip()
    if not GIT_SHA.fullmatch(source_commit):
        raise ValueError("Supply a lowercase 40-char Git commit hash for --source-commit")
    source, output = source.resolve(), output.resolve()
    if output.is_relative_to(source) or source.is_relative_to(output) or output.exists():
        raise ValueError("Use a fresh output folder outside the portable input")
    switch = "/" if os.name == "nt" else "-"
    version = subprocess.check_output([makensis, switch + "VERSION"], text=True).strip()
    if version not in {"v3.13", "v3.13-1"}:
        raise ValueError(f"Expected NSIS 3.13, found {version}")
    listing = inspect_payload(source, expected)
    dependencies = json.loads((source / "DEPENDENCIES.json").read_text(encoding="utf-8"))
    source_tree = dependencies.get("git_tree")
    if not isinstance(source_tree, str) or not GIT_SHA.fullmatch(source_tree):
        raise ValueError("DEPENDENCIES.json is missing a valid git_tree")
    if expected_tree is not None and source_tree != expected_tree:
        raise ValueError("Not the expected application tree")
    build_id = expected[:16]
    display_version = json.loads((ROOT / "apps/desktop/package.json").read_text())["version"]
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){2}(?:-[0-9A-Za-z.-]+)?", display_version):
        raise ValueError("Unexpected desktop version")
    with tempfile.TemporaryDirectory(prefix="tideseeker-installer-") as folder:
        work = Path(folder)
        stage = work / "payload"
        for name, sha in {**listing, "FILES.json": expected}.items():
            out = stage / name
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, out)
            if digest(out) != sha:
                raise ValueError(f"Input changed while staging: {name}")
        icon = stage / "resources/app/build/icon.ico"
        include = work / "payload.nsh"
        include.write_text(generate_include(stage, {*listing, "FILES.json"}),
                           encoding="utf-8-sig")
        setup_name = setup_filename(
            display_version, source_commit, include_commit=include_commit
        )
        setup = work / setup_name
        definitions = {"BRAND_ICON": icon, "SETUP_OUTPUT": setup, "PAYLOAD_INCLUDE": include,
                       "BUILD_ID": build_id, "DISPLAY_VERSION": display_version,
                       "WIZARD_ART": TOOL / "art/wizard.bmp",
                       "HEADER_ART": TOOL / "art/header.bmp",
                       "WINDOWS_VERSION": display_version.split("-", 1)[0] + ".0"}
        subprocess.run([makensis, switch + "V2", *(f"{switch}D{k}={v}" for k, v in
                       definitions.items()), str(TOOL / "setup.nsi")], check=True)
        checksum = digest(setup)
        output.mkdir()
        shutil.copyfile(setup, output / setup_name)
        (output / "SHA256SUMS").write_text(f"{checksum}  {setup_name}\n", encoding="ascii")
        (output / "INSTALLER.json").write_text(json.dumps({
            "artifact": setup_name, "sha256": checksum, "portable_manifest_sha256": expected,
            "app_version": display_version, "source_commit": source_commit,
            "source_tree": source_tree, "portable_zip_sha256": portable_zip_sha256,
            "makensis": version, "publisher_signature_verified": False,
            "status": "unsigned-internal-acceptance-candidate",
        }, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("portable", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--manifest-sha256", required=True)
    parser.add_argument("--makensis", default="makensis")
    parser.add_argument("--source-commit")
    parser.add_argument("--expected-tree")
    parser.add_argument("--portable-zip-sha256")
    parser.add_argument("--include-commit", action="store_true")
    args = parser.parse_args()
    build(
        args.portable,
        args.output,
        args.manifest_sha256,
        args.makensis,
        source_commit=args.source_commit,
        expected_tree=args.expected_tree,
        portable_zip_sha256=args.portable_zip_sha256,
        include_commit=args.include_commit,
    )


if __name__ == "__main__":
    main()
