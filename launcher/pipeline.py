"""Local ISO preparation pipeline.

The launcher does not ship PS3 firmware keys. Instead, users select an extracted
firmware/key directory and compatible local decryptor commands. Commands use
these placeholders: {input}, {output}, {firmware}, and {keys}.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import shlex
import shutil
import struct
import subprocess
import tempfile
import sys


class PipelineError(RuntimeError):
    pass


def self_info(path: pathlib.Path) -> dict:
    data = path.read_bytes()[:0x10]
    if len(data) < 0xC:
        raise PipelineError("EBOOT is too small to be a SELF")
    magic, version, key_revision, header_type, _meta = struct.unpack(">IIHHI", data)
    if magic != 0x53434500:
        raise PipelineError("EBOOT is not an SCE SELF container")
    return {"version": version, "key_revision": f"0x{key_revision:04X}",
            "header_type": header_type,
            "encrypted": key_revision != 0x8000}


def _command(template: str, values: dict[str, str]) -> list[str]:
    if not template.strip():
        raise PipelineError("A decryptor command is required")
    rendered = template.format(**values)
    # posix=False preserves Windows paths; remove quote characters left by the
    # Windows tokenizer only around complete arguments.
    args = shlex.split(rendered, posix=False)
    return [a[1:-1] if len(a) >= 2 and a[0] == a[-1] and a[0] in "\"'" else a for a in args]


def _run(template: str, values: dict[str, str], label: str) -> str:
    command = _command(template, values)
    try:
        env = os.environ.copy()
        # scetool reads keys, ldr_curves, and vsh_curves directly from %PS3%.
        ps3_dir = values.get("ps3_env") or values.get("firmware")
        if ps3_dir:
            env["PS3"] = ps3_dir
        result = subprocess.run(command, text=True, capture_output=True, check=False, env=env)
    except OSError as exc:
        raise PipelineError(f"Could not start {label}: {exc}") from exc
    if result.returncode:
        detail = (result.stderr or result.stdout or "").strip()[-2000:]
        raise PipelineError(f"{label} failed with exit code {result.returncode}.\n{detail}")
    return (result.stderr or result.stdout or "").strip()


def _install_root() -> pathlib.Path:
    """Directory holding bundled tools: PyInstaller's _MEIPASS or this file's folder."""
    return pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).resolve().parent))


def _bundled(relative: str) -> pathlib.Path | None:
    candidate = _install_root() / relative
    return candidate if candidate.is_file() else None


def cmake_executable() -> str:
    """The bundled CMake build first, so a user does not need CMake installed."""
    bundled = _bundled("tools/cmake/bin/cmake.exe") or _bundled("tools/cmake/cmake.exe")
    if bundled is not None:
        return str(bundled)
    return shutil.which("cmake") or ""


def ninja_executable() -> str:
    """The bundled Ninja build first, falling back to PATH."""
    bundled = _bundled("tools/ninja/ninja.exe") or _bundled("tools/ninja/ninja")
    if bundled is not None:
        return str(bundled)
    return shutil.which("ninja") or ""


_MSVC_ENV: dict[str, str] | None = None


def msvc_environment() -> dict[str, str]:
    """The environment `vcvars64.bat` would set, or {} when Visual Studio is absent.

    Ninja needs cl.exe, link.exe and the Windows SDK include/lib paths. Those
    only exist inside a Visual Studio developer prompt, so ask vswhere for the
    installation and read the variables its script exports instead of requiring
    the user to open one. The result is cached for the life of the process.
    """
    global _MSVC_ENV
    if _MSVC_ENV is not None:
        return _MSVC_ENV
    _MSVC_ENV = {}
    if os.name != "nt":
        return _MSVC_ENV
    vswhere = shutil.which("vswhere")
    if not vswhere:
        candidate = pathlib.Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
        vswhere = str(candidate) if candidate.is_file() else ""
    if not vswhere:
        return _MSVC_ENV
    try:
        probe = subprocess.run(
            [vswhere, "-latest", "-products", "*",
             "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
             "-property", "installationPath"],
            capture_output=True, text=True, check=False)
    except OSError:
        return _MSVC_ENV
    install = probe.stdout.strip().splitlines()[0] if probe.returncode == 0 and probe.stdout.strip() else ""
    script = pathlib.Path(install) / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
    if not install or not script.is_file():
        return _MSVC_ENV
    try:
        exported = subprocess.run(["cmd.exe", "/c", f'"{script}" >nul && set'],
                                  capture_output=True, text=True, errors="replace", check=False)
    except OSError:
        return _MSVC_ENV
    for line in exported.stdout.splitlines():
        name, separator, value = line.partition("=")
        if separator and name:
            _MSVC_ENV[name] = value
    return _MSVC_ENV


def _windows_compiler_available(env: dict[str, str]) -> bool:
    """True when some C++ compiler can be reached from this environment."""
    if env.get("CMAKE_CXX_COMPILER") or env.get("CXX"):
        return True
    if env.get("VCINSTALLDIR"):
        return True
    search_path = env.get("PATH", "")
    return bool(shutil.which("cl", path=search_path) or shutil.which("clang-cl", path=search_path)
                or shutil.which("clang++", path=search_path) or shutil.which("g++", path=search_path))


def _seven_zip() -> str:
    for bundled in (_install_root() / "tools" / "7zz.exe", _install_root() / "tools" / "7z.exe"):
        if bundled.is_file():
            return str(bundled)
    for name in ("7z", "7z.exe", "7zz"):
        found = shutil.which(name)
        if found:
            return found
    raise PipelineError("7-Zip is required to extract the ISO and is not on PATH")


_EXTRACTED_PUP_MARKERS = frozenset({
    "update_files.tar",
    "core_os_package.pkg",
    "upl.xml.pkg",
    "ps3swu.self",
    "version.txt",
    "dev_flash3",
})


def _find_scetool_keys_dir(root: pathlib.Path) -> pathlib.Path | None:
    """Locate a directory containing scetool's `keys` file near `root`."""
    candidates = [root, root / "data", root / "keys", root / "ps3"]
    try:
        children = sorted(p for p in root.iterdir() if p.is_dir())
    except OSError:
        children = []
    for child in children:
        candidates.extend([child, child / "data", child / "keys"])
    seen: set[pathlib.Path] = set()
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in seen:
            continue
        seen.add(resolved)
        if (candidate / "keys").is_file():
            return candidate
    return None


