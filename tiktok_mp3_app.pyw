"""TikTok -> MP3 batch converter, desktop edition.

Paste any text that contains TikTok links (captions, chats, a list of URLs...).
The app finds the links, downloads the audio of each one with yt-dlp and saves
it as an MP3 file. Conversion uses 192 kbps preferred quality; if TikTok itself
serves MP3 audio, yt-dlp (like the original CLI script) keeps it as-is.

Highlights
  * live link detection, per-link status, overall progress and a working Stop
  * accepts full, mobile, embed, photo/slideshow and short share links, with or
    without https://
  * drag-free paste, clipboard import and .txt import
  * right-click a link to open/copy it; hover a failed row for the reason
  * optional local browser cookies for login-required posts
  * output folder, "open when finished" and settings are remembered
  * uses a bundled FFmpeg when packaged, otherwise FFmpeg from PATH

Launch it by double-clicking this file, or run:  pythonw tiktok_mp3_app.pyw
Command line switches: --version, --smoke-test (used by the release build)

Requires: yt-dlp and FFmpeg (on PATH, unless bundled). truststore is used when
installed so HTTPS keeps working behind custom certificate stores.
"""

from __future__ import annotations

import html
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

try:
    import truststore

    truststore.inject_into_ssl()
except Exception:
    pass

try:
    import yt_dlp
    from yt_dlp.utils import DownloadCancelled
except ImportError:  # handled in the UI with a banner instead of crashing
    yt_dlp = None

    class DownloadCancelled(Exception):
        """Fallback so the rest of the module can be imported without yt-dlp."""


APP_NAME = "TikTok → MP3 Converter"
APP_VERSION = "1.1.0"

# Where the app lives: a source checkout, or the folder of the packaged .exe.
FROZEN = bool(getattr(sys, "frozen", False))
APP_DIR = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent


def _config_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = str(Path.home() / "Library" / "Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "TikTokMP3Converter"


SETTINGS_FILE = _config_dir() / "settings.json"


def _music_dir() -> Path:
    """The user's real Music folder (works when OneDrive or the registry moves it)."""
    if sys.platform == "win32":
        try:
            import ctypes

            buffer = ctypes.create_unicode_buffer(260)
            # CSIDL_MYMUSIC (13) is still supported on Windows 10 and 11.
            if ctypes.windll.shell32.SHGetFolderPathW(None, 13, None, 0, buffer) == 0 and buffer.value:
                return Path(buffer.value)
        except Exception:
            pass
    return Path.home() / "Music"


def _default_output_dir() -> Path:
    """Where MP3s go before the user picks a folder.

    Running from source keeps the original script's behaviour (a TikTok_MP3
    folder next to the script). The installed app uses the user's Music folder
    because its program files live in an install directory.
    """
    if FROZEN:
        return _music_dir() / "TikTok MP3"
    return APP_DIR / "TikTok_MP3"


DEFAULT_OUTPUT_DIR = _default_output_dir()


def _bundled_ffmpeg_dir() -> Path | None:
    """Folder containing ffmpeg/ffprobe shipped with the packaged app, if any."""
    exe = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "ffmpeg")
    candidates.append(APP_DIR / "ffmpeg")
    candidates.append(APP_DIR / "_internal" / "ffmpeg")
    for folder in candidates:
        if (folder / exe).is_file():
            return folder
    return None


FFMPEG_DIR = _bundled_ffmpeg_dir()


def _ffmpeg_available() -> bool:
    return FFMPEG_DIR is not None or shutil.which("ffmpeg") is not None


def open_path(path: Path) -> None:
    """Open a folder in the system file manager."""
    if sys.platform == "win32":
        os.startfile(str(path))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])

TIKTOK_HOSTS = {
    "tiktok.com",
    "www.tiktok.com",
    "m.tiktok.com",
    "vm.tiktok.com",
    "vt.tiktok.com",
    "lite.tiktok.com",
    "tiktokv.com",
    "www.tiktokv.com",
}

# Hosts whose paths can carry a numeric TikTok post id directly.
_TIKTOK_VIDEO_HOSTS = {
    "tiktok.com",
    "www.tiktok.com",
    "m.tiktok.com",
    "lite.tiktok.com",
    "tiktokv.com",
    "www.tiktokv.com",
}

# Matches TikTok links inside arbitrary text, with or without "https://" or
# "//". The host/path pattern is deliberately strict (ASCII URL characters
# only), so surrounding text, punctuation and emoji safely end the link.
TIKTOK_URL_PATTERN = re.compile(
    r"""(?ix)
    (?<![\w@./-])
    (?:
        (?:https?:)?//(?:[\w-]+\.)*tiktokv?\.com
        |
        (?:[\w-]+\.)*tiktokv?\.com
    )
    (?::\d+)?
    /[A-Za-z0-9\-._~/%?#=&@+!$*':]*
    """
)

_VIDEO_PAGE_PATTERN = re.compile(
    r"^/(?:@(?P<user>[\w.-]+)?/)?(?P<kind>video|photo|slideshow)/(?P<id>\d+)(?:/|$)",
    re.IGNORECASE,
)
_EMBED_PATTERN = re.compile(r"^/embed/(?:v2/)?(?P<id>\d+)(?:/|$)", re.IGNORECASE)
_SHARE_PATTERN = re.compile(r"^/share/video/(?P<id>\d+)(?:/|$)", re.IGNORECASE)
_MOBILE_PATTERN = re.compile(r"^/v/(?P<id>\d+)(?:\.html)?(?:/|$)", re.IGNORECASE)

ANSI_PATTERN = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

PLACEHOLDER_TEXT = (
    "Paste your text here — captions, chats, a list of links… "
    "anything containing TikTok URLs."
)

# Optional browser cookie source (read locally by yt-dlp, never stored by us).
COOKIE_BROWSER_CHOICES = (
    "Off", "Chrome", "Edge", "Firefox", "Brave", "Opera", "Vivaldi", "Chromium",
)
COOKIE_BROWSER_IDS = {
    "Chrome": "chrome",
    "Edge": "edge",
    "Firefox": "firefox",
    "Brave": "brave",
    "Opera": "opera",
    "Vivaldi": "vivaldi",
    "Chromium": "chromium",
}

DOWNLOAD_ATTEMPTS = 3
RETRYABLE_ERROR_MARKERS = (
    "unable to download webpage",
    "unable to download video data",
    "unable to download api page",
    "unable to download json metadata",
    "unable to extract",
    "unexpected response from webpage",
    "unable to solve js challenge",
    "failed to parse",
    "no working app info",
    "http error 403",
    "http error 408",
    "http error 425",
    "http error 429",
    "http error 500",
    "http error 502",
    "http error 503",
    "http error 504",
    "timed out",
    "timeout",
    "temporarily unavailable",
    "temporary failure",
    "connection reset",
    "connection aborted",
    "connection refused",
    "remote end closed",
    "rate limit",
    "too many requests",
    "try again later",
    "please wait",
)
PERMANENT_ERROR_MARKERS = (
    "private",
    "removed",
    "unavailable",
    "not available",
    "unsupported url",
    "login required",
    "log in",
    "sign in",
    "permission",
    "http error 404",
    "not found",
    "blocked from accessing",
    "region",
    "copyright",
    "failed to load cookies",
    "cookies",
    "age-restricted",
    "not comfortable",
)

# ---- palette -----------------------------------------------------------------
BG = "#0d1117"
CARD = "#161b22"
CARD_BORDER = "#262d38"
INPUT_BG = "#0a0e14"
TEXT = "#e6edf3"
MUTED = "#8b949e"
ACCENT = "#fe2c55"
CYAN = "#25f4ee"
SUCCESS = "#3fb950"
DONE_FG = "#7ee787"
WARN = "#e3b341"
ERROR = "#ff7b72"
WARN_BG = "#3a2c12"
WARN_FG = "#f0c36b"
ERROR_BG = "#3a1a1e"
ERROR_FG = "#ff9aa2"

UI_FONT = "Segoe UI"

