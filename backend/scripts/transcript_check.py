#!/usr/bin/env python3
"""
transcript_check.py - refuse to build a reel from a transcript that is not a transcription.

Why this file exists
--------------------
A reel was authored, rendered, composed, checked by an eight-point verifier and shipped -
with captions and motion-graphics cards whose text had nothing to do with what the speaker
said. The transcript JSON driving them had been generated during a dry run and never
replaced with a real transcription. Nothing in the pipeline noticed, because every stage
downstream treats the transcript as ground truth.

The tell was in the file the whole time: all thirty words sat exactly 0.05s apart.

Two checks:
  1. SHAPE  - real speech has irregular gaps and word lengths. Perfectly even spacing, or
              near-zero variance, means the timings were synthesised.
  2. AUDIO  - if the media file is available, the words are compared against the actual
              waveform. A transcript can be plausible-looking Arabic with plausible-looking
              timings and still describe different audio; silence in the file where the
              transcript claims speech is what catches that.

Used by gen.py and captions.py. Standalone:
    python3 scripts/transcript_check.py edit/tF/transcripts/cutF.json edit/cutF.mp4
"""
import json, math, os, subprocess, sys

def _words(data):
    ws = data["words"] if isinstance(data, dict) else data
    return [w for w in ws if w.get("type") != "spacing" and w.get("start") is not None]

def _stdev(xs):
    if len(xs) < 2: return 0.0
    m = sum(xs)/len(xs)
    return math.sqrt(sum((x-m)**2 for x in xs)/len(xs))

def _levels(path, win=0.10):
    """per-window RMS in dB from the media's audio. No numpy."""
    import array
    raw = subprocess.run(["ffmpeg","-v","error","-i",path,"-vn","-ac","1","-ar","16000",
                          "-f","s16le","-"], capture_output=True).stdout
    a = array.array("h"); a.frombytes(raw[:len(raw)//2*2])
    n = int(16000*win); out = []
    for i in range(0, len(a)-n+1, n):
        acc = 0
        for v in a[i:i+n]: acc += v*v
        out.append(10*math.log10(acc/n/(32768.0**2) + 1e-12))
    return out, win

def check(data, media=None):
    """Returns a list of problem strings. Empty list == the transcript looks real."""
    P = []
    W = _words(data)
    if len(W) < 5:
        return P

    # ---- 1. SHAPE -----------------------------------------------------------------
    gaps = [round(W[i+1]["start"] - W[i]["end"], 4) for i in range(len(W)-1)]
    durs = [round(w["end"] - w["start"], 4) for w in W]
    uniq = set(gaps)
    if len(uniq) == 1 and len(gaps) >= 6:
        P.append(f"all {len(gaps)} inter-word gaps are exactly {gaps[0]}s. "
                 "Real speech is never evenly spaced - these timings were generated, not measured.")
    elif _stdev(gaps) < 0.012 and len(gaps) >= 8:
        P.append(f"inter-word gaps have almost no variance (sd {_stdev(gaps):.4f}s). "
                 "Real speech pauses, breathes and runs words together - these timings look synthetic.")
    if _stdev(durs) < 0.02 and len(durs) >= 8:
        P.append(f"every word lasts about the same time (sd {_stdev(durs):.3f}s). "
                 "Word length tracks syllable count in real speech.")
    if all(g >= 0 for g in gaps) and _stdev(durs) > 0 and len(durs) >= 8:
        # real transcribers emit some overlap or zero-gap runs; a perfect never-touching
        # sequence with a constant floor is another synthesis fingerprint
        if min(gaps) == max(gaps) and min(gaps) > 0:
            P.append("no two words ever touch or overlap, and the gap never varies.")

    # ---- 2. AUDIO -----------------------------------------------------------------
    if media and os.path.exists(media):
        try:
            lv, win = _levels(media)
        except Exception as e:
            P.append(f"could not read audio from {media} to cross-check ({e}).")
            return P
        if not lv:
            P.append(f"{media} has no decodable audio to cross-check against.")
            return P
        dur = len(lv)*win
        span = W[-1]["end"] - W[0]["start"]
        if W[-1]["end"] > dur + 0.5:
            P.append(f"the transcript runs to {W[-1]['end']:.2f}s but the audio is only {dur:.2f}s long.")
        if span < dur*0.55:
            P.append(f"the transcript covers {span:.2f}s of a {dur:.2f}s file - "
                     "it was probably transcribed from a different (or truncated) cut.")
        srt = sorted(lv)
        floor = srt[int(len(srt)*0.10)]
        speech = srt[int(len(srt)*0.85)]
        thr = floor + (speech - floor)*0.35          # between the noise floor and speech
        # Does the transcript stop before the speaking does? This is what happens when a
        # transcript is taken from an earlier, broken render instead of the clean cut.
        last_speech = 0.0
        for i, v in enumerate(lv):
            if v >= thr: last_speech = (i+1)*win
        if last_speech > W[-1]["end"] + 0.6:
            P.append(f"the audio is still speech at {last_speech:.2f}s but the transcript ends at "
                     f"{W[-1]['end']:.2f}s - the last {last_speech - W[-1]['end']:.1f}s were never transcribed.")
        first_speech = 0.0
        for i, v in enumerate(lv):
            if v >= thr: first_speech = i*win; break
        if W[0]["start"] > first_speech + 0.8:
            P.append(f"the audio starts speaking at {first_speech:.2f}s but the transcript's first word "
                     f"is at {W[0]['start']:.2f}s.")

        silent_words = 0
        for w in W:
            i0, i1 = int(w["start"]/win), max(int(w["start"]/win)+1, int(w["end"]/win))
            seg = lv[i0:i1]
            if seg and max(seg) < thr: silent_words += 1
        frac = silent_words/len(W)
        if frac > 0.25:
            P.append(f"{silent_words} of {len(W)} words ({frac*100:.0f}%) land on silence in the audio. "
                     "This transcript does not describe this file.")
    return P

def assert_real(data, media=None, label="transcript", force_flag="--force"):
    """Print and exit non-zero unless force_flag is in sys.argv."""
    P = check(data, media)
    if not P: return
    print("\n" + "="*74)
    print(f"  THIS {label.upper()} DOES NOT LOOK LIKE A TRANSCRIPTION OF YOUR AUDIO")
    for p in P: print(f"    - {p}")
    print("="*74)
    print("  Captions and card triggers are both built from this file. If it is wrong, the")
    print("  reel will show fluent, well-timed text that has nothing to do with what was said.")
    print("  Re-run the transcriber on the actual cut:")
    print("    python3 <skill>/scripts/transcribe.py edit/cutF.mp4 --edit-dir edit --language ar --force")
    print("="*74 + "\n")
    if force_flag not in sys.argv:
        sys.exit(f"refusing to build from this {label}.")
    print(f"  {force_flag} given: continuing anyway.\n")

if __name__ == "__main__":
    d = json.load(open(sys.argv[1]))
    m = sys.argv[2] if len(sys.argv) > 2 else None
    probs = check(d, m)
    if probs:
        for p in probs: print("PROBLEM:", p)
        sys.exit(1)
    print("transcript looks real")
