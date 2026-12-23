"""Offline checks for the app: URL extraction, UI state, and saved settings.

Run from the repository root:

    python tests/test_app.py

Needs a desktop session (Tk) but no network access and downloads nothing.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
APP_PATH = ROOT / "tiktok_mp3_app.pyw"

loader = importlib.machinery.SourceFileLoader("tiktok_mp3_app_under_test", str(APP_PATH))
spec = importlib.util.spec_from_loader("tiktok_mp3_app_under_test", loader)
appmod = importlib.util.module_from_spec(spec)
loader.exec_module(appmod)

import tkinter as tk  # noqa: E402

TEMP = tempfile.TemporaryDirectory(prefix="tiktok-mp3-tests-")
TMP = Path(TEMP.name)
TESTSETTINGS = TMP / "settings.json"
appmod.SETTINGS_FILE = TESTSETTINGS

failures = 0


def check(name: str, condition: bool, extra: str = "") -> None:
    global failures
    print(("PASS " if condition else "FAIL ") + name + (f"  [{extra}]" if extra and not condition else ""))
    if not condition:
        failures += 1


# ---- URL extraction (the same rules as batchconv.py) ------------------------
test_links = """
Look at these:
https://www.tiktok.com/@user/video/7312345678901234567
(https://vt.tiktok.com/ZSbrTyaUQ/), and https://vm.tiktok.com/ZM8abcDEF/.
https://m.tiktok.com/v/7300000000000000001.html
https://www.tiktok.com/@user/video/7312345678901234567
https://youtube.com/watch?v=abc
https://tiktok.com.evil.example/@x/video/1
http://www.tiktok.com/@legacy/video/123
"""
extracted = appmod.extract_tiktok_urls(test_links)
check(
    "extracts TikTok links and strips trailing punctuation",
    extracted == [
        "https://www.tiktok.com/@user/video/7312345678901234567",
        "https://vt.tiktok.com/ZSbrTyaUQ/",
        "https://vm.tiktok.com/ZM8abcDEF/",
        "https://m.tiktok.com/v/7300000000000000001.html",
        "https://www.tiktok.com/@legacy/video/123",
    ],
    str(extracted),
)
check("plain text yields no links", appmod.extract_tiktok_urls("just a sentence, nothing to see") == [])
check("mail-style text with no URL is ignored", appmod.extract_tiktok_urls("someone@tiktok.com") == [])

# ---- link formats, normalisation and dedupe ---------------------------------
formats_text = """
www.tiktok.com/@noscheme/video/7300000000000000001
//vm.tiktok.com/ZMproto/
HTTPS://WWW.TIKTOK.COM/@Upper/video/7300000000000000002
https://www.tiktok.com/@photo_user/photo/7300000000000000003
https://www.tiktok.com/@slide_user/slideshow/7300000000000000004
https://www.tiktok.com/embed/v2/7300000000000000005
https://tiktok.com/@nowww/video/7300000000000000006
https://www.tiktok.com/t/ZTabc123/
https://www.tiktokv.com/share/video/7300000000000000007
https://www.tiktok.com/@a/video/7311111111111111111,https://vm.tiktok.com/ZMsecond/
（https://www.tiktok.com/@cjk/video/7300000000000000008）复制此链接
https://www.tiktok.com/@amp/video/7300000000000000009?a=1&amp;b=2
https://www.tiktok.com/@dup/video/7300000000000000010?is_from_webapp=1
https://tiktok.com/@dup/video/7300000000000000010/
m.tiktok.com/v/7300000000000000010.html
notiktok.com/@x/video/1 someone@tiktok.com/abc https://tiktok.com.evil.example/@x/video/1
"""
formatted = appmod.extract_tiktok_urls(formats_text)
check(
    "support and normalise scheme-less, mobile, photo, embed and short links",
    formatted == [
        "https://www.tiktok.com/@noscheme/video/7300000000000000001",
        "https://vm.tiktok.com/ZMproto/",
        "https://www.tiktok.com/@Upper/video/7300000000000000002",
        "https://www.tiktok.com/@photo_user/photo/7300000000000000003",
        "https://www.tiktok.com/@slide_user/slideshow/7300000000000000004",
        "https://www.tiktok.com/embed/v2/7300000000000000005",
        "https://www.tiktok.com/@nowww/video/7300000000000000006",
        "https://www.tiktok.com/t/ZTabc123/",
        "https://www.tiktokv.com/share/video/7300000000000000007",
        "https://www.tiktok.com/@a/video/7311111111111111111",
        "https://vm.tiktok.com/ZMsecond/",
        "https://www.tiktok.com/@cjk/video/7300000000000000008",
        "https://www.tiktok.com/@amp/video/7300000000000000009?a=1&b=2",
        "https://www.tiktok.com/@dup/video/7300000000000000010?is_from_webapp=1",
    ],
    "\n".join(formatted),
)
check(
    "same post via different links is listed once",
    sum("7300000000000000010" in url for url in formatted) == 1,
)
check(
    "www and mobile hosts share one dedupe key for the same id",
    appmod._dedupe_key("https://tiktok.com/@dup/video/7300000000000000010/")
    == appmod._dedupe_key("https://m.tiktok.com/v/7300000000000000010.html"),
)
check(
    "download URL for photo/slideshow links uses yt-dlp's canonical video path",
    appmod.download_url_for("https://www.tiktok.com/@photo_user/photo/7300000000000000003")
    == "https://www.tiktok.com/@photo_user/video/7300000000000000003"
    and appmod.download_url_for("https://www.tiktok.com/embed/v2/7300000000000000005")
    == "https://www.tiktok.com/embed/7300000000000000005"
    and appmod.download_url_for("https://m.tiktok.com/v/7300000000000000010.html")
    == "https://www.tiktok.com/embed/7300000000000000010",
)
check(
    "short-link detectors cover vm, vt and /t/ links only",
    appmod._is_short_link("https://vm.tiktok.com/ZMabc/")
    and appmod._is_short_link("https://vt.tiktok.com/ZSabc/")
    and appmod._is_short_link("https://www.tiktok.com/t/ZTabc/")
    and not appmod._is_short_link("https://www.tiktok.com/@user/video/123"),
)
check("ANSI codes are removed from errors", appmod.format_error(Exception("\x1b[31mboom\x1b[0m")) == "boom")
check("version is exposed", appmod.APP_VERSION == "1.1.0", appmod.APP_VERSION)
check(
    "transient failures are retried, permanent ones are not",
    appmod.is_retryable_error(Exception("ERROR: Unable to download webpage: HTTP Error 429: Too Many Requests"))
    and not appmod.is_retryable_error(Exception("ERROR: [TikTok] 1: Video unavailable"))
    and not appmod.is_retryable_error(Exception("ERROR: [TikTok] 1: This video is private"))
    and not appmod.is_retryable_error(Exception("ERROR: Unsupported URL: https://example.com")),
)
check(
    "error hints suggest cookies or an update where useful",
    "signed-in" in appmod.error_hint("ERROR: TikTok is requiring login for access to this content")
    and "installer" in appmod.error_hint("ERROR: Unsupported URL: https://www.tiktok.com/embed/v2/1")
    and "Firefox" in appmod.error_hint("ERROR: failed to load cookies", "Firefox"),
)
cookie_options = appmod._download_options(1, TMP, lambda *_: None, lambda *_: None, "Firefox")
plain_options = appmod._download_options(1, TMP, lambda *_: None, lambda *_: None, "Off")
check(
    "cookie option is opt-in and maps to yt-dlp's browser id",
    cookie_options.get("cookiesfrombrowser") == ("firefox",)
    and "cookiesfrombrowser" not in plain_options,
)

class _FakeYDL:
    calls: list[tuple[str, dict]] = []
    fail_times = 0
    fail_message = "ERROR: Unable to download webpage: HTTP Error 429: Too Many Requests"

    def __init__(self, options):
        self.options = options

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def extract_info(self, url, download=True):
        self.calls.append((url, self.options))
        if len(self.calls) <= self.fail_times:
            raise Exception(self.fail_message)
        return {}

class _FakeCancel:
    def is_set(self):
        return False

    def wait(self, _timeout):
        return False

original_ydl = appmod.yt_dlp.YoutubeDL
try:
    appmod.yt_dlp.YoutubeDL = _FakeYDL
    _FakeYDL.calls = []
    _FakeYDL.fail_times = 2
    appmod.download_mp3(
        "https://www.tiktok.com/@photo_user/photo/7300000000000000003", 1, TMP,
        _FakeCancel(), lambda *_: None, lambda *_: None, cookies_browser="Firefox",
    )
    check(
        "download retries transient errors and uses the canonical link",
        len(_FakeYDL.calls) == 3
        and _FakeYDL.calls[0][0] == "https://www.tiktok.com/@photo_user/video/7300000000000000003"
        and _FakeYDL.calls[-1][1].get("cookiesfrombrowser") == ("firefox",)
        and any(p.get("preferredquality") == "192" for p in _FakeYDL.calls[-1][1]["postprocessors"]),
    )
    _FakeYDL.calls = []
    _FakeYDL.fail_times = 99
    _FakeYDL.fail_message = "ERROR: [TikTok] 1: Video unavailable"
    try:
        appmod.download_mp3("https://www.tiktok.com/@gone/video/1", 1, TMP,
                            _FakeCancel(), lambda *_: None, lambda *_: None)
        permanent_raised = False
    except Exception:
        permanent_raised = True
    check("permanent errors are not retried", permanent_raised and len(_FakeYDL.calls) == 1,
          str(_FakeYDL.calls))
finally:
    appmod.yt_dlp.YoutubeDL = original_ydl
try:
    import tomllib
except ImportError:  # Python 3.10 (tests run on 3.11+ in CI)
    tomllib = None
if tomllib is not None:
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    check("pyproject version matches the app version",
          project["project"]["version"] == appmod.APP_VERSION, project["project"]["version"])
check("music folder helper returns a path", isinstance(appmod._music_dir(), Path))

# ---- UI state ----------------------------------------------------------------
messages: list[tuple[str, tuple]] = []
appmod.messagebox.showinfo = lambda *a, **k: messages.append(("info", a))
appmod.messagebox.showerror = lambda *a, **k: messages.append(("error", a))

root = tk.Tk()
app = appmod.TikTokMP3App(root)
root.update()


def pump(ms: int = 50) -> None:
    end = time.time() + ms / 1000.0
    while time.time() < end:
        root.update()
        time.sleep(0.01)


check("placeholder shown", app._placeholder_on and app.text.get("1.0", "end-1c") == appmod.PLACEHOLDER_TEXT)
check("no links initially", app.urls == [] and app.count_label.cget("text") == "No links yet")
check("download disabled initially", str(app.btn_download["state"]) == "disabled")
check("stop disabled initially", str(app.btn_stop["state"]) == "disabled")
check("empty label visible", app.empty_label.winfo_ismapped() == 1)
check("cookies default to off", app.cookie_browser.get() == "Off" and app.btn_cookies.cget("text") == "Off")
app.cookie_browser.set("Firefox")
app._on_cookie_browser_changed()
check("cookie choice is shown and saved",
      app.btn_cookies.cget("text") == "Firefox"
      and json.loads(TESTSETTINGS.read_text(encoding="utf-8")).get("cookies_browser") == "Firefox")
app._set_running(True)
check("cookie button disabled while running", str(app.btn_cookies["state"]) == "disabled")
app._set_running(False)
check("cookie button re-enabled after run", str(app.btn_cookies["state"]) == "normal")

# focus in/out with the placeholder
app._on_text_focus_in(None)
check("placeholder removed on focus", not app._placeholder_on and app.text.get("1.0", "end-1c") == "")
app._on_text_focus_out(None)
check("placeholder restored on blur when empty", app._placeholder_on and app.text.get("1.0", "end-1c") == appmod.PLACEHOLDER_TEXT)

# paste from clipboard
root.clipboard_clear()
root.clipboard_append("Hello https://vt.tiktok.com/ZSbrTyaUQ/ world https://www.tiktok.com/@x/video/123")
root.update()
app._paste_clipboard()
pump(450)
check("placeholder gone after paste", not app._placeholder_on)
check("2 urls after paste", len(app.urls) == 2, str(app.urls))
check("count label updated", app.count_label.cget("text") == "2 links found", app.count_label.cget("text"))
check("tree has 2 rows", len(app.tree.get_children()) == 2)
check("download enabled with links", str(app.btn_download["state"]) == "normal")
check("empty label hidden", app.empty_label.winfo_ismapped() == 0)
check("status mentions ready", "Press" in app.status_label.cget("text"))
check("rows waiting", app.tree.item("1", "values")[1] == "○ Waiting")

# editing text with no new links keeps results
app.text.insert("end", " https://youtube.com/watch?v=abc")
app._on_text_key_release(None)
pump(400)
check("irrelevant edit keeps 2 urls", len(app.urls) == 2)

# paste appends more links and deduplicates
root.clipboard_clear()
root.clipboard_append("more: https://vm.tiktok.com/ZM8abcDEF/")
root.update()
app._paste_clipboard()
pump(450)
check("3 urls after second paste", len(app.urls) == 3, str(app.urls))
check("tree has 3 rows", len(app.tree.get_children()) == 3)
check("duplicate not added twice", app.urls.count("https://vt.tiktok.com/ZSbrTyaUQ/") == 1)

# empty clipboard -> warning status, no crash
root.clipboard_clear()
root.update()
app._paste_clipboard()
check("empty clipboard handled", "Clipboard is empty" in app.status_label.cget("text"))

# loading from a file helper decodes UTF-8 and UTF-16 text files
utf8_file = TMP / "links.txt"
utf8_file.write_text("from file https://vt.tiktok.com/ZSfromFile/", encoding="utf-8")
utf16_file = TMP / "links16.txt"
utf16_file.write_text("wide https://vm.tiktok.com/ZMwideFile/", encoding="utf-16")
original_askopenfilename = appmod.filedialog.askopenfilename
try:
    for path, expected_url in ((utf8_file, "https://vt.tiktok.com/ZSfromFile/"),
                               (utf16_file, "https://vm.tiktok.com/ZMwideFile/")):
        app._clear_text()
        pump(400)
        appmod.filedialog.askopenfilename = lambda **_k: str(path)
        app._load_text_file()
        pump(450)
        check(f"{path.name} loaded", expected_url in app.urls, str(app.urls))
finally:
    appmod.filedialog.askopenfilename = original_askopenfilename

# selecting / copying links from the list
app.tree.selection_set("1")
selected_url = app._selected_url()
app._copy_selected_link()
root.update()
check("selected link copied to clipboard", root.clipboard_get() == selected_url == app.urls[0])
app._copy_all_links()
root.update()
check("copy all links copies every link", root.clipboard_get().splitlines() == app.urls)

# clear
app._clear_text()
pump(450)
check("placeholder back after clear", app._placeholder_on and app.text.get("1.0", "end-1c") == appmod.PLACEHOLDER_TEXT)
check("urls emptied after clear", app.urls == [])
check("tree emptied", len(app.tree.get_children()) == 0)
check("count label reset", app.count_label.cget("text") == "No links yet")
check("download disabled again", str(app.btn_download["state"]) == "disabled")
check("empty label visible again", app.empty_label.winfo_ismapped() == 1)

# download with nothing pasted -> info message, still not running
app._start_download()
check("no-link download shows info",
      bool(messages) and messages[-1][0] == "info" and messages[-1][1][0] == "No TikTok links",
      str(messages))
check("not running after empty start", app.running is False)

# select-all ignores the placeholder and works on real content
app._remove_placeholder()
app.text.insert("1.0", "abc https://vt.tiktok.com/ZSbrTyaUQ/")
app._select_all_text()
check("select all selects content", app.text.tag_ranges("sel") != ())
app._clear_text()

# settings persistence
check("default output dir is app/TikTok_MP3",
      app.output_dir.get() == str(appmod.DEFAULT_OUTPUT_DIR), app.output_dir.get())
app.output_dir.set(str(TMP / "some_out"))
app.open_when_done.set(True)
app._save_settings()
saved = json.loads(TESTSETTINGS.read_text(encoding="utf-8"))
check("settings json written",
      saved.get("output_dir") == str(TMP / "some_out") and saved.get("open_when_done") is True
      and saved.get("cookies_browser") == "Firefox",
      str(saved))

root.destroy()
pump(80)

root2 = tk.Tk()
app2 = appmod.TikTokMP3App(root2)
root2.update()
check("saved output dir restored", app2.output_dir.get() == str(TMP / "some_out"), app2.output_dir.get())
check("saved checkbox restored", app2.open_when_done.get() is True)
check("saved cookie browser restored",
      app2.cookie_browser.get() == "Firefox" and app2.btn_cookies.cget("text") == "Firefox",
      app2.cookie_browser.get())
check("helper functions present",
      callable(appmod.open_path) and callable(appmod._ffmpeg_available)
      and callable(appmod._bundled_ffmpeg_dir) and callable(appmod._resolve_short_link))
root2.destroy()

TEMP.cleanup()
print("FAILURES:", failures)
sys.exit(1 if failures else 0)
