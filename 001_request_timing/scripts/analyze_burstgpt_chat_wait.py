"""Summarize Chat wait from response completion to the next BurstGPT request."""

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import json
import math
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs/burstgpt_chat_wait.yaml"
OUT = ROOT / "results/burstgpt"


def main(path, output):
    config = yaml.safe_load(CONFIG.read_text())
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    if digest != config["sha256"]:
        raise ValueError("BurstGPT CSV SHA-256 does not match the configured input")

    sessions = defaultdict(list)
    with path.open(newline="") as file:
        for row in csv.DictReader(file):
            if row["Log Type"] != "Conversation log":
                continue
            session = row["Session ID"].strip()
            if session.lower() in ("", "nan", "none", "null"):
                continue
            timestamp = float(row["Timestamp"])
            try:
                elapsed = float(row["Elapsed time"])
                valid = (
                    math.isfinite(timestamp)
                    and math.isfinite(elapsed)
                    and elapsed >= 0
                    and int(row["Response tokens"]) > 0
                )
            except (ValueError, TypeError):
                elapsed, valid = 0, False
            sessions[session].append((timestamp, elapsed, valid, row["Model"]))

    gaps = []
    for rows in sessions.values():
        rows.sort(key=lambda row: row[0])
        times = Counter(row[0] for row in rows)
        latest_completion = -math.inf
        for previous, current in zip(rows, rows[1:]):
            submitted, elapsed, valid, model = previous
            next_submission, _, next_valid, next_model = current
            completion = submitted + elapsed
            latest_completion = max(latest_completion, completion if valid else submitted)
            if (
                valid
                and next_valid
                and model == next_model
                and times[submitted] == times[next_submission] == 1
                and next_submission >= latest_completion
            ):
                gaps.append(next_submission - completion)

    count = len(gaps)
    expected = config["expected_request_pairs"]
    if not count or count != expected:
        raise ValueError(f"Expected {expected} BurstGPT request pairs, found {count}")
    gaps.sort()
    summary = {
        "gap": {
            "n": count,
            "p50_s": gaps[math.ceil(count * 50 / 100) - 1],
            "p90_s": gaps[math.ceil(count * 90 / 100) - 1],
        }
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "chat_wait_summary.json").write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path, help="Path to BurstGPT_3.csv")
    parser.add_argument("--output-dir", type=Path, default=OUT)
    args = parser.parse_args()
    main(args.csv, args.output_dir)
