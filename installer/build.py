"""Build the installers of the desktop app. Runs the same way here and on GitHub Actions.

    python installer/build.py --version 0.3.57

Creates in dist/release/:
- Semente-Instalador-X.exe: everything, for a first install or when the runtime changed.
- Semente-Atualizacao-X.exe: only the app, downloaded by installed copies with the same runtime.
- latest.json: what installed copies read to find out there is a new version.

The runtime (Python, libraries, FFmpeg and Deno) is large and rarely changes. Its id is a hash of
runtime.json + requirements.txt, and it is only rebuilt when they change.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from email.parser import HeaderParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
DESKTOP = ROOT / "desktop"
RUNTIME_SPEC = HERE / "runtime.json"
REQUIREMENTS = HERE / "requirements.txt"
INNO = {
    "url": "https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe",
    "sha256": "a549929319f9120716677c685535ca4671e4b937b5fdc87e2585f32d8eb30e8c",
}
# Relative to runtime/python: its own libraries, then yt-dlp and the engine of the app folder.
PYTHON_PATHS = ["python312.zip", ".", r"Lib\site-packages", r"..\..\vendor", r"..\.."]
WHEELS = ["--platform", "win_amd64", "--python-version", "3.12", "--implementation", "cp", "--only-binary=:all:"]
FILTERS = "ass colorbalance curves eq hqdn3d hue loudnorm perspective unsharp".split()


def run(*cmd: object, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run([str(c) for c in cmd], check=True, **kwargs)


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fetch(spec: dict[str, str], cache: Path) -> Path:
    """Pinned download: a file that does not match its hash is never used."""
    path = cache / spec["url"].rsplit("/", 1)[1]
    if not path.is_file() or sha256(path) != spec["sha256"]:
        print(f"Baixando {spec['url']}", flush=True)
        cache.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".partial")
        with urllib.request.urlopen(spec["url"], timeout=60) as response, partial.open("wb") as f:
            shutil.copyfileobj(response, f)
        if (got := sha256(partial)) != spec["sha256"]:
            raise SystemExit(f"{path.name}: hash {got} diferente do esperado")
        partial.replace(path)
    return path


def runtime_id() -> str:
    digest = hashlib.sha256()
    for file in (RUNTIME_SPEC, REQUIREMENTS):
        digest.update(file.read_text(encoding="utf-8").encode())  # same id whatever the line endings
    return digest.hexdigest()[:12]


def pip_install(target: Path, *args: object) -> None:
    run(sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--no-compile", "--target", target, *WHEELS, *args)


def precompile(python: Path, *folders: Path) -> None:
    """Bytecode that stays valid after the installer copies the files: the first start is not slow."""
    run(python, "-m", "compileall", "-q", "-j", "0", "--invalidation-mode", "unchecked-hash", *folders)


def build_runtime(out: Path, cache: Path) -> str:
    rid = runtime_id()
    marker = out / "id.txt"
    if marker.is_file() and marker.read_text() == rid:
        print(f"Runtime {rid} já montado")
        return rid
    print(f"Montando o runtime {rid}", flush=True)
    shutil.rmtree(out, ignore_errors=True)
    spec = json.loads(RUNTIME_SPEC.read_text(encoding="utf-8"))
    python, programs, licenses = out / "python", out / "bin", out / "licenses"
    for folder in (python, programs, licenses):
        folder.mkdir(parents=True)

    with zipfile.ZipFile(fetch(spec["python"], cache)) as z:
        z.extractall(python)
    (python / "python312._pth").write_text("\n".join(PYTHON_PATHS) + "\n", encoding="utf-8")
    packages = python / "Lib" / "site-packages"
    pip_install(packages, "--no-deps", "--require-hashes", "-r", REQUIREMENTS)
    # Clean Windows installs lack the Visual C++ libraries that some packages need. Windows looks
    # for them next to python.exe.
    for dll in packages.rglob("*140*.dll"):
        if re.fullmatch(r"(msvcp|vcruntime|vcomp|concrt)140(_\w+)?\.dll", dll.name.lower()):
            if not (python / dll.name).exists():
                shutil.copy2(dll, python / dll.name)
    shutil.rmtree(packages / "bin", ignore_errors=True)
    precompile(python / "python.exe", packages)

    for name, wanted in (("ffmpeg", {"ffmpeg.exe", "ffprobe.exe"}), ("deno", {"deno.exe"})):
        with zipfile.ZipFile(fetch(spec[name], cache)) as z:
            for item in z.infolist():
                file = item.filename.rsplit("/", 1)[-1]
                if file in wanted:
                    with z.open(item) as src, (programs / file).open("wb") as dst:
                        shutil.copyfileobj(src, dst)
                elif file in ("LICENSE", "README.txt"):
                    (licenses / f"{name}-{file}").write_bytes(z.read(item))
    marker.write_text(rid)
    return rid


def build_exe(version: str) -> Path:
    config = DESKTOP / "wails.json"
    original = config.read_bytes()
    data = json.loads(original)
    data["info"]["productVersion"] = version  # shown in the file properties
    config.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        run(shutil.which("wails") or "wails", "build", "-trimpath", "-ldflags", f"-X main.version={version}", cwd=DESKTOP)
    finally:
        config.write_bytes(original)
    return DESKTOP / "build" / "bin" / "semente.exe"


def build_app(out: Path, exe: Path, python: Path) -> None:
    """Everything that changes from one version to the next."""
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    shutil.copy2(exe, out / "semente.exe")
    shutil.copytree(ROOT / "engine", out / "engine", ignore=shutil.ignore_patterns("__pycache__", "tk_gui.py"))

    # YouTube changes often and only the newest yt-dlp keeps up, so it travels with the app. It
    # says which version of its companion (the JavaScript challenge solver) it needs.
    vendor = out / "vendor"
    pip_install(vendor, "--no-deps", "yt-dlp")
    metadata = next(vendor.glob("yt_dlp-*.dist-info")) / "METADATA"
    requires = HeaderParser().parsestr(metadata.read_text(encoding="utf-8")).get_all("Requires-Dist") or []
    solver = next(r.split(";")[0].strip() for r in requires if r.startswith("yt-dlp-ejs"))
    pip_install(vendor, "--no-deps", solver)
    shutil.rmtree(vendor / "bin", ignore_errors=True)
    shutil.rmtree(vendor / "share", ignore_errors=True)
    precompile(python, out / "engine", vendor)

    licenses = out / "licenses"
    shutil.copytree(HERE / "licenses", licenses)
    shutil.copy2(ROOT / "LICENSE", licenses / "Semente.txt")
    jassub = DESKTOP / "frontend" / "public" / "jassub" / "LICENSE.txt"
    angular = DESKTOP / "frontend" / "dist" / "frontend" / "3rdpartylicenses.txt"
    for source, name in ((jassub, "JASSUB.txt"), (angular, "interface.txt")):
        if source.is_file():
            shutil.copy2(source, licenses / name)


def smoke_test(app: Path, runtime: Path) -> None:
    """Start the packaged engine as a clean computer would. Every commit reaches the users by
    itself, so a version that does not even start must stop here."""
    with tempfile.TemporaryDirectory(prefix="semente-smoke-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp) / "Semente"
        shutil.copytree(app, root)
        shutil.copytree(runtime, root / "runtime")
        system = os.environ.get("SystemRoot", r"C:\Windows")
        env = {
            "SystemRoot": system,
            "PATH": os.pathsep.join([str(root / "runtime" / "bin"), rf"{system}\System32", system]),
            "TEMP": tmp,
            "TMP": tmp,
            "USERPROFILE": tmp,
            "LOCALAPPDATA": tmp,
            "SEMENTE_DATA_DIR": str(Path(tmp) / "data"),
            "SEMENTE_CACHE_DIR": str(Path(tmp) / "cache"),
        }
        python = [root / "runtime" / "python" / "python.exe", "-X", "utf8"]
        kwargs = {"cwd": root, "env": env, "timeout": 180}
        modules = [
            ".".join(p.relative_to(root).with_suffix("").parts).removesuffix(".__init__")
            for p in sorted((root / "engine").rglob("*.py"))
            if p.name not in ("moviepy_render.py", "__main__.py")
        ]
        code = f"import importlib\nfor m in {[*modules, 'yt_dlp', 'yt_dlp_ejs', 'faster_whisper', 'cv2', 'requests']!r}: importlib.import_module(m)"
        run(*python, "-c", code, **kwargs)
        listed = run("ffmpeg", "-hide_banner", "-filters", executable=root / "runtime" / "bin" / "ffmpeg.exe", capture_output=True, text=True, **kwargs)
        missing = set(FILTERS) - {line.split()[1] for line in listed.stdout.splitlines() if len(line.split()) > 2}
        if missing:
            raise SystemExit(f"Filtros ausentes no FFmpeg: {', '.join(sorted(missing))}")
        run("deno", "--version", executable=root / "runtime" / "bin" / "deno.exe", stdout=subprocess.DEVNULL, **kwargs)
        bridge = run(
            *python, "-u", "-m", "engine.interfaces.bridge",
            input='{"id":"1","cmd":"ping"}\n{"id":"2","cmd":"quit"}\n', capture_output=True, encoding="utf-8", **kwargs,
        )  # fmt: skip
        events = {e["type"]: e for e in map(json.loads, bridge.stdout.splitlines())}
        if "pong" not in events or not events["ready"]["ffmpeg"]:
            raise SystemExit(f"O motor empacotado não respondeu como esperado:\n{bridge.stdout}\n{bridge.stderr}")
    print("Pacote verificado: o motor inicia e encontra tudo de que precisa", flush=True)


def inno_compiler(tools: Path, cache: Path) -> Path:
    compiler = tools / "inno" / "ISCC.exe"
    if not compiler.is_file():
        setup = fetch(INNO, cache)
        run(setup, "/PORTABLE=1", "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", f"/DIR={compiler.parent}")
    return compiler


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True, help="X.Y.Z")
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--exe", type=Path, help="usar este executável em vez de compilar")
    parser.add_argument("--define", action="append", default=[], help="definição extra para semente.iss (testes)")
    args = parser.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
        parser.error("--version deve ser X.Y.Z")

    out = args.out.resolve()
    cache, app, runtime, release = out / "cache", out / "app", out / "runtime", out / "release"
    rid = build_runtime(runtime, cache)
    build_app(app, args.exe or build_exe(args.version), runtime / "python" / "python.exe")
    smoke_test(app, runtime)

    shutil.rmtree(release, ignore_errors=True)
    release.mkdir(parents=True)
    compiler = inno_compiler(out / "tools", cache)
    manifest: dict[str, object] = {"version": args.version, "runtime": rid}
    for kind, name in (("installer", "Instalador"), ("update", "Atualizacao")):
        file = f"Semente-{name}-{args.version}"
        defines = {"AppVersion": args.version, "RuntimeId": rid, "App": app, "Output": release, "OutputName": file}
        if kind == "installer":
            defines["Runtime"] = runtime
        print(f"Criando {file}.exe", flush=True)
        run(compiler, "/Qp", *(f"/D{k}={v}" for k, v in defines.items()), *(f"/D{d}" for d in args.define), HERE / "semente.iss")
        path = release / f"{file}.exe"
        manifest[kind] = {"name": path.name, "sha256": sha256(path), "size": path.stat().st_size}
        print(f"   {path.stat().st_size / 1e6:.1f} MB")
    (release / "latest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
