"""Start, warm up, reset and stop a local vLLM server."""

import hashlib
import json
import os
import signal
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError, URLError
from client import complete, request_json

WORKSPACE = Path(__file__).resolve().parents[3]
VLLM = WORKSPACE / "vllm"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextmanager
def serve(policy, plan, port, log_path):
    url = f"http://127.0.0.1:{port}"
    model = Path(plan["model"])
    if not model.is_absolute():
        model = WORKSPACE / model
    python = Path(plan["python"])
    if not python.is_absolute():
        python = WORKSPACE / python
    command = [
        str(python),
        "-m",
        "vllm.entrypoints.openai.api_server",
        "--model",
        str(model),
        "--served-model-name",
        "quotaserve",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--max-num-seqs",
        str(plan["max_num_seqs"]),
        *plan["server_args"],
    ]
    env = {
        **os.environ,
        **plan["environment"],
        "EVICTION_POLICY": policy,
        "QUOTASERVE_APPS": '["chat","agent"]',
    }
    tuning = plan.get("quotaserve", {})
    if not isinstance(tuning, dict):
        raise ValueError("Experiment config 'quotaserve' must be a JSON object")
    if "quotaserve" in plan:
        env["QUOTASERVE_CONFIG"] = json.dumps(tuning, allow_nan=False)
    with log_path.open("w") as log:
        process = subprocess.Popen(
            command,
            cwd=VLLM,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            deadline = time.monotonic() + plan.get("startup_timeout_s", 240)
            while True:
                if process.poll() is not None:
                    raise RuntimeError(f"Server failed: {log_path}")
                try:
                    request_json(f"{url}/health")
                    break
                except (URLError, TimeoutError) as error:
                    if time.monotonic() > deadline:
                        raise TimeoutError("Server startup timeout") from error
                    time.sleep(1)
            try:
                applied = request_json(f"{url}/kv_cache_policy")
            except HTTPError as error:
                if error.code == 404:
                    raise RuntimeError(
                        "Running vLLM does not expose /kv_cache_policy in dev mode"
                    ) from error
                raise
            if not isinstance(applied, dict) or applied.get("policy") != policy:
                raise RuntimeError(
                    f"Requested cache policy {policy!r}; engine reported {applied!r}"
                )
            if applied.get("prefix_caching") is not True:
                raise RuntimeError("Running vLLM has prefix caching disabled")
            applied_settings = applied.get("settings")
            if not isinstance(applied_settings, dict):
                raise RuntimeError("Running vLLM returned invalid KV cache policy settings")
            if tuning and policy.startswith("quotaserve"):
                unapplied = [
                    name
                    for name, value in tuning.items()
                    if name not in applied_settings or applied_settings[name] != value
                ]
                if unapplied:
                    raise RuntimeError(
                        "Running vLLM did not apply QuotaServe settings: "
                        + ", ".join(unapplied)
                    )
            warmup = None
            for _ in range(3):
                warmup = complete(port, "chat", [100] * 513, max_tokens=32, timeout=900)
            assert warmup["cached_tokens"] >= 512, warmup
            time.sleep(6)
            request_json(f"{url}/reset_prefix_cache", {})
            print("ready", policy, "warmup_e2e_ms", warmup["e2e_ms"], flush=True)
            yield command, applied
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
