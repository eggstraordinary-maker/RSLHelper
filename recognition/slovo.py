"""Build the Slovo 360p manifest from the published archive and annotations."""

import argparse
import ast
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import re
from zipfile import ZipFile

SOURCE = "https://github.com/hukenovs/slovo"
ARCHIVE = "https://rndml-team-cv.obs.ru-moscow-1.hc.sbercloud.ru/datasets/slovo/slovo_full360.zip"
CSV_SHA = "cfd46290de657436adefa0a89c403bdb682ff03776d48bcb656b2795601da7b7"
INDEX_SHA = "0f2b452a98e1d123e4abb5b03b01ca726269fae95227778444ccaf0a9b4ddf19"
LABEL_SHA = "0190d361ff6ce76d10920899bba1327785389b499aeb15c4e85456ea36d77118"
BACKGROUND = 1000


def checked_bytes(path: Path, expected: str) -> bytes:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Unexpected SHA-256 for {path.name}")
    return data


def load_labels(path: Path) -> list[str]:
    # The published constants.py is data. Never import or execute a downloaded module.
    source = checked_bytes(path, LABEL_SHA).decode("utf-8")
    mapping = ast.literal_eval(source.split("=", 1)[1].strip())
    labels = [mapping[i] for i in range(BACKGROUND + 1)]
    if len(set(labels)) != len(labels) or labels[BACKGROUND] != "---":
        raise ValueError("Invalid Slovo vocabulary")
    return labels


def archive_index(archive: ZipFile, rows: list[dict]) -> dict:
    entries = [entry for entry in archive.infolist() if entry.filename.endswith(".mp4")]
    names = {entry.filename for entry in entries}
    expected = {
        ("train/" if row["train"] == "True" else "test/") + row["attachment_id"] + ".mp4"
        for row in rows
    }
    if names != expected or len(entries) != len(rows):
        raise ValueError("Archive paths do not match annotations")
    return {Path(e.filename).stem: [e.CRC, e.file_size] for e in entries}


def build_manifest(rows: list[dict], labels: list[str], index: dict, seen: set[str]) -> dict:
    ids = {r["attachment_id"] for r in rows}
    if len(ids) != len(rows) or ids != set(index) or not seen <= ids:
        raise ValueError("Duplicate or unmatched attachment IDs")
    classes = {name: i for i, name in enumerate(labels)}
    classes["no_event"] = classes.pop("---")
    training = {r["user_id"] for r in rows if r["train"] == "True"}
    original_test = {r["user_id"] for r in rows if r["train"] == "False"}
    # Previously inspected performers stay out of the blind test, even on other clips.
    reserved = {r["user_id"] for r in rows if r["attachment_id"] in seen}
    eligible = original_test - training - reserved
    order = sorted(eligible, key=lambda uid: hashlib.sha256(uid.encode()).digest())
    validation = reserved | set(order[::2])
    fingerprints = Counter(tuple(value) for value in index.values())
    counts = Counter()
    partitions = {key: [] for key in ("train", "validation", "test")}
    signers = {key: set() for key in partitions}
    for row in sorted(rows, key=lambda r: r["attachment_id"]):
        key, uid = row["attachment_id"], row["user_id"]
        if (row["train"] not in ("True", "False") or not uid
                or not re.fullmatch(r"(?:no)?[0-9a-f-]{36}", key) or row["text"] not in classes):
            raise ValueError("Invalid annotation")
        begin, end, length = int(row["begin"]), int(row["end"]), float(row["length"])
        if not length.is_integer() or not 0 <= begin < end <= length:
            counts["invalid_interval"] += 1
            continue
        if fingerprints[tuple(index[key])] > 1:
            counts["duplicate_crc_size"] += 1
            continue
        if row["train"] == "True":
            split = "train"
        elif uid in training:
            counts["train_signer"] += 1
            continue
        else:
            split = "validation" if uid in validation else "test"
        signers[split].add(uid)
        partitions[split].append({
            "id": key, "class_id": classes[row["text"]], "begin": begin, "end": end,
            "length": int(length), "crc32": index[key][0], "size": index[key][1],
            "seen": key in seen,
        })
    if any(not group for group in signers.values()):
        raise ValueError("Empty partition")
    if len(set.union(*signers.values())) != sum(map(len, signers.values())):
        raise ValueError("Signer leakage")
    summary = {
        "original_overlap": len(training & original_test),
        "excluded": dict(counts),
        "splits": {
            name: {"clips": len(group), "performers": len(signers[name]),
                   "classes": len({r["class_id"] for r in group})}
            for name, group in partitions.items()
        },
    }
    return {"summary": summary, "splits": partitions, "labels": labels}


def prepare(annotations: Path, constants: Path, archive: Path, seen: set[str]) -> dict:
    text = checked_bytes(annotations, CSV_SHA).decode("utf-8-sig")
    rows = list(csv.DictReader(text.splitlines(), delimiter="\t"))
    if archive.suffix == ".json":
        index = json.loads(archive.read_text(encoding="utf-8"))
    else:
        with ZipFile(archive) as source:
            index = archive_index(source, rows)
    fingerprint = hashlib.sha256(json.dumps(index, sort_keys=True, separators=(",", ":")).encode())
    if fingerprint.hexdigest() != INDEX_SHA:
        raise ValueError("Wrong Slovo 360p archive version")
    result = build_manifest(rows, load_labels(constants), index, seen)
    result["source"] = {
        "dataset": "Slovo 360p", "url": ARCHIVE, "annotations_sha256": CSV_SHA,
        "index_sha256": INDEX_SHA, "labels_sha256": LABEL_SHA,
        "license": SOURCE + "/blob/main/license/en_us.pdf",
        "usage": "Local model evaluation. Review attribution and sharing terms before distribution.",
        "split": "v1: original train, exclusive test performers ordered by SHA-256, even ranks validate",
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("annotations", type=Path)
    parser.add_argument("constants", type=Path, help="Original Slovo constants.py")
    parser.add_argument("archive", type=Path, help="slovo_full360.zip or its verified index JSON")
    parser.add_argument("output", type=Path)
    parser.add_argument("--seen", type=Path, help="JSON array of previously inspected attachment_id records")
    args = parser.parse_args()
    seen = set()
    if args.seen:
        seen = {row["attachment_id"] for row in json.loads(args.seen.read_text(encoding="utf-8"))}
    manifest = prepare(args.annotations, args.constants, args.archive, seen)
    with args.output.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(manifest, out, ensure_ascii=False, sort_keys=True)
    print(json.dumps(manifest["summary"], indent=2))


if __name__ == "__main__":
    main()
