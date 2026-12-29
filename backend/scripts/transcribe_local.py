"""Local transcription with faster-whisper (no API key, free, runs on your machine).

Drop-in alternative to transcribe.py: same CLI, same output JSON shape, so every other
script in this skill (gen.py, captions.py, make_edl.py) reads it without changes:
{ "language": "en", "words": [ { "text": "...", "start": 0.12, "end": 0.34, "type": "word" }, ... ] }

Needs:  pip install faster-whisper   (plus ffmpeg on PATH)
First run downloads the model (cached afterwards). "large-v3" = best quality; "medium"
or "small" are faster on weak machines. The API version (transcribe.py) tends to give
slightly tighter word boundaries — but this is free and fully offline.

Usage:
    python scripts/transcribe_local.py <video_path> --edit-dir edit --language en
    python scripts/transcribe_local.py <video_path> --language it --model medium
"""

from __future__ import annotations

import os as _os, logging as _logging
# The HF hub prints an "unauthenticated requests" warning on first download.
# It is harmless and reads like an error to anyone new - silence it.
_os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
_logging.getLogger("huggingface_hub").setLevel(_logging.ERROR)

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path


def extract_audio(video_path: Path, dest: Path) -> None:
    cmd = [
        "ffmpeg", "-y", "-i", str(video_path),
        "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
        str(dest),
    ]
    # Show the reason on failure. Swallowing stderr turned "ffmpeg not on PATH" and "file not
    # found" into a bare traceback that nobody could act on.
    try:
        r = subprocess.run(cmd, capture_output=True, text=True)
    except FileNotFoundError:
        sys.exit("!! ffmpeg is not on PATH. Run scripts/doctor.py (on Windows: open a NEW terminal after installing).")
    if r.returncode != 0:
        tail = "\n".join(r.stderr.strip().splitlines()[-6:])
        sys.exit(f"!! ffmpeg failed extracting audio from {cmd[3]}:\n{tail}")



def _require_ffmpeg():
    """Fail with a usable message instead of a FileNotFoundError traceback.

    Every transcriber here shells out to ffmpeg to extract the audio. Without it
    Python raises a bare FileNotFoundError from deep inside subprocess, which tells
    a non-technical user nothing at all.
    """
    import shutil, sys as _s
    if shutil.which("ffmpeg"):
        return
    _s.exit(
        "\n  ffmpeg مش مركّب / ffmpeg is not installed.\n"
        "  هو ضروري لاستخراج الصوت من الفيديو / it is required to extract audio.\n\n"
        "  macOS:\n"
        "    brew install ffmpeg\n"
        "  إذا Homebrew مش عندك / if you do not have Homebrew:\n"
        '    /bin/bash -c "$(curl -fsSL '
        'https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"\n\n'
        "  Linux:  sudo apt install ffmpeg\n\n"
        "  أو شغّل / or run:  python3 scripts/doctor.py\n"
    )


def main() -> None:
    _require_ffmpeg()
    ap = argparse.ArgumentParser(description="Transcribe a video locally with faster-whisper")
    ap.add_argument("video", type=Path, help="Path to video file")
    ap.add_argument("--edit-dir", type=Path, default=None,
                    help="Edit output directory (default: <video_parent>/edit)")
    ap.add_argument("--force", action="store_true",
                    help="re-transcribe even if a cached JSON exists. The cache is keyed by "
                         "filename only, so switching transcriber or re-cutting the video "
                         "otherwise returns the OLD result.")
    ap.add_argument("--language", type=str, default=None,
                    help="ISO language code (e.g. 'en', 'it'). Omit to auto-detect.")
    ap.add_argument("--model", type=str, default="large-v3",
                    help="model size. KEEP large-v3 for Arabic: on dialect speech, small mangles roughly 1 word in 4 (verified on Palestinian). Use --model small only for a quick pipeline test.")
    ap.add_argument("--num-speakers", type=int, default=None,
                    help="Accepted for CLI parity; ignored (local model is single-speaker).")
    args = ap.parse_args()

    try:
        from faster_whisper import WhisperModel
    except ImportError:
        sys.exit("faster-whisper not installed. Run:  pip install faster-whisper")

    video = args.video.resolve()
    if not video.exists():
        sys.exit(f"video not found: {video}")
    edit_dir = (args.edit_dir or (video.parent / "edit")).resolve()
    transcripts_dir = edit_dir / "transcripts"
    transcripts_dir.mkdir(parents=True, exist_ok=True)
    out_path = transcripts_dir / f"{video.stem}.json"
    if out_path.exists() and not args.force:
        print(f"  cached: {out_path.name}")
        print("  NOT re-transcribed - this JSON already existed.")
        print("  \u0644\u0645 \u064a\u062a\u0645 \u0627\u0644\u062a\u0641\u0631\u064a\u063a \u0645\u0646 \u062c\u062f\u064a\u062f - \u0627\u0644\u0645\u0644\u0641 \u0645\u0648\u062c\u0648\u062f \u0645\u0646 \u0642\u0628\u0644")
        print("  The cache is keyed by FILENAME ONLY, so a different transcriber")
        print("  or a re-cut video still returns the OLD result.")
        print("  Use --force, or a fresh --edit-dir.")
        return

    print(f"  loading model {args.model} (first run downloads it)", flush=True)
    model = WhisperModel(args.model, device="auto", compute_type="auto")

    with tempfile.TemporaryDirectory() as tmp:
        audio = Path(tmp) / f"{video.stem}.wav"
        print(f"  extracting audio from {video.name}", flush=True)
        extract_audio(video, audio)
        print("  transcribing (word timestamps)...", flush=True)
        segments, info = model.transcribe(
            str(audio),
            language=args.language,
            word_timestamps=True,
            vad_filter=True,
        )
        words = []
        for seg in segments:
            for w in (seg.words or []):
                words.append({
                    "text": w.word.strip(),
                    "start": round(float(w.start), 3),
                    "end": round(float(w.end), 3),
                    "type": "word",
                })

    payload = {"language": info.language, "words": words}
    out_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    print(f"  saved: {out_path.name} ({len(words)} words) -> {out_path}")


if __name__ == "__main__":
    main()
