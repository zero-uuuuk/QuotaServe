"""Prepare vLLM and its input, replay policies, or analyze recorded runs."""

import argparse
from importlib import import_module

COMMANDS = {
    "prepare-gpu": "prepare.prepare_vllm_model",
    "prepare-sessions": "prepare.build_replay_workload",
    "run": "replay.replay_policies",
    "analyze": "analysis.aggregate_replay_results",
    "plot": "analysis.plot_policy_results",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument(
        "args", nargs=argparse.REMAINDER, help="Arguments for the selected script"
    )
    args = parser.parse_args()
    import_module(COMMANDS[args.command]).main(args.args)


if __name__ == "__main__":
    main()
