import io
import json
import math
import os
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

from backend.rendering.frame_renderer import (
    draw_cartesian_graph, _font, _mono, _get_series, _window_samples, _full_samples,
    COLORS, BG, PANEL, TEXT, MUTED, ACCENT
)
from backend.audio_processing.analyze import _get_ffmpeg


def _fmt_time(seconds: float) -> str:
    seconds = max(0, int(seconds))
    m, s = divmod(seconds, 60)
    return f"{m:02d}:{s:02d}"


def _scene_plan(duration: float) -> List[Dict[str, Any]]:
    """Allocate scenes within the audio duration. All times in seconds from 0."""
    # Intro overlay 0-3s, then feature scenes, then combination, then final until end.
    intro_end = min(3.0, duration * 0.05)
    # remaining for feature scenes before final
    # We want final to take at least 40% of track
    min_final = duration * 0.40
    feature_budget = max(0, duration - intro_end - min_final)
    # 5 feature scenes: drums, bass, vocals, other, combination
    per = feature_budget / 5 if feature_budget > 0 else 0
    # but give at least 2s if possible
    per = max(per, min(4.0, feature_budget / 5)) if feature_budget > 0 else 0
    # recompute
    t = intro_end
    scenes = [{"name": "intro", "start": 0.0, "end": intro_end}]
    for name in ["drums", "bass", "vocals", "other", "combination"]:
        s = t
        e = min(t + per, duration - min_final) if name != "combination" else min(t + per, duration - min_final)
        if e < s:
            e = s
        scenes.append({"name": name, "start": s, "end": e})
        t = e
    # final from t to duration
    scenes.append({"name": "final", "start": t, "end": duration})
    # ensure last ends at duration
    scenes[-1]["end"] = duration
    return scenes


def _active_scene(scenes: List[Dict[str, Any]], t: float) -> str:
    for s in scenes:
        if s["start"] <= t < s["end"]:
            return s["name"]
    return "final"


def _draw_text_center(draw, text, y, font, fill, W):
    bb = draw.textbbox((0,0), text, font=font)
    tw = bb[2]-bb[0]
    draw.text(((W-tw)/2, y), text, fill=fill, font=font)


def _draw_formula_panel(draw, box, series_name: str, analysis: Dict[str, Any], t: float):
    left, top, right, bottom = box
    draw.rectangle([left, top, right, bottom], fill=(15, 23, 42), outline=(45, 60, 90), width=2)
    pad = 20
    x = left + pad
    y = top + pad
    font_title = _font(22)
    font = _font(18)
    font_small = _font(15)
    mono = _mono(17)

    if series_name == "intro":
        draw.text((x, y), "Function Music Visualizer", fill=TEXT, font=font_title)
        y += 36
        draw.text((x, y), "Every sound becomes a mathematical signal.", fill=MUTED, font=font_small)
        return

    if series_name == "combination":
        # show all formulas
        draw.text((x, y), "Function Combination", fill=TEXT, font=font_title)
        y += 34
        lines = [
            ("D(t)  Drums", COLORS["drums"]),
            ("B(t)  Bass", COLORS["bass"]),
            ("V(t)  Vocals", COLORS["vocals"]),
            ("O(t)  Other", COLORS["other"]),
        ]
        for label, col in lines:
            draw.rectangle([x, y+4, x+14, y+18], fill=col)
            draw.text((x+22, y), label, fill=TEXT, font=font_small)
            y += 28
        y += 8
        draw.text((x, y), "F(t) = D(t) + B(t) + V(t) + O(t)", fill=(255,255,255), font=mono)
        y += 30
        draw.text((x, y), "F[n] = x_drums[n] + x_bass[n] + x_vocals[n] + x_other[n]", fill=MUTED, font=_mono(14))
        return

    if series_name == "final":
        series = analysis["combined"]
        name = "Combined Function"
        color = COLORS["combined"]
        formula = series["formula"]
    else:
        series = analysis["stems"][series_name]
        name = series["name"]
        color = tuple(int(series["color"].lstrip('#')[i:i+2], 16) for i in (0,2,4))
        formula = series["formula"]

    draw.rectangle([x, y+4, x+16, y+20], fill=color)
    draw.text((x+24, y), name, fill=TEXT, font=font_title)
    y += 40
    draw.text((x, y), f"Time domain: {formula['time_domain']}", fill=TEXT, font=_mono(14))
    y += 28
    # model line may be long; wrap crudely
    model = f"Model: {formula['model']}"
    _draw_wrapped(draw, model, x, y, right - pad, mono, MUTED, line_h=22)
    y += 52
    draw.text((x, y), f"RMS amplitude: {series.get('rms',0):.4f}", fill=TEXT, font=font_small)
    y += 24
    draw.text((x, y), f"Peak amplitude: {series.get('peak',0):.4f}", fill=TEXT, font=font_small)
    y += 24
    dom = series.get('dominant_frequencies', [])[:4]
    dom_s = ", ".join(f"{f:.1f} Hz" for f in dom) if dom else "n/a"
    draw.text((x, y), f"Dominant freqs: {dom_s}", fill=TEXT, font=font_small)
    y += 24
    tempo = series.get('tempo_bpm')
    if tempo:
        draw.text((x, y), f"Tempo estimate: {tempo:.1f} BPM", fill=TEXT, font=font_small)
        y += 24
    # current value at time t
    cur = _value_at_time(series, t)
    draw.text((x, y), f"Current value (normalized): {cur:+.4f}", fill=(250, 204, 21), font=font_small)
    y += 30
    note = formula.get('note','')
    if note:
        _draw_wrapped(draw, f"Note: {note}", x, y, right-pad, _font(13), (120,140,165), line_h=18)


