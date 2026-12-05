"""Brightness-tolerant colour measures for UI states (claim buttons, tabs, badges).

Fixed RGB floors (r,g>180) were calibrated on one machine; darker, gamma-shifted or PrintWindow captures
push the same yellow below them. Hue and saturation survive those changes (2026-10-29 replay with
.85/.70 darkening, gamma 1.3, wash-out, -30% saturation and 1366-wide blur)."""


def hue_mask(crop, hues, s_min=150, v_min=150):
    """Pixels whose OpenCV hue (0-180) lies in any (lo, hi) range with saturation/value floors."""
    import cv2
    import numpy as np
    if crop is None or crop.size == 0:
        return np.zeros((0, 0), bool)
    hsv = cv2.cvtColor(np.clip(crop, 0, 255).astype(np.uint8), cv2.COLOR_BGR2HSV)
    h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    inside = np.zeros(h.shape, bool)
    for lo, hi in hues:
        inside |= (h >= lo) & (h <= hi)
    return inside & (s >= s_min) & (v >= v_min)


def hue_share(crop, hues, s_min=150, v_min=150):
    import numpy as np
    mask = hue_mask(crop, hues, s_min, v_min)
    return float(np.mean(mask)) if mask.size else 0.0


def label_contrast(crop):
    """Spread between the label strokes and the bar behind them (brightest channel, p95 - p5)."""
    import numpy as np
    if crop is None or crop.size == 0:
        return 0
    bright = np.asarray(crop).max(axis=2)
    return int(np.percentile(bright, 95) - np.percentile(bright, 5))
