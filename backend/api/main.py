import asyncio
import json
import os
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from backend.workers.jobs import JobManager

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
JOBS_DIR = DATA_DIR / "jobs"
UPLOADS_DIR = DATA_DIR / "uploads"
for p in [DATA_DIR, JOBS_DIR, UPLOADS_DIR]:
    p.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="Function Music Visualizer API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

manager = JobManager(JOBS_DIR)


@app.get("/api/health")
def health():
    return {"ok": True, "time": datetime.utcnow().isoformat()}


@app.post("/api/jobs/upload")
async def upload_audio(file: UploadFile = File(...)):
    name = file.filename or "audio"
    ext = Path(name).suffix.lower()
    allowed = {".mp3", ".wav", ".flac", ".m4a", ".ogg", ".aac"}
    if ext not in allowed:
        raise HTTPException(status_code=400, detail=f"Unsupported format {ext}. Allowed: {sorted(allowed)}")
    job_id = uuid.uuid4().hex[:12]
    job_dir = JOBS_DIR / job_id
    (job_dir / "original").mkdir(parents=True, exist_ok=True)
    (job_dir / "stems").mkdir(parents=True, exist_ok=True)
    (job_dir / "analysis").mkdir(parents=True, exist_ok=True)
    (job_dir / "render").mkdir(parents=True, exist_ok=True)
    dest = job_dir / "original" / f"original{ext}"
    size = 0
    with dest.open("wb") as f:
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > 200 * 1024 * 1024:
                f.close()
                shutil.rmtree(job_dir, ignore_errors=True)
                raise HTTPException(status_code=400, detail="File too large (max 200MB)")
            f.write(chunk)
    job = {
        "id": job_id,
        "status": "uploaded",
        "progress": 0,
        "stage": "uploaded",
        "message": "Audio uploaded. Ready to analyze.",
        "filename": name,
        "file_size": size,
        "original_path": str(dest),
        "created_at": datetime.utcnow().isoformat(),
        "updated_at": datetime.utcnow().isoformat(),
        "error": None,
        "analysis": None,
        "stems": None,
        "render": None,
        "duration": None,
    }
    manager.save(job_id, job)
    # probe duration
    try:
        from backend.audio_processing.analyze import probe_audio
        meta = probe_audio(str(dest))
        job["duration"] = meta.get("duration")
        job["sample_rate"] = meta.get("sample_rate")
        job["channels"] = meta.get("channels")
        manager.save(job_id, job)
    except Exception as e:
        job["message"] = f"Uploaded, but metadata probe warning: {e}"
        manager.save(job_id, job)
    return job


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    job = manager.load(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.post("/api/jobs/{job_id}/analyze")
async def analyze_job(job_id: str, background: BackgroundTasks):
    job = manager.load(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.get("status") in {"analyzing", "separating", "rendering"}:
        raise HTTPException(status_code=400, detail="Job is already processing")
    job["status"] = "analyzing"
    job["progress"] = 1
    job["stage"] = "analyzing"
    job["message"] = "Starting analysis..."
    job["error"] = None
    manager.save(job_id, job)
    background.add_task(manager.run_analysis, job_id)
    return {"ok": True, "job_id": job_id, "status": "analyzing"}


@app.post("/api/jobs/{job_id}/render")
async def render_job(job_id: str, payload: Dict[str, Any], background: BackgroundTasks):
    job = manager.load(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if not job.get("analysis"):
        raise HTTPException(status_code=400, detail="Analyze the audio first")
    if job.get("status") == "rendering":
        raise HTTPException(status_code=400, detail="Render already in progress")
    fmt = payload.get("format", "16:9")
    if fmt not in {"16:9", "9:16"}:
        raise HTTPException(status_code=400, detail="format must be 16:9 or 9:16")
    fps = int(payload.get("fps", 30))
    if fps not in {24, 30, 60}:
        fps = 30
    job["status"] = "rendering"
    job["stage"] = "rendering"
    job["progress"] = 0
    job["message"] = f"Starting render ({fmt}, {fps}fps)..."
    job["render"] = {"format": fmt, "fps": fps, "status": "running", "progress": 0, "output": None}
    manager.save(job_id, job)
    background.add_task(manager.run_render, job_id, fmt, fps)
    return {"ok": True}


@app.get("/api/jobs/{job_id}/analysis")
def get_analysis(job_id: str):
    job = manager.load(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    analysis_path = JOBS_DIR / job_id / "analysis" / "analysis.json"
    if not analysis_path.exists():
        raise HTTPException(status_code=404, detail="Analysis not ready")
    return json.loads(analysis_path.read_text())


@app.get("/api/jobs/{job_id}/download")
def download(job_id: str):
    job = manager.load(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    render = job.get("render") or {}
    output = render.get("output")
    if not output or not Path(output).exists():
        raise HTTPException(status_code=404, detail="Rendered video not found")
    return FileResponse(output, media_type="video/mp4", filename=Path(output).name)


@app.get("/api/jobs/{job_id}/audio/{kind}")
def get_audio(job_id: str, kind: str, name: Optional[str] = None):
    job = manager.load(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if kind == "original":
        path = Path(job["original_path"])
    elif kind == "stem":
        if not name:
            raise HTTPException(status_code=400, detail="stem name required")
        path = JOBS_DIR / job_id / "stems" / f"{name}.wav"
    else:
        raise HTTPException(status_code=400, detail="unknown kind")
    if not path.exists():
        raise HTTPException(status_code=404, detail="Audio not found")
    return FileResponse(str(path), media_type="audio/wav" if path.suffix == ".wav" else "audio/mpeg")


@app.get("/api/jobs/{job_id}/frame")
def get_frame(job_id: str, t: float = 0.0, format: str = "16:9", width: Optional[int] = None, scene: Optional[str] = None):
    """Render a single preview frame as PNG (used by frontend preview)."""
    from backend.rendering.video_renderer import render_frame_png
    job = manager.load(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    if not job.get("analysis"):
        raise HTTPException(status_code=400, detail="Analysis not ready")
    analysis_path = JOBS_DIR / job_id / "analysis" / "analysis.json"
    analysis = json.loads(analysis_path.read_text())
    png = render_frame_png(analysis, t=float(t), fmt=format, width=width, scene_override=scene)
    from fastapi.responses import Response
    return Response(content=png, media_type="image/png")


@app.websocket("/ws/jobs/{job_id}")
async def ws_job(websocket: WebSocket, job_id: str):
    await websocket.accept()
    try:
        last = None
        while True:
            job = manager.load(job_id)
            if not job:
                await websocket.send_json({"error": "not_found"})
                break
            payload = {
                "id": job["id"],
                "status": job.get("status"),
                "progress": job.get("progress"),
                "stage": job.get("stage"),
                "message": job.get("message"),
                "error": job.get("error"),
                "render": job.get("render"),
                "duration": job.get("duration"),
                "stems": job.get("stems"),
                "analysis_ready": bool(job.get("analysis")),
            }
            if payload != last:
                await websocket.send_json(payload)
                last = payload
            if job.get("status") in {"complete", "error"} and job.get("stage") in {"complete", "error", "render_complete", "render_error"}:
                # keep socket open a bit for final state; but exit loop
                await asyncio.sleep(0.5)
                # don't break immediately if render may follow; break only for terminal
                if job.get("stage") in {"complete", "error", "render_complete", "render_error"}:
                    # allow client to see; break
                    pass
            await asyncio.sleep(0.5)
    except WebSocketDisconnect:
        return
    except Exception:
        try:
            await websocket.close()
        except Exception:
            pass
