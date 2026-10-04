"""Sample unique original sessions and fix their Poisson arrival times."""

import argparse
from collections import Counter
import hashlib
import importlib.util
import json
from pathlib import Path
import random
import statistics

ROOT = Path(__file__).resolve().parents[1]
CHAT_REVISION = "192ab2185289094fc556ec8ce5ce1e8e587154ca"
AGENT_REVISION = "04e8940f5b6736a7ce8d22224fe2f2af74163ed2"


def schedule(rows, rate, seed):
    """Fix session arrivals; subsequent turns still wait for response completion."""
    if rate <= 0:
        raise ValueError("Session arrival rate must be positive")
    rng = random.Random(seed)
    keys = sorted({(r["app"], r["session"]) for r in rows})
    rng.shuffle(keys)
    at = 0.0
    starts = {}
    for key in keys:
        at += rng.expovariate(rate)
        starts[key] = at
    for row in rows:
        row["session_start_s"] = starts[row["app"], row["session"]]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chat-sessions", type=int, default=200)
    parser.add_argument("--agent-sessions", type=int, default=400)
    parser.add_argument("--turns", type=int, default=10)
    parser.add_argument("--max-model-len", type=int, default=16384)
    parser.add_argument("--session-rate", type=float, default=1.0)
    parser.add_argument("--seed", type=int, default=20261004)
    args = parser.parse_args()
    assert min(args.chat_sessions, args.agent_sessions, args.turns) > 0
    assert not args.output.exists(), "Never overwrite measured inputs"

    from datasets import Dataset
    from huggingface_hub import hf_hub_download, snapshot_download
    from transformers import AutoTokenizer

    spec = importlib.util.spec_from_file_location(
        "workload_dataset",
        ROOT.parent / "002_workload_characteristics/scripts/dataset.py",
    )
    dataset = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dataset)
    tokenizer = AutoTokenizer.from_pretrained(str(args.model), local_files_only=True)
    assert tokenizer.chat_template
    chat_file = hf_hub_download(
        dataset.CHAT_REPO,
        dataset.CHAT_FILE,
        repo_type="dataset",
        revision=CHAT_REVISION,
    )
    agent_dir = snapshot_download(
        dataset.AGENT_DATASET,
        repo_type="dataset",
        revision=AGENT_REVISION,
        allow_patterns=["*.parquet"],
    )
    candidates = {
        "chat": Dataset.from_list(json.loads(Path(chat_file).read_text())),
        "agent": Dataset.from_parquet(
            [str(p) for p in sorted(Path(agent_dir).glob("data/*.parquet"))]
        ),
    }
    rows, selected = [], []
    rejected = {app: Counter() for app in candidates}
    for app, count in (("chat", args.chat_sessions), ("agent", args.agent_sessions)):
        normalizer = (
            dataset._normalize_chat if app == "chat" else dataset._normalize_agent
        )
        settings = dict(
            count=args.turns,
            min_turns=args.turns,
            max_turns=args.turns,
            min_steps=args.turns - 1,
            max_steps=1_000_000,
            turns_per_session=args.turns,
            max_prompt_chars=1_000_000_000,
            progress=False,
        )
        seen = set()
        for source_index in random.Random(args.seed).sample(
            range(len(candidates[app])), len(candidates[app])
        ):
            raw = candidates[app][source_index]
            if app == "chat" and not all(
                msg.get("from") == ("human" if k % 2 == 0 else "gpt")
                for k, msg in enumerate(raw.get("conversations", [])[: args.turns * 2])
            ):
                rejected[app]["invalid_roles"] += 1
                continue
            records = normalizer([raw], settings)
            if len(records) != args.turns:
                rejected[app]["insufficient_turns_or_invalid_history"] += 1
                continue
            fingerprint = hashlib.sha256(
                json.dumps(
                    [(r["messages"], r["output_text"]) for r in records],
                    sort_keys=True,
                    ensure_ascii=False,
                ).encode()
            ).hexdigest()
            if fingerprint in seen:
                rejected[app]["duplicate_session"] += 1
                continue
            session = f"{app}_{source_index}"
            prepared = []
            for turn, r in enumerate(records, 1):
                tokens = tokenizer.apply_chat_template(
                    r["messages"],
                    tokenize=True,
                    add_generation_prompt=True,
                    return_dict=False,
                )
                output_length = max(
                    1,
                    len(
                        tokenizer.encode(
                            r["output_text"],
                            add_special_tokens=False,
                        )
                    ),
                )
                if len(tokens) + output_length > args.max_model_len:
                    break
                prepared.append(
                    dict(
                        app=app,
                        session=session,
                        turn=turn,
                        request_id=f"{session}_turn_{turn}",
                        messages=r["messages"],
                        reference_output=r["output_text"],
                        tokens=tokens,
                        max_tokens=output_length,
                    )
                )
            if len(prepared) != args.turns:
                rejected[app]["context_limit"] += 1
                continue
            seen.add(fingerprint)
            selected.append(
                dict(
                    app=app,
                    source_index=source_index,
                    session=session,
                    sha256=fingerprint,
                )
            )
            rows.extend(prepared)
            if len(seen) % 25 == 0:
                print(app, len(seen), "/", count, flush=True)
            if len(seen) == count:
                break
        if len(seen) != count:
            raise ValueError(
                f"Only {len(seen)} qualifying unique {app} sessions; need {count}"
            )
    schedule(rows, args.session_rate, args.seed + 1)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(rows, ensure_ascii=False, separators=(",", ":")))
    manifest = dict(
        model=str(args.model.resolve()),
        seed=args.seed,
        source_revisions={"chat": CHAT_REVISION, "agent": AGENT_REVISION},
        session_arrivals=dict(
            distribution="exponential interarrival",
            rate=args.session_rate,
            seed=args.seed + 1,
        ),
        think_seconds={"chat": 20, "agent": 1},
        turns_per_session=args.turns,
        max_model_len=args.max_model_len,
        selection="Random original rows without replacement; first N turns; whole-session context filter; no truncation",
        selected=selected,
        rejected=rejected,
        trace_sha256=hashlib.sha256(args.output.read_bytes()).hexdigest(),
        stats={
            app: dict(
                requests=sum(r["app"] == app for r in rows),
                prompt_mean=statistics.mean(
                    len(r["tokens"]) for r in rows if r["app"] == app
                ),
                output_mean=statistics.mean(
                    r["max_tokens"] for r in rows if r["app"] == app
                ),
                max_total_tokens=max(
                    len(r["tokens"]) + r["max_tokens"] for r in rows if r["app"] == app
                ),
            )
            for app in ("chat", "agent")
        },
    )
    args.output.with_suffix(".selection.json").write_text(
        json.dumps(manifest, indent=2)
    )
    print(json.dumps(manifest["stats"], indent=2), flush=True)


if __name__ == "__main__":
    main()
