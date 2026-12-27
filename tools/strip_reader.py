#!/usr/bin/env python3
"""Deterministic pool test-strip colour reader using CIE Lab + CIEDE2000 against in-photo reference swatches.

Supports Baracuda 6-in-1, AquaChek 4-in-1, and any custom chart defined in config/strip_charts.json.
Compares each strip pad against the printed chart swatches IN THE SAME PHOTO so ambient lighting
and camera white-balance differences cancel out.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageOps

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CHARTS_PATH = REPO_ROOT / "config" / "strip_charts.json"

FALLBACK_CHARTS: Dict[str, Dict[str, Any]] = {
    "baracuda": {
        "name": "Baracuda 6-in-1",
        "swatch_w_rel": 0.088,
        "swatch_h_rel": 0.062,
        "rows": [
            {"key": "TCl", "label": "Total Chlorine (ppm)", "y_rel": 0.095, "values": [0.0, 0.5, 1.0, 3.0, 5.0, 10.0], "x_rels": [0.245, 0.372, 0.500, 0.625, 0.752, 0.878]},
            {"key": "FCl", "label": "Free Chlorine (ppm)", "y_rel": 0.222, "values": [0.0, 0.5, 1.0, 3.0, 5.0, 10.0], "x_rels": [0.245, 0.372, 0.500, 0.625, 0.752, 0.878]},
            {"key": "pH",  "label": "pH", "y_rel": 0.395, "values": [6.2, 6.8, 7.2, 7.8, 8.4, 9.0], "x_rels": [0.252, 0.378, 0.504, 0.628, 0.754, 0.880]},
            {"key": "Alk", "label": "Total Alkalinity (ppm)", "y_rel": 0.558, "values": [0.0, 40.0, 80.0, 120.0, 180.0, 240.0], "x_rels": [0.258, 0.382, 0.508, 0.632, 0.756, 0.882]},
            {"key": "CyA", "label": "Cyanuric Acid (ppm)", "y_rel": 0.692, "values": [0.0, 40.0, 100.0, 150.0, 250.0], "x_rels": [0.262, 0.386, 0.510, 0.634, 0.758]},
            {"key": "TH",  "label": "Total Hardness (ppm)", "y_rel": 0.858, "values": [0.0, 100.0, 250.0, 450.0, 800.0], "x_rels": [0.268, 0.392, 0.516, 0.640, 0.764]},
        ],
    },
    "aquachek": {
        "name": "AquaChek 4-in-1",
        "swatch_w_rel": 0.110,
        "swatch_h_rel": 0.085,
        "rows": [
            {"key": "pH",  "label": "pH", "y_rel": 0.355, "values": [6.2, 6.8, 7.2, 7.8, 8.4], "x_rels": [0.220, 0.365, 0.510, 0.655, 0.790]},
            {"key": "FCl", "label": "Free Chlorine (ppm)", "y_rel": 0.515, "values": [0.0, 0.5, 1.0, 3.0, 5.0, 10.0], "x_rels": [0.095, 0.255, 0.425, 0.585, 0.745, 0.895]},
            {"key": "TA",  "label": "Total Alkalinity (ppm)", "y_rel": 0.665, "values": [0.0, 40.0, 80.0, 120.0, 180.0, 240.0], "x_rels": [0.075, 0.240, 0.415, 0.585, 0.755, 0.905]},
            {"key": "CyA", "label": "Stabilizer / CYA (ppm)", "y_rel": 0.810, "values": [0.0, 40.0, 100.0, 150.0, 300.0], "x_rels": [0.110, 0.300, 0.500, 0.695, 0.875]},
        ],
    },
}


def load_charts(charts_path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Load strip chart schemas from config/strip_charts.json (falling back to built-ins)."""
    candidates = []
    if charts_path is not None:
        candidates.append(charts_path)
    env_p = os.environ.get("POOL_AGENT_STRIP_CHARTS")
    if env_p:
        candidates.append(Path(env_p))
    candidates.append(Path.cwd() / "config" / "strip_charts.json")
    candidates.append(DEFAULT_CHARTS_PATH)

    for p in candidates:
        if p.exists():
            with open(p, "r", encoding="utf-8") as f:
                raw = json.load(f)
            return {k: v for k, v in raw.items() if not k.startswith("_") and isinstance(v, dict)}
    return FALLBACK_CHARTS


