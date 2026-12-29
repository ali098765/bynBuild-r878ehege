#!/usr/bin/env python3
"""Burned captions for a reel respin: 2-4 word chunks, ONE randomized style per variant.

This is deliberately different from a karaoke one-word renderer. In a respin the
captions do two jobs at once:

  1. they are one of the stacked structural changes - burned text alters every
     frame, which is far more different than a colour nudge;
  2. a different font, accent colour and vertical position per variant makes the
     repost read as a new edit to a human, not just to a fingerprint.

So the style is randomized per variant, exactly as the original skill specified.
The original did this with an ASS subtitle file burned via libass. That does not
work for Arabic: the fonts it names (Arial Black, Helvetica Neue Bold, Futura
Bold, Avenir Next Heavy) have no Arabic glyphs, and many ffmpeg builds ship
without libass at all. So the same design is rendered here with PIL - correct
letter joining, right-to-left, and a hard outline like the original style.

    python3 captions_respin.py <transcript.json> <out_dir> --variant 1
                               [--fps 12] [--seed N] [--print-style]

Prints the drawn style so it can go in the run report.
"""
import argparse
import json
import os
import random
import re
import sys
import unicodedata
import zlib

from PIL import Image, ImageDraw, ImageFont

try:
    import arabic_reshaper
    from bidi.algorithm import get_display
    HAVE_RESHAPER = True
except ImportError:
    HAVE_RESHAPER = False

try:
    RAQM = ImageFont.Layout.RAQM
    BASIC = ImageFont.Layout.BASIC
except AttributeError:
    RAQM = getattr(ImageFont, "LAYOUT_RAQM", 1)
    BASIC = getattr(ImageFont, "LAYOUT_BASIC", 0)

try:
    from PIL import features
    HAVE_RAQM = bool(features.check("raqm"))
except Exception:
    HAVE_RAQM = False

W, H = 1080, 1920
MARGIN = 70
MIN_SIZE = 40

ARABIC = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")
TASHKEEL = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")
PUNCT = ",.;:،؛۔…«»\"'"      # keep ? ! - they carry tone

# --- the randomized style pools -------------------------------------------------
# Arabic display faces, all SIL OFL and bundled in assets/fonts/.
FONTS = [
    "Cairo-Black.ttf",           # geometric, heavy, modern
    "Tajawal-Black.ttf",         # tighter, more compact
    "Almarai-ExtraBold.ttf",     # cleaner, more neutral
    "NotoKufiArabic.ttf",        # kufi, squarer
]
ACCENTS = [
    ("yellow", (255, 214, 0)),
    ("green",  (46, 224, 129)),
    ("cyan",   (0, 224, 255)),
    ("orange", (255, 138, 46)),
]
SIZE_RANGE = (84, 104)
POS_RANGE = (0.72, 0.80)        # vertical position as a fraction of frame height
OUTLINE_RANGE = (5, 7)
CHUNK_CHOICES = (2, 3, 4)


def is_ar(s):
    return bool(ARABIC.search(s))


def shape(t):
    if not is_ar(t):
        return t
    if HAVE_RAQM:
        return t
    if HAVE_RESHAPER:
        return get_display(arabic_reshaper.reshape(t))
    sys.exit("No Arabic shaping available. pip install arabic-reshaper python-bidi")


def clean(w):
    w = w.strip().strip(PUNCT)
    if is_ar(w):
        return unicodedata.normalize("NFC", TASHKEEL.sub("", w))
    return w.upper()


