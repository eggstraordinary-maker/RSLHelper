"""CPU inference shared by the Slovo evaluator and the recognition service."""

from dataclasses import dataclass
import hashlib
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort

from recognition.slovo import BACKGROUND, load_labels

SHA256 = "3414b1cca3619ba9a92994c261505d14361657fcc7a66f5a13696de526bc4975"
VERSION = "mvit32-2-" + SHA256[:12]
PREPROCESSING = "slovo-rgb-letterbox-224-step2-v1"
FRAMES = 32
WINDOW = 2 * FRAMES
SIDE = 224
SHAPE = (1, 1, 3, FRAMES, SIDE, SIDE)


def preprocess(rgb: np.ndarray) -> np.ndarray:
    if rgb.dtype != np.uint8 or rgb.ndim != 3 or rgb.shape[2] != 3 or not rgb.size:
        raise ValueError("Expected uint8 RGB image")
    h, w = rgb.shape[:2]
    scale = SIDE / max(h, w)
    width, height = max(1, round(w * scale)), max(1, round(h * scale))
    resized = cv2.resize(rgb, (width, height), interpolation=cv2.INTER_LINEAR)
    x, y = (SIDE - width) // 2, (SIDE - height) // 2
    padded = cv2.copyMakeBorder(resized, y, SIDE - y - height, x, SIDE - x - width,
                                cv2.BORDER_CONSTANT, value=(114, 114, 114))
    normalized = (padded - [123.675, 116.28, 103.53]) / [58.395, 57.12, 57.375]
    return normalized.transpose(2, 0, 1).astype(np.float32)


@dataclass(frozen=True)
class Prediction:
    index: int
    score: float
    top5: tuple[int, ...]

    def status(self, threshold: float) -> str:
        if not 0 <= threshold <= 1:
            raise ValueError("Invalid threshold")
        if self.index == BACKGROUND:
            return "no_event"
        return "recognized" if self.score >= threshold else "unknown"


def prediction(output: np.ndarray) -> Prediction:
    if (output.shape != (1, BACKGROUND + 1) or output.dtype != np.float32
            or not np.isfinite(output).all() or output.min() < 0 or output.max() > 1
            or abs(output.sum(dtype=np.float64) - 1) > 1e-5):
        raise ValueError("Invalid MViT output")
    scores = output[0]
    top = tuple(int(i) for i in np.argsort(-scores, kind="stable")[:5])
    return Prediction(top[0], float(scores[top[0]]), top)


class MViT:
    def __init__(self, path: Path, labels: Path):
        self.labels = load_labels(labels)
        with path.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != SHA256:
                raise ValueError("Unexpected MViT checksum")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
        options.log_severity_level = 3
        self.session = ort.InferenceSession(str(path), sess_options=options,
                                            providers=["CPUExecutionProvider"])
        inputs = [(x.name, x.type, tuple(x.shape)) for x in self.session.get_inputs()]
        outputs = [(x.name, x.type, tuple(x.shape)) for x in self.session.get_outputs()]
        if inputs != [("input", "tensor(float)", SHAPE)] or outputs != [
            ("output", "tensor(float)", (1, BACKGROUND + 1))
        ]:
            raise ValueError("Unexpected MViT contract")

    def predict(self, frames: list[np.ndarray]) -> Prediction:
        if len(frames) != FRAMES:
            raise ValueError("Expected 32 prepared frames")
        tensor = np.stack(frames, axis=1)[None, None]
        if tensor.shape != SHAPE or tensor.dtype != np.float32:
            raise ValueError("Invalid input tensor")
        result, = self.session.run(["output"], {"input": tensor})
        return prediction(result)
