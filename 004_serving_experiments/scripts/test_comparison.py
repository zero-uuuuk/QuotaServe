"""Policy sets must change comparison columns, not metric definitions."""

import unittest

from client import compare


def records(ttft, cached):
    return [
        {"app": app, "ttft_ms": ttft, "cached_tokens": cached, "prompt_tokens": 100}
        for app in ("chat", "agent")
    ]


class ComparisonTest(unittest.TestCase):
    def test_four_policies_and_legacy_quota_fields(self):
        result = compare(
            {
                "lru": records(100, 20),
                "lfu": records(120, 30),
                "fifo": records(150, 10),
                "quotaserve": records(80, 40),
            }
        )
        for app in ("chat", "agent", "all"):
            gains = result[app]["versus_baseline"]
            self.assertEqual(set(gains), {"lfu", "fifo", "quotaserve"})
            self.assertAlmostEqual(gains["lfu"]["ttft_reduction_pct"], -20)
            self.assertAlmostEqual(gains["fifo"]["hit_gain_pp"], -10)
            self.assertAlmostEqual(result[app]["ttft_reduction_pct"], 20)
            self.assertEqual(result[app]["hit_gain_pp"], 20)

    def test_subset_without_lru_and_single_policy(self):
        subset = compare({"fifo": records(200, 10), "lfu": records(100, 20)}, "fifo")
        self.assertEqual(
            subset["all"]["versus_baseline"]["lfu"]["ttft_reduction_pct"], 50
        )
        single = compare({"lfu": records(100, 20)}, "lfu")
        self.assertEqual(single["all"]["versus_baseline"], {})
        self.assertNotIn("ttft_reduction_pct", single["all"])


if __name__ == "__main__":
    unittest.main()
