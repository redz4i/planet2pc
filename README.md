# planet2pc
This is a recomp of LBP2, letting it run natively on pc 

# Issues: 
- No online play 
- random crashes 
- a lot of ps3 xmb features not implemented 
- fps drops

## Windows launcher

A standalone Windows launcher build is published from GitHub Releases. See [`launcher/README.md`](launcher/README.md) for setup, update behavior, and the current ISO conversion requirements. The launcher and workflow do not include game data, keys, lifted game code, or update packages.

The launcher bundles 7-Zip, scetool, make_npdata, CMake 4.5.1, and Ninja 1.13.2. Visual Studio Build Tools with the Desktop C++ workload and the Windows SDK remain a separate prerequisite for compiling the game; the launcher detects them and loads their environment automatically.
