# Third-party notices

TikTok → MP3 Converter's own code is licensed under the MIT License (see `LICENSE`). The app uses or bundles the following third-party software.

## yt-dlp

- Used for extracting and downloading TikTok audio.
- License: Unlicense (public domain dedication).
- Source: https://github.com/yt-dlp/yt-dlp

## FFmpeg

- Release builds include `ffmpeg.exe` and `ffprobe.exe` from the **FFmpeg release essentials** Windows build published by Gyan Doshi at https://www.gyan.dev/ffmpeg/builds/.
- License: GNU General Public License v3 (GPLv3). Those builds are static and include GPL-licensed libraries such as libx264 and libx265.
- Source code: https://github.com/FFmpeg/FFmpeg (the exact version, build configuration, and upstream commit are recorded in the `README.txt` and `LICENSE` files bundled in the app's `_internal\ffmpeg` folder).
- Everyone is free to redistribute and modify FFmpeg under the terms of the GPLv3; the license text is bundled alongside the binaries. FFmpeg is a separate program and is not covered by this project's MIT license.

## Python, Tcl/Tk, and bundled runtime libraries

- The packaged Windows app includes the CPython runtime and Tcl/Tk (Python Software Foundation License and Tcl/Tk license), PyInstaller bootloader components (GPLv2 with the PyInstaller bootloader exception), and the dependencies of yt-dlp and truststore that are needed at runtime.
- License texts for bundled components are available from their respective projects and in the package metadata collected by PyInstaller.

## truststore

- Used, when installed, to make HTTPS requests through the operating system's certificate store.
- License: MIT. Source: https://github.com/sethmlarson/truststore

## Build tools (not part of the app's runtime license)

- PyInstaller: GPLv2 with bootloader exception — https://pyinstaller.org
- setuptools: MIT — https://github.com/pypa/setuptools
- GitHub Actions and images: subject to GitHub's terms.
