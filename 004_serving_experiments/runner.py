"""Run this directory's analysis, experiment, or plotting scripts."""

import argparse
from pathlib import Path
import subprocess
import sys

COMMANDS = {
    "run": "run.py",
    "prepare": "prepare_trace.py",
    "prepare-sessions": "prepare_sessions.py",
    "analyze": "analyze.py",
    "plot": "plot.py",
    "test": None,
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
    command = (
        [str(scripts / script)]
        if script
        else [
            "-m",
            "unittest",
            "discover",
            "-s",
            str(scripts.parent / "tests"),
            "-p",
            "test_*.py",
        ]
    )
    return subprocess.call(
        [sys.executable, *command, *args.args], cwd=scripts if not script else None
    )


if __name__ == "__main__":
    sys.exit(main())
