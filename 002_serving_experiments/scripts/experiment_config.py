"""Paths and configuration shared by the GPU experiment scripts."""

import argparse
import hashlib
import json
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parents[1]
VLLM_CONFIG = ROOT / "configs/a10g_vllm.yaml"
SAMPLING_CONFIG = ROOT / "configs/replay_sampling.yaml"
DEFAULT_REPLAY_INPUT = ROOT / "workloads/sharegpt_terminalbench_replay.json"
THINK_SECONDS = {"chat": 20, "agent": 1}
DEFAULT_BLOCK_SIZE = 16


def configured_block_size(server_args):
    parser = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    parser.add_argument("--block-size", type=int)
    options, _ = parser.parse_known_args(server_args)
    if options.block_size is not None and options.block_size <= 0:
        raise ValueError("Cache block size must be positive")
    return options.block_size


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def load_yaml(path):
    value = yaml.safe_load(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f"Expected a YAML mapping in {path}")
    return value


def load_replay_input(path):
    data = path.read_bytes()
    sha256 = hashlib.sha256(data).hexdigest()
    if path.resolve() == DEFAULT_REPLAY_INPUT:
        expected = load_yaml(SAMPLING_CONFIG)["replay_input_sha256"]
        if sha256 != expected:
            raise ValueError(f"Workload hash mismatch: {path}")
    return json.loads(data), sha256
