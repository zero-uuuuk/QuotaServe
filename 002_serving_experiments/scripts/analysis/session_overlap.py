"""Measure overlap of active, in-flight, and waiting sessions."""

from collections import defaultdict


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


def summarize_session_overlap(rows, samples, inputs, horizon, *, block_size):
    groups = defaultdict(list)
    for r in rows:
        groups[r["app"], r["session"]].append(r)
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
                upper = (a["prompt_tokens"] + a["completion_tokens"] + block_size - 1) // block_size
                potential.append((a["completed_at_s"], b["sent_at_s"], upper))
                previous = inputs[a["app"], a["session"], a["turn"]]["tokens"]
                current = inputs[b["app"], b["session"], b["turn"]]["tokens"]
                prefix = 0
                for x, y in zip(previous, current):
                    if x != y:
                        break
                    prefix += 1
                known = (prefix // block_size) * block_size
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
    quiet = [
        s
        for s in samples
        if s["server"]["vllm:num_requests_running"] == 0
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
        ),
        default=0,
    )
    return result
