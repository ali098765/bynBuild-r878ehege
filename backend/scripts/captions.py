#!/usr/bin/env python3
"""Generate karaoke subtitles (one word at a time) as a transparent PNG sequence.

ARABIC EDITION. The original renderer drew text with PIL and a Latin font, which
gives Arabic one of three broken results: empty boxes (the font has no Arabic
glyphs), disconnected letters (no shaping), or reversed word order (no bidi).
This version fixes all three, and still renders Latin exactly as before, so a
reel that mixes Arabic speech with English tool names comes out correct.

Style: white, one word at a time, soft blurred shadow (no hard stroke) so the
word stays readable over bright B-roll.

Usage:
    python captions.py <cut_transcript.json> <out_dir> [fps=12] [size=100]

Options (env):
    CAPTION_FONT=/path/to/font.ttf   force a specific font
    KEEP_TASHKEEL=1                  keep Arabic diacritics (default: strip)
    UPPERCASE_LATIN=0                stop upper-casing latin words (default: on)

Times are ALREADY in the output timeline - always transcribe the ALREADY-CUT video.

NB: transcribers mangle proper nouns and tech terms. Patch those in the caption
    JSON ("text" field only, times unchanged) BEFORE running this.
"""
import json
import os
import re
import sys
import unicodedata

from PIL import Image, ImageDraw, ImageFont, ImageFilter

# ---------------------------------------------------------------- optional deps
try:                                    # correct joining without libraqm
    import arabic_reshaper
    from bidi.algorithm import get_display
    HAVE_RESHAPER = True
except ImportError:
    HAVE_RESHAPER = False

try:
    RAQM = ImageFont.Layout.RAQM        # Pillow >= 10
    BASIC = ImageFont.Layout.BASIC
except AttributeError:                  # older Pillow
    RAQM = getattr(ImageFont, "LAYOUT_RAQM", 1)
    BASIC = getattr(ImageFont, "LAYOUT_BASIC", 0)

try:
    from PIL import features
    HAVE_RAQM = bool(features.check("raqm"))
except Exception:
    HAVE_RAQM = False

# ---------------------------------------------------------------- args / layout
TRANSCRIPT = sys.argv[1]
OUT = sys.argv[2]
FPS = int(sys.argv[3]) if len(sys.argv) > 3 else 12
SIZE = int(sys.argv[4]) if len(sys.argv) > 4 else 100

W, H, CY = 1080, 1920, 700     # CY + overlay y=78 in compose => word sits at the video edge
MARGIN = 60                    # min side padding; long Arabic words shrink to fit
MIN_SIZE = 46

KEEP_TASHKEEL = os.environ.get("KEEP_TASHKEEL") == "1"
UPPER_LATIN = os.environ.get("UPPERCASE_LATIN", "1") != "0"

ARABIC_RANGE = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")
TASHKEEL = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")   # incl. tatweel
# strip trailing punctuation, Latin AND Arabic
PUNCT = ",.;:!?،؛؟۔…«»\"'"


def is_arabic(s):
    return bool(ARABIC_RANGE.search(s))


# ---------------------------------------------------------------- font discovery
FONT_CANDIDATES = [
    # bundled with this skill, if the user dropped one in
    "assets/fonts/Cairo-Black.ttf",
    "assets/fonts/Cairo.ttf",
    "assets/fonts/Tajawal-Black.ttf",
    "assets/fonts/Almarai-ExtraBold.ttf",
    "assets/fonts/NotoKufiArabic.ttf",
    # user-installed (macOS)
    "~/Library/Fonts/Cairo-Black.ttf",
    "~/Library/Fonts/Cairo.ttf",
    "~/Library/Fonts/Tajawal-Black.ttf",
    "~/Library/Fonts/Almarai-ExtraBold.ttf",
    "~/Library/Fonts/IBMPlexSansArabic-Bold.ttf",
    "/Library/Fonts/Cairo-Black.ttf",
    "/Library/Fonts/Tajawal-Black.ttf",
    # macOS system Arabic faces - present on every Mac, so this always resolves
    "/System/Library/Fonts/Supplemental/Baghdad.ttc",
    "/System/Library/Fonts/Supplemental/Damascus.ttc",
    "/System/Library/Fonts/Supplemental/Al Nile.ttc",
    "/System/Library/Fonts/Supplemental/GeezaPro.ttc",
    "/System/Library/Fonts/GeezaPro.ttc",
    # linux
    "~/.fonts/Cairo-Black.ttf",
    # Windows - these system faces all carry Arabic glyphs (Segoe UI and Tahoma are the
    # cleanest; Arial is everywhere). Bundled Cairo above is still preferred.
    "C:/Windows/Fonts/segoeuib.ttf",
    "C:/Windows/Fonts/tahomabd.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/tahoma.ttf",
    "C:/Windows/Fonts/arial.ttf",
    # Linux
    "/usr/share/fonts/truetype/cairo/Cairo-Black.ttf",
    "/usr/share/fonts/truetype/tajawal/Tajawal-Black.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",   # last resort: has Arabic
]


def _has_arabic_glyphs(path):
    """True if the font actually draws Arabic.

    A font without Arabic renders .notdef (tofu) for every Arabic letter, and
    .notdef is identical for any unmapped codepoint. So: render an Arabic letter
    and an unassigned private-use codepoint, and compare. Same bitmap => no Arabic.
    Dependency-free and reliable.
    """
    try:
        f = ImageFont.truetype(path, 40)

        def render(ch):
            im = Image.new("L", (90, 90), 0)
            ImageDraw.Draw(im).text((10, 10), ch, font=f, fill=255)
            return im.tobytes()

        alef = render("ا")                # ARABIC LETTER ALEF
        tofu = render("")                # private use, never assigned
        return alef != tofu and any(alef)
    except Exception:
        return False


