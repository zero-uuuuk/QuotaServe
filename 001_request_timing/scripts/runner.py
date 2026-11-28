"""Summarize BurstGPT Chat waits or plot them beside Agent tool times."""

import argparse
from pathlib import Path
import subprocess
import sys

COMMANDS = {
    "analyze": "analyze_burstgpt_chat_wait.py",
    "plot": "plot_chat_wait_and_agent_tool_time.py",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument(
        "args", nargs=argparse.REMAINDER, help="Arguments for the selected script"
    )
    args = parser.parse_args()
    scripts = Path(__file__).resolve().parent
    script = scripts / COMMANDS[args.command]
    return subprocess.call([sys.executable, str(script), *args.args])


if __name__ == "__main__":
    sys.exit(main())