def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """Convert sRGB array (..., 3) in [0, 255] to CIE Lab (D65)."""
    arr = np.asarray(rgb, dtype=np.float64) / 255.0
    mask = arr > 0.04045
    lin = np.where(mask, ((arr + 0.055) / 1.055) ** 2.4, arr / 12.92)

    r, g, b = lin[..., 0], lin[..., 1], lin[..., 2]
    x = (r * 0.4124564 + g * 0.3575761 + b * 0.1804375) / 0.95047
    y = (r * 0.2126729 + g * 0.7151522 + b * 0.0721750) / 1.00000
    z = (r * 0.0193339 + g * 0.1191920 + b * 0.9503041) / 1.08883

    eps = 216.0 / 24389.0
    kappa = 24389.0 / 27.0

    def f(t: np.ndarray) -> np.ndarray:
        return np.where(t > eps, np.cbrt(t), (kappa * t + 16.0) / 116.0)

    fx, fy, fz = f(x), f(y), f(z)
    L = 116.0 * fy - 16.0
    a = 500.0 * (fx - fy)
    b_ch = 200.0 * (fy - fz)
    return np.stack([L, a, b_ch], axis=-1)


def delta_e_2000(lab1: Tuple[float, float, float], lab2: Tuple[float, float, float], kL: float = 1.8) -> float:
    """Exact CIEDE2000 colour difference between two CIE Lab colours."""
    L1, a1, b1 = lab1
    L2, a2, b2 = lab2

    avg_L = (L1 + L2) / 2.0
    C1 = math.hypot(a1, b1)
    C2 = math.hypot(a2, b2)
    avg_C = (C1 + C2) / 2.0

    G = 0.5 * (1.0 - math.sqrt((avg_C ** 7) / (avg_C ** 7 + 25.0 ** 7)))
    a1p = (1.0 + G) * a1
    a2p = (1.0 + G) * a2
    C1p = math.hypot(a1p, b1)
    C2p = math.hypot(a2p, b2)
    avg_Cp = (C1p + C2p) / 2.0

    def hp(ap: float, bp: float) -> float:
        if ap == 0.0 and bp == 0.0:
            return 0.0
        ang = math.degrees(math.atan2(bp, ap))
        return ang + 360.0 if ang < 0.0 else ang

    h1p = hp(a1p, b1)
    h2p = hp(a2p, b2)

    dLp = L2 - L1
    dCp = C2p - C1p

    if C1p * C2p == 0.0:
        dhp = 0.0
    else:
        diff = h2p - h1p
        if abs(diff) <= 180.0:
            dhp = diff
        elif diff > 180.0:
            dhp = diff - 360.0
        else:
            dhp = diff + 360.0

    dHp = 2.0 * math.sqrt(C1p * C2p) * math.sin(math.radians(dhp / 2.0))

    if C1p * C2p == 0.0:
        avg_hp = h1p + h2p
    else:
        if abs(h1p - h2p) <= 180.0:
            avg_hp = (h1p + h2p) / 2.0
        elif (h1p + h2p) < 360.0:
            avg_hp = (h1p + h2p + 360.0) / 2.0
        else:
            avg_hp = (h1p + h2p - 360.0) / 2.0

    T = (
        1.0
        - 0.17 * math.cos(math.radians(avg_hp - 30.0))
        + 0.24 * math.cos(math.radians(2.0 * avg_hp))
        + 0.32 * math.cos(math.radians(3.0 * avg_hp + 6.0))
        - 0.20 * math.cos(math.radians(4.0 * avg_hp - 63.0))
    )

    d_ro = 30.0 * math.exp(-(((avg_hp - 275.0) / 25.0) ** 2))
    R_C = 2.0 * math.sqrt((avg_Cp ** 7) / (avg_Cp ** 7 + 25.0 ** 7))
    S_L = 1.0 + (0.015 * ((avg_L - 50.0) ** 2)) / math.sqrt(20.0 + ((avg_L - 50.0) ** 2))
    S_C = 1.0 + 0.045 * avg_Cp
    S_H = 1.0 + 0.015 * avg_Cp * T
    R_T = -math.sin(math.radians(2.0 * d_ro)) * R_C

    term_L = dLp / (kL * S_L)
    term_C = dCp / S_C
    term_H = dHp / S_H
    return math.sqrt(term_L ** 2 + term_C ** 2 + term_H ** 2 + R_T * term_C * term_H)


