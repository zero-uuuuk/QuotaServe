"""Start, warm up, reset and stop a local vLLM server."""

import hashlib
import os
import signal
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import URLError
from client import complete, request_json

WORKSPACE = Path(__file__).resolve().parents[3]
VLLM = WORKSPACE / "vllm"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextmanager
def serve(policy, plan, port, log_path):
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
                    request_json(f"http://127.0.0.1:{port}/health")
                    break
                except (URLError, TimeoutError) as error:
                    if time.monotonic() > deadline:
                        raise TimeoutError("Server startup timeout") from error
                    time.sleep(1)
            warmup = None
            for _ in range(3):
                warmup = complete(port, "chat", [100] * 513, max_tokens=32, timeout=900)
            assert warmup["cached_tokens"] >= 512, warmup
            time.sleep(6)
            request_json(f"http://127.0.0.1:{port}/reset_prefix_cache", {})
            print("ready", policy, "warmup_e2e_ms", warmup["e2e_ms"], flush=True)
            yield command
        finally:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