def _has_pup_or_extracted_firmware(root: pathlib.Path) -> str | None:
    """Identify a dev_flash, raw PUP, or extracted PUP directory layout."""
    if root.name.lower() == "dev_flash" and any(root.iterdir()):
        return "dev_flash"
    if (root / "dev_flash").is_dir():
        return "dev_flash"
    search_dirs = [root, root / "PS3_UPDATE"]
    try:
        search_dirs.extend(sorted(p for p in root.iterdir() if p.is_dir()))
    except OSError:
        pass
    for directory in search_dirs:
        if not directory.is_dir():
            continue
        if (directory / "dev_flash").is_dir():
            return "dev_flash"
        try:
            entries = list(directory.iterdir())
        except OSError:
            continue
        for entry in entries:
            lower = entry.name.lower()
            if entry.is_file() and lower.endswith(".pup"):
                return "pup"
            if lower in _EXTRACTED_PUP_MARKERS or (lower.startswith("dev_flash") and ".tar" in lower):
                return "extracted_pup"
    return None


def resolve_firmware_source(firmware: pathlib.Path) -> tuple[pathlib.Path, pathlib.Path | None, str]:
    """Resolve a user-selected firmware/key path to (firmware_root, keys_dir, kind)."""
    if not firmware.exists():
        raise PipelineError(f"Firmware/key path does not exist: {firmware}")
    if firmware.is_file():
        lower = firmware.name.lower()
        if lower.endswith(".pup"):
            root = firmware.parent
            return root, _find_scetool_keys_dir(root), "pup"
        if lower == "keys":
            return firmware.parent, firmware.parent, "keys"
        raise PipelineError(
            f"Select a PS3 firmware/key directory, PS3UPDAT.PUP, or keys file (got {firmware.name})"
        )
    keys_dir = _find_scetool_keys_dir(firmware)
    kind = _has_pup_or_extracted_firmware(firmware)
    if keys_dir is not None:
        return firmware, keys_dir, kind or "keys"
    if kind is not None:
        return firmware, None, kind
    raise PipelineError(
        f"No PS3 firmware or key files were found in {firmware}. "
        "Select a folder containing dev_flash, PS3UPDAT.PUP, extracted PUP files "
        "(such as update_files.tar or version.txt), or scetool keys (keys / data/keys)."
    )


