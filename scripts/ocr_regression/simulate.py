"""Simulate a game rendered at another 16:9 resolution: shrink a historical 1920x1080 frame to that size,
then enlarge it back to 1920x1080 with MaaFramework's own screenshot resize (cv::INTER_AREA, long side 1920).

Set OCR_REGRESSION_SCALE=1280x720 for pages.py / equipment.py; unset means the frame is used as captured."""
import os

import cv2

SCALE = os.environ.get('OCR_REGRESSION_SCALE', '').strip()


def size(spec=SCALE):
    if not spec:
        return None
    w, h = (int(v) for v in spec.lower().split('x'))
    return w, h


def degrade(img, spec=SCALE):
    target = size(spec)
    if img is None or target is None or target == (img.shape[1], img.shape[0]):
        return img
    small = cv2.resize(img, target, interpolation=cv2.INTER_AREA)
    return cv2.resize(small, (img.shape[1], img.shape[0]), interpolation=cv2.INTER_AREA)
