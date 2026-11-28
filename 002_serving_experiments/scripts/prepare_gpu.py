"""Download the measured model revision and verify the GPU/runtime before replay."""

import argparse
import hashlib
from importlib.metadata import version
import json
from pathlib import Path
import platform
import subprocess
import sys

from huggingface_hub import snapshot_download

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "results/gpu_extensions_setup"
    )
    args = parser.parse_args()
    recorded = json.loads((ROOT / "results/gpu_setup/runtime.json").read_text())
    plan = json.loads((ROOT / "configs/gpu_quotaserve.json").read_text())
    gpu = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv"],
        text=True,
    )
    assert "NVIDIA A10G" in gpu, gpu
    packages = {name: version(name) for name in ("vllm", "torch", "transformers")}
    for name in ("torch", "transformers"):
        assert packages[name].split("+")[0] == recorded["packages"][name], packages
    snapshot = Path(
        snapshot_download(
            "meta-llama/Llama-3.2-3B-Instruct",
            revision=plan["model_revision"],
            allow_patterns=list(recorded["model_files_sha256"]),
        )
    )
    hashes = {
        name: hashlib.file_digest((snapshot / name).open("rb"), "sha256").hexdigest()
        for name in recorded["model_files_sha256"]
    }
    assert hashes == recorded["model_files_sha256"], "Model differs from original run"
    model = WORKSPACE / plan["model"]
    model.parent.mkdir(exist_ok=True)
    if not model.exists():
        model.symlink_to(snapshot, target_is_directory=True)
    assert model.resolve() == snapshot.resolve()
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    runtime = dict(
        python=sys.version,
        platform=platform.platform(),
        packages=packages,
        gpu=gpu,
        model=str(snapshot),
        model_files_sha256=hashes,
        precompiled_upstream_revision="4d51588e2381018348f1022dfa3a7698899805b7",
        repos={
            name: subprocess.check_output(
                ["git", "-C", str(path), "rev-parse", "HEAD"], text=True
            ).strip()
            for name, path in (
                ("QuotaServe", ROOT.parent),
                ("vllm", WORKSPACE / "vllm"),
            )
        },
    )
    (output / "runtime.json").write_text(json.dumps(runtime, indent=2) + "\n")
    (output / "packages.txt").write_text(
        subprocess.check_output(
            [
                str(Path.home() / ".local/bin/uv"),
                "pip",
                "freeze",
                "--python",
                sys.executable,
            ],
            text=True,
        )
    )
    print(json.dumps(runtime, indent=2))


if __name__ == "__main__":
    main()
