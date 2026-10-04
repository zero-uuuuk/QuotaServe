"""Check fixed session arrivals and untruncated trajectory prefixes."""

import importlib.util
import json
from pathlib import Path
import unittest

from prepare_sessions import schedule


class SessionPreparationTest(unittest.TestCase):
    def test_arrivals_are_deterministic_and_shared_by_all_turns(self):
        rows = [
            dict(app=app, session=f"s{i}", turn=t)
            for app in ("chat", "agent")
            for i in range(20)
            for t in range(10)
        ]
        schedule(rows, 0.5, 42)
        repeated = [r.copy() for r in rows]
        schedule(repeated, 0.5, 42)
        self.assertEqual(rows, repeated)
        starts = {}
        for row in rows:
            key = row["app"], row["session"]
            starts.setdefault(key, set()).add(row["session_start_s"])
        self.assertTrue(all(len(v) == 1 for v in starts.values()))
        self.assertEqual(len({r["session_start_s"] for r in rows}), 40)
        schedule(repeated, 1.0, 42)
        for a, b in zip(rows, repeated):
            self.assertAlmostEqual(a["session_start_s"], 2 * b["session_start_s"])

    def test_first_turns_keep_tool_observations_without_requiring_final_answer(self):
        path = (
            Path(__file__).resolve().parents[2]
            / "002_workload_characteristics/scripts/dataset.py"
        )
        spec = importlib.util.spec_from_file_location("workload_dataset", path)
        dataset = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dataset)
        steps = [dict(src="user", msg="original task")]
        steps += [
            dict(
                src="agent",
                msg=f"response {i}",
                tools=[dict(cmd=f"cmd {i}")],
                obs=f"observation {i}",
            )
            for i in range(12)
        ]
        settings = dict(
            count=10,
            min_steps=9,
            max_steps=100,
            max_prompt_chars=100000,
            turns_per_session=10,
        )
        rows = dataset._normalize_agent(
            [dict(steps=json.dumps(steps), task_name="test")], settings
        )
        self.assertEqual(len(rows), 10)
        self.assertIn("response 9", rows[-1]["output_text"])
        last_prompt = json.dumps(rows[-1]["messages"])
        self.assertIn("observation 8", last_prompt)
        self.assertNotIn("observation 9", last_prompt)
        self.assertEqual(
            rows[-1]["messages"][: len(rows[0]["messages"])], rows[0]["messages"]
        )
        # The existing workload format still requires a final answer.
        del settings["turns_per_session"]
        self.assertEqual(
            dataset._normalize_agent([dict(steps=json.dumps(steps))], settings), []
        )


if __name__ == "__main__":
    unittest.main()
