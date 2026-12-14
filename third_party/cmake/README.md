# CMake (bundled)

The Windows launcher ships CMake so the player does not have to install it.

- Version: 4.5.1
- Source: https://github.com/Kitware/CMake/releases/download/v4.5.1/cmake-4.5.1-windows-x86_64.zip
- Archive SHA-256: `bfe6eadb245dc8213e0d3feea316b520cb2aae92f5667ffd76059ba6b05c430c`
- `cmake.exe` SHA-256: `0c723a8c556113b61cc6b764cfce999783c6a9e4e6f2fd91e45576c58429d392`

Only the parts the build needs are included: `bin/cmake.exe` and
`share/cmake-4.5/{Modules,Templates,Licenses}`. The official layout is preserved
so CMake locates its own modules from `<prefix>/share/cmake-4.5` below `bin/`.
`cmake-gui`, `ctest` and `cpack` are omitted.

Licensed under the BSD 3-Clause license; see `LICENSE.rst`.
