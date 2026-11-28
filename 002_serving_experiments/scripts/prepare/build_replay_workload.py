"""Sample, tokenize, and schedule ShareGPT and Terminal-Bench sessions for replay."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random
import statistics

from experiment_config import SAMPLING_CONFIG, VLLM_CONFIG, WORKSPACE, digest, load_yaml

from .normalize_session_histories import sharegpt_turns, terminalbench_turns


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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--config", type=Path, default=SAMPLING_CONFIG)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--chat-sessions", type=int)
    parser.add_argument("--agent-sessions", type=int)
    parser.add_argument("--turns", type=int)
    parser.add_argument("--max-model-len", type=int)
    parser.add_argument("--session-rate", type=float)
    parser.add_argument("--seed", type=int)
    args = parser.parse_args(argv)
    config = load_yaml(args.config)
    chat, agent = config["chat"], config["agent"]
    defaults = {
        **config,
        "chat_sessions": chat["sessions"],
        "agent_sessions": agent["sessions"],
    }
    for key in (
        "chat_sessions", "agent_sessions", "turns", "max_model_len", "session_rate", "seed"
    ):
        if getattr(args, key) is None:
            setattr(args, key, defaults[key])
    if args.model is None:
        args.model = WORKSPACE / load_yaml(VLLM_CONFIG)["model"]
    assert min(args.chat_sessions, args.agent_sessions, args.turns) > 0
    assert not args.output.exists(), "Never overwrite measured inputs"

    from datasets import Dataset
    from huggingface_hub import hf_hub_download, snapshot_download
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(str(args.model), local_files_only=True)
    assert tokenizer.chat_template
    chat_file = hf_hub_download(
        chat["repo"],
        chat["file"],
        repo_type="dataset",
        revision=chat["revision"],
    )
    agent_dir = snapshot_download(
        agent["repo"],
        repo_type="dataset",
        revision=agent["revision"],
        allow_patterns=["*.parquet"],
    )
    candidates = {
        "chat": Dataset.from_list(json.loads(Path(chat_file).read_text())),
        "agent": Dataset.from_parquet(
            [str(p) for p in sorted(Path(agent_dir).glob("data/*.parquet"))]
        ),
    }
    rows = []
    rejected = {app: Counter() for app in candidates}
    for app, count in (("chat", args.chat_sessions), ("agent", args.agent_sessions)):
        normalize = sharegpt_turns if app == "chat" else terminalbench_turns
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
            records = normalize(raw, args.turns)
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
    stats = {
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
    }
    print(
        json.dumps(
            {
                "replay_input_sha256": digest(args.output),
                "rejected": rejected,
                "stats": stats,
            },
            indent=2,
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()
