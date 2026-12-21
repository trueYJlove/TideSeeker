"""Assemble an unsigned Windows x64 portable Beta; no installer, publisher or updater."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from email.parser import Parser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "apps/desktop"
# Python.org release file table, Windows embeddable package (64-bit).
PYTHON = "3.13.17"
PYTHON_SHA = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
BETA = "TideSeeker-Beta"


def sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def run(*args, cwd=ROOT):
    return subprocess.check_output(args, cwd=cwd, text=True, encoding="utf-8").strip()


def checked_archive(cache: Path, url: str, digest: str) -> Path:
    target = cache / url.rsplit("/", 1)[-1]
    if not target.exists():
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as temp:
            download = Path(temp) / target.name
            with urllib.request.urlopen(url, timeout=180) as src, download.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            if sha(download) != digest:
                raise ValueError(f"SHA256 mismatch: {url}")
            download.replace(target)
    if sha(target) != digest:
        raise ValueError(f"Invalid cache entry: {target}")
    return target


def desktop_licenses(app: Path, notices: Path) -> dict:
    """Follow runtime dependencies only, resolving pnpm symlinks and hoisting."""
    todo = [(app, dep) for dep in read_json(app / "package.json")["dependencies"]]
    inventory = {}
    while todo:
        owner, name = todo.pop()
        module = next(
            (parent / "node_modules" / name).resolve()
            for parent in (owner, *owner.parents)
            if (parent / "node_modules" / name / "package.json").is_file()
        )
        info = read_json(module / "package.json")
        key = f"{name}@{info['version']}"
        if key in inventory:
            continue
        inventory[key] = info.get("license")
        dest = notices / key
        dest.mkdir(parents=True)
        for entry in module.iterdir():
            if entry.name.lower().startswith(("license", "notice", "copyright")):
                if entry.is_dir():
                    shutil.copytree(entry, dest / entry.name)
                else:
                    shutil.copyfile(entry, dest / entry.name)
        if not any(dest.iterdir()):
            raise ValueError(f"Missing runtime license: {key}")
        todo.extend((module, dep) for dep in info.get("dependencies", {}))
    return inventory


def install_service(name: str, resources: Path, python_zip: Path, tmp: Path) -> dict:
    project = ROOT / "services" / name
    destination = resources / "services" / name
    engine = name == "quant-engine"
    runtime = destination / "runtime"
    with zipfile.ZipFile(python_zip) as archive:
        archive.extractall(runtime)
    # Preserve the repository-relative source layout used by builtin YAML and
    # AdapterWorker. No absolute .venv paths, PYTHONPATH, user site or pip.
    paths = ["python313.zip", ".", "../vendor"]
    if engine:
        paths.append("../src")
    (runtime / "python313._pth").write_text("\n".join(paths) + "\n", encoding="ascii")

    requirements = tmp / f"{name}.txt"
    extra = [] if engine else ["--extra", "akshare"]
    subprocess.run(
        ["uv", "export", "--locked", "--no-dev", "--no-emit-project", *extra,
         "--output-file", requirements], cwd=project, check=True, stdout=subprocess.DEVNULL,
    )
    vendor = destination / "vendor"
    subprocess.run(
        ["uv", "pip", "install", "--no-deps", "--require-hashes", "--only-binary=:all:",
         "--python-platform", "x86_64-pc-windows-msvc", "--python-version", PYTHON,
         "--link-mode=copy", "--target", vendor, "-r", requirements], cwd=project, check=True,
    )
    # Host-specific entry points may contain the build machine's absolute paths.
    # This directory is created under the private staging directory for this run.
    (vendor / ".lock").unlink(missing_ok=True)
    for folder in ("bin", "Scripts"):
        if (vendor / folder).is_dir():
            shutil.rmtree(vendor / folder)
    packages = {}
    for meta in sorted(vendor.glob("*.dist-info/METADATA")):
        info = Parser().parsestr(meta.read_text(encoding="utf-8"), headersonly=True)
        packages[info["Name"].lower()] = {
            "version": info["Version"],
            "license": info.get("License-Expression") or (info.get("License") or "").split("\n")[0],
            "notices": sorted(
                path.relative_to(vendor).as_posix() for path in meta.parent.rglob("*")
                if path.is_file() and path.name.lower().startswith(("license", "copying", "notice"))
            ),
        }
    required = (
        {"polars", "duckdb", "fastapi", "uvicorn", "pydantic", "pyyaml", "httpx"}
        if engine
        else {"baostock", "akshare"}
    )
    forbidden = {"pandas", "scipy", "tushare", "akshare", "baostock"}
    if not required <= packages.keys() or (engine and forbidden & packages.keys()):
        raise ValueError(f"Incorrect dependency closure for {name}")
    return {"uv.lock": sha(project / "uv.lock"), "packages": packages}

def copy_sources(resources: Path) -> None:
    paths = run(
        "git", "ls-files", "-z", "--", "services/quant-engine/src/quant_engine",
        "strategies/builtin", "services/data-adapters/worker.py",
    )
    for rel in paths.rstrip("\0").split("\0"):
        path = ROOT / rel
        if not path.exists():
            continue
        if path.suffix not in {".py", ".yaml", ".yml"} or path.resolve() != path:
            raise ValueError(f"Review unexpected service resource: {rel}")
        dest = resources / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)


def stage(tmp: Path, cache: Path) -> Path:
    home = tmp / BETA
    resources = home / "resources"
    app = resources / "app"
    npm = APP / "node_modules/electron"
    version = read_json(npm / "package.json")["version"]
    binary = f"electron-v{version}-win32-x64.zip"
    digest = read_json(npm / "checksums.json")[binary]
    electron_url = f"https://github.com/electron/electron/releases/download/v{version}/{binary}"
    python_url = f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip"
    python_zip = checked_archive(cache, python_url, PYTHON_SHA)
    with zipfile.ZipFile(checked_archive(cache, electron_url, digest)) as archive:
        archive.extractall(home)
    (home / "electron.exe").rename(home / "TideSeeker.exe")
    (resources / "default_app.asar").unlink(missing_ok=True)
    copy_sources(resources)
    # Vite also copies public files. Do not include a development-only file
    # (including an ignored file) someone happened to leave in public/.
    public = APP / "src/renderer/public"
    if {p.name for p in public.iterdir()} != {"theme-init.js", "pinyin-pro.LICENSE.txt"}:
        raise ValueError("Unexpected renderer public asset; review packaging allowlist")
    shutil.copytree(APP / "out", app / "out")
    (app / "build").mkdir()
    for icon in ("icon.ico", "icon.png"):
        shutil.copyfile(APP / "build" / icon, app / "build" / icon)
    package = read_json(APP / "package.json")
    app_info = {k: package[k] for k in ("version", "type", "main")}
    app_info.update(name="tideseeker-beta", productName="TideSeeker Beta")
    (app / "package.json").write_text(json.dumps(app_info), encoding="utf-8")
    shutil.copyfile(ROOT / "LICENSE", home / "LICENSE-TideSeeker.txt")
    shutil.copyfile(ROOT / "docs/windows-beta.md", home / "README.md")
    shutil.copyfile(ROOT / "tools/windows_beta/verify.py", home / "verify.py")
    dependencies = {
        "application": app_info,
        "git_tree": run("git", "write-tree"),
        "pnpm-lock.yaml": sha(ROOT / "pnpm-lock.yaml"),
        "node": run("node", "--version"),
        "uv": run("uv", "--version"),
        "electron": {"url": electron_url, "sha256": digest},
        "python": {"url": python_url, "sha256": PYTHON_SHA},
        "renderer": desktop_licenses(APP, home / "notices"),
    }
    for service in ("quant-engine", "data-adapters"):
        dependencies[service] = install_service(service, resources, python_zip, tmp)
    (home / "DEPENDENCIES.json").write_text(
        json.dumps(dependencies, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8",
    )
    return home


def inventory(home: Path) -> dict:
    files = {}
    for path in sorted(home.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Unexpected symlink: {path}")
        if not path.is_file():
            continue
        rel = path.relative_to(home).as_posix()
        if (path.suffix.lower() in {".db", ".sqlite", ".sqlite3", ".parquet", ".log", ".map", ".pyc"}
                or path.name.startswith(".env")):
            raise ValueError(f"Unexpected local file: {rel}")
        files[rel] = sha(path)
    for rel in (
        "TideSeeker.exe", "resources/app/out/renderer/index.html",
        "resources/app/out/preload/preload.cjs", "resources/app/out/main/main.js",
        "resources/services/quant-engine/src/quant_engine/main.py",
        "resources/services/data-adapters/worker.py",
        "resources/strategies/builtin/a_share_mf_core_v1.yaml",
        "resources/strategies/builtin/a_share_mf_quality_v1.yaml",
        "resources/strategies/builtin/a_share_mf_core_v2.yaml",
        "resources/strategies/builtin/a_share_mf_all_a_v2.yaml",
        "resources/strategies/builtin/a_share_st_momentum_v1.yaml",
        "resources/strategies/builtin/a_share_st_20cm_v1.yaml",
        "resources/services/quant-engine/runtime/python.exe",
        "resources/services/data-adapters/runtime/python.exe",
    ):
        if rel not in files:
            raise ValueError(f"Missing package file: {rel}")
    return files


def write_zip(home: Path, archive: Path, files: list[str]) -> None:
    with zipfile.ZipFile(archive, "x") as out:
        for rel in sorted(files):
            info = zipfile.ZipInfo(f"{BETA}/{rel}")
            info.compress_type = zipfile.ZIP_DEFLATED
            with (home / rel).open("rb") as src, out.open(info, "w") as dst:
                shutil.copyfileobj(src, dst)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "dist/runtime-cache")
    args = parser.parse_args()
    pnpm = shutil.which("pnpm")
    if not pnpm or run("node", "--version") != "v" + (ROOT / ".node-version").read_text().strip():
        raise RuntimeError("Install the pinned Node and pnpm first")
    if f"pnpm@{run(pnpm, '--version')}" != read_json(ROOT / "package.json")["packageManager"]:
        raise RuntimeError("Use the project's pinned pnpm")
    subprocess.run(["git", "diff", "--exit-code", "--quiet"], cwd=ROOT, check=True)
    subprocess.run(
        ["git", "diff", "--cached", "--exit-code", "--quiet"], cwd=ROOT, check=True
    )
    if run("git", "ls-files", "--others", "--exclude-standard", "--", "apps/desktop"):
        raise ValueError("Untracked desktop files: build from a clean checkout")
    subprocess.run([pnpm, "install", "--frozen-lockfile"], cwd=ROOT, check=True)
    subprocess.run([pnpm, "run", "build"], cwd=APP, check=True)
    output = ROOT / "dist"
    output.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ts-beta-") as folder:
        tmp = Path(folder)
        home = stage(tmp, args.cache.resolve())
        files = inventory(home)
        (home / "FILES.json").write_text(json.dumps(files, sort_keys=True), encoding="utf-8")
        checked = os.name == "nt"
        label = "" if checked else "-UNTESTED"
        tree = read_json(home / "DEPENDENCIES.json")["git_tree"]
        archive = tmp / f"{BETA}-{tree[:12]}-win-x64{label}.zip"
        write_zip(home, archive, [*files, "FILES.json"])
        with zipfile.ZipFile(archive) as bundle:
            if bundle.testzip() is not None:
                raise RuntimeError("ZIP integrity check failed")
            if checked:
                target = tmp / "解压 检查"
                bundle.extractall(target)
                check = target / BETA
                subprocess.run(
                    [check / "resources/services/quant-engine/runtime/python.exe", "-I", "-B", "-X",
                     "utf8", check / "verify.py"], cwd=check, check=True, timeout=120,
                )
        final = output / archive.name
        digest = sha(archive)
        if final.exists() and sha(final) != digest:
            raise FileExistsError(f"Different build already exists: {final}")
        if not final.exists():
            with tempfile.TemporaryDirectory(dir=output) as staging:
                part = Path(staging) / archive.name
                shutil.copyfile(archive, part)
                if sha(part) != digest:
                    raise ValueError("Copy failed")
                part.rename(final)
        final.with_suffix(".zip.sha256").write_text(f"{digest}  {final.name}\n", encoding="ascii")
        print(final, digest)
        if not checked:
            print("Cross-build only. Windows engine/adapter and desktop acceptance NOT verified.")


if __name__ == "__main__":
    main()
