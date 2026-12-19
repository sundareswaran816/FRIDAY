"""Re-theme the FRIDAY avatar from hot magenta/red to FRIDAY blue.

Deterministic HSV remap of the original artwork: hue, saturation and value are
re-mapped per pixel, so the face, pose, line work and composition are untouched.

Usage:
    python scripts/recolor_avatar.py SOURCE DEST
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance


def rgb_to_hsv(arr: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    mx = arr.max(-1)
    mn = arr.min(-1)
    d = mx - mn
    s = np.where(mx > 1e-6, d / np.maximum(mx, 1e-6), 0.0)
    h = np.zeros_like(mx)
    mask = d > 1e-6
    rm = mask & (mx == r)
    gm = mask & (mx == g) & ~rm
    bm = mask & ~rm & ~gm
    h[rm] = ((g[rm] - b[rm]) / d[rm]) % 6.0
    h[gm] = ((b[gm] - r[gm]) / d[gm]) + 2.0
    h[bm] = ((r[bm] - g[bm]) / d[bm]) + 4.0
    h = (h * 60.0) % 360.0
    return h, s, mx


def hsv_to_rgb(h: np.ndarray, s: np.ndarray, v: np.ndarray) -> np.ndarray:
    h = (h % 360.0) / 60.0
    i = np.floor(h).astype(np.int64) % 6
    f = h - np.floor(h)
    p = v * (1.0 - s)
    q = v * (1.0 - f * s)
    t = v * (1.0 - (1.0 - f) * s)
    r = np.choose(i, [v, q, p, p, t, v])
    g = np.choose(i, [t, v, v, q, p, p])
    b = np.choose(i, [p, p, t, v, v, q])
    return np.stack([r, g, b], axis=-1)


def recolor(src: Path, dst: Path) -> None:
    img = Image.open(src).convert("RGB")
    arr = np.asarray(img).astype(np.float32) / 255.0
    h, s, v = rgb_to_hsv(arr)

    nh = h.copy()
    ns = s.copy()
    nv = v.copy()

    # --- Hot magenta / pink / red-pink (hair, skin, suit, glow) -> cobalt/cyan ---
    mag = (h >= 265.0) & (h < 360.0)
    nh[mag] = np.clip(203.0 + (330.0 - h[mag]) * 0.62, 186.0, 236.0)
    ns[mag] = np.clip(s[mag] * 0.97, 0.0, 1.0)
    nv[mag] = np.clip(v[mag] * 1.02 + 0.005, 0.0, 1.0)

    # --- Warm highlights: orange / yellow / cream (chest panels, shoulder glow) -> glowing cyan-white ---
    warm = (h < 120.0) & (s > 0.05)
    nh[warm] = 188.0 + h[warm] * 0.05
    ns[warm] = np.clip(s[warm] * 0.52, 0.0, 1.0)
    nv[warm] = np.clip(v[warm] * 1.05 + 0.035, 0.0, 1.0)

    # --- Already cool pixels: nudge saturated ones toward the same azure family ---
    cool = (h >= 120.0) & (h < 265.0) & (s > 0.18)
    nh[cool] = 208.0 + (h[cool] - 208.0) * 0.35
    ns[cool] = np.clip(s[cool] * 0.85, 0.0, 1.0)

    # --- Washed-out pixels (line art, background grey): cool tint, a touch darker ---
    grey = s < 0.10
    nh[grey] = 214.0
    ns[grey] = np.clip(s[grey] + 0.20, 0.0, 1.0)
    nv[grey] = v[grey] * 0.88

    out = hsv_to_rgb(nh, ns, nv)
    # Cool colour grade for a cohesive holographic blue
    out[..., 0] *= 0.92
    out[..., 1] *= 0.985
    out[..., 2] *= 1.07
    out = np.clip(out, 0.0, 1.0)

    res = Image.fromarray((out * 255.0 + 0.5).astype(np.uint8), "RGB")
    res = ImageEnhance.Contrast(res).enhance(1.04)
    res = ImageEnhance.Color(res).enhance(1.06)
    dst.parent.mkdir(parents=True, exist_ok=True)
    res.save(dst, "PNG", optimize=True)
    print(f"wrote {dst} ({res.size[0]}x{res.size[1]})")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: recolor_avatar.py SOURCE DEST")
    recolor(Path(sys.argv[1]), Path(sys.argv[2]))
