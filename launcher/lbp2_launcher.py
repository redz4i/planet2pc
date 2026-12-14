"""Windows launcher and release updater for the LBP2 recomp.

The launcher intentionally ships no title executable, disc data, lifted code, or keys.
Those are built locally from files supplied by the player.
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import webbrowser
import urllib.request
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from pipeline import PipelineError, lift_and_build, msvc_environment, prepare

OWNER = "redz4i"
REPOSITORY = "planet2pc"
API = f"https://api.github.com/repos/{OWNER}/{REPOSITORY}/releases/latest"
APP_NAME = "LBP2 Recomp Launcher"
VS_DOWNLOAD_URL = "https://visualstudio.microsoft.com/downloads/"
USER_DIR = pathlib.Path(os.environ.get("LOCALAPPDATA", pathlib.Path.home())) / "LBP2Recomp"
SETTINGS = USER_DIR / "launcher.json"


def bundled_path(relative: str) -> pathlib.Path:
    root = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).resolve().parent))
    return root / relative


def _default_bundled_command(bundled: pathlib.Path, template: str) -> str:
    return template.format(exe=bundled) if bundled.is_file() else ""


def _resolve_bundled_command(saved: str, bundled: pathlib.Path, template: str) -> str:
    """Keep custom commands, but refresh missing PyInstaller _MEIPASS tool paths."""
    default_cmd = _default_bundled_command(bundled, template)
    if not saved.strip():
        return default_cmd
    if bundled.is_file():
        try:
            first = shlex.split(saved, posix=False)[0].strip("\"'")
        except ValueError:
            first = ""
        if first and pathlib.Path(first.replace("\\", "/")).name.lower() == bundled.name.lower() and not pathlib.Path(first).is_file():
            return default_cmd
    return saved


def request(url: str, *, accept: str = "application/vnd.github+json"):
    req = urllib.request.Request(url, headers={"User-Agent": "LBP2RecompLauncher/1", "Accept": accept})
    with urllib.request.urlopen(req, timeout=30) as response:
        return response.read()


def sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def safe_member(root: pathlib.Path, name: str) -> pathlib.Path:
    dest = (root / pathlib.PurePosixPath(name)).resolve()
    if dest != root.resolve() and root.resolve() not in dest.parents:
        raise ValueError(f"Unsafe archive path: {name}")
    return dest


class Launcher(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        self.geometry("760x560")
        self.minsize(600, 400)
        USER_DIR.mkdir(parents=True, exist_ok=True)
        try:
            self.settings = json.loads(SETTINGS.read_text("utf-8"))
        except (OSError, ValueError):
            self.settings = {}
        self.game_dir = tk.StringVar(value=self.settings.get("game_dir", ""))
        self.executable = tk.StringVar(value=self.settings.get("executable", ""))
        self.elf = tk.StringVar(value=self.settings.get("elf", ""))
        self.firmware = tk.StringVar(value=self.settings.get("firmware", ""))
        self._default_self_command = _default_bundled_command(
            bundled_path("tools/scetool.exe"), '"{exe}" -d "{{input}}" "{{output}}"'
        )
        self._default_sdat_command = _default_bundled_command(
            bundled_path("tools/make_npdata.exe"), '"{exe}" -d "{{input}}" "{{output}}" 0'
        )
        self.self_command = tk.StringVar(
            value=_resolve_bundled_command(
                self.settings.get("self_command", ""),
                bundled_path("tools/scetool.exe"),
                '"{exe}" -d "{{input}}" "{{output}}"',
            )
        )
        self.sdat_command = tk.StringVar(
            value=_resolve_bundled_command(
                self.settings.get("sdat_command", ""),
                bundled_path("tools/make_npdata.exe"),
                '"{exe}" -d "{{input}}" "{{output}}" 0',
            )
        )
        self.toolkit = tk.StringVar(value=self.settings.get("toolkit", ""))
        self.project = tk.StringVar(value=self.settings.get("project", ""))
        self._busy = False
        self.status = tk.StringVar(value="Ready. Select a local build or prepare one from your own game files.")
        self._make_ui()
        self.after(500, self.check_update)

    def _make_ui(self):
        pad = {"padx": 12, "pady": 7}
        ttk.Label(self, text="LittleBigPlanet 2 · Special Edition", font=("Segoe UI", 16, "bold")).pack(anchor="w", **pad)
        ttk.Label(self, text="Your disc and locally built game files stay on this PC.", foreground="#555").pack(anchor="w", padx=12)
        box = ttk.LabelFrame(self, text="Installed game")
        box.pack(fill="x", **pad)
        ttk.Label(box, text="Game folder").grid(row=0, column=0, sticky="w", padx=8, pady=6)
        ttk.Entry(box, textvariable=self.game_dir).grid(row=0, column=1, sticky="ew", padx=8, pady=6)
        ttk.Button(box, text="Browse…", command=self.choose_folder).grid(row=0, column=2, padx=8, pady=6)
        ttk.Label(box, text="Game executable").grid(row=1, column=0, sticky="w", padx=8, pady=6)
        ttk.Entry(box, textvariable=self.executable).grid(row=1, column=1, sticky="ew", padx=8, pady=6)
        ttk.Button(box, text="Browse…", command=self.choose_exe).grid(row=1, column=2, padx=8, pady=6)
        ttk.Label(box, text="Decrypted ELF").grid(row=2, column=0, sticky="w", padx=8, pady=6)
        ttk.Entry(box, textvariable=self.elf).grid(row=2, column=1, sticky="ew", padx=8, pady=6)
        ttk.Button(box, text="Browse…", command=self.choose_elf).grid(row=2, column=2, padx=8, pady=6)
        ttk.Label(box, text="PS3 firmware/key dir").grid(row=3, column=0, sticky="w", padx=8, pady=6)
        ttk.Entry(box, textvariable=self.firmware).grid(row=3, column=1, sticky="ew", padx=8, pady=6)
        ttk.Button(box, text="Browse…", command=self.choose_firmware).grid(row=3, column=2, padx=8, pady=6)
        box.columnconfigure(1, weight=1)
        buttons = ttk.Frame(self)
        buttons.pack(fill="x", **pad)
        ttk.Button(buttons, text="Play", command=self.play).pack(side="left", padx=4)
        ttk.Button(buttons, text="Import savedata…", command=self.import_savedata).pack(side="left", padx=4)
        ttk.Button(buttons, text="Build native game", command=self.build_native).pack(side="left", padx=4)
        ttk.Button(buttons, text="Check Windows tools", command=self.check_windows_tools).pack(side="left", padx=4)
        ttk.Button(buttons, text="Prepare from ISO…", command=self.prepare_iso).pack(side="left", padx=4)
        ttk.Button(buttons, text="Check for updates", command=self.check_update).pack(side="left", padx=4)
        ttk.Label(self, textvariable=self.status, wraplength=640).pack(anchor="w", fill="x", **pad)
        ttk.Label(self, text="Updates are downloaded from this project's GitHub Releases. Game data and keys are never uploaded.", foreground="#555", wraplength=640).pack(anchor="w", padx=12, pady=4)

    def save(self):
        self_cmd = self.self_command.get().strip()
        sdat_cmd = self.sdat_command.get().strip()
        # Do not persist ephemeral PyInstaller _MEIPASS paths across launches.
        if getattr(sys, "frozen", False):
            if self_cmd == self._default_self_command:
                self_cmd = ""
            if sdat_cmd == self._default_sdat_command:
                sdat_cmd = ""
        self.settings.update(game_dir=self.game_dir.get().strip(), executable=self.executable.get().strip(), elf=self.elf.get().strip(), firmware=self.firmware.get().strip(), self_command=self_cmd, sdat_command=sdat_cmd, toolkit=self.toolkit.get().strip(), project=self.project.get().strip())
        SETTINGS.write_text(json.dumps(self.settings, indent=2), "utf-8")

    def choose_folder(self):
        value = filedialog.askdirectory(title="Select the locally prepared game folder")
        if value:
            self.game_dir.set(value)
            self.save()

    def choose_exe(self):
        value = filedialog.askopenfilename(title="Select the locally built game", filetypes=[("Windows executable", "*.exe"), ("All files", "*.*")])
        if value:
            self.executable.set(value)
            if not self.game_dir.get():
                self.game_dir.set(str(pathlib.Path(value).parent))
            self.save()

    def choose_elf(self):
        value = filedialog.askopenfilename(title="Select your decrypted game ELF", filetypes=[("ELF files", "*.elf"), ("All files", "*.*")])
        if value:
            self.elf.set(value)
            self.save()

    def choose_firmware(self):
        value = filedialog.askdirectory(
            title="Select PS3 firmware/key folder (dev_flash, PS3UPDAT.PUP, extracted PUP, or keys)"
        )
        if value:
            self.firmware.set(value)
            self.save()

    @staticmethod
    def _locate_save(selected: pathlib.Path) -> pathlib.Path | None:
        """Accept either one save folder or a PS3/SAVEDATA parent folder."""
        if (selected / "PARAM.SFO").is_file():
            return selected
        candidates = list(selected.glob("PS3/SAVEDATA/*/PARAM.SFO"))
        if not candidates:
            candidates = list(selected.glob("*/SAVEDATA/*/PARAM.SFO"))
        return candidates[0].parent if candidates else None

    def import_savedata(self):
        selected = filedialog.askdirectory(title="Choose a PS3 save folder or PS3/SAVEDATA parent")
        if not selected:
            return
        source = self._locate_save(pathlib.Path(selected))
        if source is None:
            messagebox.showerror(APP_NAME, "No save folder containing PARAM.SFO was found.")
            return
        game = pathlib.Path(self.game_dir.get().strip())
        if not game.is_dir():
            messagebox.showerror(APP_NAME, "Choose the installed game folder first.")
            return
        name = source.name
        destinations = [
            game / "gamedata" / "dev_hdd0" / "home" / "00000001" / "savedata" / name,
            game / "hdd0" / "home" / "00000001" / "savedata" / name,
        ]
        existing = [d for d in destinations if d.exists()]
        if existing:
            messagebox.showwarning(APP_NAME, f"Savedata {name} already exists. Nothing was overwritten.")
            return
        try:
            for destination in destinations:
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(source, destination)
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Savedata import failed:\n{exc}")
            return
        self.status.set(f"Imported savedata {name}. It will be available when the game starts.")
        messagebox.showinfo(APP_NAME, f"Savedata {name} was imported. Start the game to use it.")

    def _run_background(self, status_text: str, work, on_success, error_title: str):
        if self._busy:
            messagebox.showinfo(APP_NAME, "Another task is already running. Please wait for it to finish.")
            return
        self._busy = True
        self.status.set(status_text)

        def worker():
            try:
                result = work()
            except (PipelineError, OSError, ValueError) as exc:
                self.after(0, lambda exc=exc: self._finish_background_error(error_title, str(exc)))
                return
            self.after(0, lambda result=result: self._finish_background_ok(on_success, result))

        threading.Thread(target=worker, daemon=True).start()

    def _finish_background_ok(self, on_success, result):
        self._busy = False
        on_success(result)

    def _finish_background_error(self, title: str, message: str):
        self._busy = False
        self.status.set(title)
        messagebox.showerror(APP_NAME, message)

    def build_native(self):
        if self._busy:
            messagebox.showinfo(APP_NAME, "Another task is already running. Please wait for it to finish.")
            return
        prepared = pathlib.Path(self.game_dir.get().strip()).parent if self.game_dir.get().strip() else pathlib.Path()
        if not prepared or not (prepared / "prepare-manifest.json").is_file():
            messagebox.showerror(APP_NAME, "Prepare an ISO first.")
            return
        if not self.toolkit.get().strip():
            value = filedialog.askdirectory(title="Select the ps3recomp toolkit checkout")
            if not value: return
            self.toolkit.set(value)
        if not self.project.get().strip():
            value = filedialog.askdirectory(title="Select the game project checkout")
            if not value: return
            self.project.set(value)
        self.save()
        toolkit_path = pathlib.Path(self.toolkit.get())
        project_path = pathlib.Path(self.project.get())

        def on_done(binary: pathlib.Path):
            self.executable.set(str(binary))
            self.save()
            self.status.set("Native Windows game build completed.")
            messagebox.showinfo(APP_NAME, f"Build completed:\n{binary}")

        self._run_background(
            "Lifting PPU/SPU code and compiling the native game…",
            lambda: lift_and_build(prepared, toolkit_path, project_path),
            on_done,
            "Native build failed.",
        )

    def play(self):
        exe = pathlib.Path(self.executable.get().strip())
        game = pathlib.Path(self.game_dir.get().strip()) if self.game_dir.get().strip() else exe.parent
        if not exe.is_file():
            messagebox.showerror(APP_NAME, "Choose a locally built lbp2_recomp.exe first.")
            return
        elf = pathlib.Path(self.elf.get().strip())
        if not elf.is_file():
            messagebox.showerror(APP_NAME, "Select the matching decrypted ELF used to build this game.")
            return
        self.save()
        try:
            env = os.environ.copy()
            env["PS3_VFS_ROOT"] = str(game)
            env["PS3_HDD0_ROOT"] = str(game / "hdd0")
            env["PS3_HDD1_ROOT"] = str(game / "hdd1")
            env["PS3_GAMEDATA_ROOT"] = str(game / "gamedata")
            subprocess.Popen([str(exe), str(elf)], cwd=str(game), env=env)
        except OSError as exc:
            messagebox.showerror(APP_NAME, f"Could not start the game:\n{exc}")

    @staticmethod
    def _tool_version(exe: str) -> str:
        try:
            result = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=20, check=False)
        except (OSError, subprocess.SubprocessError):
            return ""
        first = (result.stdout or "").strip().splitlines()
        return first[0].strip() if first else ""

    def check_windows_tools(self):
        bundled = {
            "CMake": bundled_path("tools/cmake/bin/cmake.exe"),
            "Ninja": bundled_path("tools/ninja/ninja.exe"),
        }
        lines = []
        missing = []
        for name, path in bundled.items():
            if path.is_file():
                version = self._tool_version(str(path))
                lines.append(f"{name}: bundled ({version or path.name})")
            else:
                on_path = shutil.which(name.lower())
                if on_path:
                    lines.append(f"{name}: {on_path} ({self._tool_version(on_path) or 'on PATH'})")
                else:
                    lines.append(f"{name}: not found")
                    missing.append(name)
        compiler = None
        if os.name == "nt":
            tools = msvc_environment()
            compiler = tools.get("VCToolsInstallDir") or ""
            if compiler:
                lines.append(f"MSVC: {compiler}")
            else:
                vswhere = shutil.which("vswhere")
                if not vswhere:
                    candidate = pathlib.Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
                    vswhere = str(candidate) if candidate.is_file() else ""
                if vswhere:
                    try:
                        result = subprocess.run([vswhere, "-latest", "-products", "*", "-requires", "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"], capture_output=True, text=True, check=False)
                        if result.returncode == 0 and result.stdout.strip():
                            compiler = result.stdout.strip().splitlines()[0]
                    except OSError:
                        pass
                lines.append(f"Visual Studio: {compiler or 'not found'}")
            if not compiler:
                missing.append("Visual Studio")
        python_exe = os.environ.get("PYTHON") or shutil.which("python") or shutil.which("python3") or ""
        if python_exe:
            lines.append(f"Python: {python_exe} ({self._tool_version(python_exe) or 'on PATH'})")
        else:
            lines.append("Python: not found (needed for Build native game)")
            missing.append("Python")
        text = "\n".join(lines)
        if missing:
            message = (text + "\n\nCMake and Ninja ship inside the launcher. Building the game still needs "
                       "Python 3 on PATH and Visual Studio Build Tools with the Desktop C++ workload and Windows SDK.")
            if "Visual Studio" in missing and messagebox.askyesno(APP_NAME, message + "\n\nOpen the official Microsoft download page?"):
                webbrowser.open(VS_DOWNLOAD_URL)
            elif "Visual Studio" not in missing:
                messagebox.showwarning(APP_NAME, message)
        else:
            messagebox.showinfo(APP_NAME, "Windows build tools detected:\n" + text)

    def prepare_iso(self):
        if self._busy:
            messagebox.showinfo(APP_NAME, "Another task is already running. Please wait for it to finish.")
            return
        iso = filedialog.askopenfilename(title="Select your legally obtained Special Edition ISO", filetypes=[("PS3 disc image", "*.iso"), ("All files", "*.*")])
        if not iso:
            return
        if not self.firmware.get().strip(): self.choose_firmware()
        if not self.firmware.get().strip(): return
        if not self.self_command.get().strip():
            value = simpledialog.askstring("SELF decryptor", "Command template for your decryptor. Use {input}, {output}, {firmware}, {keys}:")
            if not value: return
            self.self_command.set(value)
        if not self.sdat_command.get().strip():
            value = simpledialog.askstring("SDAT decryptor", "Command template for SDAT decryption. Use {input}, {output}, {firmware}, {keys}:")
            if not value: return
            self.sdat_command.set(value)
        existing_game = self.game_dir.get().strip()
        already_prepared = bool(
            existing_game and (
                (pathlib.Path(existing_game).parent / "prepare-manifest.json").is_file()
                or pathlib.Path(existing_game).name == "game"
            )
        )
        output_value = "" if already_prepared else existing_game
        output_value = output_value or filedialog.askdirectory(title="Choose preparation output folder")
        if not output_value: return
        output = pathlib.Path(output_value)
        self.save()
        firmware_path = pathlib.Path(self.firmware.get())
        self_cmd = self.self_command.get()
        sdat_cmd = self.sdat_command.get()

        def on_done(manifest: dict):
            self.game_dir.set(manifest["game_root"])
            self.elf.set(manifest["elf"])
            self.save()
            self.status.set("ISO preparation completed. Generated ELF and decrypted SDAT are ready for lifting/building.")
            messagebox.showinfo(APP_NAME, "ISO preparation completed. The next step is the PPU/SPU lift and Windows build.")

        self._run_background(
            "Extracting ISO and decrypting locally…",
            lambda: prepare(pathlib.Path(iso), firmware_path, output, self_cmd, sdat_cmd),
            on_done,
            "Preparation failed.",
        )

    def check_update(self):
        self.status.set("Checking GitHub Releases…")
        threading.Thread(target=self._update_worker, daemon=True).start()

    def _update_worker(self):
        try:
            release = json.loads(request(API))
            assets = {item["name"]: item for item in release.get("assets", [])}
            exe_asset = assets.get("LBP2RecompLauncher.exe")
            checksum_asset = assets.get("LBP2RecompLauncher.exe.sha256")
            if not exe_asset or not checksum_asset:
                message = f"Latest GitHub release: {release.get('tag_name', 'unknown')}. No launcher asset and SHA-256 pair has been published yet."
                self.after(0, lambda message=message: self.status.set(message))
                return
            if not getattr(sys, "frozen", False):
                self.after(0, lambda: self.status.set(f"Launcher source is running. Latest release: {release.get('tag_name', 'unknown')}"))
                return
            local = pathlib.Path(sys.executable)
            # Compare a release-provided SHA256 sidecar before offering an update.
            with tempfile.TemporaryDirectory(prefix="lbp2-update-") as td:
                expected = request(checksum_asset["browser_download_url"]).decode("ascii").split()[0].lower()
                candidate = pathlib.Path(td) / "LBP2RecompLauncher.exe"
                candidate.write_bytes(request(exe_asset["browser_download_url"], accept="application/octet-stream"))
                if sha256(candidate) != expected:
                    raise ValueError("The downloaded launcher did not match its release SHA-256.")
                if sha256(local) == expected:
                    self.after(0, lambda: self.status.set(f"Launcher is up to date ({release.get('tag_name', '')})."))
                    return
                staged = USER_DIR / "LBP2RecompLauncher.new.exe"
                shutil.copy2(candidate, staged)
            self.after(0, lambda: self._offer_update(staged, release.get("tag_name", "latest")))
        except Exception as exc:
            message = f"Update check failed: {exc}"
            self.after(0, lambda message=message: self.status.set(message))

    def _offer_update(self, staged: pathlib.Path, tag: str):
        self.status.set(f"Update {tag} is ready.")
        if messagebox.askyesno(APP_NAME, f"Install launcher update {tag} and restart?"):
            # Update the running executable in-place when writable so copies in
            # Downloads do not stay outdated; otherwise fall back to LocalAppData.
            running = pathlib.Path(sys.executable)
            current = running if os.access(running.parent, os.W_OK) else USER_DIR / "LBP2RecompLauncher.exe"
            script = USER_DIR / "update-launcher.cmd"
            script.write_text(f'@echo off\r\ntimeout /t 2 /nobreak >nul\r\ncopy /y "{staged}" "{current}" >nul\r\nstart "" "{current}"\r\ndel "%~f0"\r\n', encoding="utf-8")
            subprocess.Popen(["cmd.exe", "/c", str(script)], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.destroy()
        else:
            self.status.set("Launcher update downloaded and staged; install it later by checking again.")


if __name__ == "__main__":
    Launcher().mainloop()