def _draw_wrapped(draw, text, x, y, max_x, font, fill, line_h=20):
    words = text.split()
    line = ""
    for w in words:
        test = (line + " " + w).strip()
        bb = draw.textbbox((0,0), test, font=font)
        if bb[2]-bb[0] > (max_x - x) and line:
            draw.text((x, y), line, fill=fill, font=font)
            y += line_h
            line = w
        else:
            line = test
    if line:
        draw.text((x, y), line, fill=fill, font=font)


def _value_at_time(series: Dict[str, Any], t: float) -> float:
    wave = series.get('waveform') or []
    times = series.get('times') or []
    if not wave or not times:
        return 0.0
    duration = times[-1] if times[-1] > 0 else 1.0
    # clamp
    if t <= 0: return float(wave[0])
    if t >= duration: return float(wave[-1])
    pos = (t / duration) * (len(wave) - 1)
    i0 = int(math.floor(pos))
    i1 = min(len(wave)-1, i0+1)
    f = pos - i0
    return float(wave[i0]*(1-f) + wave[i1]*f)


def _series_color(name: str) -> Tuple[int,int,int]:
    return COLORS.get(name, (255,255,255))


def _build_series_for_scene(analysis: Dict[str, Any], scene: str, t: float, window: float, x_range: float) -> List[Dict[str, Any]]:
    def mk(name, lw=2):
        s = _get_series(analysis, name)
        pts = _window_samples(s, t, window, x_range)
        return {"points": pts, "color_rgb": _series_color(name), "line_width": lw, "name": name}

    if scene == "intro":
        # show original faint
        return [mk("original", 1)]
    if scene in ("drums", "bass", "vocals", "other"):
        return [mk(scene, 3)]
    if scene == "combination":
        # show all plus combined emerging based on time
        return [mk("drums",2), mk("bass",2), mk("vocals",2), mk("other",2), mk("combined",3)]
    if scene == "final":
        return [mk("combined", 3)]
    # preview modes
    if scene == "all":
        return [mk("drums",2), mk("bass",2), mk("vocals",2), mk("other",2), mk("combined",2)]
    return [mk("combined", 3)]


