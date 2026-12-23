# TikTok → MP3 Converter

[![CI](https://github.com/johnsif/tiktok-mp3-converter/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/johnsif/tiktok-mp3-converter/actions/workflows/ci.yml)
[![Latest release](https://img.shields.io/github/v/release/johnsif/tiktok-mp3-converter)](https://github.com/johnsif/tiktok-mp3-converter/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A small Windows desktop app that turns TikTok links into MP3 files.

Paste **any text** that contains TikTok links — captions, chats, a list of URLs, a whole `.txt` file — and the app finds the links, downloads the audio with [yt-dlp](https://github.com/yt-dlp/yt-dlp), and saves numbered MP3 files using [FFmpeg](https://ffmpeg.org/). Extra words are ignored.

![TikTok MP3 Converter after a finished batch](docs/screenshot.png)

## Supported links

Paste links mixed with captions, chats, emoji or punctuation. These forms are detected automatically, with or without `https://` and with or without `www.`:

| Link form | Example |
| --- | --- |
| Standard video | `https://www.tiktok.com/@creator/video/7312345678901234567` |
| Photo / slideshow post | `https://www.tiktok.com/@creator/photo/7312345678901234567` |
| Short share links | `https://vm.tiktok.com/ZMabcDEF/`, `https://vt.tiktok.com/ZSabcDEF/`, `https://www.tiktok.com/t/ZTabcDEF/` |
| Embed links | `https://www.tiktok.com/embed/7312345678901234567`, `.../embed/v2/7312345678901234567` |
| Older mobile / share links | `https://m.tiktok.com/v/7312345678901234567.html`, `https://www.tiktokv.com/share/video/7312345678901234567` |

- Links separated by spaces, commas, line breaks or other punctuation are found even when pasted back-to-back; duplicate links to the same post are merged into one row.
- Photo/slideshow, `/embed/v2/`, old `m.tiktok.com` and `tiktokv.com` links are rewritten internally into the URL form yt-dlp's TikTok extractor accepts. Without that step yt-dlp hands them to its generic extractor and reports `Unsupported URL`.
- `vm.`, `vt.` and `/t/` short links follow TikTok's redirect first and then use the same mapping.
- Temporary network or extractor errors are retried up to 3 times. Login-required posts can use optional browser cookies (see [Use](#use)).

**Some links cannot be downloaded by any tool:** deleted or private videos, posts blocked for your country or network, and posts TikTok requires an account for unless you provide cookies. Hover a failed row in the app for the exact reason and a suggested next step. If every link starts failing after previously working, TikTok has probably changed its site — rerun the installer (or `pip install -U yt-dlp` for a source install) to update yt-dlp.

## Install

Windows 10 or 11, 64-bit. No administrator rights needed.

### Option 1 — One-line installer (recommended)

Open **PowerShell** (or press `Win + R`, paste and press Enter) and run:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/johnsif/tiktok-mp3-converter/main/install.ps1 | iex"
```

The installer downloads the latest release, verifies its SHA-256 checksum, and then:

- installs the app with FFmpeg bundled (no separate FFmpeg install) to `%LOCALAPPDATA%\Programs\TikTok MP3 Converter`
- adds **TikTok MP3 Converter** to the Start Menu and Desktop
- registers an uninstaller in **Settings → Apps**
- starts the app

To update later, run the same line again. To uninstall, use **Settings → Apps → TikTok MP3 Converter → Uninstall** (or the **Uninstall** shortcut in the Start Menu folder). Your settings and downloaded MP3s are kept unless you remove them yourself.

<details>
<summary>Installer options</summary>

The one-liner runs the [install.ps1](install.ps1) script from this repository, so you can read it before running it.

| Environment variable | Effect |
| --- | --- |
| `TIKTOK_MP3_INSTALL_DIR` | Install into a custom folder. |
| `TIKTOK_MP3_NO_DESKTOP=1` | Do not create a Desktop shortcut. |
| `TIKTOK_MP3_NO_LAUNCH=1` | Do not start the app after installing. |

</details>

### Option 2 — Portable zip

Prefer not to run a script? Download the zip from the [latest release](https://github.com/johnsif/tiktok-mp3-converter/releases/latest):

**[TikTok-MP3-Converter-win64.zip](https://github.com/johnsif/tiktok-mp3-converter/releases/latest/download/TikTok-MP3-Converter-win64.zip)** (~104 MB, FFmpeg included)

Extract it anywhere and run `TikTok MP3 Converter.exe`. To check the download against the published SHA-256, see [SHA256SUMS.txt](https://github.com/johnsif/tiktok-mp3-converter/releases/latest/download/SHA256SUMS.txt).

### Option 3 — From source with pip

Needs Python 3.10+ and FFmpeg available (either on `PATH` or via `winget install ffmpeg`).

```powershell
pip install "git+https://github.com/johnsif/tiktok-mp3-converter.git"
tiktok-mp3
```

No GitHub account or git needed for options 1 and 2.

## Use

1. **Paste text with TikTok links.** Paste into the box, press **Paste from clipboard**, or load a `.txt` file. Links are detected as you type. Right-click the box for Cut / Copy / Paste / Select all.
2. **Check the links.** Every unique TikTok link is listed with its own status. Right-click a link to open it in your browser or copy it (double-click also opens it).
3. **Pick an output folder.** The installed app defaults to `TikTok MP3` inside your Music folder. Tick **Open folder when finished** if you want the folder to pop up when a run ends.
4. **Optional — sign-in cookies.** If a post says it needs a login, click **Sign-in cookies: Off** next to the checkbox, choose the browser you are signed in to TikTok with, and try again. Leave it **Off** for public posts.
5. **Press Download MP3s** (or `Ctrl + Enter`). `Esc` or **Stop** cancels the rest of the batch and cleans up partial downloads.

While a batch is running you get per-link progress, an overall progress bar, and a Stop button:

![TikTok MP3 Converter mid-run](docs/screenshot-running.png)

### What you get

- Files are saved as `01 - title.mp3`, `02 - title.mp3`, … in the chosen output folder.
- Conversion uses the same yt-dlp settings as the original `batchconv.py`: `bestaudio/best`, `noplaylist`, and `FFmpegExtractAudio` → MP3 with `192` as the preferred quality.
- **A note on 192 kbps:** yt-dlp only re-encodes when it has to. If TikTok already serves a video's audio as an MP3 (often 128 kbps), that file is kept as-is instead of being re-encoded to a higher bitrate. AAC and other formats are converted to MP3 at 192 kbps.
- If some links fail, a summary appears at the end, failed links are written to `failed_links.txt` inside the output folder, and **hovering a failed row shows the exact reason plus a suggested fix** (private/removed video, region block, login needed, rate limit, etc.). A stale `failed_links.txt` is removed when a later run has no failures.
- The output folder, the “Open folder when finished” setting, and the cookie browser choice are remembered in `%APPDATA%\TikTokMP3Converter\settings.json`.
- The original command-line script, [batchconv.py](batchconv.py), is still included unchanged for anyone who prefers a console workflow.

## Privacy

- **No telemetry, ads, or accounts.** The app sends no analytics and makes no update checks; it only contacts TikTok through yt-dlp for the links you paste.
- **Local processing.** Pasted text, converted MP3s, and `failed_links.txt` stay on your PC. `failed_links.txt` contains only the URLs that failed — not your pasted text or error details.
- **Local settings only.** `settings.json` stores the output folder, the “Open folder when finished” checkbox, and which cookie browser you chose. Pasted text and links are never saved to settings.
- **Cookies are off by default and are never stored by the app.** When you choose a browser under **Sign-in cookies**, yt-dlp reads that browser's local TikTok cookies directly so it can open login-required posts; the app never logs or saves cookie values. Choose **Off** when you no longer need it.
- **Checksummed installs.** The installer downloads release files from this repository's GitHub Releases and verifies the zip's SHA-256 against the published `SHA256SUMS.txt` before installing. The source is MIT-licensed and readable in this repository.

## Troubleshooting

| Problem | What to do |
| --- | --- |
| A post says it needs a login or is age-restricted | Sign in to TikTok in a browser, choose that browser under **Sign-in cookies**, and retry. Firefox is usually the most reliable cookie source on Windows. If your browser fails with `failed to load cookies`, close it completely first (Chrome, Edge and Brave lock their cookie database while open). |
| A post fails with unavailable / private / blocked / region-restricted | The video may be private, removed, region-restricted, or blocked for your network. Hover the failed row for the reason; test the link in a browser. Cookies cannot unlock a deleted or region-blocked post. |
| Every link suddenly fails, or a new link shape says `Unsupported URL` | TikTok changes its site regularly. Run the installer again to update the app and its bundled yt-dlp, or with a source install run `pip install -U yt-dlp`. |
| A download fails with `HTTP Error 403/429` or a timeout | TikTok may be rate-limiting you. Wait a moment and press **Download MP3s** again; the app already retries temporary errors up to 3 times. |
| Windows shows a SmartScreen warning for the one-liner or exe | The app is new and unsigned. The full source is in this repository and `install.ps1` is short and readable; you can also use the portable zip. |
| Antivirus flags the packaged exe | PyInstaller apps sometimes trigger false positives. You can always run from source or build the release yourself with `packaging/build_release.py`. |
| `FFmpeg was not found` banner | Only happens when running from source on a machine without FFmpeg. Install it (for example `winget install ffmpeg`) or use the packaged app, which bundles it. |

## Development

```powershell
# From a checkout of this repository
python -m pip install -r requirements-build.txt

# Offline tests: URL extraction/normalisation, retries, settings, UI (no downloads)
python tests\test_app.py

# Start the app from source
pythonw tiktok_mp3_app.pyw

# Build the same release zip that GitHub Releases uses.
# --ffmpeg-dir is a folder containing ffmpeg.exe and ffprobe.exe.
python packaging\build_release.py --ffmpeg-dir C:\path\to\ffmpeg\bin
```

Repository layout:

| Path | Purpose |
| --- | --- |
| `tiktok_mp3_app.pyw` | The whole desktop app: Tkinter UI, URL extraction, download worker, embedded icon. |
| `batchconv.py` | Original command-line batch converter, kept as-is. |
| `install.ps1`, `uninstall.ps1` | Per-user Windows installer and uninstaller. |
| `packaging/build_release.py` | Builds the PyInstaller app, bundles FFmpeg, zips it, and writes checksums. |
| `tests/test_app.py` | Offline test suite (runs on Windows in CI). |
| `.github/workflows/` | CI on pushes/PRs; tagged pushes like `v1.0.0` build and publish a GitHub Release. |
| `pyproject.toml`, `setup.py` | Let `pip install git+https://github.com/johnsif/tiktok-mp3-converter.git` expose the `tiktok-mp3` launcher. |

### Making a release

1. Update `APP_VERSION` in `tiktok_mp3_app.pyw` and `version` in `pyproject.toml`.
2. Commit and push a matching tag, for example `git tag v1.1.0` and `git push origin v1.1.0`.
3. The **Build and publish release** workflow runs the tests, bundles the current FFmpeg release essentials build, smoke-tests the packaged exe, tests the installer, and publishes the zip, checksum file, and `install.ps1` under that tag. The installer's `/releases/latest/` URLs then serve the newest published tag automatically.

## Credits and license

- App code: MIT License — see [LICENSE](LICENSE).
- The release zip bundles FFmpeg binaries under their own license (GPL v3 for the gyan.dev essentials build). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and the `LICENSE` / `README.txt` that ship inside the app's `_internal\ffmpeg` folder.
- Not affiliated with TikTok, ByteDance, YouTube, or yt-dlp. Only download content you have the right to download, and respect creators' rights and TikTok's terms.
