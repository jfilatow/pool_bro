import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))
import strip_reader  # noqa: E402


def build_synthetic_baracuda_image(
    target_indices: dict[str, int],
    lighting_gain: tuple[float, float, float] = (1.06, 0.98, 0.88),
) -> Image.Image:
    """Render a calibrated synthetic Baracuda 6-in-1 chart + plastic strip with a realistic colour cast."""
    w, h = 900, 1000
    # Dark tabletop background
    bg = np.full((h, w, 3), (45, 50, 58), dtype=np.uint8)
    img = Image.fromarray(bg)
    draw = ImageDraw.Draw(img)

    # White reference chart card
    cx0, cy0, cx1, cy1 = 100, 100, 680, 820
    cw, ch = cx1 - cx0, cy1 - cy0
    draw.rectangle([cx0, cy0, cx1, cy1], fill=(242, 242, 242))

    # White plastic test strip to the right of the card, extending below card as a handle
    sx0, sx1 = 720, 775
    draw.rectangle([sx0, cy0 - 10, sx1, cy1 + 110], fill=(240, 240, 240))

    # Distinct synthetic swatch palettes per row (6 rows for Baracuda)
    palettes = {
        "TCl": [(245, 242, 200), (225, 232, 145), (185, 215, 115), (120, 185, 95), (65, 145, 95), (30, 95, 110)],
        "FCl": [(246, 238, 222), (235, 198, 215), (215, 145, 185), (185, 90, 155), (145, 50, 130), (95, 30, 115)],
        "pH":  [(238, 195, 70),  (235, 150, 55),  (228, 105, 55),  (215, 70, 75),  (195, 48, 105), (155, 35, 115)],
        "Alk": [(235, 210, 95),  (195, 205, 90),  (145, 185, 95),  (95, 165, 115), (55, 135, 125), (35, 95, 115)],
        "CyA": [(230, 165, 85),  (218, 125, 75),  (202, 85, 85),   (178, 55, 105), (145, 40, 120)],
        "TH":  [(80, 125, 180),  (105, 105, 175), (135, 85, 160),  (165, 65, 135), (185, 45, 100)],
    }

    charts = strip_reader.load_charts(REPO_ROOT / "config" / "strip_charts.json")
    chart = charts["baracuda"]
    sw_w = cw * chart["swatch_w_rel"]
    sw_h = ch * chart["swatch_h_rel"]

    # Equally spaced pads along strip matching card vertical span
    pad_dy = int(ch * 0.148)
    pad_y0 = cy0 + int(ch * 0.105)
    pad_h = int(pad_dy * 0.42)

    for idx, row in enumerate(chart["rows"]):
        key = row["key"]
        colors = palettes[key]
        y_c = cy0 + ch * row["y_rel"]
        for c_idx, x_rel in enumerate(row["x_rels"]):
            x_c = cx0 + cw * x_rel
            draw.rectangle(
                [int(x_c - sw_w / 2), int(y_c - sw_h / 2), int(x_c + sw_w / 2), int(y_c + sw_h / 2)],
                fill=colors[c_idx],
            )
        # Draw the corresponding test pad on the plastic strip
        py_c = pad_y0 + idx * pad_dy
        pad_color = colors[target_indices[key]]
        draw.rectangle([sx0 + 4, py_c - pad_h // 2, sx1 - 4, py_c + pad_h // 2], fill=pad_color)

    # Apply a uniform warm lighting cast across the whole image to verify illumination invariance
    arr = np.array(img, dtype=np.float32)
    arr[..., 0] *= lighting_gain[0]
    arr[..., 1] *= lighting_gain[1]
    arr[..., 2] *= lighting_gain[2]
    arr = np.clip(arr, 0, 255).astype(np.uint8)
    return Image.fromarray(arr)


class TestStripReader(unittest.TestCase):
    def test_synthetic_calibrated_strip_with_lighting_cast_and_high_ph_warning(self) -> None:
        # Target values: TCl=1.0 (idx 2), FCl=1.0 (idx 2), pH=9.0 (idx 5 -> triggers CyA warning!),
        # Alk=120 (idx 3), CyA=40 (idx 1), TH=250 (idx 2)
        targets = {"TCl": 2, "FCl": 2, "pH": 5, "Alk": 3, "CyA": 1, "TH": 2}
        expected = {"TCl": 1.0, "FCl": 1.0, "pH": 9.0, "Alk": 120.0, "CyA": 40.0, "TH": 250.0}

        img = build_synthetic_baracuda_image(targets)
        with tempfile.TemporaryDirectory() as td:
            in_path = Path(td) / "synthetic_strip.jpg"
            dbg_path = Path(td) / "synthetic_strip_debug.jpg"
            img.save(in_path, quality=95)

            res = strip_reader.analyze_strip(
                str(in_path),
                strip_type="baracuda",
                charts_path=REPO_ROOT / "config" / "strip_charts.json",
                save_debug=True,
                debug_out=str(dbg_path),
            )
            self.assertTrue(dbg_path.exists())
            self.assertEqual(res["detection"]["strip_side"], "right")
            for k, exp_val in expected.items():
                self.assertEqual(res["readings"][k]["nearest_swatch"], exp_val, f"Mismatch on {k}: {res['readings'][k]}")
                self.assertEqual(res["readings"][k]["confidence"], "high")
            # pH 9.0 (> 8.4) must emit CyA unreliability warning
            self.assertTrue(any("CyA" in w for w in res["warnings"]), f"Expected CyA warning, got {res['warnings']}")


if __name__ == "__main__":
    unittest.main()
