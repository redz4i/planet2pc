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

## ISO preparation

The launcher can extract a user-owned ISO and run user-selected decryptors. Set
an extracted PS3 firmware/key directory containing `dev_flash` or `keys`, then
provide command templates for the SELF and SDAT tools. Templates may use
`{input}`, `{output}`, `{firmware}`, and `{keys}`. For example, a local helper
can receive the input and output paths without the launcher knowing its private
key format. The launcher records `prepare-manifest.json` and refuses to replace
an existing preparation directory.

The launcher does not contain PS3 firmware keys or a retail decryption key. A
firmware PUP must first be installed/extracted by a compatible local tool, and
the selected decryptors must be able to use that installation. `7z`/`7zz` must
also be available on PATH for ISO extraction.

The Windows release bundles the GPLv2 scetool executable and source under
`third_party/scetool`. It is selected automatically for SELF decryption. Scetool
still needs the user’s local key database and loader curves; the selected
firmware directory is exposed through the `PS3` environment variable. SDAT
The release also bundles `make_npdata.exe` and its source under
`third_party/make_npdata`. It is selected automatically for SDAT decryption in
mode `0`, which derives the SDAT key from the file header. A different NPDRM
mode can still be supplied through the command template.