def _uses_scetool(template: str, values: dict[str, str]) -> bool:
    try:
        args = _command(template, values)
    except PipelineError:
        return False
    return bool(args) and pathlib.Path(args[0]).name.lower().startswith("scetool")


def prepare(iso: pathlib.Path, firmware: pathlib.Path, out: pathlib.Path,
            self_command: str, sdat_command: str) -> dict:
    iso = iso.resolve(); firmware = firmware.resolve(); out = out.resolve()
    if not iso.is_file(): raise PipelineError(f"ISO does not exist: {iso}")
    firmware_root, keys_dir, firmware_kind = resolve_firmware_source(firmware)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lbp2-iso-") as td:
        extracted = pathlib.Path(td) / "disc"
        extracted.mkdir()
        command = [_seven_zip(), "x", "-y", f"-o{extracted}", str(iso), "PS3_GAME/*"]
        result = subprocess.run(command, text=True, capture_output=True, check=False)
        if result.returncode:
            raise PipelineError(f"ISO extraction failed:\n{(result.stderr or result.stdout)[-2000:]}")
        hits = list(extracted.glob("**/EBOOT.BIN"))
        if not hits: raise PipelineError("The ISO did not contain PS3_GAME/USRDIR/EBOOT.BIN")
        eboot = hits[0]
        info = self_info(eboot)
        game = out / "game"
        if game.exists():
            raise PipelineError(f"Preparation output already contains {game}; choose an empty output folder")
        shutil.copytree(extracted, game)
        target = game / "PS3_GAME" / "USRDIR" / "EBOOT.elf"
        effective_keys = (keys_dir / "keys") if keys_dir is not None else (firmware_root / "keys")
        values = {
            "input": str(eboot),
            "output": str(target),
            "firmware": str(firmware_root),
            "keys": str(effective_keys),
            "ps3_env": str(keys_dir or firmware_root),
        }
        if info["encrypted"]:
            if _uses_scetool(self_command, values) and keys_dir is None:
                raise PipelineError(
                    f"Found PS3 firmware ({firmware_kind}) at {firmware_root}, but bundled scetool "
                    "requires scetool's key database (keys, ldr_curves, vsh_curves) to decrypt "
                    "a retail EBOOT.BIN. Sony's PS3UPDAT.PUP and dev_flash do not contain those "
                    f"key files. Place keys, ldr_curves, and vsh_curves in {firmware_root} "
                    f"(or {firmware_root / 'data'}), or supply a custom SELF decryptor."
                )
            output = _run(self_command, values, "SELF decryptor")
            if not target.is_file() or target.stat().st_size < 4 or target.read_bytes()[:4] != b"\x7fELF":
                detail = f"\n{output[-2000:]}" if output else ""
                raise PipelineError(f"SELF decryptor did not produce a valid ELF at {target}.{detail}")
        else:
            shutil.copy2(eboot, target)
        sdat = game / "PS3_GAME" / "USRDIR" / "data.sdat"
        dec = game / "PS3_GAME" / "USRDIR" / "data.sdat.dec"
        if sdat.is_file():
            output = _run(sdat_command, {**values, "input": str(sdat), "output": str(dec)}, "SDAT decryptor")
            if not dec.is_file() or dec.stat().st_size == 0:
                detail = f"\n{output[-2000:]}" if output else ""
                raise PipelineError(f"SDAT decryptor did not produce {dec}.{detail}")
        manifest = {
            "iso": str(iso),
            "firmware": str(firmware_root),
            "firmware_kind": firmware_kind,
            "keys_dir": str(keys_dir) if keys_dir is not None else None,
            "self": info,
            "game_root": str(game),
            "elf": str(target),
            "sdat": str(dec) if dec.exists() else None,
        }
        (out / "prepare-manifest.json").write_text(json.dumps(manifest, indent=2), "utf-8")
        return manifest


