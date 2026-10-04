"""Check that the reorganized launcher retains the measured CPU configuration."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from server import serve

ROOT = Path(__file__).resolve().parents[1]


class ServerConfigurationTest(unittest.TestCase):
    def test_cpu_launch_warmup_and_reset(self):
        plan = json.loads((ROOT / "configs/cpu_validation.json").read_text())
        process = Mock(pid=123, **{"poll.return_value": None})
        with tempfile.TemporaryDirectory() as folder:
            with (
                patch("server.subprocess.Popen", return_value=process) as start,
                patch("server.request_json") as request,
                patch(
                    "server.complete", return_value={"cached_tokens": 512, "e2e_ms": 1}
                ) as complete,
                patch("server.time.sleep"),
                patch("server.os.killpg"),
            ):
                with serve(
                    "quotaserve", plan, 8146, Path(folder) / "server.log"
                ) as command:
                    recorded = json.loads(
                        (ROOT / "results/cpu_validation/manifest.json").read_text()
                    )["runs"][0]["command"]
                    # Flag order, local paths and the common served-model alias may change.
                    for flag in (
                        "--dtype",
                        "--kv-cache-memory-bytes",
                        "--max-model-len",
                        "--num-gpu-blocks-override",
                        "--block-size",
                        "--max-num-seqs",
                        "--max-num-batched-tokens",
                        "--distributed-executor-backend",
                    ):
                        self.assertEqual(
                            command[command.index(flag) + 1],
                            recorded[recorded.index(flag) + 1],
                        )
                    self.assertIn("--enable-prefix-caching", command)
                    self.assertIn("--enable-prompt-tokens-details", command)
                    env = start.call_args.kwargs["env"]
                    self.assertEqual(env["QUOTASERVE_SESSION_IDLE_TTL_S"], "60")
                    self.assertEqual(env["OMP_NUM_THREADS"], "4")
                    self.assertEqual(env["EVICTION_POLICY"], "quotaserve")
                    self.assertEqual(complete.call_count, 3)
                    request.assert_called_with(
                        "http://127.0.0.1:8146/reset_prefix_cache", {}
                    )
                process.wait.assert_called_once_with(timeout=20)


if __name__ == "__main__":
    unittest.main()
