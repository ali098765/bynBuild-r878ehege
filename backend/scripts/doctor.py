#!/usr/bin/env python3
"""فحص وتركيب متطلبات السكيل / Check and install what this skill needs.

    python3 scripts/doctor.py            فحص + عرض تركيب اللي ناقص
    python3 scripts/doctor.py --check    فحص بس، بدون ما يركّب إشي
    python3 scripts/doctor.py --yes      يركّب بدون ما يسأل

Nothing is installed without asking, unless --yes is passed. Anything it cannot
install itself, it prints the exact command for.

--check exits non-zero when something REQUIRED is missing, so a skill can gate
on it and fail in two seconds with a clear message instead of nine minutes into
a render.
"""
import argparse
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)


def _detect_skill():
    """Identify the skill by its FILES, not its folder name.

    macOS renames folders on repeated unzips ("arabic-reel-editor 3"), and a
    name-keyed lookup then silently falls back to a minimal profile - the doctor
    reports "everything ready" while skipping the ffmpeg/Node/transcriber checks.
    Marker scripts cannot be renamed by the OS.
    """
    def has(name):
        return os.path.exists(os.path.join(HERE, name))
    if has("compose.py") or has("render_cards.py") or has("gen.py"):
        return "arabic-reel-editor"
    if has("respin.py"):
        return "arabic-repurpose-ig"
    if has("normalize.py"):
        return "arabic-ig-carousel"
    if has("check_thumbnail.py"):
        return "arabic-thumbnail"
    return os.path.basename(SKILL_DIR)


SKILL = _detect_skill()

MAC = sys.platform == "darwin"
WIN = sys.platform.startswith("win")
LINUX = sys.platform.startswith("linux")

# System packages are named by a neutral key; each platform's package manager gets its own
# spelling. The first version of this file only knew `brew`, which on Windows meant the
# skill told the user to run a command that does not exist there.
SYS_PKG = {
    #            brew        winget                     apt
    "ffmpeg": ("ffmpeg",   "Gyan.FFmpeg",             "ffmpeg"),
    "node":   ("node",     "OpenJS.NodeJS.LTS",       "nodejs npm"),
    "yt-dlp": ("yt-dlp",   "yt-dlp.yt-dlp",           "yt-dlp"),
}
def sys_manager():
    if MAC:   return "brew",   ["brew", "install"]
    if WIN:   return "winget", ["winget", "install", "-e", "--accept-package-agreements",
                                "--accept-source-agreements", "--id"]
    if have_cmd("apt-get"): return "apt", ["sudo", "apt-get", "install", "-y"]
    if have_cmd("dnf"):     return "dnf", ["sudo", "dnf", "install", "-y"]
    return None, []
def sys_pkg_name(key):
    b, w, a = SYS_PKG[key]
    mgr, _ = sys_manager()
    return {"brew": b, "winget": w, "apt": a, "dnf": a}.get(mgr, b)

# --------------------------------------------------------------------- profiles
# (key, required?) per skill. Keys map to CHECKS below.
PROFILES = {
    "arabic-reel-editor": [
        ("python", True), ("pillow", True), ("shaping", True),
        ("ffmpeg", True), ("node", True), ("fonts", True),
        ("transcriber", True), ("requests", True), ("yt-dlp", False),
    ],
    "arabic-repurpose-ig": [
        ("python", True), ("pillow", True), ("shaping", True),
        ("ffmpeg", True), ("fonts", True),
        ("transcriber", True), ("requests", True), ("yt-dlp", False),
    ],
    "arabic-ig-carousel": [
        ("python", True), ("pillow", True), ("mcp", True),
    ],
    "arabic-thumbnail": [
        ("python", True), ("pillow", True), ("mcp", True),
    ],
}
DEFAULT_PROFILE = [("python", True), ("pillow", True)]


def have_cmd(c):
    return shutil.which(c) is not None


def have_mod(m):
    return subprocess.run([sys.executable, "-c", f"import {m}"],
                          capture_output=True).returncode == 0


def pip_install(pkgs):
    return subprocess.run(
        [sys.executable, "-m", "pip", "install", "--upgrade", *pkgs]).returncode == 0


def sys_install(keys):
    mgr, cmd = sys_manager()
    if not mgr or not have_cmd(cmd[0]):
        return False
    ok = True
    if mgr == "winget":
        # winget takes one --id per call
        for k in keys:
            ok = subprocess.run([*cmd, sys_pkg_name(k)]).returncode == 0 and ok
    else:
        names = []
        for k in keys: names += sys_pkg_name(k).split()
        ok = subprocess.run([*cmd, *names]).returncode == 0
    return ok