# 64x64 window/taskbar icon (duotone circles + beamed note), embedded so the
# app stays a single self-contained file.
ICON_PNG_BASE64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAEkElEQVR42u1b30sUURT2cf8AH3zw0WAJQQgSgoWCqIceYgki0aK1"
    "kn5RkVhtPsgiiUVI5ZL9wBgoMAqiH1BRS4VREAVFYIQZrbqGZeYSGkYrczpndtYdp7mzs7tnZn8wH3ywqDO737d37v3uuceKChcu"
    "XLhw4cKFCxf8kGs3VyJ9yAAyiAypDKo/o99VlpNgD9KPlJBRJFhkVL2GrvWUnPADdyM1+MHDyHgWokWMq/eqKXrhy+ZmqpfHp6S3"
    "DccSDML1TKijorpYxbchZx8e7AYbxGs5i2wrJuFVyAgSes9etVu8lhFkVaHFe5ExEt/0/BUk6rY4aQAxhvQWSryPhjyJr535DrF1"
    "e5wTvhbf68gZgGv3AYZHZwHAV4hvXhFPPN8j2Se2rgHkLUGQT0oAD14CfJsGA5AJXief+VhK/KqxUZhf0cgneFUA5P3dAP23AV4P"
    "AfyeB4uIIaucMCCSEk+UTlxkEQ63ngB8mYA8EXFiqVsUX/djEuZWbuUxgA9ttoUc7XNPbB+4xzb0GUHzQbUdBkha8cQXzR3FaABB"
    "4hZfg0zohz/nus+MBLKG04Cw/tvf++Ap63JnA8Jc4j3IuN4A7rU/L9BSSUsmLZ3plSSO9HAY4NeLJz7e11U4AygMYSiicKSEJApL"
    "qfuQEWn4bZn8iMMbDzljwMICwNBnJfZS/FVisNl9lhogcRgQNTJgavVOew0YeAhycwjk+m3Z3UdrwNhkNF/xlUbiidyZX9nYaKCI"
    "z+U+WgPwdV41RnXH54gBJNgmA3z5GBAoAwMC+RgQFBnAPQfYaEAwHwNCIgO4VwEbDQjZYgB3DihWA4SPAHsVqEgfAeEkyL0XKNZJ"
    "ULgMcu8GLRuwpgXg0i2Aj1GAP3+TfzwyjpkPaxO+HezLoDAIcdcDLBlAhdGUaNEeYWySLwiZRWHuilAmA/RJ0RLyjcJmm6Gca4L+"
    "VpA7L4PcdzO5m2tsz2zA4Z7CVYZE2+Gsq8K7u5LPrRFwtyd3XBAaAO8/5WqA37aCSDbnAkqhIhNo2ysyIBtgQYRGF1y5w1MQEZXE"
    "LGeC3us5fXVLDNCZY3odPi7qdTwlMVFRVEvh2SAWL7L58EIDXryzdhEVTdK9BLwNFWaTofB0mJatbPDkdXJyJK7fl74PvhacCSaB"
    "S6Myoabfm7csLjoY0fO//gB6Fq0CR4ppuYtCDoYdJfSoopVJFUMRhSNdA4U9XST6ozEjLukQ0c3spkMe5wqmTGFv94j+cFRP769p"
    "eNN0fPGkF75OZVaPqwRX14jjx+OigPR0d2fyQ204kKzqGgGHMOUDxm4RZ1pm9A0SopFwo/1c+gNS4qOJiiY4SoKUCHkbp5xtldG2"
    "yJjx6I37bEfoJuKdbZExapIy45qRERjcFSqvJimjNrlMbHk0CB82tZZPm5xRo6RVI2iSzLGgUlyNkgZhSTKLzVrWT4wrNQXKDj99"
    "zaXdKmuwdwib7SJFO8vtz14qE+fpvgElWV461R/Hx6Y0mqUFW2m/OiqiWZgRVa+ha0uvXT5DjdGnVpuD6rlDSH0dUH9XPv8w4cKF"
    "Cxelhn+SBIWorlrxMQAAAABJRU5ErkJggg=="
)


# ---- core logic (same idea as batchconv.py) -----------------------------------
def _canonical_host(host: str) -> str:
    if host == "tiktok.com":
        return "www.tiktok.com"
    if host == "tiktokv.com":
        return "www.tiktokv.com"
    return host


def _split_tiktok_url(url: str):
    """Return (SplitResult, lowercased host) for a TikTok URL, or None."""
    candidate = (url or "").strip()
    if not candidate:
        return None
    if candidate.startswith("//"):
        candidate = "https:" + candidate
    elif not re.match(r"(?i)^https?://", candidate):
        candidate = "https://" + candidate
    try:
        parts = urllib.parse.urlsplit(candidate)
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if host not in TIKTOK_HOSTS:
        return None
    return parts, host


def _clean_tiktok_url(raw: str) -> str | None:
    """Normalise one matched link, dropping trailing punctuation and noise."""
    candidate = html.unescape(raw).strip().rstrip(".,!?;:…。！？；：、，)]}\"'")
    split = _split_tiktok_url(candidate)
    if split is None:
        return None
    parts, host = split
    host = _canonical_host(host)
    path = parts.path or "/"
    cleaned = f"https://{host}{path}"
    if parts.query:
        cleaned += f"?{parts.query}"
    return cleaned


def _is_short_link(url: str) -> bool:
    split = _split_tiktok_url(url)
    if split is None:
        return False
    parts, host = split
    if host in ("vm.tiktok.com", "vt.tiktok.com"):
        return True
    return host in ("tiktok.com", "www.tiktok.com") and parts.path.lower().startswith("/t/")


def _video_link_parts(url: str) -> dict | None:
    """Identify a post id in full, embed, share, photo/slideshow or old mobile links."""
    split = _split_tiktok_url(url)
    if split is None:
        return None
    parts, host = split
    if host not in _TIKTOK_VIDEO_HOSTS:
        return None
    path = parts.path
    match = _VIDEO_PAGE_PATTERN.match(path)
    if match:
        return {
            "id": match.group("id"),
            "user": match.group("user"),
            "kind": match.group("kind").lower(),
        }
    match = _EMBED_PATTERN.match(path) or _SHARE_PATTERN.match(path) or _MOBILE_PATTERN.match(path)
    if match:
        return {"id": match.group("id"), "user": None, "kind": "video"}
    return None


def _dedupe_key(url: str) -> str:
    """Different links to the same post collapse into one row."""
    split = _split_tiktok_url(url)
    if split is None:
        return f"raw:{url}"
    parts, host = split
    host = _canonical_host(host)
    info = _video_link_parts(url)
    if info is not None:
        return f"video:{info['id']}"
    path = parts.path.rstrip("/") or "/"
    if _is_short_link(url):
        return f"short:{host}{path}"
    query = f"?{parts.query}" if parts.query else ""
    return f"page:{host}{path}{query}"


def extract_tiktok_urls(text: str) -> list[str]:
    """Extract unique, normalised TikTok URLs from arbitrary pasted text."""
    urls: list[str] = []
    seen: set[str] = set()
    source = html.unescape(text or "")
    for match in TIKTOK_URL_PATTERN.finditer(source):
        cleaned = _clean_tiktok_url(match.group(0))
        if not cleaned:
            continue
        key = _dedupe_key(cleaned)
        if key in seen:
            continue
        seen.add(key)
        urls.append(cleaned)
    return urls


def download_url_for(url: str) -> str:
    """Map a recognised TikTok link onto a URL yt-dlp's TikTok extractor accepts.

    Photo/slideshow pages, old m.tiktok.com links, /embed/v2/ links and links
    without "www." are otherwise handed to yt-dlp's generic extractor, which
    rejects them as unsupported.
    """
    info = _video_link_parts(url)
    if info is None:
        return url
    video_id = info["id"]
    user = info.get("user")
    if user:
        return f"https://www.tiktok.com/@{user}/video/{video_id}"
    return f"https://www.tiktok.com/embed/{video_id}"


