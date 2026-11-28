"""Check that the reorganized launcher retains the measured GPU configuration."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, call, patch

from server import serve

ROOT = Path(__file__).resolve().parents[1]


class ServerConfigurationTest(unittest.TestCase):
    def test_gpu_launch_warmup_and_reset(self):
        plan = json.loads((ROOT / "configs/gpu_quotaserve.json").read_text())
        plan["quotaserve"] = {"ewma_alpha": 0.35, "session_idle_prior_s": 37.5}
        process = Mock(pid=123, **{"poll.return_value": None})
        settings = {
            "policy": "quotaserve",
            "prefix_caching": True,
            "settings": {**plan["quotaserve"], "min_idle_timeout_s": 5.0},
        }
        with tempfile.TemporaryDirectory() as folder:
            with (
                patch("server.subprocess.Popen", return_value=process) as start,
                patch("server.request_json", side_effect=[None, settings, None]) as request,
                patch(
                    "server.complete", return_value={"cached_tokens": 512, "e2e_ms": 1}
                ) as complete,
                patch("server.time.sleep"),
                patch("server.os.killpg"),
            ):
                with serve(
                    "quotaserve", plan, 8146, Path(folder) / "server.log"
                ) as (command, applied):
                    self.assertEqual(applied, settings)
                    recorded = json.loads(
                        (ROOT / "results/gpu_baselines/manifest.json").read_text()
                    )["runs"][0]["command"]
                    # Flag order, local paths and the common served-model alias may change.
                    for flag in (
                        "--dtype",
                        "--kv-cache-memory-bytes",
                        "--max-model-len",
                        "--block-size",
                        "--max-num-seqs",
                        "--max-num-batched-tokens",
                    ):
                        self.assertEqual(
                            command[command.index(flag) + 1],
                            recorded[recorded.index(flag) + 1],
                        )
                    self.assertIn("--enable-prefix-caching", command)
                    self.assertIn("--enable-prompt-tokens-details", command)
                    env = start.call_args.kwargs["env"]
                    self.assertEqual(
                        json.loads(env["QUOTASERVE_CONFIG"]), plan["quotaserve"]
                    )
                    self.assertEqual(env["QUOTASERVE_SESSION_IDLE_TTL_S"], "60")
                    self.assertEqual(env["EVICTION_POLICY"], "quotaserve")
                    self.assertEqual(complete.call_count, 3)
                    self.assertEqual(
                        request.call_args_list,
                        [
                            call("http://127.0.0.1:8146/health"),
                            call("http://127.0.0.1:8146/kv_cache_policy"),
                            call("http://127.0.0.1:8146/reset_prefix_cache", {}),
                        ],
                    )
                process.wait.assert_called_once_with(timeout=20)

    def test_policy_mismatch_stops_before_warmup(self):
        plan = json.loads((ROOT / "configs/gpu_quotaserve.json").read_text())
        process = Mock(pid=123, **{"poll.return_value": None})
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("server.subprocess.Popen", return_value=process),
            patch(
                "server.request_json",
                side_effect=[None, {"policy": "lru", "prefix_caching": True}],
            ),
            patch("server.complete") as complete,
            patch("server.os.killpg"),
            self.assertRaisesRegex(RuntimeError, "engine reported"),
        ):
            with serve("unicache", plan, 8146, Path(folder) / "server.log"):
                self.fail("A mismatched engine was accepted")
        complete.assert_not_called()
        process.wait.assert_called_once_with(timeout=20)

    def test_ignored_tuning_stops_before_warmup(self):
        plan = json.loads((ROOT / "configs/gpu_quotaserve.json").read_text())
        plan["quotaserve"] = {"ewma_alpha": 0.35}
        process = Mock(pid=123, **{"poll.return_value": None})
        applied = {
            "policy": "quotaserve",
            "prefix_caching": True,
            "settings": {"ewma_alpha": 0.2},
        }
        with (
            tempfile.TemporaryDirectory() as folder,
            patch("server.subprocess.Popen", return_value=process),
            patch("server.request_json", side_effect=[None, applied]),
            patch("server.complete") as complete,
            patch("server.os.killpg"),
            self.assertRaisesRegex(RuntimeError, "did not apply.*ewma_alpha"),
        ):
            with serve("quotaserve", plan, 8146, Path(folder) / "server.log"):
                self.fail("Ignored tuning was accepted")
        complete.assert_not_called()


if __name__ == "__main__":
    unittest.main()
