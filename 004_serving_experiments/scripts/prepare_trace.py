"""Retokenize the fixed validation conversations for a chosen model."""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def prepare(model, output, max_model_len, source):
    from transformers import AutoTokenizer

    assert not output.exists(), (
        "Choose a new output trace; never overwrite a measured input."
    )
    rows = json.loads(source.read_text())
    selected = {(r["app"], r["session"]) for r in rows}
    tokenizer = AutoTokenizer.from_pretrained(str(model), local_files_only=True)
    assert tokenizer.chat_template
    for row in rows:
        row["tokens"] = tokenizer.apply_chat_template(
            row["messages"],
            tokenize=True,
            add_generation_prompt=True,
            return_dict=False,
        )
        row["max_tokens"] = max(
            1, len(tokenizer.encode(row["reference_output"], add_special_tokens=False))
        )
        assert len(row["tokens"]) + row["max_tokens"] <= max_model_len, row[
            "request_id"
        ]
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")))
    output.with_suffix(".selection.json").write_text(
        json.dumps(
            {
                "source": str(source.resolve()),
                "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                "model": str(model.resolve()),
                "trace_sha256": hashlib.sha256(output.read_bytes()).hexdigest(),
                "selection": "Retokenized all source sessions; arrivals and turns unchanged",
            },
            indent=2,
        )
        + "\n"
    )
    print(
        f"{len(rows)} requests, {len(selected)} sessions; sha256={hashlib.sha256(output.read_bytes()).hexdigest()}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-model-len", type=int, default=16384)
    parser.add_argument(
        "--trace", type=Path, default=ROOT / "workloads/gpu_180sessions_10turns.json"
    )
    args = parser.parse_args()
    prepare(args.model, args.output, args.max_model_len, args.trace)
