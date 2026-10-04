"""Run this directory's analysis, experiment, or plotting scripts."""

import argparse
from pathlib import Path
import subprocess
import sys

COMMANDS = {
    "simulate": "simulate.py",
    "overload": "simulate_overload.py",
    "plot": "plot.py",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=COMMANDS)
    parser.add_argument(
        "args", nargs=argparse.REMAINDER, help="Arguments for the selected script"
    )
    args = parser.parse_args()
    scripts = Path(__file__).resolve().parent / "scripts"
    script = COMMANDS[args.command]
    command = [str(scripts / script)]
    return subprocess.call([sys.executable, *command, *args.args])


if __name__ == "__main__":
    sys.exit(main())