def sample_patch_lab(
    img_rgb: np.ndarray,
    box: Tuple[int, int, int, int],
    inner_frac: float = 0.5,
) -> Tuple[Tuple[float, float, float], Tuple[float, float, float]]:
    """Sample inner fraction of a rectangle, trimming specular highlights/shadows (20th-80th pct luminance)."""
    h, w, _ = img_rgb.shape
    x0, y0, x1, y1 = box
    bw = max(4, x1 - x0)
    bh = max(4, y1 - y0)
    mx = int(bw * (1.0 - inner_frac) / 2.0)
    my = int(bh * (1.0 - inner_frac) / 2.0)
    sx0 = max(0, min(w - 2, x0 + mx))
    sy0 = max(0, min(h - 2, y0 + my))
    sx1 = max(sx0 + 2, min(w, x1 - mx))
    sy1 = max(sy0 + 2, min(h, y1 - my))

    patch = img_rgb[sy0:sy1, sx0:sx1].reshape(-1, 3).astype(np.float64)
    lum = 0.299 * patch[:, 0] + 0.587 * patch[:, 1] + 0.114 * patch[:, 2]
    lo, hi = np.percentile(lum, [20, 80])
    keep = (lum >= lo) & (lum <= hi)
    trimmed = patch[keep] if np.any(keep) else patch
    med_rgb = np.median(trimmed, axis=0)
    med_lab = srgb_to_lab(med_rgb)
    return (float(med_lab[0]), float(med_lab[1]), float(med_lab[2])), (float(med_rgb[0]), float(med_rgb[1]), float(med_rgb[2]))


def white_paper_mask(img_rgb: np.ndarray) -> np.ndarray:
    """Identify bright neutral-white pixels (chart card & plastic strip), tolerant of lighting gradients."""
    r = img_rgb[..., 0].astype(np.float32)
    g = img_rgb[..., 1].astype(np.float32)
    b = img_rgb[..., 2].astype(np.float32)
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    sat = np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b)
    p90 = float(np.percentile(lum, 90))
    lum_thr = max(115.0, p90 * 0.62)
    return (lum >= lum_thr) & (sat <= 48.0)


def largest_contiguous_run(mask_1d: np.ndarray) -> Tuple[int, int]:
    """Return (start, end) of the longest True run in a 1D boolean array."""
    best_s, best_e = 0, 0
    s = -1
    for i, val in enumerate(mask_1d):
        if val and s < 0:
            s = i
        elif not val and s >= 0:
            if (i - s) > (best_e - best_s):
                best_s, best_e = s, i
            s = -1
    if s >= 0 and (len(mask_1d) - s) > (best_e - best_s):
        best_s, best_e = s, len(mask_1d)
    return best_s, best_e


