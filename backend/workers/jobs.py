import json
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional
import threading


class JobManager:
    def __init__(self, jobs_dir: Path):
        self.jobs_dir = jobs_dir
        self._locks: Dict[str, threading.Lock] = {}
        self._global = threading.Lock()

    def _lock(self, job_id: str) -> threading.Lock:
        with self._global:
            if job_id not in self._locks:
                self._locks[job_id] = threading.Lock()
            return self._locks[job_id]

    def _path(self, job_id: str) -> Path:
        return self.jobs_dir / job_id / "job.json"

    def load(self, job_id: str) -> Optional[Dict[str, Any]]:
        p = self._path(job_id)
        if not p.exists():
            return None
        with self._lock(job_id):
            try:
                return json.loads(p.read_text())
            except Exception:
                return None

    def save(self, job_id: str, job: Dict[str, Any]) -> None:
        job["updated_at"] = datetime.utcnow().isoformat()
        p = self._path(job_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        with self._lock(job_id):
            tmp = p.with_suffix('.tmp')
            tmp.write_text(json.dumps(job, ensure_ascii=False))
            tmp.replace(p)

    def update(self, job_id: str, **fields):
        job = self.load(job_id) or {"id": job_id}
        job.update(fields)
        self.save(job_id, job)
        return job

    def run_analysis(self, job_id: str):
        try:
            from backend.audio_processing.analyze import run_full_analysis
            job = self.load(job_id)
            if not job:
                return
            def progress(pct, stage, message, **extra):
                j = self.load(job_id) or job
                j["progress"] = int(max(0, min(100, pct)))
                j["stage"] = stage
                j["status"] = "analyzing" if stage != "complete" else "complete"
                j["message"] = message
                j.update(extra)
                self.save(job_id, j)
            result = run_full_analysis(job, self.jobs_dir / job_id, progress)
            job = self.load(job_id) or job
            job["status"] = "complete"
            job["stage"] = "complete"
            job["progress"] = 100
            job["message"] = "Analysis complete. Ready to preview and render."
            job["analysis"] = result.get("summary")
            job["stems"] = result.get("stems")
            job["duration"] = result.get("duration", job.get("duration"))
            self.save(job_id, job)
        except Exception as e:
            tb = traceback.format_exc()
            job = self.load(job_id) or {"id": job_id}
            job["status"] = "error"
            job["stage"] = "error"
            job["error"] = str(e)
            job["message"] = f"Analysis failed: {e}"
            job["traceback"] = tb[-4000:]
            self.save(job_id, job)

    def run_render(self, job_id: str, fmt: str, fps: int):
        try:
            from backend.rendering.video_renderer import render_video
            job = self.load(job_id)
            if not job:
                return
            def progress(pct, message):
                j = self.load(job_id) or job
                j["status"] = "rendering"
                j["stage"] = "rendering"
                j["progress"] = int(max(0, min(100, pct)))
                j["message"] = message
                j.setdefault("render", {})
                j["render"].update({"format": fmt, "fps": fps, "status": "running", "progress": int(pct), "output": j["render"].get("output")})
                self.save(job_id, j)
            out = render_video(job, self.jobs_dir / job_id, fmt=fmt, fps=fps, progress=progress)
            job = self.load(job_id) or job
            job["status"] = "complete"
            job["stage"] = "render_complete"
            job["progress"] = 100
            job["message"] = "Render complete. MP4 ready to download."
            job.setdefault("render", {})
            job["render"].update({"format": fmt, "fps": fps, "status": "complete", "progress": 100, "output": str(out)})
            self.save(job_id, job)
        except Exception as e:
            tb = traceback.format_exc()
            job = self.load(job_id) or {"id": job_id}
            job["status"] = "error"
            job["stage"] = "render_error"
            job["error"] = str(e)
            job["message"] = f"Render failed: {e}"
            job.setdefault("render", {})
            job["render"]["status"] = "error"
            job["traceback"] = tb[-4000:]
            self.save(job_id, job)
