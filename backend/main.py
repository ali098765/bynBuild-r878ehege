import json, os, shutil, subprocess, tempfile
from pathlib import Path
import requests
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.responses import Response

app = FastAPI(title="Arabic Repurpose Processing API")
ROOT = Path(__file__).parent
SCRIPTS = ROOT / "scripts"


def run(args, cwd=None):
    p = subprocess.run(args, cwd=cwd, text=True, capture_output=True)
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout)[-3500:])
    return p.stdout


def duration(path):
    data = json.loads(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)]))
    return float(data["format"]["duration"])


def transcribe_groq(video: Path, edit_dir: Path):
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        raise RuntimeError("GROQ_API_KEY غير مضبوط في إعدادات الخادم")
    audio = edit_dir / "audio.mp3"
    run(["ffmpeg", "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k", str(audio)])
    if audio.stat().st_size > 24_000_000:
        raise RuntimeError("الصوت أكبر من حد Groq الحالي لهذا المسار. جرّب فيديو أقصر.")
    with audio.open("rb") as f:
        res = requests.post("https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {key}"},
            files={"file": ("audio.mp3", f, "audio/mpeg")},
            data={"model": "whisper-large-v3", "response_format": "verbose_json", "timestamp_granularities[]": "word"}, timeout=900)
    if not res.ok:
        raise RuntimeError(f"Groq transcription error {res.status_code}: {res.text[:500]}")
    raw = res.json()
    words = [{"text": str(w["word"]).strip(), "start": float(w["start"]), "end": float(w["end"]), "type": "word"} for w in raw.get("words", [])]
    if not words:
        raise RuntimeError("لم يرجع التفريغ توقيتات كلمات صالحة")
    target = edit_dir / "transcripts" / f"{video.stem}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"language": raw.get("language", ""), "words": words}, ensure_ascii=False), encoding="utf-8")
    return target, words


def make_plan(words, dur):
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY غير مضبوط في إعدادات الخادم")
    transcript = " ".join(w["text"] for w in words)
    prompt = f'''You are an editor creating a genuinely new, coherent short-form edit from content the user owns or has permission to edit. Video duration: {dur:.2f} seconds. Word-timed transcript: {transcript[:14000]}
Return ONLY valid JSON with shape {{"segments":[{{"start":0.0,"end":5.0}}, ...],"flip_ok":false}}.
Choose a compelling 2-4 second hook from the transcript and put its time range first, then include the remaining useful body in chronological order. All times must be within 0..{dur:.2f}, each segment at least 0.5 seconds, total selected duration between 70% and 105% of source. Do not invent speech. Never flip Arabic or any visible text; set flip_ok false.'''
    r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={key}",
        json={"contents":[{"parts":[{"text":prompt}]}],"generationConfig":{"responseMimeType":"application/json","temperature":0.3}}, timeout=180)
    if not r.ok:
        raise RuntimeError(f"Gemini error {r.status_code}: {r.text[:500]}")
    text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
    plan = json.loads(text)
    segs = plan.get("segments", [])
    if not segs or len(segs) > 30:
        raise RuntimeError("Gemini أعاد خطة مونتاج غير صالحة")
    for s in segs:
        a, b = float(s["start"]), float(s["end"])
        if a < 0 or b > dur + 0.05 or b - a < 0.5:
            raise RuntimeError("Gemini أعاد توقيتات خارج حدود الفيديو")
    plan["flip_ok"] = False
    return plan


@app.get("/health")
def health():
    return {"ok": True, "service": "Arabic Repurpose"}


@app.post("/process")
def process(file: UploadFile = File(...)):
    name = (file.filename or "video.mp4").lower()
    if not name.endswith((".mp4", ".mov", ".m4v", ".webm")):
        raise HTTPException(400, "ارفع فيديو MP4 أو MOV أو M4V أو WebM")
    with tempfile.TemporaryDirectory(prefix="arabic-repurpose-") as td:
        work = Path(td)
        src = work / "input.mp4"
        with src.open("wb") as f:
            shutil.copyfileobj(file.file, f)
        if src.stat().st_size > 180 * 1024 * 1024:
            raise HTTPException(413, "حجم الفيديو أكبر من 180MB")
        try:
            dur = duration(src)
            if dur < 10 or dur > 600:
                raise RuntimeError("مدة الفيديو يجب أن تكون بين 10 ثوانٍ و10 دقائق")
            edit = work / "edit"
            edit.mkdir()
            transcript, words = transcribe_groq(src, edit)
            plan = make_plan(words, dur)
            plan_file = work / "plan.json"
            plan_file.write_text(json.dumps(plan), encoding="utf-8")
            assembled = work / "assembled.mp4"
            run(["python", str(SCRIPTS / "respin.py"), str(src), str(assembled), "--plan", str(plan_file), "--variant", "1"])
            final_edit = work / "final-edit"
            final_edit.mkdir()
            final_json, _ = transcribe_groq(assembled, final_edit)
            captions = work / "captions"
            run(["python", str(SCRIPTS / "captions_respin.py"), str(final_json), str(captions), "--variant", "1", "--print-style"])
            output = work / "final.mp4"
            run(["ffmpeg", "-y", "-i", str(assembled), "-framerate", "12", "-i", str(captions / "%05d.png"),
                 "-filter_complex", "[0:v][1:v]overlay=0:0:shortest=1[v]", "-map", "[v]", "-map", "0:a",
                 "-movflags", "+faststart", "-c:v", "libx264", "-crf", "20", "-preset", "veryfast",
                 "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", str(output)])
            return Response(content=output.read_bytes(), media_type="video/mp4", headers={"Content-Disposition": "attachment; filename=arabic-repurpose-final.mp4"})
        except Exception as e:
            raise HTTPException(500, str(e)[:1800])
