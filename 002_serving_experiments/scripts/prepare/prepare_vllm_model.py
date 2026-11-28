"""Verify the vLLM runtime and prepare the configured model snapshot."""

import argparse
from importlib.metadata import version
from pathlib import Path
import subprocess

from experiment_config import VLLM_CONFIG, WORKSPACE, digest, load_yaml


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=VLLM_CONFIG)
    args = parser.parse_args(argv)
    from huggingface_hub import snapshot_download

    plan = load_yaml(args.config)
    expected = plan["runtime"]
    expected_hashes = plan["model_files_sha256"]
    gpu = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv"],
        text=True,
    )
    assert expected["gpu"] in gpu, gpu
    packages = {name: version(name) for name in ("vllm", "torch", "transformers")}
    for name, package_version in expected["packages"].items():
        assert packages[name].split("+")[0] == package_version, packages
    snapshot = Path(
        snapshot_download(
            plan["model_repo"],
            revision=plan["model_revision"],
            allow_patterns=list(expected_hashes),
        )
    )
    for name, expected_hash in expected_hashes.items():
        assert digest(snapshot / name) == expected_hash, f"Model file hash differs: {name}"
    model = WORKSPACE / plan["model"]
    model.parent.mkdir(exist_ok=True)
    if not model.exists():
        model.symlink_to(snapshot, target_is_directory=True)
    assert model.resolve() == snapshot.resolve()
    print(gpu.rstrip())
    print(packages)
    print(f"Verified {len(expected_hashes)} model files at {model}")


if __name__ == "__main__":
    main()
