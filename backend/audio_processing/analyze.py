import json
import math
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
import soundfile as sf

try:
    import librosa
except Exception as e:
    librosa = None

# Optional demucs
def _demucs_available() -> bool:
    try:
        import demucs.separate  # noqa
        return True
    except Exception:
        return False


def probe_audio(path: str) -> Dict[str, Any]:
    """Probe using ffprobe if available, else soundfile/librosa."""
    meta: Dict[str, Any] = {"duration": None, "sample_rate": None, "channels": None}
    # Try ffprobe
    ffprobe = shutil_which("ffprobe")
    if ffprobe:
        try:
            cmd = [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path]
            out = subprocess.check_output(cmd, stderr=subprocess.STDOUT, text=True).strip()
            if out:
                meta["duration"] = float(out)
        except Exception:
            pass
    # soundfile for sr/channels
    try:
        info = sf.info(path)
        meta["sample_rate"] = info.samplerate
        meta["channels"] = info.channels
        if not meta.get("duration") and info.samplerate:
            meta["duration"] = info.frames / float(info.samplerate)
    except Exception:
        pass
    return meta


def shutil_which(name: str) -> Optional[str]:
    from shutil import which
    return which(name)


def _get_ffmpeg() -> Optional[str]:
    # prefer system ffmpeg, then imageio-ffmpeg
    p = shutil_which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _convert_to_wav(src: str, dst: str, sr: int = 22050) -> str:
    ffmpeg = _get_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found (needed to decode this audio format). Install ffmpeg or imageio-ffmpeg.")
    cmd = [ffmpeg, "-y", "-i", src, "-ac", "1", "-ar", str(sr), "-vn", dst]
    subprocess.check_call(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return dst


def _load_audio(path: str, sr: int = 22050) -> Tuple[np.ndarray, int]:
    if librosa is None:
        raise RuntimeError("librosa is not installed")
    try:
        y, sr = librosa.load(path, sr=sr, mono=True)
        return y.astype(np.float32), sr
    except Exception:
        # fallback: convert to wav via ffmpeg then load
        tmp = str(Path(path).with_suffix('.analysis.wav'))
        _convert_to_wav(path, tmp, sr=sr)
        y, sr = librosa.load(tmp, sr=sr, mono=True)
        try:
            os.remove(tmp)
        except Exception:
            pass
        return y.astype(np.float32), sr


def _save_wav(path: Path, y: np.ndarray, sr: int):
    path.parent.mkdir(parents=True, exist_ok=True)
    # normalize to prevent clipping
    y = np.asarray(y, dtype=np.float32)
    peak = float(np.max(np.abs(y))) if y.size else 0.0
    if peak > 1.0:
        y = y / peak
    sf.write(str(path), y, sr)


def _rms_envelope(y: np.ndarray, frame_length: int = 2048, hop_length: int = 512) -> np.ndarray:
    if y.size == 0:
        return np.zeros(1, dtype=np.float32)
    rms = librosa.feature.rms(y=y, frame_length=frame_length, hop_length=hop_length)[0]
    return rms.astype(np.float32)


def _stft_mag(y: np.ndarray, n_fft: int = 2048, hop_length: int = 512):
    S = np.abs(librosa.stft(y=y, n_fft=n_fft, hop_length=hop_length))
    return S


def _dominant_frequencies(S: np.ndarray, sr: int, n_fft: int, top_k: int = 5) -> List[float]:
    if S.size == 0:
        return []
    mag = np.mean(S, axis=1)
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    idx = np.argsort(mag)[::-1]
    out = []
    for i in idx:
        f = float(freqs[i])
        if f < 20:
            continue
        # skip if too close to existing
        if any(abs(f - e) < 20 for e in out):
            continue
        out.append(round(f, 2))
        if len(out) >= top_k:
            break
    return out


def _spectrum(S: np.ndarray, sr: int, n_fft: int, bins: int = 256) -> Dict[str, List[float]]:
    mag = np.mean(S, axis=1) if S.size else np.zeros(n_fft // 2 + 1)
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    # log-spaced binning for display
    max_f = min(sr / 2, 8000)
    edges = np.linspace(0, max_f, bins + 1)
    bin_vals = []
    bin_freqs = []
    for i in range(bins):
        lo, hi = edges[i], edges[i + 1]
        mask = (freqs >= lo) & (freqs < hi)
        v = float(np.mean(mag[mask])) if np.any(mask) else 0.0
        bin_vals.append(v)
        bin_freqs.append(float((lo + hi) / 2))
    # normalize
    m = max(bin_vals) if bin_vals else 1.0
    if m > 0:
        bin_vals = [v / m for v in bin_vals]
    return {"freqs": [round(f, 1) for f in bin_freqs], "magnitudes": [round(v, 5) for v in bin_vals]}


def _waveform_envelope(y: np.ndarray, points: int = 1200) -> List[float]:
    if y.size == 0:
        return [0.0] * points
    # take windowed max-abs for envelope (preserves shape)
    seg = max(1, len(y) // points)
    out = []
    for i in range(points):
        chunk = y[i * seg:(i + 1) * seg]
        if chunk.size == 0:
            out.append(0.0)
        else:
            # signed value with max abs in chunk
            j = int(np.argmax(np.abs(chunk)))
            out.append(float(chunk[j]))
    # normalize to [-1,1]
    m = max(abs(v) for v in out) or 1.0
    return [round(v / m, 5) for v in out]


def _time_points(duration: float, n: int) -> List[float]:
    if n <= 1:
        return [0.0]
    return [round(i * duration / (n - 1), 4) for i in range(n)]


def _beat_events(y: np.ndarray, sr: int) -> Tuple[List[float], List[float], float]:
    if y.size == 0:
        return [], [], 0.0
    onset_env = librosa.onset.onset_strength(y=y, sr=sr)
    tempo = 0.0
    try:
        # librosa >= 0.10
        tempo_arr = librosa.feature.tempo(onset_envelope=onset_env, sr=sr)
        tempo = float(tempo_arr[0]) if hasattr(tempo_arr, '__len__') and len(tempo_arr) else float(tempo_arr)
    except Exception:
        try:
            tempo_arr = librosa.beat.tempo(onset_envelope=onset_env, sr=sr)
            tempo = float(tempo_arr[0]) if hasattr(tempo_arr, '__len__') and len(tempo_arr) else float(tempo_arr)
        except Exception:
            try:
                tempo, _ = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr)
                tempo = float(tempo) if not hasattr(tempo, '__len__') else float(tempo[0])
            except Exception:
                tempo = 0.0
    onset_frames = librosa.onset.onset_detect(onset_envelope=onset_env, sr=sr, units='frames')
    times = librosa.frames_to_time(onset_frames, sr=sr)
    # strengths
    strengths = []
    for fr in onset_frames:
        if fr < len(onset_env):
            strengths.append(float(onset_env[fr]))
        else:
            strengths.append(0.0)
    m = max(strengths) if strengths else 1.0
    strengths = [s / m for s in strengths] if m > 0 else strengths
    # limit to reasonable count for rendering
    return [round(float(t), 4) for t in times], [round(float(s), 4) for s in strengths], round(float(tempo), 2)


def _approximate_separation(y: np.ndarray, sr: int) -> Dict[str, np.ndarray]:
    """Fallback separation using HPSS + band filtering. Honest approximation."""
    from scipy.signal import butter, sosfiltfilt
    harmonic, percussive = librosa.effects.hpss(y)
    # bass: low-passed harmonic
    sos_lp = butter(4, min(220, sr/2 - 100), btype='low', fs=sr, output='sos')
    bass = sosfiltfilt(sos_lp, harmonic).astype(np.float32)
    # vocals proxy: midrange harmonic 200-4000
    hi = min(4000, sr/2 - 100)
    lo = 200
    if hi <= lo + 100:
        hi = sr/2 - 100
        lo = min(200, hi/2)
    sos_bp = butter(4, [lo, hi], btype='band', fs=sr, output='sos')
    vocals = sosfiltfilt(sos_bp, harmonic).astype(np.float32)
    # other: residual
    other = (harmonic - bass - vocals * 0.3).astype(np.float32)
    drums = percussive.astype(np.float32)
    return {
        "drums": np.nan_to_num(drums).astype(np.float32),
        "bass": np.nan_to_num(bass).astype(np.float32),
        "vocals": np.nan_to_num(vocals).astype(np.float32),
        "other": np.nan_to_num(other).astype(np.float32),
    }


def _separate_stems(input_path: str, out_dir: Path, sr: int, progress: Callable) -> Tuple[Dict[str, np.ndarray], str]:
    """Try demucs; fallback to approximation. Returns (stems, method)."""
    if _demucs_available():
        try:
            progress(15, "separating", "Separating stems with Demucs (this may take a while)...")
            return _separate_with_demucs(input_path, out_dir, sr), "demucs"
        except Exception as e:
            # fallback
            progress(18, "separating", f"Demucs failed ({e}); using HPSS/band approximation fallback...")
    progress(18, "separating", "Separating stems using HPSS + band analysis (approximation fallback)...")
    y, _ = _load_audio(input_path, sr=sr)
    stems = _approximate_separation(y, sr)
    return stems, "hpss_band_approximation"


def _separate_with_demucs(input_path: str, out_dir: Path, sr: int) -> Dict[str, np.ndarray]:
    """Run demucs separation. Requires demucs+torch installed."""
    import subprocess, sys
    tmp = out_dir / "_demucs"
    tmp.mkdir(parents=True, exist_ok=True)
    cmd = [sys.executable, "-m", "demucs.separate", "-n", "htdemucs", "-o", str(tmp), input_path]
    subprocess.check_call(cmd)
    # demucs outputs tmp/htdemucs/<trackname>/{drums,bass,other,vocals}.wav
    track_name = Path(input_path).stem
    # find the output dir
    base = tmp / "htdemucs"
    cand = base / track_name
    if not cand.exists():
        # sometimes name differs
        dirs = [d for d in base.glob('*') if d.is_dir()]
        if not dirs:
            raise RuntimeError("Demucs output not found")
        cand = dirs[0]
    stems = {}
    for name in ["drums", "bass", "vocals", "other"]:
        p = cand / f"{name}.wav"
        if p.exists():
            y, _ = librosa.load(str(p), sr=sr, mono=True)
            stems[name] = y.astype(np.float32)
        else:
            stems[name] = np.zeros(1, dtype=np.float32)
    return stems

def _spectrogram_summary(S: np.ndarray, sr: int, n_fft: int, hop_length: int, max_frames: int = 300, max_bins: int = 128) -> Dict[str, Any]:
    """Downsample spectrogram for UI display."""
    if S.size == 0:
        return {"frames": 0, "bins": 0, "data": []}
    # S shape: (freq_bins, frames)
    S_db = librosa.amplitude_to_db(S, ref=np.max)
    # limit freq range to 8kHz
    freqs = np.fft.rfftfreq(n_fft, 1.0 / sr)
    max_bin = int(np.searchsorted(freqs, min(8000, sr/2)))
    S_db = S_db[:max_bin, :]
    # downsample
    f_step = max(1, S_db.shape[0] // max_bins)
    t_step = max(1, S_db.shape[1] // max_frames)
    small = S_db[::f_step, ::t_step]
    # normalize 0-1
    mn, mx = float(np.min(small)), float(np.max(small))
    if mx - mn < 1e-9:
        norm = np.zeros_like(small)
    else:
        norm = (small - mn) / (mx - mn)
    # quantize to reduce size
    data = [[round(float(v), 3) for v in row] for row in norm]
    return {
        "bins": len(data),
        "frames": len(data[0]) if data else 0,
        "freq_max": int(min(8000, sr/2)),
        "data": data,  # [bin][frame]
    }


def _signal_series(y: np.ndarray, points: int = 4000) -> List[float]:
    """Downsampled signed signal for visualization (real samples, not synthetic)."""
    if y.size == 0:
        return [0.0] * points
    seg = max(1, len(y) // points)
    out = []
    for i in range(points):
        chunk = y[i * seg:(i + 1) * seg]
        if chunk.size == 0:
            out.append(0.0)
        else:
            # pick sample with max abs to preserve peaks
            j = int(np.argmax(np.abs(chunk)))
            out.append(float(chunk[j]))
    m = max(abs(v) for v in out) or 1.0
    return [round(v / m, 5) for v in out]


def _make_formula(stem: str, dom_freqs: List[float], tempo: float) -> Dict[str, str]:
    if stem == "drums":
        return {
            "name": "Drums / Beat",
            "time_domain": "D[n] = x_drums[n]",
            "model": "B(t) = Σ A_k · exp(-α (t - t_k)²)",
            "note": "A_k = detected onset strength, t_k = detected onset time, α = pulse width"
        }
    if stem == "bass":
        f = dom_freqs[0] if dom_freqs else 0
        return {
            "name": "Bass",
            "time_domain": "B_s[n] = x_bass[n]",
            "model": f"Bass(t) = A(t) · sin(2π · f(t) · t + φ),  f₀≈{f} Hz",
            "note": "Low-pass filtered harmonic component; A(t), f(t) estimated from STFT"
        }
    if stem == "vocals":
        f = dom_freqs[0] if dom_freqs else 0
        return {
            "name": "Vocals",
            "time_domain": "V[n] = x_vocals[n]",
            "model": f"V(t) = Σ A_n(t) · sin(2π · n·f₀(t) · t + φ_n),  f₀≈{f} Hz",
            "note": "Harmonic/mid-band component; harmonic structure estimated from STFT"
        }
    if stem == "other":
        f = dom_freqs[0] if dom_freqs else 0
        return {
            "name": "Other Instruments",
            "time_domain": "O[n] = x_other[n]",
            "model": f"O(t) = Σ (a_n cos(nωt) + b_n sin(nωt)),  dominant≈{f} Hz",
            "note": "Residual harmonic/melodic content after drums/bass/vocals extraction"
        }
    return {"name": stem, "time_domain": "x[n]", "model": "f(t)", "note": ""}


def run_full_analysis(job: Dict[str, Any], job_dir: Path, progress: Callable):
    if librosa is None:
        raise RuntimeError("librosa is required but not installed")
    input_path = job["original_path"]
    sr = 22050
    progress(2, "analyzing", "Loading audio...")
    y, sr = _load_audio(input_path, sr=sr)
    duration = float(len(y) / sr)
    if duration < 1:
        raise RuntimeError("Audio too short")

    # limit processing for very long tracks but keep full duration for render sync
    max_analysis_seconds = 7 * 60  # 7 minutes cap for analysis heavy work
    analysis_y = y
    analysis_duration = duration
    trimmed = False
    if duration > max_analysis_seconds:
        analysis_y = y[: int(max_analysis_seconds * sr)]
        analysis_duration = max_analysis_seconds
        trimmed = True

    progress(8, "analyzing", "Computing original waveform and spectrum...")
    n_fft = 2048
    hop_length = 512
    S_orig = _stft_mag(analysis_y, n_fft=n_fft, hop_length=hop_length)
    orig_spectrum = _spectrum(S_orig, sr, n_fft)
    orig_wave = _waveform_envelope(analysis_y, points=1600)
    orig_times = _time_points(analysis_duration, len(orig_wave))
    orig_rms = float(np.sqrt(np.mean(analysis_y ** 2)))
    orig_peak = float(np.max(np.abs(analysis_y)))

    # Stem separation
    stems, sep_method = _separate_stems(input_path, job_dir, sr, progress)
    # ensure same length
    target_len = len(analysis_y)
    for k in list(stems.keys()):
        v = stems[k]
        if len(v) < target_len:
            v = np.pad(v, (0, target_len - len(v)))
        elif len(v) > target_len:
            v = v[:target_len]
        stems[k] = v.astype(np.float32)

    progress(45, "analyzing", "Extracting mathematical features from each stem...")
    stem_results = {}
    colors = {
        "drums": "#3B82F6",
        "bass": "#A855F7",
        "vocals": "#06B6D4",
        "other": "#10B981",
    }
    names = {"drums": "Drums / Beat", "bass": "Bass", "vocals": "Vocals", "other": "Other Instruments"}

    for idx, name in enumerate(["drums", "bass", "vocals", "other"]):
        progress(45 + idx * 10, "analyzing", f"Analyzing {names[name]}...")
        sy = stems[name]
        S = _stft_mag(sy, n_fft=n_fft, hop_length=hop_length)
        dom = _dominant_frequencies(S, sr, n_fft, top_k=6)
        spec = _spectrum(S, sr, n_fft)
        wave = _signal_series(sy, points=4000)
        env = _waveform_envelope(sy, points=1600)
        rms = float(np.sqrt(np.mean(sy ** 2))) if sy.size else 0.0
        peak = float(np.max(np.abs(sy))) if sy.size else 0.0
        # beat info for drums (and also useful generally)
        beat_times, beat_strengths, tempo = _beat_events(sy, sr)
        # also get global tempo from original once
        # spectrogram summary (small)
        specgram = _spectrogram_summary(S, sr, n_fft, hop_length, max_frames=240, max_bins=96)
        # save stem wav
        stem_path = job_dir / "stems" / f"{name}.wav"
        _save_wav(stem_path, sy, sr)
        stem_results[name] = {
            "name": names[name],
            "color": colors[name],
            "duration": analysis_duration,
            "sample_rate": sr,
            "rms": round(rms, 6),
            "peak": round(peak, 6),
            "dominant_frequencies": dom,
            "tempo_bpm": tempo,
            "beat_times": beat_times[:400],
            "beat_strengths": beat_strengths[:400],
            "spectrum": spec,
            "waveform": wave,        # signed, real samples (downsampled)
            "envelope": env,
            "times": _time_points(analysis_duration, len(wave)),
            "envelope_times": orig_times,
            "spectrogram": specgram,
            "formula": _make_formula(name, dom, tempo),
            "audio_url": f"/api/jobs/{job['id']}/audio/stem?name={name}",
        }

    progress(86, "analyzing", "Computing combined function F(t)=D(t)+B(t)+V(t)+O(t)...")
    # Combined: sum of real stem signals (aligned, same sr/length). Normalize for display but keep ratio info.
    combined = (stems["drums"] + stems["bass"] + stems["vocals"] + stems["other"]).astype(np.float32)
    # alignment note: all from same source separation, same length/sr.
    combined_peak = float(np.max(np.abs(combined))) or 1.0
    combined_norm = combined / combined_peak
    S_comb = _stft_mag(combined, n_fft=n_fft, hop_length=hop_length)
    comb_dom = _dominant_frequencies(S_comb, sr, n_fft, top_k=6)
    comb_spec = _spectrum(S_comb, sr, n_fft)
    comb_wave = _signal_series(combined, points=4000)
    comb_env = _waveform_envelope(combined, points=1600)
    # also compute "reconstruction error" relative to original
    # align lengths
    minlen = min(len(combined), len(analysis_y))
    recon_err = float(np.sqrt(np.mean((combined[:minlen] - analysis_y[:minlen]) ** 2)))
    orig_rms_val = float(np.sqrt(np.mean(analysis_y[:minlen] ** 2))) or 1.0
    recon_rel = recon_err / orig_rms_val

    # global tempo from original
    _, _, global_tempo = _beat_events(analysis_y, sr)

    combined_result = {
        "name": "Combined Function",
        "color": "#F8FAFC",
        "duration": analysis_duration,
        "sample_rate": sr,
        "rms": round(float(np.sqrt(np.mean(combined ** 2))), 6),
        "peak": round(float(np.max(np.abs(combined))), 6),
        "dominant_frequencies": comb_dom,
        "tempo_bpm": global_tempo,
        "spectrum": comb_spec,
        "waveform": comb_wave,
        "envelope": comb_env,
        "times": _time_points(analysis_duration, len(comb_wave)),
        "envelope_times": orig_times,
        "formula": {
            "name": "Combined",
            "time_domain": "F[n] = D[n] + B_s[n] + V[n] + O[n]",
            "model": "F(t) = D(t) + Bass(t) + V(t) + O(t)",
            "note": "Sum of separated real signals (aligned sample rate/length). Normalized for display; original audio preserved separately."
        },
        "reconstruction_relative_rmse": round(recon_rel, 5),
    }

    analysis = {
        "version": 1,
        "job_id": job["id"],
        "filename": job.get("filename"),
        "duration": duration,
        "analysis_duration": analysis_duration,
        "trimmed_for_analysis": trimmed,
        "sample_rate": sr,
        "channels": job.get("channels", 1),
        "separation_method": sep_method,
        "separation_note": (
            "Demucs pretrained source separation (drums/bass/vocals/other)."
            if sep_method == "demucs"
            else "Approximation fallback: HPSS + band filtering (drums=percussive, bass=low-pass harmonic, vocals=mid-band harmonic proxy, other=residual). Not perfect isolation."
        ),
        "original": {
            "duration": duration,
            "sample_rate": sr,
            "rms": round(orig_rms, 6),
            "peak": round(orig_peak, 6),
            "spectrum": orig_spectrum,
            "waveform": _signal_series(analysis_y, points=4000),
            "envelope": orig_wave,
            "times": _time_points(analysis_duration, 4000),
            "envelope_times": orig_times,
            "dominant_frequencies": _dominant_frequencies(S_orig, sr, n_fft, top_k=8),
            "tempo_bpm": global_tempo,
            "audio_url": f"/api/jobs/{job['id']}/audio/original",
        },
        "stems": stem_results,
        "combined": combined_result,
        "coordinate_system": {
            "x_label": "time (s)",
            "y_label": "amplitude",
            "origin": [0, 0],
            "note": "Cartesian plane centered at (0,0) with signed amplitude. X mapped to time window around playback position."
        },
    }

    progress(95, "analyzing", "Saving analysis data...")
    analysis_path = job_dir / "analysis" / "analysis.json"
    analysis_path.write_text(json.dumps(analysis))

    summary = {
        "duration": duration,
        "analysis_duration": analysis_duration,
        "sample_rate": sr,
        "separation_method": sep_method,
        "stems": ["drums", "bass", "vocals", "other"],
        "tempo_bpm": global_tempo,
    }
    progress(100, "complete", "Analysis complete.")
    return {"summary": summary, "stems": list(stem_results.keys()), "duration": duration}
