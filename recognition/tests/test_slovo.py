import io
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from recognition.slovo import archive_index, build_manifest, load_labels


def record(i, signer, train=False):
    return dict(attachment_id=f"{i:036d}", user_id=signer, train=str(train),
                text="мир", begin="2", end="61", length="76.0")


class SlovoTests(unittest.TestCase):
    def setUp(self):
        self.rows = [record(1, "a", True), record(2, "a"), record(3, "b"),
                     record(4, "b"), record(5, "c"), record(6, "d")]

    def split(self, rows, index=None):
        if index is None:
            index = {r["attachment_id"]: [int(r["attachment_id"]), 128] for r in rows}
        return build_manifest(rows, ["мир", "---"], index, {self.rows[2]["attachment_id"]})

    def test_signers_are_disjoint_and_seen_signer_is_not_tested(self):
        data = self.split(self.rows)
        self.assertEqual(data, self.split(self.rows[::-1]))
        self.assertEqual(data["summary"]["excluded"], {"train_signer": 1})
        self.assertEqual(data["summary"]["original_overlap"], 1)
        self.assertEqual([len(data["splits"][s]) for s in ("train", "validation", "test")], [1, 3, 1])
        self.assertTrue({3, 4} <= {int(x["id"]) for x in data["splits"]["validation"]})
        self.assertNotIn("user_id", str(data))

    def test_bad_interval_and_both_copies_are_quarantined(self):
        rows = self.rows + [record(7, "e", True), record(8, "f", True), record(9, "g", True)]
        rows[-1]["end"] = "80"
        index = {r["attachment_id"]: [i, 1] for i, r in enumerate(rows)}
        index[rows[-2]["attachment_id"]] = index[rows[-3]["attachment_id"]]
        self.assertEqual(self.split(rows, index)["summary"]["excluded"],
                         {"invalid_interval": 1, "duplicate_crc_size": 2, "train_signer": 1})

    def test_duplicate_id_unknown_label_and_missing_index_are_errors(self):
        for rows in [self.rows + [self.rows[0]], self.rows + [dict(record(7, "g"), text="other")]]:
            with self.assertRaises(ValueError):
                self.split(rows)
        with self.assertRaises(ValueError):
            self.split(self.rows, {})

    def test_wrong_archive_folder_or_modified_label_map_rejected(self):
        with ZipFile(io.BytesIO(), "w") as archive:
            archive.writestr("test/" + self.rows[0]["attachment_id"] + ".mp4", b"v")
            with self.assertRaises(ValueError):
                archive_index(archive, self.rows[:1])
        with patch.object(Path, "read_bytes", return_value=b"classes = {}"):
            with self.assertRaises(ValueError):
                load_labels(Path("bad"))
