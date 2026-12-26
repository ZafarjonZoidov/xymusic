import io
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def _font(size: int):
    for name in [
        "DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans.ttf",
        "Arial.ttf",
    ]:
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    return ImageFont.load_default()


def _mono(size: int):
    for name in [
        "DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/TTF/DejaVuSansMono.ttf",
        "/usr/share/fonts/dejavu/DejaVuSansMono.ttf",
    ]:
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            continue
    return _font(size)


COLORS = {
    "drums": (59, 130, 246),    # #3B82F6
    "bass": (168, 85, 247),     # #A855F7
    "vocals": (6, 182, 212),    # #06B6D4
    "other": (16, 185, 129),    # #10B981
    "combined": (248, 250, 252),
    "original": (148, 163, 184),
}
BG = (10, 15, 28)
PANEL = (15, 23, 42)
GRID = (40, 55, 80)
AXIS = (180, 198, 225)
TEXT = (226, 232, 240)
MUTED = (148, 163, 184)
ACCENT = (99, 102, 241)


def _lerp(a, b, t):
    return a + (b - a) * t


def _get_series(analysis: Dict[str, Any], name: str) -> Dict[str, Any]:
    if name == "combined":
        return analysis["combined"]
    if name == "original":
        return analysis["original"]
    return analysis["stems"][name]


def _window_samples(series: Dict[str, Any], t: float, window: float, x_range: float) -> List[Tuple[float, float]]:
    """Return points (x, y) in Cartesian coords for the visible time window.
    x is mapped so that current time t is at x=0? No - better map time window to [-X,+X].
    We'll show a window centered at t: [t-window/2, t+window/2] mapped to [-x_range, +x_range].
    y is signed amplitude in [-y_range, +y_range] (normalized).
    """
    wave = series.get("waveform") or []
    times = series.get("times") or []
    n = len(wave)
    if n < 2 or not times:
        return []
    duration = float(times[-1]) if times[-1] > 0 else 1.0
    # window centered on t
    t0 = t - window / 2
    t1 = t + window / 2
    # clamp to duration (but keep window size)
    if t0 < 0:
        t1 -= t0
        t0 = 0
    if t1 > duration:
        t0 -= (t1 - duration)
        t1 = duration
    if t0 < 0:
        t0 = 0
    # find indices
    # times are evenly spaced
    total = duration
    i0 = int(max(0, min(n - 2, (t0 / total) * (n - 1))))
    i1 = int(max(i0 + 2, min(n - 1, (t1 / total) * (n - 1))))
    pts = []
    span = (t1 - t0) if (t1 - t0) > 1e-9 else 1.0
    for i in range(i0, i1 + 1):
        tt = times[i]
        x = -x_range + 2 * x_range * ((tt - t0) / span)
        y = float(wave[i])
        pts.append((x, y))
    return pts


def _full_samples(series: Dict[str, Any], x_range: float) -> List[Tuple[float, float]]:
    wave = series.get("waveform") or []
    n = len(wave)
    if n < 2:
        return []
    pts = []
    for i, v in enumerate(wave):
        x = -x_range + 2 * x_range * (i / (n - 1))
        pts.append((x, float(v)))
    return pts


