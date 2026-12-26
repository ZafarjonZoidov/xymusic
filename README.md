# Function Music Visualizer

A web application that turns uploaded music into mathematical function visualizations and renders synchronized MP4 videos.

## What it does
- Uploads real audio (`.mp3`, `.wav`, `.flac`, `.m4a`)
- Analyzes audio with Librosa/NumPy/SciPy (waveform, RMS, FFT/STFT spectrum, onset/tempo)
- Separates components into **Drums / Bass / Vocals / Other**
  - Uses **Demucs** (`htdemucs`) when installed/available
  - Falls back to an explicit **HPSS + band-filter approximation** when Demucs is unavailable (labeled in UI)
- Builds mathematical representations from real audio signals:
  - Time-domain signal `x[n]`
  - Frequency-domain analysis (FFT/STFT)
  - Beat/onset pulse model for drums: `B(t)=Σ A_k · exp(-α (t-t_k)^2)`
  - Component models and combined function: `F(t)=D(t)+B(t)+V(t)+O(t)`
- Visualizes on a **Cartesian coordinate plane centered at (0,0)** with all four quadrants (X/Y both negative and positive)
- Previews animation synced to audio playback
- Renders/export MP4 in **16:9 (1920×1080)** or **9:16 (1080×1920)** with H.264 video + AAC audio

## Project structure
```text
frontend/                 # Next.js + React + TypeScript + Tailwind UI
backend/
  api/                    # FastAPI app
  audio_processing/       # probing, loading, analysis
  stem_separation/        # separation (Demucs/HPSS fallback)
  mathematical_engine/    # formulas/features (integrated in analysis)
  visualization_data/     # analysis payload
  rendering/              # frame renderer + ffmpeg video export
  workers/                # background job manager
data/                     # runtime jobs/uploads/renders (gitignored)
```

## Requirements
- Python 3.10+ (tested with 3.14)
- Node.js 18+ (tested with Node 24)
- FFmpeg (system ffmpeg OR `imageio-ffmpeg` binary; backend auto-detects)

## Setup

### 1) Backend
```bash
cd backend
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

Optional (real Demucs separation, heavier):
```bash
pip install demucs torch torchaudio
```

Run API:
```bash
cd /path/to/xymusic
PYTHONPATH=. backend/.venv/bin/uvicorn backend.api.main:app --host 0.0.0.0 --port 8000 --reload
```

### 2) Frontend
```bash
cd frontend
npm install
npm run dev
```

Open http://localhost:3000

The frontend expects the API at `http://localhost:8000` by default. Override with:
```bash
NEXT_PUBLIC_API_URL=http://localhost:8000 npm run dev
```

## How to use
1. Upload an MP3/WAV/FLAC/M4A file.
2. Click **Analyze Audio**.
3. Wait for stem separation + math analysis.
4. Preview individual functions or the combined function in the Visualization Studio.
5. Choose **16:9** or **9:16** and click **Render MP4**.
6. Download the exported video.

## Notes / Honesty
- The visualized signals are derived from real uploaded audio.
- If Demucs is not installed, the app uses an explicit HPSS/band-filter fallback (not perfect isolation).
- Combined function is computed from aligned separated signals; original audio is preserved as the reference track.
- Long files are processed in background jobs; rendering is also backgrounded.

## Quick smoke test (CLI)
```bash
PYTHONPATH=. backend/.venv/bin/python - <<'PY'
from backend.rendering.video_renderer import render_frame_png
print('renderer import ok')
PY
```
