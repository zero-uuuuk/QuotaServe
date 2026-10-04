"""Concurrent, memory-bounded processor-sharing replay for Figure 4."""

import trace_loader as source
import json
import math
from collections import Counter, OrderedDict, deque
from pathlib import Path
from statistics import mean, pstdev

ROOT = Path(__file__).resolve().parents[1]
BLOCK = source.BLOCK
CAPACITY = source.CAPACITY_TOKENS // BLOCK
N = 8


class Instance:
    def __init__(self, speed, limit, capacity=CAPACITY):
        self.speed, self.limit, self.capacity = speed, limit, capacity
        self.idle = OrderedDict()
        self.pinned = Counter()
        self.fresh = 0
        self.active = []
        self.queue = deque()
        self.queued_work = 0.0
        self.time = 0.0
        self.active_time = self.pinned_time = self.idle_time = 0.0
        self.max_active = self.max_occupancy = self.evicted = self.memory_stalls = 0
        self.records = []

    def hits(self, row):
        n = 0
        for key in row[5]:
            if key not in self.idle and key not in self.pinned:
                break
            n += 1
        return n

    def advance(self, now):
        delta = now - self.time
        assert delta >= -1e-8
        delta = max(0.0, delta)
        k = len(self.active)
        self.active_time += delta * k
        self.pinned_time += delta * (len(self.pinned) + self.fresh)
        self.idle_time += delta * len(self.idle)
        if k:
            progress = delta * self.speed / k
            for job in self.active:
                job["remaining"] = max(0.0, job["remaining"] - progress)
        self.time = now

    def next_finish(self):
        if not self.active:
            return math.inf
        return (
            self.time
            + min(j["remaining"] for j in self.active) * len(self.active) / self.speed
        )

    def admit(self):
        while self.queue and len(self.active) < self.limit:
            row, estimate = self.queue[0]
            cached = self.hits(row)
            reused = row[5][:cached]
            needed = math.ceil((row[3] + row[4]) / BLOCK) - cached
            newly_pinned = sum(key in self.idle for key in reused)
            # Existing active requests are never evicted. Strict FCFS within each instance.
            if len(self.pinned) + self.fresh + newly_pinned + needed > self.capacity:
                self.memory_stalls += 1
                break
            self.queue.popleft()
            self.queued_work -= estimate
            for key in reused:
                self.idle.pop(key, None)
                self.pinned[key] += 1
            self.fresh += needed
            while len(self.idle) + len(self.pinned) + self.fresh > self.capacity:
                self.idle.popitem(last=False)
                self.evicted += 1
            self.active.append(
                dict(
                    row=row,
                    start=self.time,
                    remaining=row[3] - cached * BLOCK + 10 * row[4],
                    cached=cached * BLOCK,
                    reused=reused,
                    fresh=needed,
                )
            )
            self.max_active = max(self.max_active, len(self.active))
            self.check()

    def finish(self):
        done = [j for j in self.active if j["remaining"] <= 1e-6]
        assert done
        for job in done:
            self.active.remove(job)
            self.fresh -= job["fresh"]
            for key in job["reused"]:
                self.pinned[key] -= 1
                if not self.pinned[key]:
                    del self.pinned[key]
                    self.idle[key] = None
            # Completed duplicate prefixes merge into existing canonical cached entries.
            # In-flight private allocations stay reserved until their own completion.
            for key in job["row"][5]:
                if key not in self.pinned:
                    self.idle[key] = None
                    self.idle.move_to_end(key)
            self.records.append(
                dict(
                    arrival=job["row"][0],
                    start=job["start"],
                    end=self.time,
                    app=job["row"][2],
                    prompt=job["row"][3],
                    cached=job["cached"],
                )
            )
            self.check()
        self.admit()

    def check(self):
        used = len(self.idle) + len(self.pinned) + self.fresh
        assert 0 <= used <= self.capacity
        assert self.fresh >= 0 and all(v > 0 for v in self.pinned.values())
        assert not set(self.idle).intersection(self.pinned)
        assert len(self.active) <= self.limit
        self.max_occupancy = max(self.max_occupancy, used)


