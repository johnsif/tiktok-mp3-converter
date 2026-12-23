"""Build the ready-to-run Windows release zip (and its checksum file).

Usage (from the repository root, with requirements-build.txt installed):

    python packaging/build_release.py --ffmpeg-dir C:\\path\\to\\ffmpeg\\bin

The result is written to dist/release/:

    TikTok-MP3-Converter-win64.zip   ready-to-run app with FFmpeg bundled
    SHA256SUMS.txt                   checksum checked by install.ps1
    install.ps1                      copy of the installer

The same script is used by .github/workflows/release.yml when a version tag
is pushed, so local builds and GitHub Releases are produced the same way.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "TikTok MP3 Converter"
EXE_NAME = f"{APP_NAME}.exe"
ZIP_NAME = "TikTok-MP3-Converter-win64.zip"
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build"
RELEASE_DIR = DIST_DIR / "release"


def app_version() -> str:
    text = (ROOT / "tiktok_mp3_app.pyw").read_text(encoding="utf-8")
    match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit("Could not find APP_VERSION in tiktok_mp3_app.pyw")
    return match.group(1)


def make_version_info(version: str, destination: Path) -> None:
    """Write the Windows version resource PyInstaller attaches to the exe."""
    numbers = [int(part) for part in re.findall(r"\d+", version)[:4]]
    while len(numbers) < 4:
        numbers.append(0)
    numbers = numbers[:4]
    version_tuple = f"({numbers[0]}, {numbers[1]}, {numbers[2]}, {numbers[3]})"
    text = f"""# UTF-8
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={version_tuple},
    prodvers={version_tuple},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040904B0',
        [StringStruct('CompanyName', 'johnsif'),
         StringStruct('FileDescription', 'TikTok to MP3 batch converter'),
         StringStruct('FileVersion', '{version}'),
         StringStruct('InternalName', 'TikTok MP3 Converter'),
         StringStruct('LegalCopyright', 'Copyright (c) 2026 johnsif and contributors. MIT License.'),
         StringStruct('OriginalFilename', '{EXE_NAME}'),
         StringStruct('ProductName', '{APP_NAME}'),
         StringStruct('ProductVersion', '{version}')]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    destination.write_text(text, encoding="utf-8")


def stage_ffmpeg(ffmpeg_dir: Path) -> Path:
    required = ("ffmpeg.exe", "ffprobe.exe")
    missing = [name for name in required if not (ffmpeg_dir / name).is_file()]
    if missing:
        raise SystemExit(f"FFmpeg files not found in {ffmpeg_dir}: {', '.join(missing)}")

    stage = BUILD_DIR / "ffmpeg"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    for name in required:
        shutil.copy2(ffmpeg_dir / name, stage / name)

    # Gyan's builds keep LICENSE and README.txt one level above bin/. Copy
    # them (with the binaries) so the license travels with the release.
    for folder in (ffmpeg_dir, ffmpeg_dir.parent):
        for name in ("LICENSE", "LICENSE.txt", "README.txt"):
            source = folder / name
            if source.is_file() and not (stage / name).exists():
                shutil.copy2(source, stage / name)
    return stage


def run_pyinstaller(version: str, ffmpeg_stage: Path, version_file: Path) -> None:
    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--log-level=WARN",
        "--windowed", "--onedir",
        "--name", APP_NAME,
        "--icon", str(ROOT / "assets" / "app.ico"),
        "--version-file", str(version_file),
        "--add-data", f"{ffmpeg_stage}{os.pathsep}ffmpeg",
        "--collect-all", "yt_dlp",
        "--collect-all", "truststore",
        "--distpath", str(DIST_DIR),
        "--workpath", str(BUILD_DIR / "pyinstaller"),
        "--specpath", str(BUILD_DIR),
        str(ROOT / "tiktok_mp3_app.pyw"),
    ]
    print(f"Building {APP_NAME} {version} with PyInstaller...")
    subprocess.run(command, check=True, cwd=ROOT)


def add_extra_files(app_dir: Path) -> None:
    for name in ("README.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "uninstall.ps1"):
        source = ROOT / name
        if source.is_file():
            shutil.copy2(source, app_dir / name)

    # Sanity-check that the bundled tools and the app both made it in.
    if not (app_dir / EXE_NAME).is_file():
        raise SystemExit(f"Missing {EXE_NAME} in {app_dir}")
    ffmpeg_internal = app_dir / "_internal" / "ffmpeg"
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        if not (ffmpeg_internal / name).is_file():
            raise SystemExit(f"Bundled FFmpeg is missing: {ffmpeg_internal / name}")


def make_zip(app_dir: Path, zip_path: Path) -> None:
    if zip_path.exists():
        zip_path.unlink()
    files = sorted(path for path in app_dir.rglob("*") if path.is_file())
    print(f"Packing {len(files)} files into {zip_path.name}...")
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=6, allowZip64=True) as archive:
        for path in files:
            relative = path.relative_to(app_dir).as_posix()
            archive.write(path, f"{APP_NAME}/{relative}")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ffmpeg-dir", required=True, type=Path,
                        help="folder containing ffmpeg.exe and ffprobe.exe")
    parser.add_argument("--skip-build", action="store_true",
                        help="reuse dist/TikTok MP3 Converter and only re-pack the zip")
    args = parser.parse_args()

    if os.name != "nt":
        raise SystemExit("The Windows release can only be built on Windows.")

    version = app_version()
    ffmpeg_dir = args.ffmpeg_dir.resolve()
    ffmpeg_stage = stage_ffmpeg(ffmpeg_dir)

    BUILD_DIR.mkdir(exist_ok=True)
    version_file = BUILD_DIR / "version_info.txt"
    make_version_info(version, version_file)

    if not args.skip_build:
        run_pyinstaller(version, ffmpeg_stage, version_file)

    app_dir = DIST_DIR / APP_NAME
    add_extra_files(app_dir)

    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = RELEASE_DIR / ZIP_NAME
    make_zip(app_dir, zip_path)

    digest = sha256(zip_path)
    (RELEASE_DIR / "SHA256SUMS.txt").write_text(
        f"{digest}  {ZIP_NAME}\n", encoding="utf-8", newline="\n"
    )
    shutil.copy2(ROOT / "install.ps1", RELEASE_DIR / "install.ps1")

    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print()
    print(f"Version : {version}")
    print(f"Zip     : {zip_path} ({size_mb:.1f} MB)")
    print(f"SHA-256 : {digest}")
    print(f"Release : {RELEASE_DIR}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
