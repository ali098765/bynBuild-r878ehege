#!/usr/bin/env python3
"""Transform pass for a reel respin: re-cut, then apply randomized visual and audio
variation, then re-encode with fresh metadata.

This is the deterministic half of the skill. Everything here is mechanical, so it
lives in a script instead of in prose ffmpeg commands that get retyped slightly
differently every run. Choosing WHICH moment becomes the new hook is a judgement
call and stays with Claude - this script just executes the plan it is given.

    python3 respin.py <input.mp4> <out.mp4> --plan plan.json [--variant 1]
                      [--no-flip] [--seed N] [--dry-run]

plan.json:
{
  "segments": [{"start": 12.4, "end": 15.1}, {"start": 0.9, "end": 11.8}],
  "flip_ok": false          # optional; false when the frames contain readable text
}

Segments are concatenated in the order given - put the cold-open hook first.

Every tunable is re-randomized per variant, so two runs never produce identical
files. Ranges are deliberately subtle: if a viewer can notice the change, it is
too much, and the thing that made the reel work in the first place is damaged.
"""
import argparse
import json
import zlib
import os
import random
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

# Subtle by design. Wider ranges make a visibly worse reel, not a fresher one.
RANGES = {
    "saturation": (0.92, 1.10),
    "contrast":   (0.97, 1.05),
    "brightness": (-0.03, 0.03),
    "gamma":      (0.96, 1.04),
    "speed":      (0.97, 1.03),
    "pitch":      (0.985, 1.015),
    "drift_px":   (12, 24),
    "drift_x_s":  (6.0, 11.0),
    "drift_y_s":  (6.0, 11.0),
    "eq_tilt_db": (0.8, 1.5),
    "crf":        (19, 23),
    "head_trim":  (0.10, 0.40),
    "tail_trim":  (0.10, 0.50),
}


def run(cmd, dry=False):
    if dry:
        print("  $", " ".join(str(c) for c in cmd))
        return
    r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if r.returncode != 0:
        sys.exit(f"ffmpeg failed:\n{r.stderr.decode()[-2000:]}")