def run(rows, policy, limit, arrival_scale=1.0):
    assert arrival_scale > 0
    duration = rows[-1][0] - rows[0][0]
    speed = sum(r[3] + 10 * r[4] for r in rows) / (N * duration * 0.75)
    # Derive capacity from original timestamps, so denser arrivals cannot raise compute capacity.
    start = rows[0][0]
    rows = [(start + (r[0] - start) / arrival_scale, *r[1:]) for r in rows]
    instances = [Instance(speed, limit) for _ in range(N)]
    cv_sum = 0.0
    active_at_arrival = []

    def advance(now):
        while True:
            finishes = [i.next_finish() for i in instances]
            index = min(range(N), key=finishes.__getitem__)
            if finishes[index] > now:
                break
            finish = finishes[index]
            assert math.isfinite(finish)
            for instance in instances:
                instance.advance(finish)
            instances[index].finish()
        if math.isfinite(now):
            for instance in instances:
                instance.advance(now)

    for row in rows:
        advance(row[0])
        pending = [
            sum(j["remaining"] for j in i.active) + i.queued_work for i in instances
        ]
        avg = mean(pending)
        cv_sum += pstdev(pending) / avg if avg > 1e-8 else 0.0
        active_at_arrival.append(sum(len(i.active) for i in instances))
        hits = [i.hits(row) * BLOCK for i in instances]
        if policy == "cache_first":

            def choose(i):
                return (-hits[i], pending[i], i)
        elif policy == "least_work":

            def choose(i):
                return (pending[i], i)
        else:
            assert policy == "cache_load"

            def choose(i):
                return (pending[i] + row[3] - hits[i], i)

        target = instances[min(range(N), key=choose)]
        estimate = row[3] - target.hits(row) * BLOCK + 10 * row[4]
        target.queue.append((row, estimate))
        target.queued_work += estimate
        target.admit()
    while any(i.active for i in instances):
        advance(min(i.next_finish() for i in instances))
    assert all(not i.queue and not i.pinned and i.fresh == 0 for i in instances)
    records = [r for i in instances for r in i.records]
    assert len(records) == len(rows)
    horizon = max(r["end"] for r in records) - rows[0][0]
    summaries = {}
    for app in ("all", 0, 1):
        selected = [r for r in records if app == "all" or r["app"] == app]
        summaries[str(app)] = dict(
            requests=len(selected),
            hit_pct=100
            * sum(r["cached"] for r in selected)
            / sum(r["prompt"] for r in selected),
            mean_admission_wait_s=mean(r["start"] - r["arrival"] for r in selected),
            mean_completion_s=mean(r["end"] - r["arrival"] for r in selected),
        )
    return dict(
        policy=policy,
        concurrent_limit=limit,
        requests=len(rows),
        arrival_scale=arrival_scale,
        speed_work_units_per_second=speed,
        summary=summaries,
        mean_pending_cv=cv_sum / len(rows),
        time_mean_running_per_instance=sum(i.active_time for i in instances)
        / (N * horizon),
        max_running_per_instance=[i.max_active for i in instances],
        mean_active_kv_fraction=sum(i.pinned_time for i in instances)
        / (N * horizon * CAPACITY),
        mean_retained_kv_fraction=sum(i.idle_time for i in instances)
        / (N * horizon * CAPACITY),
        memory_blocked_admission_checks=sum(i.memory_stalls for i in instances),
        peak_pool_blocks=[i.max_occupancy for i in instances],
        evicted_blocks=sum(i.evicted for i in instances),
    )


def check():
    # Shared cached prefixes consume one physical block, even across active requests.
    i = Instance(1, 2, capacity=3)
    key = (0, 1)
    i.idle[key] = None
    for name in (b"a", b"b"):
        row = (0, name, 0, 512, 512, (key,))
        i.queue.append((row, 5120.0))
        i.queued_work += 5120.0
    i.admit()
    assert len(i.active) == 2 and len(i.pinned) == 1 and i.fresh == 2
    assert i.pinned[key] == 2 and i.max_occupancy == 3
    assert math.isclose(
        i.next_finish(), 10240.0
    )  # Equal share of fixed aggregate speed.
    i.advance(i.next_finish())
    i.finish()
    assert not i.active and len(i.idle) == 1
    # Capacity must queue a second request rather than evict the first's active KV.
    i = Instance(1, 16, capacity=2)
    for n in range(2):
        row = (0, bytes([n]), n, 512, 512, ((n, 1),))
        i.queue.append((row, 5632.0))
        i.queued_work += 5632.0
    i.admit()
    assert len(i.active) == 1 and len(i.queue) == 1 and i.memory_stalls == 1
    i.advance(i.next_finish())
    i.finish()
    assert len(i.active) == 1 and not i.queue and i.evicted == 1
    i.advance(i.next_finish())
    i.finish()
    assert len(i.records) == 2


if __name__ == "__main__":
    check()
    original = source.read_requests()
    rows = [r for r in original if r[3] + r[4] <= source.CAPACITY_TOKENS]
    assert all(len(set(r[5])) == len(r[5]) for r in rows)
    results = dict(
        requests=len(rows),
        excluded=len(original) - len(rows),
        replicas=N,
        capacity_tokens=source.CAPACITY_TOKENS,
        kv_gib=7,
        block_tokens=BLOCK,
        alpha=10,
        rho=0.75,
        service_model="Fixed aggregate speed per instance, equally shared by active requests; not GPU batching or TTFT",
        memory_model="Peak input+output reserved at admission; shared cached prefix pinned once; strict FCFS memory admission",
        runs=[],
    )
    for limit in (1, 4, 16):
        for policy in ("cache_first", "least_work", "cache_load"):
            r = run(rows, policy, limit)
            results["runs"].append(r)
            (ROOT / "results/routing_results.json").write_text(
                json.dumps(results, indent=2)
            )
            print(
                limit,
                policy,
                r["summary"]["all"],
                "CV",
                r["mean_pending_cv"],
                "max active",
                max(r["max_running_per_instance"]),
                flush=True,
            )
