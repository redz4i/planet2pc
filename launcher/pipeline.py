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


def _run(template: str, values: dict[str, str], label: str) -> None:
    command = _command(template, values)
    try:
        result = subprocess.run(command, text=True, capture_output=True, check=False)
    except OSError as exc:
        raise PipelineError(f"Could not start {label}: {exc}") from exc
    if result.returncode:
        detail = (result.stderr or result.stdout or "").strip()[-2000:]
        raise PipelineError(f"{label} failed with exit code {result.returncode}.\n{detail}")


def _seven_zip() -> str:
    for name in ("7z", "7z.exe", "7zz"):
        found = shutil.which(name)
        if found:
            return found
    raise PipelineError("7-Zip is required to extract the ISO and is not on PATH")


def prepare(iso: pathlib.Path, firmware: pathlib.Path, out: pathlib.Path,
            self_command: str, sdat_command: str) -> dict:
    iso = iso.resolve(); firmware = firmware.resolve(); out = out.resolve()
    if not iso.is_file(): raise PipelineError(f"ISO does not exist: {iso}")
    if not firmware.is_dir(): raise PipelineError(f"Firmware/key directory does not exist: {firmware}")
    if not (firmware / "dev_flash").exists() and not (firmware / "keys").exists():
        raise PipelineError("Select an extracted PS3 firmware/key directory containing dev_flash or keys")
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
        values = {"input": str(eboot), "output": str(target), "firmware": str(firmware), "keys": str(firmware / "keys")}
        if info["encrypted"]: _run(self_command, values, "SELF decryptor")
        else: shutil.copy2(eboot, target)
        sdat = game / "PS3_GAME" / "USRDIR" / "data.sdat"
        dec = game / "PS3_GAME" / "USRDIR" / "data.sdat.dec"
        if sdat.is_file():
            _run(sdat_command, {**values, "input": str(sdat), "output": str(dec)}, "SDAT decryptor")
        manifest = {"iso": str(iso), "firmware": str(firmware), "self": info,
                    "game_root": str(game), "elf": str(target), "sdat": str(dec) if dec.exists() else None}
        (out / "prepare-manifest.json").write_text(json.dumps(manifest, indent=2), "utf-8")
        return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description="Prepare a user-owned LBP2 ISO locally")
    ap.add_argument("iso", type=pathlib.Path); ap.add_argument("firmware", type=pathlib.Path)
    ap.add_argument("output", type=pathlib.Path); ap.add_argument("--self-command", required=True)
    ap.add_argument("--sdat-command", required=True)
    args = ap.parse_args()
    try:
        print(json.dumps(prepare(args.iso, args.firmware, args.output, args.self_command, args.sdat_command), indent=2))
    except PipelineError as exc:
        print(f"error: {exc}", file=os.sys.stderr); return 1
    return 0


if __name__ == "__main__": raise SystemExit(main())