def _toolkit_script(toolkit: pathlib.Path, name: str) -> pathlib.Path:
    path = toolkit / "tools" / name
    if not path.is_file():
        raise PipelineError(f"Toolkit script is missing: {path}")
    return path


def lift_and_build(prepared: pathlib.Path, toolkit: pathlib.Path,
                   project: pathlib.Path, jobs: int = 2) -> pathlib.Path:
    """Run the repository's PPU/SPU generation and CMake build stages."""
    prepared = prepared.resolve(); toolkit = toolkit.resolve(); project = project.resolve()
    manifest_path = prepared / "prepare-manifest.json"
    if not manifest_path.is_file(): raise PipelineError("Run ISO preparation before building")
    manifest = json.loads(manifest_path.read_text("utf-8"))
    elf = pathlib.Path(manifest["elf"]); game = pathlib.Path(manifest["game_root"])
    if not elf.is_file(): raise PipelineError(f"Prepared ELF is missing: {elf}")
    python = os.environ.get("PYTHON") or shutil.which("python") or shutil.which("python3") or ""
    if not python:
        raise PipelineError("Python was not found on PATH. Install Python 3 and enable 'Add python.exe to PATH'.")
    build_env = os.environ.copy()
    build_env.update(msvc_environment())
    lift = prepared / "lift"; recompiled = prepared / "recompiled"; spu = prepared / "spu"
    lift.mkdir(exist_ok=True); recompiled.mkdir(exist_ok=True); (spu / "images").mkdir(parents=True, exist_ok=True)
    def run(args, label, cwd=project):
        try: result = subprocess.run(args, cwd=str(cwd), text=True, capture_output=True, check=False, env=build_env)
        except OSError as exc: raise PipelineError(f"Could not start {label}: {exc}") from exc
        if result.returncode: raise PipelineError(f"{label} failed ({result.returncode}):\n{(result.stderr or result.stdout)[-3000:]}")
    run([python, str(_toolkit_script(toolkit, "ppu_loader.py")), str(elf), "-o", str(lift)], "PPU analysis")
    functions = lift / f"{elf.stem}.functions.json"
    if not functions.is_file():
        functions = next(iter(sorted(lift.glob("*.functions.json"))), functions)
    imports = lift / f"{elf.stem}.imports.json"
    if not imports.is_file():
        imports = next(iter(sorted(lift.glob("*.imports.json"))), imports)
    run([python, str(_toolkit_script(toolkit, "ppu_lifter.py")), str(elf), "--functions", str(functions), "--hle-stubs", str(imports), "--output", str(recompiled), "--jobs", str(max(1, jobs))], "PPU lifting")
    patch_stubs = project / "patch_stubs.py"
    if patch_stubs.is_file():
        # patch_stubs.py edits recompiled/ppu_recomp_*.cpp relative to cwd.
        run([python, str(patch_stubs)], "import stub patching", cwd=prepared)
    run([python, str(_toolkit_script(toolkit, "extract_spu_images.py")), str(elf), "-o", str(spu / "images")], "SPU image extraction")
    run([python, str(_toolkit_script(toolkit, "build_spu_workloads.py")), "--images", str(spu / "images"), "--lifted", str(spu), "--out", str(spu / "spu_workloads.c"), "--register-fn", "port_spu_register_all", "--constructor"], "SPU lifting")
    sdat = game / "PS3_GAME" / "USRDIR" / "data.sdat.dec"
    if sdat.is_file():
        run([python, str(_toolkit_script(toolkit, "extract_jobmods.py")), "--usrdir", str(game / "PS3_GAME" / "USRDIR"), "--sdat", sdat.name, "--out", str(spu / "jobmods")], "job module extraction")
        run([python, str(_toolkit_script(toolkit, "lift_jobmods.py")), "--jobmods", str(spu / "jobmods"), "--out", str(spu), "--register", str(spu / "jobmods_register.c")], "job module lifting")
    build = prepared / "build"
    cmake = cmake_executable()
    if not cmake:
        raise PipelineError("CMake was not found. Use the Windows launcher, which bundles CMake, or install CMake.")
    ninja = ninja_executable()
    generator: list[str] = []
    if ninja:
        # Ninja is single-config, so pin Release; MSVC would otherwise build the
        # generator's default configuration.
        generator = ["-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={ninja}", "-DCMAKE_BUILD_TYPE=Release"]
    else:
        generator = ["-DCMAKE_BUILD_TYPE=Release"]
    if os.name == "nt" and not _windows_compiler_available(build_env):
        raise PipelineError("Visual Studio Build Tools (Desktop C++ workload and Windows SDK) were not found. Install them with the Visual Studio installer, then try again.")
    run([cmake, "-S", str(project / "project"), "-B", str(build), *generator,
         f"-DPS3RECOMP_DIR={toolkit}", f"-DRECOMP_DIR={recompiled}", f"-DSPU_DIR={spu}"], "CMake configure")
    run([cmake, "--build", str(build), "--parallel", str(max(1, jobs))], "native build")
    name = "lbp2_recomp.exe" if os.name == "nt" else "lbp2_recomp"
    # Multi-config generators (Visual Studio without Ninja) nest the output in
    # a per-configuration directory.
    candidates = [build / name] + [build / config / name for config in ("Release", "RelWithDebInfo")]
    binary = next((path for path in candidates if path.is_file()), candidates[0])
    if not binary.is_file(): raise PipelineError(f"Build completed but executable was not found: {binary}")
    manifest["build"] = str(build); manifest["executable"] = str(binary)
    manifest_path.write_text(json.dumps(manifest, indent=2), "utf-8")
    return binary


def main() -> int:
    ap = argparse.ArgumentParser(description="Prepare a user-owned LBP2 ISO locally")
    ap.add_argument("iso", type=pathlib.Path); ap.add_argument("firmware", type=pathlib.Path)
    ap.add_argument("output", type=pathlib.Path); ap.add_argument("--self-command", required=True)
    ap.add_argument("--sdat-command", required=True)
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--toolkit", type=pathlib.Path)
    ap.add_argument("--project", type=pathlib.Path)
    ap.add_argument("--jobs", type=int, default=2)
    args = ap.parse_args()
    try:
        manifest = prepare(args.iso, args.firmware, args.output, args.self_command, args.sdat_command)
        if args.build:
            if not args.toolkit or not args.project: raise PipelineError("--build requires --toolkit and --project")
            manifest["executable"] = str(lift_and_build(args.output, args.toolkit, args.project, args.jobs))
        print(json.dumps(manifest, indent=2))
    except PipelineError as exc:
        print(f"error: {exc}", file=os.sys.stderr); return 1
    return 0


if __name__ == "__main__": raise SystemExit(main())
