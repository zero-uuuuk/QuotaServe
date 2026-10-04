"""Pinned Mooncake trace loader and KV capacity assumptions."""

import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "traces"
BLOCK = 512
N = 8
KV_BYTES_PER_TOKEN = 2 * 28 * 8 * 128 * 2
KV_BUDGET_BYTES = 7 * 2**30
CAPACITY_TOKENS = KV_BUDGET_BYTES // KV_BYTES_PER_TOKEN
assert CAPACITY_TOKENS == 65536


def read_requests():
    rows = []
    sources = json.loads((ROOT / "sources.json").read_text())
    for app, source in enumerate(sources["files"]):
        raw = (ROOT / source["file"]).read_bytes()
        assert hashlib.sha256(raw).hexdigest() == source["sha256"]
        for index, line in enumerate(raw.splitlines()):
            r = json.loads(line)
            assert (
                r["input_length"] > 0
                and r["output_length"] >= 0
                and r["timestamp"] >= 0
            )
            assert len(r["hash_ids"]) == math.ceil(r["input_length"] / BLOCK)
            # File-local anonymized IDs must never imply cross-workload reuse.
            blocks = tuple(
                (app, h) for h in r["hash_ids"][: r["input_length"] // BLOCK]
            )
            # Deterministic tie ordering interleaves the two traces without app priority.
            tie = hashlib.sha256(f"{app}:{index}".encode()).digest()
            rows.append(
                (
                    r["timestamp"] / 1000,
                    tie,
                    app,
                    r["input_length"],
                    r["output_length"],
                    blocks,
                )
            )
    return sorted(rows)