def detect_card_and_strip(img_rgb: np.ndarray) -> Dict[str, Any]:
    """Detect white reference chart card bounding box and strip position (left or right of card)."""
    h, w, _ = img_rgb.shape
    wmask = white_paper_mask(img_rgb)

    row_frac = wmask.mean(axis=1)
    cy0, cy1 = largest_contiguous_run(row_frac >= 0.16)
    if (cy1 - cy0) < h * 0.30:
        cy0, cy1 = largest_contiguous_run(row_frac >= 0.12)

    below_y0 = min(h - 1, cy1 + int(h * 0.02))
    below_y1 = min(h, cy1 + int(h * 0.12))
    strip_side: Optional[str] = None
    sx0, sx1 = 0, 0

    if below_y1 > below_y0 + 5:
        below_col = wmask[below_y0:below_y1, :].mean(axis=0)
        bs0, bs1 = largest_contiguous_run(below_col >= 0.45)
        if (bs1 - bs0) >= w * 0.025 and (bs1 - bs0) <= w * 0.15:
            sx0, sx1 = bs0, bs1
            strip_side = "left" if (bs0 + bs1) / 2.0 < w * 0.5 else "right"

    card_col = wmask[cy0:cy1, :].mean(axis=0)
    if strip_side is not None:
        card_col_clean = card_col.copy()
        pad_excl = max(3, int(w * 0.008))
        card_col_clean[max(0, sx0 - pad_excl):min(w, sx1 + pad_excl)] = 0.0
        cx0, cx1 = largest_contiguous_run(card_col_clean >= 0.25)
    else:
        cx0, cx1 = largest_contiguous_run(card_col >= 0.25)
        left_band = wmask[cy0:cy1, max(0, cx0 - int(w * 0.10)):cx0].mean() if cx0 > 10 else 0.0
        right_band = wmask[cy0:cy1, cx1:min(w, cx1 + int(w * 0.10))].mean() if cx1 < w - 10 else 0.0
        if right_band >= left_band:
            strip_side = "right"
            sx0, sx1 = cx1 + 2, min(w, cx1 + int((cx1 - cx0) * 0.10))
        else:
            strip_side = "left"
            sx0, sx1 = max(0, cx0 - int((cx1 - cx0) * 0.10)), cx0 - 2

    cw = cx1 - cx0
    ch = cy1 - cy0
    if ch > 0 and (cw / ch) < 0.73:
        expected_w = int(ch * 0.765)
        if strip_side == "left":
            cx0 = max(0, cx1 - expected_w)
        elif strip_side == "right":
            cx1 = min(w, cx0 + expected_w)
        cw = cx1 - cx0

    return {
        "card_box": (int(cx0), int(cy0), int(cx1), int(cy1)),
        "strip_side": strip_side,
        "strip_x_band": (int(sx0), int(sx1)),
        "card_w": int(cw),
        "card_h": int(ch),
    }


