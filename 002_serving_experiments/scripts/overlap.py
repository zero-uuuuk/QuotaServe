"""Summarize real session overlap separately from simultaneous model execution."""

from collections import defaultdict
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def overlap(intervals, horizon):
    events = []
    for start, end, weight in intervals:
        assert 0 <= start <= end <= horizon + 1e-6
        events.extend([(start, weight), (end, -weight)])
    value = peak = 0
    integral = previous = 0.0
    for at, delta in sorted(events):
        integral += (at - previous) * value
        value += delta
        peak = max(peak, value)
        previous = at
    assert value == 0
    return dict(peak=peak, time_mean=integral / horizon)


def details(run, folder, trace_path):
    rows = [json.loads(s) for s in (folder / "requests.jsonl").read_text().splitlines()]
    groups = defaultdict(list)
    for r in rows:
        groups[r["app"], r["session"]].append(r)
    trace = json.loads(trace_path.read_text())
    inputs = {(r["app"], r["session"], r["turn"]): r["tokens"] for r in trace}
    horizon = run["elapsed_s"]
    result = {}
    for app in ("chat", "agent", "all"):
        selected = [
            sorted(v, key=lambda r: r["turn"])
            for k, v in groups.items()
            if app == "all" or k[0] == app
        ]
        live = []
        history = []
        thinking = []
        potential = []
        inflight = []
        reusable = lost = returns = affected = 0
        for seq in selected:
            live.append((seq[0]["sent_at_s"], seq[-1]["completed_at_s"], 1))
            history.append((seq[0]["completed_at_s"], seq[-1]["completed_at_s"], 1))
            inflight.extend((r["sent_at_s"], r["completed_at_s"], 1) for r in seq)
            for a, b in zip(seq, seq[1:]):
                assert b["sent_at_s"] >= a["completed_at_s"]
                thinking.append((a["completed_at_s"], b["sent_at_s"], 1))
                upper = (a["prompt_tokens"] + a["completion_tokens"] + 15) // 16
                potential.append((a["completed_at_s"], b["sent_at_s"], upper))
                previous = inputs[a["app"], a["session"], a["turn"]]
                current = inputs[b["app"], b["session"], b["turn"]]
                prefix = 0
                for x, y in zip(previous, current):
                    if x != y:
                        break
                    prefix += 1
                known = (prefix // 16) * 16
                missing = max(0, known - b["cached_tokens"])
                reusable += known
                lost += missing
                returns += 1
                affected += missing > 0
        result[app] = dict(
            live_sessions=overlap(live, horizon),
            inflight_sessions=overlap(inflight, horizon),
            unfinished_sessions_with_previous_response=overlap(history, horizon),
            thinking_sessions=overlap(thinking, horizon),
            thinking_footprint_blocks_upper_bound=overlap(potential, horizon),
            previous_prompt_reuse=dict(
                return_requests=returns,
                reusable_full_block_tokens=reusable,
                tokens_not_reused=lost,
                requests_with_tokens_not_reused=affected,
            ),
        )
    samples = [
        json.loads(s) for s in (folder / "metrics.jsonl").read_text().splitlines()
    ]
    quiet = [
        s
        for s in samples
        if "server" in s and s["server"]["vllm:num_requests_running"] == 0
    ]
    result["zero_running_samples"] = dict(
        count=len(quiet),
        max_thinking_chat=max(
            (s["apps"]["chat"]["thinking"] for s in quiet), default=0
        ),
        max_thinking_agent=max(
            (s["apps"]["agent"]["thinking"] for s in quiet), default=0
        ),
    )
    events = defaultdict(lambda: [0, 0])
    for at, end, _ in inflight:
        events[at][0] += 1
        events[end][0] -= 1
    for at, end, _ in thinking:
        events[at][1] += 1
        events[end][1] -= 1
    active = waiting = peak = 0
    duration = previous = 0.0
    for at, (delta_active, delta_waiting) in sorted(events.items()):
        if active == 0 and waiting > 0 and at > previous:
            duration += at - previous
            peak = max(peak, waiting)
        active += delta_active
        waiting += delta_waiting
        previous = at
    result["zero_inflight_intervals"] = dict(
        duration_s=duration, max_thinking_sessions=peak
    )
    result["observed_preemptions_counter_max"] = max(
        (
            s["server"].get("vllm:num_preemptions_total", 0)
            for s in samples
            if "server" in s
        ),
        default=0,
    )
    return result
