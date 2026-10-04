"""Retokenize the fixed validation conversations for a chosen model."""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def prepare(model, output, max_model_len):
    from transformers import AutoTokenizer

    assert not output.exists(), (
        "Choose a new output trace; never overwrite a measured input."
    )
    selection = json.loads((ROOT / "configs/selection.json").read_text())
    source = (
        ROOT.parent / "002_workload_characteristics/workloads/tokenized_workloads.jsonl"
    )
    assert hashlib.sha256(source.read_bytes()).hexdigest() == selection["source_sha256"]
    rows = json.loads((ROOT / "results/cpu_validation/trace.json").read_text())
    selected = {(r["app"], r["session"]) for r in rows}
    assert selected == {tuple(s) for s in selection["selected_sessions"]}
    assert not selected.intersection(map(tuple, selection["excluded_sessions"]))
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
    output.write_text(json.dumps(rows, indent=2))
    print(
        f"{len(rows)} requests, {len(selected)} sessions; sha256={hashlib.sha256(output.read_bytes()).hexdigest()}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-model-len", type=int, default=8192)
    args = parser.parse_args()
    prepare(args.model, args.output, args.max_model_len)
