# Arabic Repurpose IG — Android APK + Cloud processor

This repository wraps the supplied Arabic Repurpose IG Python scripts in a small Android app. The Android app selects a video and uploads it to a cloud API. The cloud API runs the original FFmpeg editing scripts, uses Groq Whisper for word-timed transcription, asks Gemini to prepare a cut plan, re-transcribes the edited video, burns Arabic captions, and returns an MP4.

## Important: APK build is not cloud deployment

GitHub Actions builds the Android APK only. Video processing needs a separately deployed backend. The app will not process videos until its cloud backend is deployed and its URL is entered in the app.

## Deploy the backend

1. Create a GitHub repository and upload this folder's contents.
2. In Render, create a new Blueprint from the repository. `render.yaml` describes the Docker service.
3. In the Render service environment settings, set:
   - `GROQ_API_KEY` — create at https://console.groq.com/keys
   - `GEMINI_API_KEY` — create at https://aistudio.google.com/app/apikey
4. Deploy and wait until `/health` responds with `{"ok":true,...}`.
5. Copy the service HTTPS URL, for example `https://your-service.onrender.com`.
6. In the Android app, replace `https://YOUR-SERVICE.onrender.com` with that URL.

Render's free service availability, sleep behavior, upload limits, processing time, and current pricing can change. This project uses `starter` in `render.yaml`; check the provider's current plan and cost before deploying. Do not commit API keys to GitHub.

## Build APK with GitHub Actions

1. Push the repository to GitHub.
2. Open **Actions** → **Build Android APK**.
3. Wait for the workflow to finish successfully.
4. Open the workflow run and download **Arabic-Repurpose-APK** from Artifacts.
5. Extract `app-debug.apk` and install it on Android.

## Current limitations

- The app sends the full video to the backend. The backend currently accepts MP4, MOV, M4V and WebM up to 180 MB and 10 minutes.
- Transcription is through Groq `whisper-large-v3`; Gemini 2.5 Flash creates the edit segment plan. API usage may incur charges or rate limits according to provider terms.
- This is a first integration, not a tested production service. Long processing requests, provider limits, Render request timeouts, and large in-memory output responses may require a background-job/storage upgrade.
- Gemini chooses a segment plan from the transcript; it does not visually inspect the frames. The backend disables horizontal flipping.
- Use only videos you own or have permission to edit. It creates a new creative edit; it does not bypass Instagram's duplicate-content systems.

## Security

Keep `GROQ_API_KEY` and `GEMINI_API_KEY` in backend environment variables only. Never put secrets in the Android app or commit them to this repository. Add authentication and per-user rate limits before exposing the backend publicly.