brew_install = sys_install   # old name, kept for anything that still calls it


# ----------------------------------------------------------------------- checks
def check_python():
    ok = sys.version_info >= (3, 10)
    return ok, f"Python {sys.version_info.major}.{sys.version_info.minor}", None


def check_pillow():
    return have_mod("PIL"), "Pillow", ("pip", ["pillow"])


def check_requests():
    return have_mod("requests"), "requests", ("pip", ["requests"])


def check_shaping():
    """Arabic letter joining. Either Pillow-with-raqm, or reshaper+bidi."""
    raqm = subprocess.run(
        [sys.executable, "-c",
         "from PIL import features;import sys;sys.exit(0 if features.check('raqm') else 1)"],
        capture_output=True).returncode == 0
    fallback = have_mod("arabic_reshaper") and have_mod("bidi")
    if raqm and fallback:
        return True, "Arabic shaping (raqm + reshaper)", None
    if raqm:
        return True, "Arabic shaping (raqm)", None
    if fallback:
        return True, "Arabic shaping (reshaper+bidi)", None
    return False, "Arabic shaping", ("pip", ["arabic-reshaper", "python-bidi"])


def check_ffmpeg():
    ok = have_cmd("ffmpeg") and have_cmd("ffprobe")
    return ok, "ffmpeg + ffprobe", ("sys", ["ffmpeg"])


def check_node():
    ok = have_cmd("node") and have_cmd("npx")
    return ok, "Node (npm/npx - Remotion renders the animated cards)", ("sys", ["node"])


def check_ytdlp():
    return have_cmd("yt-dlp"), "yt-dlp (only for downloading a reference reel)", ("sys", ["yt-dlp"])


def check_fonts():
    d = os.path.join(SKILL_DIR, "assets", "fonts")
    found = [f for f in os.listdir(d)] if os.path.isdir(d) else []
    ttf = [f for f in found if f.lower().endswith((".ttf", ".otf"))]
    if ttf:
        return True, f"Arabic font ({len(ttf)} bundled)", None
    if MAC:  # every Mac ships Arabic system faces
        return True, "Arabic font (macOS system fallback)", None
    return False, "Arabic font", ("script", ["fetch_fonts.py"])


def check_transcriber():
    """Three routes, in the order we recommend them.

    ElevenLabs Scribe first: no model download, and the tightest word boundaries,
    which is what one-word karaoke captions need. Groq second. Local Whisper last
    - it needs no account, but on Arabic dialect the small model mangles roughly
    one word in four, and large-v3 is a 1.5GB download.
    """
    if os.environ.get("ELEVENLABS_API_KEY"):
        return True, "Transcriber (ElevenLabs Scribe - best word timings)", None
    if os.environ.get("GROQ_API_KEY"):
        return True, "Transcriber (Groq key found)", None
    if have_mod("faster_whisper"):
        return True, "Transcriber (local Whisper, no key)", None
    return False, "Transcriber", ("pip", ["faster-whisper"])


def check_mcp():
    # We cannot probe Claude's connectors from here, so this is informational.
    return None, "Higgsfield or kie.ai MCP connected", None


CHECKS = {
    "python": check_python, "pillow": check_pillow, "requests": check_requests,
    "shaping": check_shaping, "ffmpeg": check_ffmpeg, "node": check_node,
    "yt-dlp": check_ytdlp, "fonts": check_fonts,
    "transcriber": check_transcriber, "mcp": check_mcp,
}