def draw_cartesian_graph(
    draw: ImageDraw.ImageDraw,
    box: Tuple[int, int, int, int],  # left, top, right, bottom
    series_list: List[Dict[str, Any]],
    t: float,
    window: float,
    x_range: float = 10.0,
    y_range: float = 1.0,
    show_full: bool = False,
    title: str = "",
    show_playhead: bool = True,
    playback_x: Optional[float] = None,
):
    """Draw a Cartesian plane with origin at center and plot series."""
    left, top, right, bottom = box
    w = right - left
    h = bottom - top
    cx = left + w // 2
    cy = top + h // 2

    # background
    draw.rectangle([left, top, right, bottom], fill=(12, 18, 34), outline=(45, 60, 90), width=2)

    # margins for labels
    pad_l, pad_r, pad_t, pad_b = 55, 30, 40, 45
    gx0, gy0, gx1, gy1 = left + pad_l, top + pad_t, right - pad_r, bottom - pad_b
    gw, gh = gx1 - gx0, gy1 - gy0
    gcx = (gx0 + gx1) / 2
    gcy = (gy0 + gy1) / 2

    def to_px(x, y):
        # x in [-x_range, x_range], y in [-y_range, y_range]
        px = gcx + (x / x_range) * (gw / 2)
        py = gcy - (y / y_range) * (gh / 2)
        return px, py

    # grid
    # vertical grid lines
    x_ticks = _nice_ticks(-x_range, x_range, 10)
    y_ticks = _nice_ticks(-y_range, y_range, 8)
    for xv in x_ticks:
        px, _ = to_px(xv, 0)
        if gx0 <= px <= gx1:
            draw.line([(px, gy0), (px, gy1)], fill=GRID, width=1)
    for yv in y_ticks:
        _, py = to_px(0, yv)
        if gy0 <= py <= gy1:
            draw.line([(gx0, py), (gx1, py)], fill=GRID, width=1)

    # axes
    # X axis (y=0)
    draw.line([(gx0, gcy), (gx1, gcy)], fill=AXIS, width=2)
    # Y axis (x=0)
    draw.line([(gcx, gy0), (gcx, gy1)], fill=AXIS, width=2)

    # arrowheads
    ah = 8
    # +X
    draw.polygon([(gx1, gcy), (gx1 - ah, gcy - ah/2), (gx1 - ah, gcy + ah/2)], fill=AXIS)
    # -X
    draw.polygon([(gx0, gcy), (gx0 + ah, gcy - ah/2), (gx0 + ah, gcy + ah/2)], fill=AXIS)
    # +Y (top, remember screen y is inverted)
    draw.polygon([(gcx, gy0), (gcx - ah/2, gy0 + ah), (gcx + ah/2, gy0 + ah)], fill=AXIS)
    # -Y
    draw.polygon([(gcx, gy1), (gcx - ah/2, gy1 - ah), (gcx + ah/2, gy1 - ah)], fill=AXIS)

    # tick labels
    font = _font(14)
    small = _font(12)
    for xv in x_ticks:
        px, _ = to_px(xv, 0)
        if gx0 <= px <= gx1:
            label = _fmt_tick(xv)
            bb = draw.textbbox((0, 0), label, font=small)
            tw = bb[2] - bb[0]
            # avoid clutter at origin
            if abs(xv) < 1e-9:
                draw.text((px + 4, gcy + 4), "0", fill=MUTED, font=small)
            else:
                draw.text((px - tw / 2, gcy + 6), label, fill=MUTED, font=small)
    for yv in y_ticks:
        _, py = to_px(0, yv)
        if gy0 <= py <= gy1 and abs(yv) > 1e-9:
            label = _fmt_tick(yv)
            bb = draw.textbbox((0, 0), label, font=small)
            tw = bb[2] - bb[0]
            draw.text((gcx - tw - 8, py - 7), label, fill=MUTED, font=small)

    # axis labels
    draw.text((gx1 - 10, gcy + 10), "t", fill=TEXT, font=font)
    draw.text((gcx + 10, gy0 - 2), "A", fill=TEXT, font=font)
    # quadrant labels (subtle)
    qfont = _font(11)
    draw.text((gcx + gw*0.25, gcy - gh*0.35), "I (+,+)", fill=(70, 85, 110), font=qfont)
    draw.text((gcx - gw*0.35, gcy - gh*0.35), "II (-,+)", fill=(70, 85, 110), font=qfont)
    draw.text((gcx - gw*0.38, gcy + gh*0.25), "III (-,-)", fill=(70, 85, 110), font=qfont)
    draw.text((gcx + gw*0.22, gcy + gh*0.25), "IV (+,-)", fill=(70, 85, 110), font=qfont)

    # origin marker
    ox, oy = to_px(0, 0)
    draw.ellipse([ox-4, oy-4, ox+4, oy+4], outline=(255,255,255), width=1)

    # clip region for plots
    # plot each series
    for s in series_list:
        color = tuple(s.get("color_rgb", (255, 255, 255)))
        alpha_width = s.get("line_width", 2)
        pts = s.get("points") or []
        if len(pts) < 2:
            continue
        xy = []
        for x, y in pts:
            # clamp y to range
            y = max(-y_range, min(y_range, y))
            px, py = to_px(x, y)
            # clamp to graph area
            px = max(gx0, min(gx1, px))
            py = max(gy0, min(gy1, py))
            xy.append((px, py))
        # draw line
        if len(xy) >= 2:
            draw.line(xy, fill=color, width=alpha_width, joint="curve")

    # playhead (vertical line at center representing current time t)
    if show_playhead:
        phx = gcx if playback_x is None else to_px(playback_x, 0)[0]
        draw.line([(phx, gy0), (phx, gy1)], fill=(250, 204, 21), width=2)
        # label
        tlabel = f"t = {t:.2f}s"
        draw.text((phx + 6, gy0 + 4), tlabel, fill=(250, 204, 21), font=small)

    # title
    if title:
        draw.text((left + 12, top + 8), title, fill=TEXT, font=_font(18))

    # range label
    draw.text((right - 220, bottom - 22), f"x∈[-{_fmt_tick(x_range)},{_fmt_tick(x_range)}]  y∈[-{_fmt_tick(y_range)},{_fmt_tick(y_range)}]", fill=(100,116,139), font=_font(11))


def _nice_ticks(lo: float, hi: float, target: int) -> List[float]:
    if hi <= lo:
        return [lo]
    span = hi - lo
    raw = span / max(1, target)
    # nice step
    mag = 10 ** math.floor(math.log10(raw))
    step = mag
    for m in [1, 2, 2.5, 5, 10]:
        if m * mag >= raw:
            step = m * mag
            break
    start = math.ceil(lo / step) * step
    ticks = []
    v = start
    while v <= hi + step * 0.001:
        ticks.append(round(v, 6))
        v += step
    return ticks


def _fmt_tick(v: float) -> str:
    if abs(v - round(v)) < 1e-6:
        return str(int(round(v)))
    return f"{v:.1f}" if abs(v) < 10 else f"{v:.2f}"
