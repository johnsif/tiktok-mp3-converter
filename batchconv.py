import re
import sys
from pathlib import Path
import truststore
truststore.inject_into_ssl()

# TikTok -> MP3 batch downloader
# Paste any text containing TikTok links. The script extracts the links,
# downloads the audio, and saves MP3 files in a folder next to this script.

OUTPUT_DIR = Path(__file__).resolve().parent / "TikTok_MP3"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

try:
    import yt_dlp
except ImportError:
    print("yt-dlp is not installed.")
    print("Install it with: python -m pip install -U yt-dlp")
    sys.exit(1)


def extract_tiktok_urls(text):
    """Extract TikTok URLs from arbitrary pasted text."""
    candidates = re.findall(r'https?://[^\s<>"\']+', text)
    urls = []

    for url in candidates:
        url = url.rstrip('.,!?;:)]}\'"')
        host = re.sub(r'^https?://', '', url, flags=re.IGNORECASE).split('/')[0].lower()

        if host in {
            "tiktok.com",
            "www.tiktok.com",
            "m.tiktok.com",
            "vm.tiktok.com",
            "vt.tiktok.com",
        }:
            if url not in urls:
                urls.append(url)

    return urls


def download_mp3(url, number):
    """Download one TikTok and extract its audio as MP3."""
    print(f"\n[{number}] {url}")

    options = {
        "format": "bestaudio/best",
        "outtmpl": str(OUTPUT_DIR / f"{number:02d} - %(title)s.%(ext)s"),
        "noplaylist": True,
        "quiet": False,
        "no_warnings": False,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }
        ],
    }

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            ydl.download([url])

        print("  ✓ Downloaded")
        return True

    except Exception as error:
        print(f"  ✗ Failed: {error}")
        return False


def main():
    print("=" * 70)
    print("TikTok -> MP3")
    print("=" * 70)
    print()
    print("Paste any text containing TikTok links.")
    print("Normal text will be ignored.")
    print()
    print("When you are finished, press ENTER on an empty line.")
    print()

    lines = []

    while True:
        try:
            line = input()
        except EOFError:
            break

        if not line:
            break

        lines.append(line)

    text = "\n".join(lines)
    urls = extract_tiktok_urls(text)

    print()
    print("=" * 70)

    if not urls:
        print("No TikTok links were found.")
        print("=" * 70)
        input("\nPress Enter to exit...")
        return

    print(f"Found {len(urls)} TikTok link(s):")
    for index, url in enumerate(urls, 1):
        print(f"  {index}. {url}")

    print()
    print(f"Output folder: {OUTPUT_DIR}")
    print("=" * 70)

    successful = 0
    failed_urls = []

    for number, url in enumerate(urls, 1):
        if download_mp3(url, number):
            successful += 1
        else:
            failed_urls.append(url)

    if failed_urls:
        failed_file = OUTPUT_DIR / "failed_links.txt"
        failed_file.write_text(
            "\n".join(failed_urls),
            encoding="utf-8",
        )

    print()
    print("=" * 70)
    print("FINISHED")
    print("=" * 70)
    print(f"Total links : {len(urls)}")
    print(f"Successful  : {successful}")
    print(f"Failed      : {len(failed_urls)}")
    print()
    print(f"MP3 folder  : {OUTPUT_DIR}")

    if failed_urls:
        print(f"Failed links: {OUTPUT_DIR / 'failed_links.txt'}")

    print("=" * 70)
    input("\nPress Enter to exit...")


if __name__ == "__main__":
    main()

