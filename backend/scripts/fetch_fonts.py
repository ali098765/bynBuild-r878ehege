#!/usr/bin/env python3
"""Download an Arabic display font into this skill's assets/fonts/ folder.

Why this exists: an Arabic reel needs an Arabic font, and Arabic fonts are large
and licence-bound, so this skill does not ship one. This grabs a good open one
(SIL OFL, free for commercial use) straight from the Google Fonts repository.

    python3 scripts/fetch_fonts.py            # Cairo Black - the default
    python3 scripts/fetch_fonts.py tajawal    # heavier, more geometric
    python3 scripts/fetch_fonts.py almarai    # cleaner, more neutral
    python3 scripts/fetch_fonts.py --all

If you are offline or the download is blocked, you do not need this at all:
every Mac already ships Arabic faces (Geeza Pro, Baghdad, Damascus, Al Nile) and
captions.py finds them automatically. This just gets you a better-looking one.
"""
import os
import sys
import urllib.request

BASE = "https://raw.githubusercontent.com/google/fonts/main/ofl"

FONTS = {
    "cairo":   (f"{BASE}/cairo/Cairo%5Bslnt%2Cwght%5D.ttf",        "Cairo-Black.ttf"),
    "tajawal": (f"{BASE}/tajawal/Tajawal-Black.ttf",               "Tajawal-Black.ttf"),
    "almarai": (f"{BASE}/almarai/Almarai-ExtraBold.ttf",           "Almarai-ExtraBold.ttf"),
    "kufi":    (f"{BASE}/notokufiarabic/NotoKufiArabic%5Bwght%5D.ttf", "NotoKufiArabic.ttf"),
}

HERE = os.path.dirname(os.path.abspath(__file__))
DEST = os.path.join(HERE, "..", "assets", "fonts")


def fetch(key):
    url, name = FONTS[key]
    out = os.path.join(DEST, name)
    os.makedirs(DEST, exist_ok=True)
    print(f"  {key:8s} -> {name} ... ", end="", flush=True)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "arabic-reel-editor"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
    except Exception as e:
        print(f"FAILED ({e})")
        return False
    # a GitHub error page is a few hundred bytes; a real font is hundreds of KB
    if len(data) < 50_000 or data[:4] not in (b"\x00\x01\x00\x00", b"true", b"OTTO", b"ttcf"):
        print(f"FAILED (got {len(data)} bytes, not a font)")
        return False
    with open(out, "wb") as f:
        f.write(data)
    print(f"ok ({len(data)//1024} KB)")
    return True


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("-")]
    keys = list(FONTS) if "--all" in sys.argv else (args or ["cairo"])
    bad = [k for k in keys if k not in FONTS]
    if bad:
        sys.exit(f"unknown font(s): {', '.join(bad)}\navailable: {', '.join(FONTS)}")

    print(f"downloading into {os.path.normpath(DEST)}")
    results = [fetch(k) for k in keys]

    if any(results):
        print("\nDone. captions.py will pick this up automatically.")
    else:
        print(
            "\nNothing downloaded. That is not fatal:\n"
            "  - On macOS, captions.py falls back to the system Arabic fonts\n"
            "    (Geeza Pro, Baghdad, Damascus, Al Nile) with no setup at all.\n"
            "  - Or download any Arabic .ttf yourself and point at it:\n"
            "      CAPTION_FONT=/path/to/font.ttf"
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
