"""Hold instance capacity fixed and double arrivals for the Figure 4 stress case."""

import hashlib
import json
from pathlib import Path
import simulate as routing

ROOT = Path(__file__).resolve().parents[1]

if __name__ == "__main__":
    routing.check()
    baseline = json.loads((ROOT / "results/routing_results.json").read_text())
    rows = [
        r
        for r in routing.source.read_requests()
        if r[3] + r[4] <= routing.source.CAPACITY_TOKENS
    ]
    result = {k: v for k, v in baseline.items() if k != "runs"}
    result.update(
        arrival_scale=2,
        concurrency_limit=16,
        runs=[],
        interpretation="Arrival timestamps compressed 2x; fixed per-instance aggregate speed and KV budget; a stress case, not original observed arrival intensity",
        source_sha256={
            str(p): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in (
                Path(__file__),
                Path(routing.__file__),
                Path(routing.source.__file__),
            )
        },
    )
    for policy in ("cache_first", "least_work", "cache_load"):
        run = routing.run(rows, policy, 16, arrival_scale=2)
        original = next(
            r
            for r in baseline["runs"]
            if r["policy"] == policy and r["concurrent_limit"] == 16
        )
        assert (
            run["speed_work_units_per_second"]
            == original["speed_work_units_per_second"]
        )
        result["runs"].append(run)
        (ROOT / "results/routing_dense_results.json").write_text(
            json.dumps(result, indent=2)
        )
        print(
            policy,
            run["summary"]["all"],
            "CV",
            run["mean_pending_cv"],
            "mean running",
            run["time_mean_running_per_instance"],
            flush=True,
        )
