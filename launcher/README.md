# Windows launcher

`lbp2_launcher.py` is a small standard-library Tkinter front end. The Windows
workflow packages it as `LBP2RecompLauncher.exe` and attaches the executable and
SHA-256 sidecar to releases tagged `launcher-v*`. The launcher checks the latest
GitHub release, verifies the downloaded executable against that sidecar, asks
before replacing itself, and remembers the paths to a locally built game and its
matching decrypted ELF. It launches with the selected game directory as the VFS.

## Current limit

This is not yet an ISO-to-playable one-click installer. A retail Special Edition
ISO contains a retail encrypted SELF. The repository's `unfself.py` accepts only
debug/prototype fSELF images and cannot decrypt that retail executable. A matching
decrypted ELF and decrypted `data.sdat` are also required to produce the PPU and
SPU lifts, which are generated locally and are deliberately excluded from Git.
The launcher explains these requirements when an ISO is selected; it does not
copy/upload the ISO or claim the conversion is complete.

The current GitHub workflow distributes only the launcher. It does not bundle
Sony's game update PKGs, game code, disc contents, keys, generated lifts, or a
prebuilt game binary. Publishing those would redistribute copyrighted game
content. A later installer can automate extraction, decryption using user-owned
keys/tooling, lifting, and compilation after those steps are made reproducible
on Windows. Updates to the launcher can be published by pushing a `launcher-vX.Y.Z`
tag; the updater verifies their SHA-256 before installation.

## Build locally

```powershell
py -m pip install pyinstaller
pyinstaller --noconfirm --clean --onefile --windowed --name LBP2RecompLauncher launcher/lbp2_launcher.py
```

To publish, push a `launcher-v*` tag. The Actions workflow builds the Windows
executable and attaches it, plus its SHA-256 sidecar, to the GitHub release.
