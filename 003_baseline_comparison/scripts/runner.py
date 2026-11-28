"""Replay cache policies on A10G or report the recorded comparison."""

import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REPLAY_RUNNER = ROOT.parent / "002_serving_experiments/scripts/runner.py"
REPORT = ROOT / "results/policy_comparison_report"
RECORDED_RUNS = ["--runs", str(ROOT / "results/a10g_policy_measurements")]
COMMANDS = {
    "run": ["--case", str(ROOT / "configs/replay_policies.yaml")],
    "analyze": [*RECORDED_RUNS, "--output", str(REPORT / "policy_comparison.json")],
    "plot": [
        *RECORDED_RUNS,
        "--output-dir", str(REPORT),
        "--name", "a10g_cache_policy_comparison",
    ],
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument("args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    return subprocess.call(
        [sys.executable, str(REPLAY_RUNNER), args.command, *COMMANDS[args.command], *args.args]
    )


if __name__ == "__main__":
    sys.exit(main())
