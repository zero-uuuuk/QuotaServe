"""Combining unequal repeats must preserve counts and reject resource changes."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from analyze import analyze_many


class CombinedAnalysisTest(unittest.TestCase):
    def test_unequal_repeats_and_changed_resources(self):
        with tempfile.TemporaryDirectory() as temp:
            folders = [Path(temp) / name for name in ("baseline", "candidate")]
            for folder, policy, latencies in (
                (folders[0], "lru", [100]),
                (folders[1], "quotaserve", [20, 80]),
            ):
                folder.mkdir()
                (folder / "trace.json").write_text("[{}, {}]")
                runs = []
                for repeat, latency in enumerate(latencies):
                    path = folder / f"r{repeat}_{policy}"
                    path.mkdir()
                    rows = [
                        dict(
                            app=app,
                            session=0,
                            turn=0,
                            output_token_ids=[1],
                            prompt_tokens=100,
                            cached_tokens=50,
                            ttft_ms=latency,
                        )
                        for app in ("chat", "agent")
                    ]
                    (path / "requests.jsonl").write_text(
                        "\n".join(json.dumps(row) for row in rows)
                    )
                    runs.append(
                        dict(
                            policy=policy,
                            repeat=repeat,
                            summary={},
                            elapsed_s=1,
                            evictions={},
                        )
                    )
                manifest = dict(
                    input_sha256="same",
                    plan={"kv_bytes": 1024},
                    workload={},
                    max_num_seqs=64,
                    runs=runs,
                )
                (folder / "manifest.json").write_text(json.dumps(manifest))
            # Folder-level integrity is checked by analyze; exercise the pooling
            # layer independently so these tiny records need no serving fixture.
            with patch("analyze.analyze", return_value={"overlap": []}):
                result = analyze_many(folders)
                self.assertEqual(
                    result["repeats_by_policy"], {"lru": 1, "quotaserve": 2}
                )
                q = result["totals"]["all"]["quotaserve"]
                self.assertEqual(q["requests"], 4)
                self.assertEqual(q["ttft_ms_mean"], 50)
                self.assertEqual(q["ttft_ms_p95"], 80)
                selected = analyze_many(folders, baseline="quotaserve")
                self.assertEqual(selected["baseline"], "quotaserve")
                self.assertEqual(
                    selected["totals"]["all"]["versus_baseline"]["lru"][
                        "ttft_reduction_pct"
                    ],
                    -100,
                )
                with self.assertRaisesRegex(AssertionError, "Unknown baseline"):
                    analyze_many(folders, baseline="missing")
                manifest["plan"]["kv_bytes"] = 2048
                (folders[1] / "manifest.json").write_text(json.dumps(manifest))
                with self.assertRaisesRegex(AssertionError, "Different plan"):
                    analyze_many(folders)


if __name__ == "__main__":
    unittest.main()
