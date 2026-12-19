import os
import tempfile
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from zlib import crc32

import numpy as np

from recognition.evaluate import calibrate, evaluate, metrics, read_window, select
from recognition.mvit import MViT, prediction, Prediction, preprocess
from recognition.slovo import BACKGROUND, CSV_SHA, INDEX_SHA, LABEL_SHA


class MViTTests(unittest.TestCase):
    def test_letterbox_normalizes_rgb_without_stretching(self):
        image = np.full((2, 4, 3), (255, 0, 64), np.uint8)
        x = preprocess(image)
        self.assertEqual(x.shape, (3, 224, 224))
        self.assertEqual(x.dtype, np.float32)
        mean, std = np.array([123.675, 116.28, 103.53]), np.array([58.395, 57.12, 57.375])
        np.testing.assert_allclose(x[:, 55, 0], (114 - mean) / std)
        np.testing.assert_allclose(x[:, 56, 0], ([255, 0, 64] - mean) / std)
        np.testing.assert_allclose(x[:, 168, 0], (114 - mean) / std)
        with self.assertRaises(ValueError):
            preprocess(image.astype(float))

    @patch("recognition.evaluate.cv2.VideoCapture")
    def test_window_samples_odd_frames_and_releases_truncated_video(self, capture):
        reader = capture.return_value
        reader.read.side_effect = [(True, np.full((2, 2, 3), i, np.uint8)) for i in range(70)]
        row = dict(begin=20, end=56, length=70)
        x = read_window("clip", row)
        self.assertEqual(len(x), 32)
        self.assertAlmostEqual(float(x[0][0, 0, 0]), (7 - 123.675) / 58.395, places=5)
        self.assertAlmostEqual(float(x[-1][0, 0, 0]), (69 - 123.675) / 58.395, places=5)
        reader.read.side_effect = [(False, None)]
        with self.assertRaises(ValueError):
            read_window("clip", row)
        self.assertEqual(reader.release.call_count, 2)

    def test_scores_invalid_and_no_event(self):
        out = np.zeros((1, 1001), dtype=np.float32)
        for value in (0, np.nan, np.inf, -1):
            out[0, 0] = value
            with self.assertRaises(ValueError):
                prediction(out)
        out[0, 0], out[0, 1000] = 0.25, 0.75
        self.assertEqual(prediction(out).status(0.9), "no_event")
        out[0, 0], out[0, 1000] = 0.75, 0.25
        self.assertEqual(prediction(out).status(0.75), "recognized")
        self.assertEqual(prediction(out).status(0.8), "unknown")
        with self.assertRaises(ValueError):
            prediction(out).status(float("nan"))

    def test_calibration_balances_rejections_and_correct_predictions(self):
        pairs = [(5, Prediction(5, 0.9, (5,))), (7, Prediction(3, 0.55, (3, 7))),
                 (BACKGROUND, Prediction(1, 0.6, (1,)))]
        threshold = calibrate(pairs)
        self.assertEqual(threshold, 0.65)
        self.assertEqual(metrics(pairs, threshold), {
            "gestures": 2, "backgrounds": 1, "raw_top1": 1, "raw_top5": 2,
            "correct_accepted": 1, "rejected_gestures": 1, "false_accepts": 0,
        })
        with self.assertRaises(ValueError):
            calibrate(pairs[:1])

    def test_selection_does_not_replace_missing_background_or_reuse_seen(self):
        rows = [dict(id=str(i), seen=i == 1, length=64, class_id=BACKGROUND if i == 2 else 1)
                for i in range(1, 4)]
        self.assertEqual(select(rows, 1, 1), rows[1:])
        with self.assertRaises(ValueError):
            select(rows, 2, 1)

    @patch("recognition.evaluate.read_window", return_value=[])
    def test_evaluation_rejects_repeated_content_across_partitions(self, read):
        model = Mock(labels=["a"])
        model.predict.return_value = Prediction(0, 0.6, (0,))
        source = dict(annotations_sha256=CSV_SHA, index_sha256=INDEX_SHA, labels_sha256=LABEL_SHA)
        with tempfile.TemporaryDirectory() as temp:
            rows = []
            for i, data in enumerate((b"a", b"b", b"a", b"c")):
                key = f"{i:036d}"
                (Path(temp) / (key + ".mp4")).write_bytes(data)
                rows.append(dict(id=key, class_id=BACKGROUND if i % 2 == 0 else 0,
                                 size=1, crc32=crc32(data), length=64, begin=1, end=50, seen=False))
            manifest = dict(source=source, labels=model.labels,
                            splits=dict(validation=rows[:2], test=rows[2:]))
            with self.assertRaisesRegex(ValueError, "duplicate"):
                evaluate(model, manifest, Path(temp), 1, 1)
            self.assertEqual(read.call_count, 2)

    @patch("recognition.mvit.load_labels", return_value=[])
    @patch("recognition.mvit.ort.InferenceSession")
    def test_bad_checksum_prevents_loading(self, session, labels):
        with self.assertRaises(ValueError):
            MViT(Path(__file__), Path("unused"))
        session.assert_not_called()

    @unittest.skipUnless(os.getenv("RSL_MVIT_GOLDEN") == "1", "requires pinned local Slovo files")
    def test_reference_family_clip(self):
        model = MViT(Path("/mvit.onnx"), Path("/data/classes.txt"))
        frames = read_window("/data/71bd152c-fec9-4252-9862-5c07cbf73f66.mp4",
                             dict(begin=20, end=55, length=97))
        result = model.predict(frames)
        self.assertEqual(result.index, 516)
        self.assertEqual(model.labels[result.index], "семья")
