"""Add vLLM cached-block eviction counters to a completed experiment summary."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from urllib.request import urlopen


def parse_evictions(body: str, policy: str) -> dict[str, int]:
    name = "vllm:kv_cache_evictions_total"
    if f"# TYPE {name} counter" not in body.splitlines():
        raise ValueError("vLLM /metrics has no cache eviction counter")
    totals = {"lru": 0, policy: 0}
    for line in body.splitlines():
        if not line.startswith(name + "{"):
            continue
        labels, value = line[len(name) + 1 :].split("}", 1)
        selection = re.search(r'(?:^|,)selection="([a-z][a-z0-9_-]*)"(?:,|$)', labels)
        if selection is None:
            raise ValueError("cache eviction counter has no selection label")
        key = selection.group(1)
        totals[key] = totals.get(key, 0) + int(float(value.split()[0]))
    return totals


def main(info_path: Path) -> None:
    info = json.loads(info_path.read_text(encoding="utf-8"))
    server = urlsplit(info["server_url"])
    metrics_url = urlunsplit((server.scheme, server.netloc, "/metrics", "", ""))
    with urlopen(metrics_url, timeout=10) as response:
        evictions = parse_evictions(response.read().decode("utf-8"), info["policy"])

    summary_path = Path(info["summary"])
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary["cached_block_evictions"] = evictions
    summary_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"cached_block_evictions={evictions}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