def _resolve_short_link(url: str, timeout: float = 12.0) -> str:
    """Follow vm./vt./tiktok.com/t/ redirects so photo/slideshow links can be mapped.

    Any failure simply returns the original short URL and lets yt-dlp try it.
    """
    if not _is_short_link(url):
        return url
    request = urllib.request.Request(
        url,
        method="HEAD",
        headers={"User-Agent": "facebookexternalhit/1.1", "Accept": "*/*"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            final_url = response.geturl()
    except Exception:
        return url
    if not final_url or final_url == url:
        return url
    split = _split_tiktok_url(final_url)
    if split is None or _video_link_parts(final_url) is None:
        return url
    return final_url


def format_error(error: Exception) -> str:
    """Turn a yt-dlp exception into a short, readable message."""
    text = ANSI_PATTERN.sub("", str(error)).strip()
    while text.startswith("ERROR:"):
        text = text[len("ERROR:"):].strip()
    return text or error.__class__.__name__


def error_hint(message: str, cookies_browser: str = "Off") -> str:
    """Suggest a practical next step below a failed row's error message."""
    text = message.lower()
    if "failed to load cookies" in text:
        return (
            f"Could not read cookies from {cookies_browser}. Close that browser completely, "
            "or choose Off under Cookies and try again."
        )
    if any(marker in text for marker in (
        "login", "log in", "sign in", "cookies", "permission",
        "age-restricted", "age restricted", "not comfortable",
    )):
        return (
            "This post needs a signed-in session. Sign in to TikTok in the browser chosen "
            "under Cookies, then try again."
        )
    if "unsupported url" in text:
        return (
            "yt-dlp did not recognise this link. Rerun the installer to update the app, "
            "or copy the link again from TikTok's Share button."
        )
    if any(marker in text for marker in (
        "blocked from accessing", "not available in your country", "region",
    )):
        return (
            "TikTok is restricting this post from your network or region. "
            "Try another connection or open the link in a browser to check."
        )
    if any(marker in text for marker in (
        "unable to extract", "unable to download", "http error 403", "http error 429",
        "rate limit", "too many requests", "timed out", "timeout", "try again later",
    )):
        return (
            "TikTok may be rate-limiting or may have changed its site. Wait a moment and retry; "
            "if every link fails, rerun the installer to update the bundled yt-dlp."
        )
    if any(marker in text for marker in (
        "private", "removed", "unavailable", "not available", "not found", "status code",
    )):
        return "The post may be private, removed, or restricted."
    return ""


def is_retryable_error(error: Exception) -> bool:
    """True for temporary network/extractor failures worth retrying."""
    text = format_error(error).lower()
    if any(marker in text for marker in PERMANENT_ERROR_MARKERS):
        return False
    return any(marker in text for marker in RETRYABLE_ERROR_MARKERS)


class _QuietLogger:
    """Route yt-dlp console output nowhere; failures still raise as usual."""

    def debug(self, message: str) -> None:
        pass

    def info(self, message: str) -> None:
        pass

    def warning(self, message: str) -> None:
        pass

    def error(self, message: str) -> None:
        pass


def _download_options(number: int, output_dir: Path, progress_hook, postprocessor_hook,
                      cookies_browser: str) -> dict:
    options = {
        "format": "bestaudio/best",
        "outtmpl": str(output_dir / f"{number:02d} - %(title)s.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _QuietLogger(),
        "progress_hooks": [progress_hook],
        "postprocessor_hooks": [postprocessor_hook],
        "retries": 3,
        "fragment_retries": 3,
        "extractor_retries": 2,
        "socket_timeout": 20,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }

    if FFMPEG_DIR is not None:
        options["ffmpeg_location"] = str(FFMPEG_DIR)

    browser_id = COOKIE_BROWSER_IDS.get(cookies_browser)
    if browser_id:
        # yt-dlp reads the browser's local cookie store directly; the app never
        # stores cookie values itself.
        options["cookiesfrombrowser"] = (browser_id,)

    return options


def download_mp3(url: str, number: int, output_dir: Path, cancel_event: threading.Event,
                 progress_hook, postprocessor_hook, cookies_browser: str = "Off") -> None:
    """Download one TikTok and convert its audio to MP3.

    Raises on failure, or DownloadCancelled when the user stopped the batch.
    Temporary errors are retried a couple of times with backoff.
    """
    if cancel_event.is_set():
        raise DownloadCancelled("Cancelled by user")

    target_url = download_url_for(_resolve_short_link(url))

    last_error: Exception | None = None
    for attempt in range(1, DOWNLOAD_ATTEMPTS + 1):
        if cancel_event.is_set():
            raise DownloadCancelled("Cancelled by user")
        options = _download_options(
            number, output_dir, progress_hook, postprocessor_hook, cookies_browser
        )
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.extract_info(target_url, download=True)
            return
        except DownloadCancelled:
            raise
        except Exception as error:
            last_error = error
            if attempt >= DOWNLOAD_ATTEMPTS or not is_retryable_error(error):
                raise
            if cancel_event.wait(min(1.2 * attempt, 3.0)):
                raise DownloadCancelled("Cancelled by user")

    if last_error is not None:
        raise last_error


def cleanup_partials(output_dir: Path, number: int) -> None:
    """Remove leftover .part / .ytdl files of a cancelled download."""
    for pattern in (f"{number:02d} - *.part", f"{number:02d} - *.part-*", f"{number:02d} - *.ytdl"):
        for leftover in output_dir.glob(pattern):
            try:
                leftover.unlink()
            except OSError:
                pass


# ---- widgets ------------------------------------------------------------------
class AppButton(tk.Button):
    """Flat tk.Button with hover colours and a proper disabled look."""

    PALETTES = {
        "primary": {
            "bg": ACCENT, "hover": "#ff4b6c", "active": "#d81f45", "fg": "#ffffff",
            "border": ACCENT, "disabled_bg": "#3b1d26", "disabled_fg": "#8d616c",
            "disabled_border": "#3b1d26",
        },
        "secondary": {
            "bg": "#20262e", "hover": "#2b333d", "active": "#171c22", "fg": TEXT,
            "border": CARD_BORDER, "disabled_bg": "#141920", "disabled_fg": "#5b6673",
            "disabled_border": "#1d242d",
        },
        "danger": {
            "bg": "#20262e", "hover": "#3a1d24", "active": "#2a151a", "fg": "#ff7b85",
            "border": "#5c2a33", "disabled_bg": "#141920", "disabled_fg": "#56545c",
            "disabled_border": "#1d242d",
        },
    }

    def __init__(self, master, text: str, command, kind: str = "secondary", **kwargs):
        self._palette = self.PALETTES[kind]
        self._enabled = True
        palette = self._palette
        super().__init__(
            master,
            text=text,
            command=command,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=palette["border"],
            highlightcolor=palette["border"],
            bg=palette["bg"],
            fg=palette["fg"],
            activebackground=palette["active"],
            activeforeground=palette["fg"],
            disabledforeground=palette["disabled_fg"],
            font=(UI_FONT, 10, "bold"),
            padx=16,
            pady=7,
            cursor="hand2",
            takefocus=False,
            **kwargs,
        )
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)

    def _on_enter(self, _event):
        if self._enabled:
            self.configure(bg=self._palette["hover"])

    def _on_leave(self, _event):
        if self._enabled:
            self.configure(bg=self._palette["bg"])

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        palette = self._palette
        if self._enabled:
            self.configure(
                state="normal",
                bg=palette["bg"],
                fg=palette["fg"],
                cursor="hand2",
                highlightbackground=palette["border"],
                highlightcolor=palette["border"],
            )
        else:
            self.configure(
                state="disabled",
                bg=palette["disabled_bg"],
                cursor="arrow",
                highlightbackground=palette["disabled_border"],
                highlightcolor=palette["disabled_border"],
            )


class TikTokMP3App:
    POLL_MS = 60
    SCAN_DELAY_MS = 250

    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(f"{APP_NAME} {APP_VERSION}")
        self.root.configure(bg=BG)
        self.root.minsize(900, 690)
        self._set_window_icon()

        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width, height = 1000, min(814, screen_h - 50)
        top = max(0, (screen_h - (height + 40)) // 2)
        self.root.geometry(f"{width}x{height}+{(screen_w - width) // 2}+{top}")

        # runtime state
        self.urls: list[str] = []
        self.running = False
        self.total = 0
        self.ok_count = 0
        self.fail_count = 0
        self.failed_items: list[int] = []
        self.item_errors: dict[int, str] = {}
        self.was_cancelled = False
        self.current_output_dir = DEFAULT_OUTPUT_DIR

        self.cancel_event = threading.Event()
        self.events: queue.Queue = queue.Queue()
        self._scan_job = None
        self._poll_job = None
        self._placeholder_on = False
        self._tooltip = None
        self._tooltip_key = None

        saved = self._load_settings()
        output_dir = str(saved.get("output_dir") or DEFAULT_OUTPUT_DIR)
        self.output_dir = tk.StringVar(value=output_dir)
        self.open_when_done = tk.BooleanVar(value=bool(saved.get("open_when_done", False)))
        saved_cookie = str(saved.get("cookies_browser") or "Off")
        if saved_cookie not in COOKIE_BROWSER_CHOICES:
            saved_cookie = "Off"
        self.cookie_browser = tk.StringVar(value=saved_cookie)

        self._build_styles()
        self._build_ui()
        self._apply_window_chrome()
        self._show_startup_warnings()
        self._set_running(False)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<Destroy>", self._on_destroy, add="+")
        self.root.bind("<Control-Return>", self._on_ctrl_enter)
        self.root.bind("<Escape>", self._on_escape)
        self._poll_job = self.root.after(self.POLL_MS, self._poll_events)

    # ---- settings ------------------------------------------------------------
    def _load_settings(self) -> dict:
        try:
            data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_settings(self) -> None:
        try:
            SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
            data = {
                "output_dir": self.output_dir.get().strip(),
                "open_when_done": bool(self.open_when_done.get()),
                "cookies_browser": self.cookie_browser.get() if hasattr(self, "cookie_browser") else "Off",
            }
            SETTINGS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError:
            pass

    def _on_ctrl_enter(self, _event=None):
        if not self.running:
            self._start_download()
        return "break"

    def _on_escape(self, _event=None):
        if self.running and self._enabled(self.btn_stop):
            self._on_stop()
        return "break"

    @staticmethod
    def _enabled(button: AppButton) -> bool:
        return str(button["state"]) != "disabled"

    def _on_destroy(self, event) -> None:
        """Cancel pending timers so Tk shuts down quietly."""
        if event.widget is not self.root:
            return
        for attribute in ("_poll_job", "_scan_job"):
            job = getattr(self, attribute, None)
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except tk.TclError:
                    pass
                setattr(self, attribute, None)

    def _set_window_icon(self) -> None:
        try:
            self._icon_image = tk.PhotoImage(data=ICON_PNG_BASE64)
            self.root.iconphoto(True, self._icon_image)
        except tk.TclError:
            pass

    def _apply_window_chrome(self) -> None:
        """Give the native Windows title bar a dark caption that matches the app."""
        try:
            import ctypes

            self.root.update_idletasks()
            user32 = ctypes.windll.user32
            dwmapi = ctypes.windll.dwmapi
            user32.GetParent.argtypes = [ctypes.c_void_p]
            user32.GetParent.restype = ctypes.c_void_p
            dwmapi.DwmSetWindowAttribute.argtypes = [
                ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint,
            ]
            hwnd = user32.GetParent(self.root.winfo_id()) or self.root.winfo_id()

            def set_attribute(attribute: int, value: int) -> None:
                data = ctypes.c_int(value)
                dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(data), ctypes.sizeof(data))

            set_attribute(20, 1)  # DWMWA_USE_IMMERSIVE_DARK_MODE
            set_attribute(19, 1)  # same flag on older Windows 10 builds
            set_attribute(35, 0x0017110D)  # DWMWA_CAPTION_COLOR  (#0d1117 as COLORREF)
            set_attribute(36, 0x00F3EDE6)  # DWMWA_TEXT_COLOR     (#e6edf3 as COLORREF)
        except Exception:
            pass  # non-Windows platforms simply keep their native title bar

    # ---- styling -------------------------------------------------------------
    def _build_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        self.style = style

        style.configure(
            "Treeview",
            background=CARD,
            fieldbackground=CARD,
            foreground=TEXT,
            bordercolor=CARD,
            lightcolor=CARD,
            darkcolor=CARD,
            borderwidth=0,
            relief="flat",
            rowheight=30,
            font=(UI_FONT, 10),
        )
        # Drop clam's sunken 3D border around the list; it shows up as a bright
        # white frame on a dark card.
        style.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
        style.map(
            "Treeview",
            background=[("selected", "#243041")],
            foreground=[("selected", TEXT)],
        )
        style.configure(
            "Treeview.Heading",
            background=CARD,
            foreground=MUTED,
            lightcolor=CARD,
            darkcolor=CARD,
            borderwidth=0,
            relief="flat",
            font=(UI_FONT, 9, "bold"),
            padding=(8, 8),
        )
        style.map(
            "Treeview.Heading",
            background=[("active", CARD), ("pressed", CARD)],
            foreground=[("active", TEXT)],
        )

        for name, trough in (("Card", CARD), ("Input", INPUT_BG)):
            style.configure(
                f"{name}.Vertical.TScrollbar",
                troughcolor=trough,
                background="#2c343f",
                bordercolor=trough,
                lightcolor="#2c343f",
                darkcolor="#2c343f",
                arrowcolor=MUTED,
                relief="flat",
                gripcount=0,
                arrowsize=12,
            )
            style.map(
                f"{name}.Vertical.TScrollbar",
                background=[("active", "#3b4654"), ("pressed", "#4a5668")],
            )

        self._set_bar_color(CYAN)

    def _set_bar_color(self, color: str) -> None:
        self.style.configure(
            "App.Horizontal.TProgressbar",
            troughcolor="#1a212b",
            bordercolor="#1a212b",
            lightcolor=color,
            darkcolor=color,
            background=color,
            thickness=8,
        )
        if hasattr(self, "progress"):
            self.progress.configure(style="App.Horizontal.TProgressbar")

    # ---- layout --------------------------------------------------------------
    @staticmethod
    def _card(parent) -> tuple[tk.Frame, tk.Frame]:
        """Return (outer, inner): a card with a crisp 1px border."""
        outer = tk.Frame(parent, bg=CARD_BORDER)
        inner = tk.Frame(outer, bg=CARD)
        inner.pack(fill="both", expand=True, padx=1, pady=1)
        return outer, inner

    def _section_title(self, parent, step: str, title: str) -> tk.Frame:
        box = tk.Frame(parent, bg=CARD)
        tk.Label(box, text=step, bg=CARD, fg=ACCENT, font=(UI_FONT, 11, "bold")).pack(side="left", padx=(0, 8))
        tk.Label(box, text=title, bg=CARD, fg=TEXT, font=(UI_FONT, 11, "bold")).pack(side="left")
        return box

    def _build_ui(self) -> None:
        main = tk.Frame(self.root, bg=BG)
        main.pack(fill="both", expand=True, padx=22, pady=14)
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(3, weight=1)  # links card absorbs extra height

        self._build_header(main)

        # warning banner (hidden unless something is missing)
        self.banner = tk.Label(
            main, text="", anchor="w", justify="left", font=(UI_FONT, 9, "bold"),
            padx=14, pady=9,
        )
        self.banner.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        self.banner.grid_remove()

        self._build_paste_card(main)
        self._build_links_card(main)
        self._build_output_card(main)
        self._build_footer(main)

        # placeholder + bindings
        self._show_placeholder()
        self.text.bind("<FocusIn>", self._on_text_focus_in)
        self.text.bind("<FocusOut>", self._on_text_focus_out)
        self.text.bind("<KeyRelease>", self._on_text_key_release)
        self.text.bind("<Control-a>", self._select_all_text)
        self.text.bind("<Control-A>", self._select_all_text)
        self.text.bind("<Button-3>", self._show_text_menu)

        self._populate_tree()

    def _build_header(self, main) -> None:
        header = tk.Frame(main, bg=BG)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        header.grid_columnconfigure(1, weight=1)

        logo = tk.Canvas(header, width=46, height=46, bg=BG, highlightthickness=0)
        logo.grid(row=0, column=0, rowspan=2, padx=(0, 13))
        logo.create_oval(3, 5, 39, 41, fill=CYAN, outline="")
        logo.create_oval(8, 3, 44, 39, fill=ACCENT, outline="")
        logo.create_text(26, 20, text="♪", fill="#ffffff", font=(UI_FONT, 20, "bold"))

        tk.Label(header, text="TikTok → MP3", bg=BG, fg=TEXT, font=(UI_FONT, 19, "bold")).grid(
            row=0, column=1, sticky="w"
        )
        tk.Label(
            header,
            text="Batch-convert TikTok links from any text into MP3 audio — 192 kbps preferred.",
            bg=BG, fg=MUTED, font=(UI_FONT, 10),
        ).grid(row=1, column=1, sticky="w")

        tk.Label(
            header, text="MP3 · 192 kbps", bg=CARD, fg=CYAN, font=(UI_FONT, 9, "bold"),
            padx=12, pady=5, highlightthickness=1, highlightbackground=CARD_BORDER,
        ).grid(row=0, column=2, rowspan=2, sticky="e")

    def _build_paste_card(self, main) -> None:
        outer, body = self._card(main)
        outer.grid(row=2, column=0, sticky="ew", pady=(0, 10))

        head = tk.Frame(body, bg=CARD)
        head.pack(fill="x", padx=16, pady=(12, 8))
        self._section_title(head, "1", "Paste text with TikTok links").pack(side="left")
        self.count_label = tk.Label(head, text="No links yet", bg=CARD, fg=MUTED, font=(UI_FONT, 9, "bold"))
        self.count_label.pack(side="right")

        self.text_box = tk.Frame(body, bg=INPUT_BG, highlightthickness=1, highlightbackground=CARD_BORDER)
        self.text_box.pack(fill="x", padx=16)
        self.text = tk.Text(
            self.text_box,
            height=5,
            wrap="word",
            bg=INPUT_BG,
            fg=TEXT,
            insertbackground=CYAN,
            insertwidth=2,
            selectbackground="#264f78",
            selectforeground=TEXT,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=(UI_FONT, 10),
            padx=11,
            pady=9,
            spacing1=2,
            spacing3=2,
            undo=True,
            maxundo=-1,
            autoseparators=True,
        )
        self.text_scroll = ttk.Scrollbar(
            self.text_box, orient="vertical", command=self.text.yview, style="Input.Vertical.TScrollbar"
        )
        self.text.configure(yscrollcommand=self.text_scroll.set)
        self.text.pack(side="left", fill="both", expand=True)
        self.text_scroll.pack(side="right", fill="y", padx=(0, 3), pady=3)
        self.text.tag_configure("placeholder", foreground=MUTED, font=(UI_FONT, 10, "italic"))

        row = tk.Frame(body, bg=CARD)
        row.pack(fill="x", padx=16, pady=(9, 12))
        self.btn_paste = AppButton(row, "Paste from clipboard", self._paste_clipboard, "secondary")
        self.btn_paste.pack(side="left")
        self.btn_load = AppButton(row, "Load .txt…", self._load_text_file, "secondary")
        self.btn_load.pack(side="left", padx=(8, 0))
        self.btn_clear = AppButton(row, "Clear", self._clear_text, "secondary")
        self.btn_clear.pack(side="left", padx=(8, 0))
        tk.Label(
            row, text="Extra words are ignored — only TikTok links are used.",
            bg=CARD, fg=MUTED, font=(UI_FONT, 9),
        ).pack(side="right")

        # right-click menu for the text box
        self.text_menu = tk.Menu(
            self.root, tearoff=0, bg="#1c222b", fg=TEXT, activebackground="#2d3744",
            activeforeground=TEXT, bd=0, relief="flat", font=(UI_FONT, 9),
        )
        self.text_menu.add_command(label="Cut", command=lambda: self.text.event_generate("<<Cut>>"))
        self.text_menu.add_command(label="Copy", command=lambda: self.text.event_generate("<<Copy>>"))
        self.text_menu.add_command(label="Paste", command=lambda: self.text.event_generate("<<Paste>>"))
        self.text_menu.add_separator()
        self.text_menu.add_command(label="Select all", command=self._select_all_text)

    def _build_links_card(self, main) -> None:
        outer, body = self._card(main)
        outer.grid(row=3, column=0, sticky="nsew", pady=(0, 10))

        head = tk.Frame(body, bg=CARD)
        head.pack(fill="x", padx=16, pady=(12, 8))
        self._section_title(head, "2", "Links to convert").pack(side="left")
        tk.Label(
            head, text="Hover a failed row to see why it failed",
            bg=CARD, fg=MUTED, font=(UI_FONT, 9),
        ).pack(side="right")

        self.tree_box = tk.Frame(body, bg=CARD)
        self.tree_box.pack(fill="both", expand=True, padx=16, pady=(0, 12))
        self.tree_box.grid_columnconfigure(0, weight=1)
        self.tree_box.grid_rowconfigure(0, weight=1)

        self.tree = ttk.Treeview(
            self.tree_box, columns=("num", "status", "link"), show="headings",
            selectmode="browse", height=7,
        )
        self.tree.heading("num", text="#", anchor="center")
        self.tree.heading("status", text="Status", anchor="w")
        self.tree.heading("link", text="TikTok link", anchor="w")
        self.tree.column("num", width=52, minwidth=44, stretch=False, anchor="center")
        self.tree.column("status", width=190, minwidth=150, stretch=False, anchor="w")
        self.tree.column("link", width=560, minwidth=240, stretch=True, anchor="w")
        self.tree.grid(row=0, column=0, sticky="nsew")

        self.tree_scroll = ttk.Scrollbar(
            self.tree_box, orient="vertical", command=self.tree.yview, style="Card.Vertical.TScrollbar"
        )
        self.tree.configure(yscrollcommand=self.tree_scroll.set)
        self.tree_scroll.grid(row=0, column=1, sticky="ns", padx=(2, 0))

        self.tree.tag_configure("waiting", foreground=MUTED)
        self.tree.tag_configure("running", foreground=CYAN)
        self.tree.tag_configure("processing", foreground="#79c0ff")
        self.tree.tag_configure("done", foreground=DONE_FG)
        self.tree.tag_configure("failed", foreground=ERROR)
        self.tree.tag_configure("cancelled", foreground=MUTED)

        self.empty_label = tk.Label(
            self.tree_box, text="Pasted links will appear here",
            bg=CARD, fg=MUTED, font=(UI_FONT, 10),
        )

        self.tree.bind("<Motion>", self._on_tree_motion)
        self.tree.bind("<Leave>", lambda _e: self._hide_tooltip())
        self.tree.bind("<Double-1>", self._on_tree_double_click)
        self.tree.bind("<Button-3>", self._on_tree_right_click)

        self.tree_menu = tk.Menu(
            self.root, tearoff=0, bg="#1c222b", fg=TEXT, activebackground="#2d3744",
            activeforeground=TEXT, bd=0, relief="flat", font=(UI_FONT, 9),
        )
        self.tree_menu.add_command(label="Open link in browser", command=self._open_selected_link)
        self.tree_menu.add_command(label="Copy link", command=self._copy_selected_link)
        self.tree_menu.add_separator()
        self.tree_menu.add_command(label="Copy all links", command=self._copy_all_links)

    def _build_output_card(self, main) -> None:
        outer, body = self._card(main)
        outer.grid(row=4, column=0, sticky="ew", pady=(0, 12))

        row = tk.Frame(body, bg=CARD)
        row.pack(fill="x", padx=16, pady=12)
        self._section_title(row, "3", "Output folder").pack(side="left", padx=(0, 14))
        entry_box = tk.Frame(row, bg=INPUT_BG, highlightthickness=1, highlightbackground=CARD_BORDER)
        entry_box.pack(side="left", fill="x", expand=True)
        self.output_entry = tk.Entry(
            entry_box, textvariable=self.output_dir, state="readonly",
            readonlybackground=INPUT_BG, fg=TEXT, bd=0, relief="flat",
            highlightthickness=0, font=(UI_FONT, 10), cursor="arrow",
            selectbackground="#264f78", selectforeground=TEXT,
        )
        self.output_entry.pack(fill="x", padx=11, pady=8)
        self.btn_browse = AppButton(row, "Browse…", self._browse_output, "secondary")
        self.btn_browse.pack(side="left", padx=(10, 0))
        self.btn_open = AppButton(row, "Open folder", self._open_output_folder, "secondary")
        self.btn_open.pack(side="left", padx=(8, 0))

    def _build_footer(self, main) -> None:
        footer = tk.Frame(main, bg=BG)
        footer.grid(row=5, column=0, sticky="ew")
        footer.grid_columnconfigure(0, weight=1)

        top = tk.Frame(footer, bg=BG)
        top.grid(row=0, column=0, sticky="ew")
        self.status_label = tk.Label(
            top, text="Ready — paste some text containing TikTok links.",
            bg=BG, fg=TEXT, font=(UI_FONT, 10, "bold"), anchor="w",
        )
        self.status_label.pack(side="left")
        self.fail_label = tk.Label(top, text="", bg=BG, fg=ERROR, font=(UI_FONT, 9, "bold"))
        self.fail_label.pack(side="right")
        self.ok_label = tk.Label(top, text="", bg=BG, fg=SUCCESS, font=(UI_FONT, 9, "bold"))
        self.ok_label.pack(side="right", padx=(0, 14))

        self.progress = ttk.Progressbar(
            footer, style="App.Horizontal.TProgressbar", mode="determinate", maximum=100, value=0
        )
        self.progress.grid(row=1, column=0, sticky="ew", pady=(7, 9))

        bottom = tk.Frame(footer, bg=BG)
        bottom.grid(row=2, column=0, sticky="ew")
        self.open_check = tk.Checkbutton(
            bottom, text="Open folder when finished", variable=self.open_when_done,
            command=self._save_settings,
            bg=BG, fg=MUTED, activebackground=BG, activeforeground=TEXT,
            selectcolor=INPUT_BG, highlightthickness=0, bd=0, cursor="hand2",
            font=(UI_FONT, 9, "bold"),
        )
        self.open_check.pack(side="left")
        tk.Label(
            bottom, text="Sign-in cookies:", bg=BG, fg=MUTED, font=(UI_FONT, 9, "bold"),
        ).pack(side="left", padx=(18, 5))
        self.cookie_menu = tk.Menu(
            self.root, tearoff=0, bg="#1c222b", fg=TEXT, activebackground="#2d3744",
            activeforeground=TEXT, bd=0, relief="flat", font=(UI_FONT, 9),
        )
        for name in COOKIE_BROWSER_CHOICES:
            label = "Off (no browser cookies)" if name == "Off" else name
            self.cookie_menu.add_radiobutton(
                label=label, variable=self.cookie_browser, value=name,
                command=self._on_cookie_browser_changed,
            )
        self.cookie_menu.add_separator()
        self.cookie_menu.add_command(
            label="Sign in to TikTok in that browser first", state="disabled",
        )
        self.btn_cookies = AppButton(bottom, self._cookie_button_text(), self._show_cookie_menu, "secondary")
        self.btn_cookies.pack(side="left")
        self.btn_download = AppButton(bottom, "Download MP3s", self._start_download, "primary")
        self.btn_download.pack(side="right")
        self.btn_stop = AppButton(bottom, "Stop", self._on_stop, "danger")
        self.btn_stop.pack(side="right", padx=(0, 8))

    def _cookie_button_text(self) -> str:
        return self.cookie_browser.get()

    def _on_cookie_browser_changed(self) -> None:
        self.btn_cookies.configure(text=self._cookie_button_text())
        self._save_settings()

    def _show_cookie_menu(self) -> None:
        if self.running:
            return
        self.btn_cookies.update_idletasks()
        x = self.btn_cookies.winfo_rootx()
        y = self.btn_cookies.winfo_rooty() - self.cookie_menu.winfo_reqheight()
        if y < 0:
            y = self.btn_cookies.winfo_rooty() + self.btn_cookies.winfo_height()
        try:
            self.cookie_menu.tk_popup(x, y)
        finally:
            self.cookie_menu.grab_release()

    def _show_startup_warnings(self) -> None:
        messages: list[tuple[str, str]] = []
        if yt_dlp is None:
            messages.append((
                "error",
                "yt-dlp is not installed — downloads are disabled.  "
                "Install it with:  python -m pip install -U yt-dlp",
            ))
        elif not _ffmpeg_available():
            messages.append((
                "warn",
                "FFmpeg was not found — MP3 conversion will fail until FFmpeg is installed and on PATH.",
            ))
        if not messages:
            return
        colors = {"error": (ERROR_BG, ERROR_FG), "warn": (WARN_BG, WARN_FG)}
        bg, fg = colors[messages[0][0]]
        self.banner.configure(text="\n".join(text for _, text in messages), bg=bg, fg=fg)
        self.banner.grid()

    # ---- text box helpers ----------------------------------------------------
    def _show_placeholder(self) -> None:
        if self.text.get("1.0", "end-1c"):
            return
        self.text.delete("1.0", "end")
        self.text.insert("1.0", PLACEHOLDER_TEXT, ("placeholder",))
        self._placeholder_on = True

    def _remove_placeholder(self) -> None:
        if not self._placeholder_on:
            return
        self.text.delete("1.0", "end")
        self._placeholder_on = False

    def _on_text_focus_in(self, _event):
        self.text_box.configure(highlightbackground=CYAN)
        if self._placeholder_on:
            self._remove_placeholder()

    def _on_text_focus_out(self, _event):
        self.text_box.configure(highlightbackground=CARD_BORDER)
        if not self.text.get("1.0", "end-1c").strip():
            self._show_placeholder()

    def _on_text_key_release(self, _event):
        if not self.running and not self._placeholder_on:
            self._schedule_scan()

    def _select_all_text(self, _event=None):
        if self._placeholder_on:
            return "break"
        self.text.tag_add("sel", "1.0", "end-1c")
        self.text.mark_set("insert", "end-1c")
        return "break"

    def _show_text_menu(self, event):
        if str(self.text["state"]) == "disabled":
            return "break"
        self.text.focus_set()
        try:
            self.text_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.text_menu.grab_release()
        return "break"

    def _paste_clipboard(self) -> None:
        if self.running:
            return
        try:
            data = self.root.clipboard_get()
        except tk.TclError:
            data = ""
        if not data.strip():
            self._set_status("Clipboard is empty — copy some text with TikTok links first.", WARN)
            return
        self._insert_text(data)

    def _load_text_file(self) -> None:
        if self.running:
            return
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Load text from a file",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            raw = Path(path).read_bytes()
        except OSError as error:
            messagebox.showerror("Cannot read file", f"Could not read:\n{path}\n\n{error}", parent=self.root)
            return
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            data = raw.decode("utf-16", errors="replace")
        else:
            try:
                data = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                data = raw.decode("cp1252", errors="replace")
        if not data.strip():
            self._set_status(f"{Path(path).name} is empty — nothing to add.", WARN)
            return
        self._insert_text(data)
        self._set_status(f"Loaded {Path(path).name} — scanning for TikTok links…", TEXT)

    def _insert_text(self, data: str) -> None:
        """Append text to the paste box and schedule a link scan."""
        self._remove_placeholder()
        existing = self.text.get("1.0", "end-1c")
        if existing and not existing.endswith("\n"):
            self.text.insert("end", "\n")
        self.text.insert("end", data)
        self.text.see("end")
        self.text.focus_set()
        self._schedule_scan()

    def _clear_text(self) -> None:
        if self.running:
            return
        self._remove_placeholder()
        self.text.delete("1.0", "end")
        self._show_placeholder()
        self._schedule_scan()

    # ---- scanning ------------------------------------------------------------
    def _schedule_scan(self) -> None:
        if self._scan_job is not None:
            self.root.after_cancel(self._scan_job)
        self._scan_job = self.root.after(self.SCAN_DELAY_MS, self._scan_now)

    def _scan_now(self) -> None:
        self._scan_job = None
        if self.running:
            return
        text = "" if self._placeholder_on else self.text.get("1.0", "end-1c")
        urls = extract_tiktok_urls(text)
        if urls == self.urls:
            return
        self.urls = urls
        self._populate_tree()
        self._reset_run_ui()

    def _populate_tree(self) -> None:
        self._hide_tooltip()
        for item in self.tree.get_children():
            self.tree.delete(item)
        self.item_errors = {}

        for number, url in enumerate(self.urls, 1):
            self.tree.insert(
                "", "end", iid=str(number),
                values=(f"{number:02d}", "○ Waiting", url), tags=("waiting",),
            )

        count = len(self.urls)
        if count:
            self.count_label.configure(text=f"{count} link{'s' if count != 1 else ''} found", fg=CYAN)
            self.empty_label.place_forget()
        else:
            self.count_label.configure(text="No links yet", fg=MUTED)
            self.empty_label.place(relx=0.5, rely=0.55, anchor="center")
        self._update_download_button()

    def _reset_run_ui(self) -> None:
        self.ok_count = 0
        self.fail_count = 0
        self.failed_items = []
        self.total = len(self.urls)
        self._set_bar_color(CYAN)
        self.progress["value"] = 0
        self.ok_label.configure(text="")
        self.fail_label.configure(text="")
        if self.urls:
            self._set_status(
                f"Ready — {len(self.urls)} link{'s' if len(self.urls) != 1 else ''} detected. "
                "Press “Download MP3s” to start.",
                TEXT,
            )
        else:
            self._set_status("Ready — paste some text containing TikTok links.", TEXT)

    # ---- link list interactions ----------------------------------------------
    def _url_for_row(self, row_id: str) -> str | None:
        try:
            index = int(row_id)
        except (TypeError, ValueError):
            return None
        if 1 <= index <= len(self.urls):
            return self.urls[index - 1]
        return None

    def _on_tree_double_click(self, event):
        if self.tree.identify_region(event.x, event.y) not in ("cell", "tree"):
            return
        row = self.tree.identify_row(event.y)
        url = self._url_for_row(row) if row else None
        if url:
            self._open_url(url)

    def _on_tree_right_click(self, event):
        row = self.tree.identify_row(event.y)
        if not row:
            return
        self._hide_tooltip()
        self.tree.selection_set(row)
        self.tree.focus(row)
        try:
            self.tree_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.tree_menu.grab_release()

    def _selected_url(self) -> str | None:
        selection = self.tree.selection()
        return self._url_for_row(selection[0]) if selection else None

    def _open_selected_link(self) -> None:
        url = self._selected_url()
        if url:
            self._open_url(url)

    def _copy_selected_link(self) -> None:
        url = self._selected_url()
        if url:
            self._copy_to_clipboard(url, "Link copied to clipboard.")

    def _copy_all_links(self) -> None:
        if self.urls:
            self._copy_to_clipboard("\n".join(self.urls), f"Copied {len(self.urls)} link(s) to clipboard.")

    def _copy_to_clipboard(self, text: str, message: str) -> None:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
        except tk.TclError:
            return
        self._set_status(message, TEXT)

    @staticmethod
    def _open_url(url: str) -> None:
        try:
            webbrowser.open(url, new=2)
        except Exception:
            pass

    # ---- output folder -------------------------------------------------------
    def _browse_output(self) -> None:
        if self.running:
            return
        current = Path(self.output_dir.get().strip() or str(DEFAULT_OUTPUT_DIR))
        initial = current if current.exists() else APP_DIR
        chosen = filedialog.askdirectory(
            parent=self.root, title="Choose where to save the MP3 files",
            initialdir=str(initial), mustexist=False,
        )
        if chosen:
            self.output_dir.set(str(Path(chosen)))
            self._save_settings()

    def _open_output_folder(self) -> None:
        path = Path(self.output_dir.get().strip() or str(DEFAULT_OUTPUT_DIR))
        try:
            path.mkdir(parents=True, exist_ok=True)
            open_path(path)
        except OSError as error:
            messagebox.showerror("Cannot open folder", f"Could not open:\n{path}\n\n{error}", parent=self.root)

    # ---- footer helpers ------------------------------------------------------
    def _set_status(self, text: str, color: str = TEXT) -> None:
        self.status_label.configure(text=text, fg=color)

    def _set_overall(self, fraction: float) -> None:
        self.progress["value"] = max(0.0, min(1.0, fraction)) * 100

    def _update_download_button(self) -> None:
        self.btn_download.set_enabled((not self.running) and bool(self.urls) and yt_dlp is not None)

    def _set_running(self, running: bool) -> None:
        self.running = running
        if hasattr(self, "btn_paste"):
            self.text.configure(state="disabled" if running else "normal")
            for button in (self.btn_paste, self.btn_load, self.btn_clear, self.btn_browse, self.btn_cookies):
                button.set_enabled(not running)
            self.btn_stop.set_enabled(running)
            self._update_download_button()
            if running:
                self._hide_tooltip()

    # ---- tooltip for failed rows ---------------------------------------------
    def _hide_tooltip(self) -> None:
        if self._tooltip is not None:
            self._tooltip.destroy()
            self._tooltip = None
        self._tooltip_key = None

    def _on_tree_motion(self, event) -> None:
        row = self.tree.identify_row(event.y)
        if not row:
            self._hide_tooltip()
            return
        try:
            error = self.item_errors.get(int(row))
        except ValueError:
            error = None
        if not error:
            self._hide_tooltip()
            return
        key = (row, error)
        if key == self._tooltip_key and self._tooltip is not None:
            return
        self._hide_tooltip()
        self._tooltip_key = key

        tip = tk.Toplevel(self.root)
        tip.wm_overrideredirect(True)
        tip.configure(bg=CARD_BORDER)
        tk.Label(
            tip, text=error, bg="#1c222b", fg=TEXT, justify="left", wraplength=430,
            font=(UI_FONT, 9), padx=11, pady=8,
        ).pack(padx=1, pady=1)
        tip.update_idletasks()
        width, height = tip.winfo_reqwidth(), tip.winfo_reqheight()
        screen_w, screen_h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        x = min(max(8, event.x_root + 16), screen_w - width - 8)
        y = event.y_root + 18
        if y + height > screen_h - 8:
            y = event.y_root - height - 12
        tip.geometry(f"+{x}+{y}")
        self._tooltip = tip

    # ---- downloading ---------------------------------------------------------
    def _start_download(self) -> None:
        if self.running:
            return
        if yt_dlp is None:
            messagebox.showerror(
                "yt-dlp is missing",
                "yt-dlp is not installed.\n\nInstall it with:\n    python -m pip install -U yt-dlp",
                parent=self.root,
            )
            return

        # pick up any pending edits right away
        if self._scan_job is not None:
            self.root.after_cancel(self._scan_job)
            self._scan_job = None
        self._scan_now()

        if not self.urls:
            messagebox.showinfo(
                "No TikTok links",
                "No TikTok links were found.\n\nPaste some text containing TikTok links first.",
                parent=self.root,
            )
            return

        output_dir = Path(self.output_dir.get().strip() or str(DEFAULT_OUTPUT_DIR))
        try:
            output_dir.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            messagebox.showerror(
                "Invalid output folder",
                f"Could not create the output folder:\n{output_dir}\n\n{error}",
                parent=self.root,
            )
            return
        self.output_dir.set(str(output_dir))
        self.current_output_dir = output_dir
        self._save_settings()

        # reset the run
        self.total = len(self.urls)
        self.ok_count = 0
        self.fail_count = 0
        self.failed_items = []
        self.item_errors = {}
        self.was_cancelled = False
        self.cancel_event.clear()
        self._hide_tooltip()
        for number, url in enumerate(self.urls, 1):
            self.tree.item(str(number), values=(f"{number:02d}", "○ Waiting", url), tags=("waiting",))

        self._set_bar_color(CYAN)
        self._set_overall(0)
        self.ok_label.configure(text="✓ 0")
        self.fail_label.configure(text="✗ 0")
        self._set_status(f"Starting — {self.total} link{'s' if self.total != 1 else ''} to convert…", TEXT)
        self._set_running(True)
        cookie_browser = self.cookie_browser.get()

        worker = threading.Thread(
            target=self._worker, args=(list(self.urls), output_dir, cookie_browser),
            daemon=True, name="tiktok-mp3-worker",
        )
        worker.start()

    def _on_stop(self) -> None:
        if not self.running:
            return
        self.cancel_event.set()
        self.btn_stop.set_enabled(False)
        self._set_status("Stopping…", WARN)

    def _worker(self, urls: list[str], output_dir: Path, cookies_browser: str = "Off") -> None:
        """Runs in a background thread; communicates only through self.events."""
        total = len(urls)
        cancelled_from = None

        for number, url in enumerate(urls, 1):
            if self.cancel_event.is_set():
                cancelled_from = number
                break

            self.events.put(("item", number, "running", "● Starting…"))
            try:
                self._download_one(url, number, output_dir, cookies_browser)
            except DownloadCancelled:
                cleanup_partials(output_dir, number)
                self.events.put(("item", number, "cancelled", "■ Cancelled"))
                cancelled_from = number + 1
                break
            except Exception as error:  # yt-dlp raises DownloadError and friends
                message = format_error(error)
                hint = error_hint(message, cookies_browser)
                if hint:
                    message = f"{message}\n\n{hint}"
                self.events.put(("item_failed", number, message))
            else:
                self.events.put(("item_done", number))

            self.events.put(("overall", number / total))

        if cancelled_from is not None:
            for number in range(cancelled_from, total + 1):
                self.events.put(("item", number, "cancelled", "■ Cancelled"))

        self.events.put(("finished",))

    def _download_one(self, url: str, number: int, output_dir: Path,
                      cookies_browser: str = "Off") -> None:
        def progress_hook(data):
            if self.cancel_event.is_set():
                raise DownloadCancelled("Cancelled by user")
            status = data.get("status")
            if status == "downloading":
                total = data.get("total_bytes") or data.get("total_bytes_estimate")
                downloaded = data.get("downloaded_bytes") or 0
                fraction = (downloaded / total) if total else None
                self.events.put(("progress", number, fraction))
            elif status == "finished":
                self.events.put(("item", number, "processing", "↻ Converting to MP3…"))

        def postprocessor_hook(data):
            # Only report status here; the current file is allowed to finish
            # converting so no half-written files are left behind on cancel.
            if data.get("status") == "started":
                self.events.put(("item", number, "processing", "↻ Converting to MP3…"))

        download_mp3(
            url, number, output_dir, self.cancel_event, progress_hook, postprocessor_hook,
            cookies_browser=cookies_browser,
        )

    # ---- event pump (main thread) --------------------------------------------
    def _poll_events(self) -> None:
        try:
            while True:
                self._handle_event(self.events.get_nowait())
        except queue.Empty:
            pass
        self._poll_job = self.root.after(self.POLL_MS, self._poll_events)

    def _handle_event(self, event: tuple) -> None:
        kind = event[0]

        if kind == "item":
            _, number, tag, text = event
            self._set_row(number, tag, text)
            if tag == "running":
                self.tree.see(str(number))
                self._set_status(f"Working on link {number} of {self.total}…", TEXT)
            elif tag == "processing":
                self._set_status(f"Converting link {number} of {self.total} to MP3…", "#79c0ff")
            elif tag == "cancelled":
                self.was_cancelled = True

        elif kind == "progress":
            _, number, fraction = event
            if fraction is None:
                self._set_row(number, "running", "● Downloading…")
                overall = ((number - 1) + 0.3) / self.total
                self._set_status(f"Downloading link {number} of {self.total}…", TEXT)
            else:
                pct = int(max(0.0, min(1.0, fraction)) * 100)
                self._set_row(number, "running", f"● {pct}%")
                overall = ((number - 1) + 0.95 * min(fraction, 1.0)) / self.total
                self._set_status(f"Downloading link {number} of {self.total} — {pct}%", TEXT)
            self._set_overall(overall)

        elif kind == "item_done":
            _, number = event
            self._set_row(number, "done", "✓ Done")
            self.tree.see(str(number))
            self.ok_count += 1
            self.ok_label.configure(text=f"✓ {self.ok_count}")
            self._set_overall(number / self.total)

        elif kind == "item_failed":
            _, number, message = event
            self.item_errors[number] = message
            self.failed_items.append(number)
            self.fail_count += 1
            self._set_row(number, "failed", "✗ Failed")
            self.tree.see(str(number))
            self.fail_label.configure(text=f"✗ {self.fail_count}")
            self._set_overall(number / self.total)

        elif kind == "overall":
            self._set_overall(event[1])

        elif kind == "finished":
            self._on_finished()

    def _set_row(self, number: int, tag: str, status_text: str) -> None:
        iid = str(number)
        if not self.tree.exists(iid):
            return
        values = list(self.tree.item(iid, "values"))
        values[1] = status_text
        self.tree.item(iid, values=values, tags=(tag,))

    def _on_finished(self) -> None:
        self._set_running(False)
        total, ok, failed = self.total, self.ok_count, self.fail_count
        failed_urls = [self.urls[number - 1] for number in self.failed_items]
        failed_file = self.current_output_dir / "failed_links.txt"

        try:
            if failed_urls:
                failed_file.write_text("\n".join(failed_urls), encoding="utf-8")
            elif failed_file.exists():
                failed_file.unlink()  # no stale list from an older run
        except OSError:
            pass

        if self.was_cancelled:
            self._set_bar_color(WARN)
            self._set_status(f"Stopped — {ok} of {total} link{'s' if total != 1 else ''} converted.", WARN)
        elif failed:
            self._set_bar_color("#f0883e")
            self._set_status(f"Finished with errors — {ok} converted, {failed} failed.", ERROR)
        else:
            self._set_bar_color(SUCCESS)
            self._set_overall(1)
            self._set_status(f"All done — {ok} MP3 file{'s' if ok != 1 else ''} saved.", SUCCESS)

        if self.open_when_done.get() and ok:
            self._open_output_folder()

        if failed and not self.was_cancelled:
            messagebox.showwarning(
                "Some links failed",
                f"Converted: {ok} of {total}\nFailed: {failed}\n\n"
                f"The failed links were saved to:\n{failed_file}\n\n"
                "Hover over a failed row to see the reason.",
                parent=self.root,
            )

    def _on_close(self) -> None:
        if self.running:
            if not messagebox.askyesno(
                "Quit", "A conversion is still running.\nStop it and quit?", parent=self.root
            ):
                return
            self.cancel_event.set()
        self._save_settings()
        self.root.destroy()


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--version" in args or "-V" in args:
        try:
            print(f"{APP_NAME} {APP_VERSION}")
        except Exception:
            pass  # windowed builds have no attached console
        return 0

    root = tk.Tk()
    smoke_test = "--smoke-test" in args
    if smoke_test:
        root.withdraw()
    TikTokMP3App(root)
    if smoke_test:
        # Used by the release workflow to make sure the packaged app starts.
        root.update_idletasks()
        root.update()
        root.destroy()
        return 0
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