def refine_swatch_box(
    img_rgb: np.ndarray,
    est_cx: float,
    est_cy: float,
    sw: float,
    sh: float,
    card_white_lab: Tuple[float, float, float],
) -> Tuple[int, int, int, int]:
    """Locally refine a swatch center to lock onto the printed colour square."""
    h, w, _ = img_rgb.shape
    search_r = max(4, int(min(sw, sh) * 0.45))
    rx0 = max(0, int(est_cx - sw * 0.85))
    ry0 = max(0, int(est_cy - sh * 0.85))
    rx1 = min(w, int(est_cx + sw * 0.85))
    ry1 = min(h, int(est_cy + sh * 0.85))
    if rx1 <= rx0 + 4 or ry1 <= ry0 + 4:
        return (int(est_cx - sw / 2), int(est_cy - sh / 2), int(est_cx + sw / 2), int(est_cy + sh / 2))

    region = img_rgb[ry0:ry1, rx0:rx1]
    reg_lab = srgb_to_lab(region)
    d_white = np.sqrt(
        (reg_lab[..., 0] - card_white_lab[0]) ** 2
        + (reg_lab[..., 1] - card_white_lab[1]) ** 2
        + (reg_lab[..., 2] - card_white_lab[2]) ** 2
    )
    not_black_text = reg_lab[..., 0] > 38.0
    swatch_mask = (d_white > 7.5) & not_black_text

    bw = max(6, int(sw * 0.72))
    bh = max(6, int(sh * 0.72))
    best_score = -1e9
    best_cx, best_cy = est_cx, est_cy

    step = max(2, search_r // 6)
    for dy in range(-search_r, search_r + 1, step):
        for dx in range(-search_r, search_r + 1, step):
            cx = int(est_cx + dx) - rx0
            cy = int(est_cy + dy) - ry0
            x0, x1 = cx - bw // 2, cx + bw // 2
            y0, y1 = cy - bh // 2, cy + bh // 2
            if x0 < 0 or y0 < 0 or x1 > region.shape[1] or y1 > region.shape[0]:
                continue
            sub_mask = swatch_mask[y0:y1, x0:x1]
            fill = float(sub_mask.mean())
            if fill < 0.45:
                continue
            sub_lab = reg_lab[y0:y1, x0:x1]
            std_pen = float(sub_lab[..., 0].std() + sub_lab[..., 1].std() + sub_lab[..., 2].std())
            dist_pen = math.hypot(dx, dy) * 0.15
            score = fill * 100.0 - std_pen * 1.5 - dist_pen
            if score > best_score:
                best_score = score
                best_cx = est_cx + dx
                best_cy = est_cy + dy

    return (
        int(best_cx - sw / 2.0),
        int(best_cy - sh / 2.0),
        int(best_cx + sw / 2.0),
        int(best_cy + sh / 2.0),
    )


def detect_strip_pads(
    img_rgb: np.ndarray,
    card_box: Tuple[int, int, int, int],
    strip_x_band: Tuple[int, int],
    num_pads: int,
) -> List[Tuple[int, int, int, int]]:
    """Detect N equally spaced test pads along the plastic strip using 1D template matching."""
    h, w, _ = img_rgb.shape
    cx0, cy0, cx1, cy1 = card_box
    ch = cy1 - cy0
    sx0, sx1 = strip_x_band
    sw = max(12, sx1 - sx0)

    ix0 = max(0, sx0 + int(sw * 0.22))
    ix1 = min(w, sx1 - int(sw * 0.22))
    if ix1 <= ix0 + 4:
        ix0, ix1 = max(0, sx0), min(w, sx1)

    y_scan0 = max(0, cy0 - int(ch * 0.05))
    y_scan1 = min(h, cy1 + int(ch * 0.12))
    strip_slice = img_rgb[y_scan0:y_scan1, ix0:ix1]
    strip_lab = srgb_to_lab(strip_slice)

    row_lab = np.median(strip_lab, axis=1)
    chroma = np.hypot(row_lab[:, 1], row_lab[:, 2])
    bright_neutral = (row_lab[:, 0] > np.percentile(row_lab[:, 0], 65)) & (chroma < np.percentile(chroma, 45))
    plastic_lab = np.median(row_lab[bright_neutral], axis=0) if np.any(bright_neutral) else np.array([85.0, 0.0, 0.0])

    d_plastic = np.sqrt(
        (row_lab[:, 0] - plastic_lab[0]) ** 2
        + (row_lab[:, 1] - plastic_lab[1]) ** 2
        + (row_lab[:, 2] - plastic_lab[2]) ** 2
    )
    pad_signal = np.clip(d_plastic, 0.0, 35.0)

    if num_pads == 6:
        dy_min, dy_max = int(ch * 0.125), int(ch * 0.175)
        pad_h_frac = 0.42
    else:
        dy_min, dy_max = int(ch * 0.14), int(ch * 0.25)
        pad_h_frac = 0.42

    best_score = -1e9
    best_y0 = 0
    best_dy = (dy_min + dy_max) // 2
    n_rows = len(pad_signal)
    ps = np.concatenate([[0.0], np.cumsum(pad_signal)])

    def win_mean(c: int, half: int) -> float:
        a = max(0, c - half)
        b = min(n_rows, c + half)
        return float((ps[b] - ps[a]) / max(1, b - a))

    for dy in range(dy_min, dy_max + 1, 2):
        half_pad = max(3, int(dy * pad_h_frac * 0.5))
        half_gap = max(2, int(dy * 0.16))
        max_y0 = n_rows - int((num_pads - 1) * dy) - half_pad - 1
        min_y0 = half_pad + 1
        for y0 in range(min_y0, max(min_y0 + 1, max_y0), 2):
            pad_vals = [win_mean(y0 + k * dy, half_pad) for k in range(num_pads)]
            gap_vals = [win_mean(y0 + int((k + 0.5) * dy), half_gap) for k in range(num_pads - 1)]
            handle_y = y0 + int((num_pads - 0.35) * dy)
            handle_pen = win_mean(handle_y, half_gap) if handle_y + half_gap < n_rows else 0.0
            score = sum(pad_vals) - 1.45 * sum(gap_vals) - 0.8 * handle_pen
            if score > best_score:
                best_score = score
                best_y0 = y0
                best_dy = dy

    pad_boxes: List[Tuple[int, int, int, int]] = []
    pad_h = max(10, int(best_dy * 0.44))
    pad_w = max(10, int(sw * 0.72))

    for k in range(num_pads):
        py_c = y_scan0 + best_y0 + k * best_dy
        gap_y = min(h - 4, py_c + int(best_dy * 0.50))
        search_x0 = max(0, sx0 - int(sw * 0.6))
        search_x1 = min(w, sx1 + int(sw * 0.6))
        gap_strip = img_rgb[max(0, gap_y - 3):min(h, gap_y + 4), search_x0:search_x1]
        if gap_strip.size > 0:
            g_lum = 0.299 * gap_strip[..., 0] + 0.587 * gap_strip[..., 1] + 0.114 * gap_strip[..., 2]
            col_lum = g_lum.mean(axis=0)
            thr = max(120.0, float(np.percentile(col_lum, 80)) * 0.85)
            rs0, rs1 = largest_contiguous_run(col_lum >= thr)
            if (rs1 - rs0) >= sw * 0.5 and (rs1 - rs0) <= sw * 1.6:
                px_c = search_x0 + (rs0 + rs1) / 2.0
            else:
                px_c = (sx0 + sx1) / 2.0
        else:
            px_c = (sx0 + sx1) / 2.0

        pad_boxes.append((
            int(px_c - pad_w / 2.0),
            int(py_c - pad_h / 2.0),
            int(px_c + pad_w / 2.0),
            int(py_c + pad_h / 2.0),
        ))

    return pad_boxes


def match_pad_to_swatches(
    pad_lab: Tuple[float, float, float],
    swatch_labs: List[Tuple[float, float, float]],
    values: List[float],
) -> Dict[str, Any]:
    """Match pad Lab to row swatches via CIEDE2000 and compute Lab-space projection interpolation."""
    des = [delta_e_2000(pad_lab, s_lab) for s_lab in swatch_labs]
    best_i = int(np.argmin(des))
    best_de = des[best_i]

    neighbours = []
    if best_i > 0:
        neighbours.append(best_i - 1)
    if best_i < len(values) - 1:
        neighbours.append(best_i + 1)

    interp_val = values[best_i]
    second_i = best_i
    second_de = best_de

    if neighbours:
        second_i = min(neighbours, key=lambda idx: des[idx])
        second_de = des[second_i]

        p = np.array(pad_lab, dtype=np.float64)
        a = np.array(swatch_labs[best_i], dtype=np.float64)
        b = np.array(swatch_labs[second_i], dtype=np.float64)
        ab = b - a
        denom = float(np.dot(ab, ab))
        if denom > 1e-6:
            t = max(0.0, min(1.0, float(np.dot(p - a, ab) / denom)))
            if t > 0.15 and second_de < best_de * 2.2 + 4.0:
                interp_val = values[best_i] + t * (values[second_i] - values[best_i])

    if best_de <= 6.5:
        confidence = "high"
    elif best_de <= 12.0:
        confidence = "medium"
    else:
        confidence = "low"

    return {
        "nearest_swatch": values[best_i],
        "interpolated_value": round(float(interp_val), 2),
        "second_swatch": values[second_i],
        "delta_e_best": round(float(best_de), 2),
        "delta_e_second": round(float(second_de), 2),
        "all_delta_e": [round(float(d), 2) for d in des],
        "confidence": confidence,
    }


def analyze_strip(
    image_path: str,
    strip_type: str = "baracuda",
    charts_path: Optional[Path] = None,
    roi_override: Optional[Dict[str, Any]] = None,
    save_debug: bool = True,
    debug_out: Optional[str] = None,
) -> Dict[str, Any]:
    """Run deterministic test-strip colour reading and optionally write an annotated debug image."""
    p = Path(image_path)
    if not p.exists():
        raise FileNotFoundError(f"Image not found: {image_path}")

    charts = load_charts(charts_path)
    chart_key = strip_type.lower()
    if chart_key == "auto":
        chart_key = "baracuda" if "baracuda" in charts else next(iter(charts.keys()))
    if chart_key not in charts:
        raise ValueError(f"Unsupported strip type: {strip_type}. Choose from {list(charts.keys())}")
    chart = charts[chart_key]

    pil_img = ImageOps.exif_transpose(Image.open(p)).convert("RGB")
    img_rgb = np.array(pil_img)
    h, w, _ = img_rgb.shape

    if roi_override and "card_box" in roi_override:
        cx0, cy0, cx1, cy1 = roi_override["card_box"]
        strip_side = roi_override.get("strip_side", "right")
        sx0, sx1 = roi_override.get("strip_x_band", (cx1 + 5, min(w, cx1 + int((cx1 - cx0) * 0.1))))
        det = {
            "card_box": (int(cx0), int(cy0), int(cx1), int(cy1)),
            "strip_side": strip_side,
            "strip_x_band": (int(sx0), int(sx1)),
            "card_w": int(cx1 - cx0),
            "card_h": int(cy1 - cy0),
        }
    else:
        det = detect_card_and_strip(img_rgb)

    cx0, cy0, cx1, cy1 = det["card_box"]
    cw, ch = det["card_w"], det["card_h"]

    margin_box = (cx0 + int(cw * 0.15), cy0 + int(ch * 0.01), cx0 + int(cw * 0.85), cy0 + int(ch * 0.04))
    card_white_lab, _ = sample_patch_lab(img_rgb, margin_box, inner_frac=0.8)

    if roi_override and "pad_boxes" in roi_override:
        pad_boxes = [tuple(map(int, b)) for b in roi_override["pad_boxes"]]
    else:
        pad_boxes = detect_strip_pads(img_rgb, det["card_box"], det["strip_x_band"], len(chart["rows"]))

    readings: Dict[str, Any] = {}
    debug_swatches: List[Tuple[Tuple[int, int, int, int], str, bool]] = []
    sw_w = cw * chart["swatch_w_rel"]
    sw_h = ch * chart["swatch_h_rel"]

    for row_idx, row in enumerate(chart["rows"]):
        y_est = cy0 + ch * row["y_rel"]
        swatch_labs = []
        swatch_boxes = []
        for x_rel in row["x_rels"]:
            x_est = cx0 + cw * x_rel
            sbox = refine_swatch_box(img_rgb, x_est, y_est, sw_w, sw_h, card_white_lab)
            slab, _ = sample_patch_lab(img_rgb, sbox, inner_frac=0.50)
            swatch_labs.append(slab)
            swatch_boxes.append(sbox)

        pbox = pad_boxes[row_idx]
        pad_lab, pad_rgb = sample_patch_lab(img_rgb, pbox, inner_frac=0.50)
        match = match_pad_to_swatches(pad_lab, swatch_labs, row["values"])

        best_idx = row["values"].index(match["nearest_swatch"])
        for col_idx, sbox in enumerate(swatch_boxes):
            debug_swatches.append((sbox, f"{row['values'][col_idx]:g}", col_idx == best_idx))

        readings[row["key"]] = {
            "label": row["label"],
            **match,
            "pad_lab": [round(x, 2) for x in pad_lab],
            "pad_rgb": [round(x, 1) for x in pad_rgb],
            "pad_box": list(pbox),
        }

    warnings: List[str] = []
    ph_val = readings.get("pH", {}).get("interpolated_value")
    if ph_val is not None and (ph_val > 8.4 or ph_val < 7.0):
        warnings.append(
            f"pH is {ph_val:.2f} (outside 7.0-8.4): CyA test-strip reading is unreliable per standard test-strip chemistry."
        )
    fcl_val = readings.get("FCl", {}).get("nearest_swatch")
    if fcl_val is not None and fcl_val >= 10.0:
        warnings.append("Very high Free Chlorine (>=10 ppm): pH pad may read falsely high/violet.")
    low_conf = [k for k, v in readings.items() if v["confidence"] == "low"]
    if low_conf:
        warnings.append(f"Low colour-match confidence (Delta-E > 12) on: {', '.join(low_conf)} - inspect debug image.")

    debug_path_str: Optional[str] = None
    if save_debug:
        out_path = Path(debug_out) if debug_out else (p.parent / f"{p.stem}_debug.jpg")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        dbg = pil_img.copy()
        draw = ImageDraw.Draw(dbg)

        draw.rectangle([cx0, cy0, cx1, cy1], outline=(0, 120, 255), width=4)
        for sbox, _val_lbl, is_best in debug_swatches:
            color = (255, 220, 0) if is_best else (0, 200, 80)
            width = 5 if is_best else 2
            draw.rectangle(list(sbox), outline=color, width=width)
            bw = sbox[2] - sbox[0]
            bh = sbox[3] - sbox[1]
            draw.rectangle(
                [sbox[0] + bw // 4, sbox[1] + bh // 4, sbox[2] - bw // 4, sbox[3] - bh // 4],
                outline=(255, 255, 255),
                width=1,
            )

        for row in chart["rows"]:
            r = readings[row["key"]]
            pbox = r["pad_box"]
            draw.rectangle(pbox, outline=(0, 240, 255), width=4)
            bw = pbox[2] - pbox[0]
            bh = pbox[3] - pbox[1]
            draw.rectangle(
                [pbox[0] + bw // 4, pbox[1] + bh // 4, pbox[2] - bw // 4, pbox[3] - bh // 4],
                outline=(255, 60, 60),
                width=2,
            )
            tag = f"{row['key']}:{r['interpolated_value']} (dE={r['delta_e_best']})"
            tx = max(4, pbox[0] - 130) if det["strip_side"] == "right" else min(w - 150, pbox[2] + 6)
            ty = max(4, pbox[1])
            draw.rectangle([tx - 2, ty - 2, tx + len(tag) * 7 + 4, ty + 14], fill=(0, 0, 0))
            draw.text((tx, ty), tag, fill=(255, 255, 0))

        dbg.save(out_path, quality=90)
        debug_path_str = str(out_path)

    return {
        "image": str(p),
        "image_size": [w, h],
        "strip_type": chart_key,
        "chart_name": chart["name"],
        "detection": {
            "card_box": list(det["card_box"]),
            "strip_side": det["strip_side"],
            "strip_x_band": list(det["strip_x_band"]),
        },
        "readings": readings,
        "warnings": warnings,
        "debug_image": debug_path_str,
    }


def format_human(res: Dict[str, Any]) -> str:
    lines = [
        f"Test Strip Read ({res['chart_name']}) - {Path(res['image']).name}",
        f"Strip side: {res['detection']['strip_side']} | Debug image: {res['debug_image']}",
    ]
    for k, r in res["readings"].items():
        lines.append(
            f"  - {k:4s}: nearest={r['nearest_swatch']:<5g} | interp={r['interpolated_value']:<6g} "
            f"| dE2000={r['delta_e_best']:<5.2f} ({r['confidence']})"
        )
    if res["warnings"]:
        lines.append("Warnings:")
        for w in res["warnings"]:
            lines.append(f"  ! {w}")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministic CIE Lab + CIEDE2000 pool test-strip colour reader")
    parser.add_argument("image", help="Path to test strip photo")
    parser.add_argument("--strip-type", default="baracuda", help="Chart key from strip_charts.json (e.g. baracuda, aquachek, auto)")
    parser.add_argument("--charts-config", type=str, default=None, help="Path to strip_charts.json")
    parser.add_argument("--roi-json", type=str, default=None, help="Optional JSON file with manual card_box/pad_boxes override")
    parser.add_argument("--no-debug", action="store_true", help="Do not save annotated debug image")
    parser.add_argument("--debug-out", type=str, default=None, help="Custom path for annotated debug image")
    parser.add_argument("--human", action="store_true", help="Print human-readable summary")
    args = parser.parse_args()

    roi = None
    if args.roi_json:
        with open(args.roi_json, "r", encoding="utf-8") as f:
            roi = json.load(f)

    result = analyze_strip(
        args.image,
        strip_type=args.strip_type,
        charts_path=Path(args.charts_config) if args.charts_config else None,
        roi_override=roi,
        save_debug=not args.no_debug,
        debug_out=args.debug_out,
    )
    if args.human:
        print(format_human(result))
    else:
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
