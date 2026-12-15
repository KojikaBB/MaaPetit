"""Observe the foreground Star Orders page without sending input."""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

import cv2
import numpy as np

from maapetit.paths import app_root
from .img_types import Frame
from .ort_ctypes import create_ort_session

def publish(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


@lru_cache(maxsize=1)
def reader():
    root = app_root() / "resource/model/ocr"
    model = create_ort_session((root / "rec.onnx").read_bytes())
    if model is None:
        raise RuntimeError("本地文字识别模型不可用")
    alphabet = ["", *(root / "keys.txt").read_text(encoding="utf-8-sig").splitlines(), " "]
    return model, alphabet


def recognize(image: Frame) -> str:
    if image.size == 0:
        return ""
    net, alphabet = reader()
    w = round(48 * image.shape[1] / image.shape[0])
    blob = np.zeros((1, 3, 48, max(320, w)), np.float32)
    blob[0, :, :, :w] = cv2.resize(image, (w, 48)).transpose(2, 0, 1) / 127.5 - 1
    output = net.run(blob)[0]
    sequence = output.argmax(1)
    return str("".join(alphabet[k] for i,k in enumerate(sequence)
                   if 0 < k < len(alphabet) and (i == 0 or sequence[i - 1] != k)
                   and output[i,k] > 0.60).strip())


def order_page(frame: Frame) -> bool:
    return "星订单" in recognize(frame[22:59, 86:176])


def remaining(frame: Frame) -> int | None:
    text = recognize(frame[23:57, 181:333])
    found = re.search(r"订单\s*[:：]?\s*([0-3])\s*$", text)
    return int(found[1]) if found else None


def order_view(frame, scale=1.0):
    """Undo the game's bottom-anchored vertical squeeze for the order panel only."""
    if frame is None or not isinstance(scale, (int, float)) or not 0.75 <= scale < 0.999:
        return frame
    top = round(720 * (1 - scale))
    return cv2.resize(frame[top:], (1280, 720), interpolation=cv2.INTER_LINEAR)