def find_font(name):
    here = os.path.dirname(os.path.abspath(__file__))
    p = os.path.join(here, "..", "assets", "fonts", name)
    return p if os.path.exists(p) else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("transcript")
    ap.add_argument("out_dir")
    ap.add_argument("--media", help="the video/audio the transcript came from, for verification")
    ap.add_argument("--variant", type=int, default=1)
    ap.add_argument("--fps", type=int, default=12)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--print-style", action="store_true")
    args = ap.parse_args()

    seed = args.seed if args.seed is not None else (
        zlib.crc32(os.path.basename(args.transcript).encode()) & 0xffff
    ) + args.variant * 6271
    rnd = random.Random(seed)

    # --- draw the style for THIS variant ----------------------------------------
    available = [f for f in FONTS if find_font(f)]
    if not available:
        sys.exit("No bundled Arabic fonts found. Run: python3 scripts/fetch_fonts.py --all")
    font_name = rnd.choice(available)
    accent_name, accent_rgb = rnd.choice(ACCENTS)
    size = rnd.randint(*SIZE_RANGE)
    pos = rnd.uniform(*POS_RANGE)
    outline = rnd.randint(*OUTLINE_RANGE)
    chunk_n = rnd.choice(CHUNK_CHOICES)
    cy = int(H * pos)

    style = {
        "variant": args.variant, "font": font_name, "accent": accent_name,
        "size": size, "position": round(pos, 3), "outline": outline,
        "words_per_chunk": chunk_n,
    }
    if args.print_style:
        print(json.dumps(style, ensure_ascii=False))

    font_path = find_font(font_name)
    layout = RAQM if HAVE_RAQM else BASIC

    def load(px):
        try:
            f = ImageFont.truetype(font_path, px, layout_engine=layout)
        except Exception:
            f = ImageFont.truetype(font_path, px)
        try:
            f.set_variation_by_axes([900])
        except Exception:
            pass
        return f

    cache = {}

    # --- group words into chunks -------------------------------------------------
    data = json.load(open(args.transcript, encoding="utf-8"))

    # Is this actually a transcription of the audio? See transcript_check.py.
    try:
        import sys as _sys, os as _os
        _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
        import transcript_check
        transcript_check.assert_real(data, getattr(args, "media", None), label="caption transcript")
    except ImportError:
        print("  note: transcript_check.py not found - transcript not verified")
    words = [w for w in data["words"]
             if w.get("type") != "spacing" and w.get("start") is not None]
    if not words:
        sys.exit("transcript has no timed words")

    chunks = []
    for i in range(0, len(words), chunk_n):
        grp = words[i:i + chunk_n]
        txt = [clean(w["text"]) for w in grp]
        txt = [t for t in txt if t]
        if not txt:
            continue
        # one emphasis word per chunk, in the accent colour
        emph = rnd.randrange(len(txt)) if len(txt) > 1 else 0
        chunks.append({
            "start": grp[0]["start"],
            "end": grp[-1]["end"],
            "parts": txt,
            "emph": emph,
        })

    os.makedirs(args.out_dir, exist_ok=True)
    total = words[-1]["end"] + 0.3
    n = int(total * args.fps)

    def measure(parts, f, d):
        # RTL: the visual order of the parts is reversed for Arabic
        seq = parts[::-1] if is_ar(" ".join(parts)) else parts
        widths = [d.textlength(shape(p), font=f) for p in seq]
        space = d.textlength(" ", font=f)
        return seq, widths, sum(widths) + space * (len(seq) - 1)

    probe = ImageDraw.Draw(Image.new("L", (1, 1)))

    for i in range(n):
        t = i / args.fps
        ch = next((c for c in chunks if c["start"] <= t < c["end"]), None)
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        if ch:
            px = size
            while px > MIN_SIZE:
                f = cache.setdefault(px, load(px))
                seq, widths, tw = measure(ch["parts"], f, probe)
                if tw <= W - 2 * MARGIN:
                    break
                px -= 4
            f = cache.setdefault(px, load(px))
            seq, widths, tw = measure(ch["parts"], f, probe)
            space = probe.textlength(" ", font=f)
            # emphasis index flips too when the visual order reverses
            emph_vis = (len(seq) - 1 - ch["emph"]) if seq != ch["parts"] else ch["emph"]

            d = ImageDraw.Draw(img)
            x = (W - tw) / 2
            for j, part in enumerate(seq):
                fill = accent_rgb if j == emph_vis else (255, 255, 255)
                d.text((x, cy), shape(part), font=f, fill=fill + (255,),
                       stroke_width=outline, stroke_fill=(0, 0, 0, 255))
                x += widths[j] + space
        img.save(f"{args.out_dir}/{i:05d}.png")

    print(f"caption frames: {n} ({len(chunks)} chunks of {chunk_n}) -> {args.out_dir}")
    print(f"style: {font_name.replace('.ttf','')} / {accent_name} / {size}px / "
          f"pos {pos:.2f} / outline {outline}")
    print(f"arabic shaping: {'raqm' if HAVE_RAQM else ('reshaper+bidi' if HAVE_RESHAPER else 'NONE')}")


if __name__ == "__main__":
    main()