HINTS = {
    "transcriber": "مفتاح ElevenLabs مجاني (الأدق)، أو faster-whisper بدون مفتاح / a free ElevenLabs key is the most accurate, or faster-whisper with no key at all",
    "node": "بدونه ما في كروت (Remotion)، وبدون كروت ما في ريل / no Node = no cards (Remotion), and without cards there is no reel - do not continue",
    "mcp": "افحصه من إعدادات كلود / check it in Claude's connector settings",
    "ffmpeg": "أساسي للفيديو / core video tool",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="check only, install nothing")
    ap.add_argument("--yes", action="store_true", help="install without asking")
    args = ap.parse_args()

    profile = PROFILES.get(SKILL, DEFAULT_PROFILE)

    print(f"\n  فحص متطلبات / Checking requirements — {SKILL}\n")

    missing_req, missing_opt, info = [], [], []
    for key, required in profile:
        ok, label, fix = CHECKS[key]()
        if ok is None:
            info.append((key, label))
            print(f"  [?]  {label}")
            continue
        mark = "[✓]" if ok else ("[✗]" if required else "[-]")
        print(f"  {mark}  {label}")
        if not ok:
            (missing_req if required else missing_opt).append((key, label, fix))

    for key, label in info:
        print(f"\n  ملاحظة / note — {label}: {HINTS.get(key,'')}")

    if not missing_req and not missing_opt:
        print("\n  كل إشي جاهز / Everything is ready.\n")
        return 0

    if missing_req:
        print("\n  ناقص (أساسي) / Missing (required):")
        for key, label, fix in missing_req:
            print(f"    - {label}" + (f"   {HINTS[key]}" if key in HINTS else ""))
    if missing_opt:
        print("\n  ناقص (اختياري) / Missing (optional):")
        for key, label, fix in missing_opt:
            print(f"    - {label}" + (f"   {HINTS[key]}" if key in HINTS else ""))

    if args.check:
        print("\n  شغّل بدون --check عشان يركّبهم / Run without --check to install.\n")
        return 1 if missing_req else 0

    todo = missing_req + missing_opt
    pips = sorted({p for _, _, f in todo if f and f[0] == "pip" for p in f[1]})
    brews = sorted({p for _, _, f in todo if f and f[0] in ("brew", "sys") for p in f[1]})
    scripts = sorted({p for _, _, f in todo if f and f[0] == "script" for p in f[1]})

    print("\n  رح يركّب / Will install:")
    if pips:
        print(f"    pip:  {' '.join(pips)}")
    mgr, cmd = sys_manager()
    if brews:
        if mgr:
            print(f"    {mgr}: {' '.join(sys_pkg_name(k) for k in brews)}")
        else:
            print(f"    system packages (install by hand): {' '.join(brews)}")
    if scripts:
        print(f"    run:  {' '.join(scripts)}")

    if brews and (not mgr or not have_cmd(cmd[0])):
        if MAC:
            print("\n  Homebrew مش مركّب. ركّبه أول إشي / Homebrew missing. Install it first:")
            print('    /bin/bash -c "$(curl -fsSL '
                  'https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"')
        elif WIN:
            print("\n  winget مش موجود / winget not found. Install these by hand, then open a NEW terminal:")
            for k in brews:
                print(f"    - {k}: " + {"ffmpeg": "https://www.gyan.dev/ffmpeg/builds/  (add its bin folder to PATH)",
                                        "node":   "https://nodejs.org  (LTS installer)",
                                        "yt-dlp": "https://github.com/yt-dlp/yt-dlp/releases"}.get(k, ""))
        else:
            print("\n  ما لقيت مدير حزم / No package manager found. Install by hand: " + ", ".join(brews))
        brews = []

    if not args.yes:
        try:
            ans = input("\n  أكمل؟ / Proceed? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print()
            return 1
        if ans not in ("y", "yes"):
            print("  تمام، ما ركّبت إشي / OK, nothing installed.\n")
            return 1

    if pips and not pip_install(pips):
        print("  pip فشل / pip failed")
    if brews and not sys_install(brews):
        print(f"  {mgr or 'system install'} فشل / failed")
    for s in scripts:
        subprocess.run([sys.executable, os.path.join(HERE, s)])

    # verify
    print("\n  إعادة فحص / Re-checking...\n")
    still = []
    for key, required in profile:
        ok, label, _ = CHECKS[key]()
        if ok is None:
            continue
        print(f"  {'[✓]' if ok else '[✗]'}  {label}")
        if not ok and required:
            still.append(label)

    if still:
        print("\n  لسا ناقص / Still missing: " + ", ".join(still))
        print("  جرّب تفتح تيرمنال جديد وتعيد / Try a fresh terminal and run again.")
        if WIN:
            print("  على ويندوز: بعد تركيب ffmpeg أو Node لازم تسكّر التيرمنال وتفتحه من جديد عشان الـ PATH يتحدّث.")
            print("  On Windows: after installing ffmpeg or Node, close the terminal and open a new one so PATH updates.\n")
        else:
            print()
        return 1
    print("\n  كل إشي جاهز / Everything is ready.\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
