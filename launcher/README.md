# Windows launcher

`lbp2_launcher.py` is a small standard-library Tkinter front end. The Windows
workflow packages it as `LBP2RecompLauncher.exe` and attaches the executable and
SHA-256 sidecar to releases tagged `launcher-v*`. The launcher checks the latest
GitHub release, verifies the downloaded executable against that sidecar, asks
before replacing itself, and remembers the paths to a locally built game and its
matching decrypted ELF. It launches with the selected game directory as the VFS.

## Bundled tools

The release executable carries everything except the game compiler:

- **7-Zip `7zz.exe`** for extracting the ISO (`third_party/7zip`).
- **scetool** for SELF decryption (`third_party/scetool`, GPLv2). It still needs
  the user's local key database and loader curves; the selected firmware
  directory is exposed through the `PS3` environment variable.
- **make_npdata** for SDAT decryption in mode `0`, which derives the SDAT key
  from the file header (`third_party/make_npdata`). A different NPDRM mode can
  still be supplied through the command template.
- **CMake 4.5.1** for configuring the native build (`third_party/cmake`).
- **Ninja 1.13.2** as the CMake generator (`third_party/ninja`).

CMake and Ninja are used before anything on `PATH`. The layout of the bundled
CMake matches the official distribution (`bin/cmake.exe` beside
`share/cmake-4.5/Modules`) so CMake finds its own modules when it is extracted
from the launcher into PyInstaller's temporary `_MEIPASS` directory.

The launcher does **not** bundle a C++ compiler or the Windows SDK. Building the
game still needs Visual Studio Build Tools with the Desktop C++ workload and the
Windows SDK. The launcher detects the installation with `vswhere` and loads the
`vcvars64.bat` environment itself, so the player does not need to open a
developer prompt. **Check Windows tools** reports the bundled CMake and Ninja
versions and the detected Visual Studio, and links to the official Microsoft
download page when the compiler is missing.

## Current limit

This is not yet an ISO-to-playable one-click installer. A retail Special Edition
ISO contains a retail encrypted SELF. The repository's `unfself.py` accepts only
debug/prototype fSELF images and cannot decrypt that retail executable. A matching
decrypted ELF and decrypted `data.sdat` are also required to produce the PPU and
SPU lifts, which are generated locally and are deliberately excluded from Git.
The launcher explains these requirements when an ISO is selected; it does not
copy/upload the ISO or claim the conversion is complete.

The GitHub workflow distributes only the launcher and its bundled third-party
tools. It does not bundle Sony's game update PKGs, game code, disc contents,
keys, generated lifts, or a prebuilt game binary. Publishing those would
redistribute copyrighted game content. Updates to the launcher can be published
by pushing a `launcher-vX.Y.Z` tag; the updater verifies their SHA-256 before
installation.

## Build locally

```powershell
py -m pip install pyinstaller
pyinstaller --noconfirm --clean launcher/launcher.spec
```

`launcher/launcher.spec` lists every bundled binary and data file explicitly and
produces the same `dist/LBP2RecompLauncher.exe` as the workflow. To publish, push
a `launcher-v*` tag. The Actions workflow builds the Windows executable, checks
that the bundled toolchain is present, and attaches the executable plus its
SHA-256 sidecar to the GitHub release.

## ISO preparation

The launcher can extract a user-owned ISO and run the bundled helpers or
user-selected decryptors. Set a PS3 firmware/key directory containing
`dev_flash`, `PS3UPDAT.PUP`, extracted PUP files (such as `update_files.tar` or
`version.txt`), or `scetool` keys (`keys` or `data/keys`), then provide command
templates for the SELF and SDAT tools. Templates may use `{input}`, `{output}`,
`{firmware}`, and `{keys}`. For example, a local helper can receive the input
and output paths without the launcher knowing its private key format. The
launcher records `prepare-manifest.json` and refuses to replace an existing
preparation directory.

The launcher does not contain PS3 firmware keys or a retail decryption key. The
bundled `scetool.exe` requires the user's `keys`, `ldr_curves`, and `vsh_curves`
files (passed via `PS3` from the detected key directory); a raw or extracted
`PS3UPDAT.PUP` / `dev_flash` alone does not include those `scetool` key files.
