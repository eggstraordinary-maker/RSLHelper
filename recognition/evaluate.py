"""Evaluate the pinned Slovo model on annotated, untrimmed 360p clips."""

import argparse
import hashlib
import json
from pathlib import Path
import re
from time import perf_counter
from zlib import crc32

import cv2

from recognition.mvit import MViT, PREPROCESSING, SHA256, WINDOW, Prediction, preprocess
from recognition.slovo import BACKGROUND, CSV_SHA, INDEX_SHA, LABEL_SHA


def select(rows, gestures, backgrounds):
    eligible = [r for r in rows if r["length"] >= WINDOW and not r["seen"]]
    result = []
    for background, count in [(True, backgrounds), (False, gestures)]:
        candidates = sorted((r for r in eligible if (r["class_id"] == BACKGROUND) == background),
                            key=lambda r: r["id"])
        if not 0 < count <= len(candidates):
            raise ValueError("Insufficient eligible clips or invalid quota")
        result.extend(candidates[:count])
    return result


def read_window(path, row):
    # Reproduce the upstream demo interval, sampled at indices 1, 3, ..., 63.
    center = (row["begin"] + row["end"]) // 2
    start = max(0, min(row["length"] - WINDOW, center - WINDOW // 2))
    capture = cv2.VideoCapture(str(path))
    try:
        prepared = []
        for i in range(start + WINDOW):
            ok, frame = capture.read()
            if not ok:
                raise ValueError("Truncated or unreadable Slovo clip")
            if i >= start and (i - start) % 2:
                prepared.append(preprocess(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)))
        return prepared
    finally:
        capture.release()


def metrics(pairs: list[tuple[int, Prediction]], threshold: float) -> dict:
    positives = [(y, p) for y, p in pairs if y != BACKGROUND]
    negatives = [p for y, p in pairs if y == BACKGROUND]
    if not positives or not negatives:
        raise ValueError("Both gestures and background are required")
    accepted = [(y, p) for y, p in positives if p.status(threshold) == "recognized"]
    return {
        "gestures": len(positives), "backgrounds": len(negatives),
        "raw_top1": sum(y == p.index for y, p in positives),
        "raw_top5": sum(y in p.top5 for y, p in positives),
        "correct_accepted": sum(y == p.index for y, p in accepted),
        "rejected_gestures": len(positives) - len(accepted),
        "false_accepts": sum(p.status(threshold) == "recognized" for p in negatives),
    }


def calibrate(validation):
    # Equal weight to correct gesture recognition and background rejection.
    # On a tie, prefer the lower threshold to avoid additional rejections.
    def utility(threshold):
        m = metrics(validation, threshold)
        return m["correct_accepted"] * m["backgrounds"] - m["false_accepts"] * m["gestures"]

    return max((n / 20 for n in range(21)), key=utility)


def evaluate(model, manifest, directory, gestures, backgrounds):
    source = manifest["source"]
    if (source["annotations_sha256"] != CSV_SHA or source["index_sha256"] != INDEX_SHA
            or source["labels_sha256"] != LABEL_SHA or manifest["labels"] != model.labels):
        raise ValueError("Unmatched data version")
    used = set()
    report = {"model_sha256": SHA256, "preprocessing": PREPROCESSING}
    for split in ("validation", "test"):
        pairs, details = [], []
        for row in select(manifest["splits"][split], gestures, backgrounds):
            if (not re.fullmatch(r"(?:no)?[0-9a-f-]{36}", row["id"])
                    or not 0 <= row["class_id"] <= BACKGROUND
                    or not 0 <= row["begin"] < row["end"] <= row["length"] <= 302):
                raise ValueError("Invalid Slovo annotation")
            path = directory / (row["id"] + ".mp4")
            if not path.is_file() or path.stat().st_size != row["size"]:
                raise ValueError("Missing or incomplete Slovo clip")
            raw = path.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            if len(raw) != row["size"] or crc32(raw) != row["crc32"] or digest in used:
                raise ValueError("Corrupt or duplicate clip")
            used.add(digest)
            frames = read_window(path, row)
            started = perf_counter()
            result = model.predict(frames)
            pairs.append((row["class_id"], result))
            details.append({"id": row["id"], "sha256": digest, "truth": row["class_id"],
                            "top5": result.top5, "score": result.score,
                            "inference_seconds": round(perf_counter() - started, 4)})
        if split == "validation":
            report["threshold"] = calibrate(pairs)
        report[split] = {"raw": metrics(pairs, 0), "filtered": metrics(pairs, report["threshold"]),
                         "clips": details}
        print(split, report["threshold"], report[split]["filtered"], flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("model", "constants", "manifest", "clips", "output"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--gestures", type=int, default=13)
    parser.add_argument("--backgrounds", type=int, default=3)
    args = parser.parse_args()
    cv2.setNumThreads(1)
    data = args.manifest.read_bytes()
    report = evaluate(MViT(args.model, args.constants), json.loads(data), args.clips,
                      args.gestures, args.backgrounds)
    report["manifest_sha256"] = hashlib.sha256(data).hexdigest()
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2)


if __name__ == "__main__":
    main()