def find_font():
    env = os.environ.get("CAPTION_FONT")
    here = os.path.dirname(os.path.abspath(__file__))
    cands = ([env] if env else []) + [
        c if os.path.isabs(c) or c.startswith("~")
        else os.path.join(here, "..", c)
        for c in FONT_CANDIDATES
    ]
    checked = []
    for c in cands:
        p = os.path.expanduser(c)
        if os.path.exists(p):
            checked.append(p)
            if _has_arabic_glyphs(p):
                return p
    msg = ["No Arabic-capable font found."]
    if checked:
        msg.append("These exist but have no Arabic glyphs: " + ", ".join(checked))
    msg += [
        "",
        "Fix it with either:",
        "  python3 scripts/fetch_fonts.py          # downloads Cairo into this skill",
        "  CAPTION_FONT=/path/to/ArabicFont.ttf python3 scripts/captions.py ...",
    ]
    raise SystemExit("\n".join(msg))


FONT = find_font()


# ---------------------------------------------------------------- text shaping
def shape(word):
    """Return the string ready to hand to PIL.

    With libraqm, PIL shapes and reorders itself - pass the text through.
    Without it, pre-shape with arabic_reshaper and reorder with python-bidi.
    Latin is unaffected either way.
    """
    if not is_arabic(word):
        return word
    if HAVE_RAQM:
        return word
    if HAVE_RESHAPER:
        return get_display(arabic_reshaper.reshape(word))
    raise SystemExit(
        "This Pillow has no raqm support and arabic-reshaper is not installed, so\n"
        "Arabic letters would render disconnected. Install the fallback:\n"
        "    python3 -m pip install arabic-reshaper python-bidi"
    )


def clean(word):
    w = word.strip().strip(PUNCT)
    if is_arabic(w):
        if not KEEP_TASHKEEL:
            w = TASHKEEL.sub("", w)
        w = unicodedata.normalize("NFC", w)
    elif UPPER_LATIN:
        w = w.upper()          # keeps the original look for latin tool names
    return w


def load_font(px):
    layout = RAQM if HAVE_RAQM else BASIC
    try:
        f = ImageFont.truetype(FONT, px, layout_engine=layout)
    except Exception:
        f = ImageFont.truetype(FONT, px)
    try:
        f.set_variation_by_axes([900])      # Black, if the face is variable
    except Exception:
        pass
    return f


_font_cache = {}


def fit(text):
    """Largest size <= SIZE whose rendered width fits the frame.

    Arabic words are often longer than their English equivalents, and a word that
    overflows the frame is worse than one rendered slightly smaller.
    """
    px = SIZE
    probe = Image.new("L", (1, 1))
    d = ImageDraw.Draw(probe)
    while px > MIN_SIZE:
        f = _font_cache.setdefault(px, load_font(px))
        bb = d.textbbox((0, 0), text, font=f)
        if bb[2] - bb[0] <= W - 2 * MARGIN:
            return f, bb
        px -= 4
    f = _font_cache.setdefault(px, load_font(px))
    return f, d.textbbox((0, 0), text, font=f)


# ---------------------------------------------------------------- build entries
os.makedirs(OUT, exist_ok=True)
data = json.load(open(TRANSCRIPT, encoding="utf-8"))
# Is this actually a transcription of the audio? See transcript_check.py.
try:
    import sys as _sys, os as _os
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
    import transcript_check
    _media = None
    if "--media" in _sys.argv:
        _i = _sys.argv.index("--media")
        if _i+1 < len(_sys.argv): _media = _sys.argv[_i+1]
    transcript_check.assert_real(data, _media, label="caption transcript")
except ImportError:
    print("  note: transcript_check.py not found - transcript not verified")

words = [w for w in data["words"]
         if w.get("type") != "spacing" and w.get("start") is not None]

ents = []
for i, w in enumerate(words):
    a = w["start"]
    nxt = words[i + 1]["start"] if i + 1 < len(words) else a + 0.4
    b = min(nxt, a + 1.0)
    b = b if b > a else a + 0.12
    txt = clean(w["text"])
    if txt:
        ents.append((a, b, shape(txt)))

if not ents:
    raise SystemExit("no renderable words in the transcript")

total = words[-1]["end"] + 0.3
n = int(total * FPS)

for i in range(n):
    t = i / FPS
    word = next((txt for a, b, txt in ents if a <= t < b), None)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if word:
        f, bb = fit(word)
        x = (W - (bb[2] - bb[0])) // 2 - bb[0]
        # soft blurred shadow: invisible on black, readable over bright B-roll
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ds = ImageDraw.Draw(sh)
        ds.text((x, CY + 4), word, font=f, fill=(0, 0, 0, 180))
        ds.text((x, CY), word, font=f, fill=(0, 0, 0, 180))
        img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(9)))
        ImageDraw.Draw(img).text((x, CY), word, font=f, fill=(255, 255, 255, 255))
    img.save(f"{OUT}/{i:05d}.png")

shaping = "raqm" if HAVE_RAQM else ("reshaper+bidi" if HAVE_RESHAPER else "NONE")
print(f"caption frames: {n} ({len(ents)} words) -> {OUT}")
print(f"font: {FONT}")
print(f"arabic shaping: {shaping}")