def probe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration:stream=index,codec_type,width,height",
         "-of", "json", path],
        capture_output=True, text=True).stdout
    d = json.loads(out)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    return float(d["format"]["duration"]), v, a


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("input")
    ap.add_argument("output")
    ap.add_argument("--plan", required=True)
    ap.add_argument("--variant", type=int, default=1)
    ap.add_argument("--no-flip", action="store_true")
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not shutil.which("ffmpeg"):
        sys.exit("ffmpeg not found on PATH")

    # Seed from the variant so a given variant is reproducible, but variants differ.
    # crc32, NOT hash(): Python randomises str hashing per process (PYTHONHASHSEED),
    # so hash() would give a different "variant 1" on every run.
    base = zlib.crc32(os.path.basename(args.input).encode()) & 0xffff
    rnd = random.Random(args.seed if args.seed is not None else base + args.variant * 7919)

    def pick(k):
        lo, hi = RANGES[k]
        return rnd.uniform(lo, hi) if isinstance(lo, float) else rnd.randint(lo, hi)

    plan = json.load(open(args.plan, encoding="utf-8"))
    segs = plan["segments"]
    if not segs:
        sys.exit("plan has no segments")

    src_dur, v, a = probe(args.input)
    if a is None:
        sys.exit("no audio stream - this pipeline needs speech. Use visual-only mode instead.")
    W, H = int(v["width"]), int(v["height"])

    flip = (not args.no_flip) and plan.get("flip_ok", False)

    p = {k: pick(k) for k in RANGES}
    head, tail = p["head_trim"], p["tail_trim"]

    work = tempfile.mkdtemp(prefix="respin_")
    try:
        # ---- cut the segments -------------------------------------------------
        listf = os.path.join(work, "list.txt")
        with open(listf, "w") as lf:
            for i, s in enumerate(segs):
                a0, b0 = float(s["start"]), float(s["end"])
                if i == 0:
                    a0 += head                    # shave the head so frame timing differs
                if i == len(segs) - 1:
                    b0 = max(a0 + 0.4, b0 - tail)
                d = round(b0 - a0, 3)
                seg = os.path.join(work, f"s{i:02d}.mp4")
                run(["ffmpeg", "-y", "-v", "error", "-ss", f"{a0:.3f}", "-i", args.input,
                     "-t", f"{d:.3f}", "-c:v", "libx264", "-crf", "16", "-preset", "fast",
                     "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                     "-video_track_timescale", "12800", seg], args.dry_run)
                lf.write(f"file '{os.path.abspath(seg)}'\n")

        cut = os.path.join(work, "cut.mp4")
        run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", listf,
             "-c", "copy", cut], args.dry_run)

        # ---- one transform pass ----------------------------------------------
        # scale up ~10% then drift-crop back => Ken Burns; x and y periods differ so
        # the path never repeats.
        up_w, up_h = int(W * 1.10) // 2 * 2, int(H * 1.10) // 2 * 2
        dx, dy = p["drift_px"], p["drift_px"] * 0.8
        vf = []
        if flip:
            vf.append("hflip")
        vf += [
            f"eq=saturation={p['saturation']:.3f}:contrast={p['contrast']:.3f}"
            f":brightness={p['brightness']:.3f}:gamma={p['gamma']:.3f}",
            f"scale={up_w}:{up_h}",
            f"crop={W}:{H}:x='(iw-ow)/2+{dx:.1f}*sin(t/{p['drift_x_s']:.2f})'"
            f":y='(ih-oh)/2+{dy:.1f}*cos(t/{p['drift_y_s']:.2f})'",
            f"setpts=PTS/{p['speed']:.4f}",
            "fps=30",
        ]
        af = [
            f"atempo={p['speed']:.4f}",
            f"asetrate=48000*{p['pitch']:.4f}", "aresample=48000",
            f"atempo={1/p['pitch']:.4f}",
            f"equalizer=f=120:t=q:w=1:g={p['eq_tilt_db']:.2f}",
            f"equalizer=f=8000:t=q:w=1:g={-p['eq_tilt_db']:.2f}",
        ]

        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        run(["ffmpeg", "-y", "-v", "error", "-i", cut,
             "-vf", ",".join(vf), "-af", ",".join(af),
             "-map_metadata", "-1", "-metadata", f"creation_time={stamp}",
             "-metadata", "encoder=Lavf", "-movflags", "+faststart",
             "-c:v", "libx264", "-crf", str(p["crf"]), "-preset", "medium",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
             args.output], args.dry_run)

        if args.dry_run:
            print("\n(dry run - nothing written)")
            return

        out_dur, ov, oa = probe(args.output)
        drift = (out_dur - src_dur) / src_dur * 100   # signed: negative = shorter

        print(f"variant {args.variant} -> {args.output}")
        print(f"  segments   : {len(segs)}  (hook first)")
        print(f"  duration   : {out_dur:.2f}s  vs source {src_dur:.2f}s  ({drift:+.1f}%)")
        print(f"  flip       : {'yes' if flip else 'no'}")
        print(f"  colour     : sat {p['saturation']:.3f}  con {p['contrast']:.3f}  "
              f"bri {p['brightness']:+.3f}  gam {p['gamma']:.3f}")
        print(f"  speed/pitch: {p['speed']:.4f}x / {p['pitch']:.4f}")
        print(f"  drift      : {dx:.0f}px @ {p['drift_x_s']:.1f}s x, "
              f"{dy:.0f}px @ {p['drift_y_s']:.1f}s y")
        print(f"  crf        : {p['crf']}   trims: head {head:.2f}s tail {tail:.2f}s")
        if abs(drift) > 12:
            print(f"  WARNING: {abs(drift):.1f}% off the original length - re-check the segment plan")
        if oa is None:
            print("  WARNING: output has no audio stream")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