def render_frame(analysis: Dict[str, Any], t: float, fmt: str = "16:9", width: Optional[int] = None, scene_override: Optional[str] = None) -> Image.Image:
    if fmt == "9:16":
        W, H = 1080, 1920
    else:
        W, H = 1920, 1080
    if width and width != W:
        scale = width / W
        W = int(W * scale)
        H = int(H * scale)

    duration = float(analysis.get("duration") or analysis.get("analysis_duration") or 1.0)
    t = max(0.0, min(t, duration))
    scenes = _scene_plan(duration)
    scene = scene_override or _active_scene(scenes, t)

    img = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(img)

    # header
    title_font = _font(28 if W > 1200 else 22)
    small_font = _font(18 if W > 1200 else 14)
    song = analysis.get("filename", "Audio")
    draw.text((30, 20), "Function Music Visualizer", fill=TEXT, font=title_font)
    draw.text((30, 54 if W>1200 else 48), f"{song}  •  {_fmt_time(t)} / {_fmt_time(duration)}  •  {fmt}", fill=MUTED, font=small_font)

    # layout
    margin = 30
    header_h = 90
    if fmt == "9:16":
        # top graph, bottom formulas
        graph_top = header_h
        graph_h = int((H - header_h - margin) * 0.58)
        graph_box = (margin, graph_top, W - margin, graph_top + graph_h)
        panel_box = (margin, graph_top + graph_h + 15, W - margin, H - margin)
    else:
        # left graph, right formulas
        graph_w = int((W - margin*2) * 0.65)
        graph_box = (margin, header_h, margin + graph_w, H - margin)
        panel_box = (margin + graph_w + 15, header_h, W - margin, H - margin)

    # x range / window based on scene
    window = 10.0  # seconds visible
    x_range = 10.0
    y_range = 1.0

    # for intro show full-ish window
    if scene == "intro":
        window = min(duration, 20.0)
        x_range = 10.0
    elif scene == "final":
        window = min(duration, 15.0)
        x_range = 10.0
    else:
        window = min(max(6.0, duration * 0.08), 15.0)
        x_range = 10.0

    series_list = _build_series_for_scene(analysis, scene, t, window, x_range)

    # graph title
    scene_titles = {
        "intro": "Original Signal (preview)",
        "drums": "Drums / Beat — D(t)",
        "bass": "Bass — B(t)",
        "vocals": "Vocals — V(t)",
        "other": "Other Instruments — O(t)",
        "combination": "Combining Functions → F(t)",
        "final": "Final Combined Function — F(t)",
        "all": "All Functions",
    }
    gtitle = scene_titles.get(scene, scene)

    # determine playhead position: map t within window to x coordinate
    # our window_samples centers on t, so playhead is at center x=0
    playback_x = 0.0

    draw_cartesian_graph(
        draw, graph_box, series_list, t=t, window=window,
        x_range=x_range, y_range=y_range, title=gtitle,
        show_playhead=True, playback_x=playback_x,
    )

    # panel
    panel_scene = scene
    _draw_formula_panel(draw, panel_box, panel_scene, analysis, t)

    # footer progress bar
    bar_y = H - 12
    draw.rectangle([0, bar_y, W, H], fill=(30, 41, 59))
    prog = 0 if duration <= 0 else (t / duration)
    draw.rectangle([0, bar_y, int(W * prog), H], fill=(99, 102, 241))

    # scene indicator
    scene_label = scene.upper()
    draw.text((W - 180, 24), scene_label, fill=(148,163,184), font=small_font)

    return img


def render_frame_png(analysis: Dict[str, Any], t: float, fmt: str = "16:9", width: Optional[int] = None, scene_override: Optional[str] = None) -> bytes:
    img = render_frame(analysis, t=t, fmt=fmt, width=width, scene_override=scene_override)
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()


def render_video(job: Dict[str, Any], job_dir: Path, fmt: str = "16:9", fps: int = 30, progress: Callable[[int,str], None] = None) -> Path:
    analysis_path = job_dir / "analysis" / "analysis.json"
    analysis = json.loads(analysis_path.read_text())
    duration = float(analysis.get("duration") or 0)
    if duration <= 0:
        raise RuntimeError("Invalid duration")

    ffmpeg = _get_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg not found. Install ffmpeg or ensure imageio-ffmpeg is available.")

    W, H = (1080, 1920) if fmt == "9:16" else (1920, 1080)
    out_dir = job_dir / "render"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"visualizer_{fmt.replace(':','x')}_{fps}fps.mp4"
    audio_path = job["original_path"]

    total_frames = max(1, int(math.ceil(duration * fps)))

    cmd = [
        ffmpeg, "-y",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}",
        "-r", str(fps),
        "-i", "-",
        "-i", audio_path,
        "-map", "0:v:0",
        "-map", "1:a:0?",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-shortest",
        "-movflags", "+faststart",
        str(out_path),
    ]

    if progress:
        progress(1, "Starting ffmpeg encoder...")

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    try:
        for i in range(total_frames):
            t = i / fps
            img = render_frame(analysis, t=t, fmt=fmt)
            frame = np.array(img.convert("RGB"), dtype=np.uint8)
            proc.stdin.write(frame.tobytes())
            if i % max(1, fps // 2) == 0:
                pct = int((i / total_frames) * 95)
                if progress:
                    progress(pct, f"Rendering frame {i+1}/{total_frames} ({_fmt_time(t)}/{_fmt_time(duration)})")
        if proc.stdin:
            proc.stdin.close()
        # wait for ffmpeg
        stderr = b""
        if proc.stderr:
            stderr = proc.stderr.read()
        ret = proc.wait(timeout=300)
        if ret != 0:
            err = stderr.decode(errors='ignore')[-2000:]
            raise RuntimeError(f"ffmpeg failed (code {ret}): {err}")
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        raise

    if progress:
        progress(100, "Render complete")
    return out_path
