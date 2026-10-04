"""Regression checks for the HTTP measurement reader, not performance estimates."""

import io
import json
import unittest
from unittest.mock import patch

from client import complete


class StreamMeasurementTest(unittest.TestCase):
    def test_session_identity_is_sent_without_changing_prompt(self):
        with patch(
            "client.urlopen",
            return_value=self.response([{"text": "A", "token_ids": [10]}]),
        ) as send:
            complete(1, "chat", [100, 101], session_id="chat-a")
        body = json.loads(send.call_args.args[0].data)
        self.assertEqual(body["prompt"], [100, 101])
        self.assertEqual(
            body["vllm_xargs"], {"application_id": "chat", "session_id": "chat-a"}
        )

    def response(self, choices):
        events = [
            {"choices": choices},
            {
                "choices": [],
                "usage": {
                    "prompt_tokens": 2,
                    "completion_tokens": 1,
                    "total_tokens": 3,
                },
            },
        ]
        return io.BytesIO(
            b"".join(
                b"data: " + json.dumps(event).encode() + b"\n\n" for event in events
            )
            + b"data: [DONE]\n\n"
        )

    def test_empty_decoded_token_is_still_a_first_token(self):
        with patch(
            "client.urlopen",
            return_value=self.response(
                [
                    {"text": "", "token_ids": [0]},
                ]
            ),
        ):
            result = complete(1, "agent", [100, 101])
        self.assertGreater(result["ttft_ms"], 0)
        self.assertEqual(result["output_token_ids"], [0])
        self.assertEqual(result["cached_tokens"], 0)

    def test_usage_without_output_token_is_not_a_measurement(self):
        with (
            patch("client.urlopen", return_value=self.response([])),
            self.assertRaisesRegex(RuntimeError, "Missing first token"),
        ):
            complete(1, "agent", [100, 101])

    def test_original_response_length_spans_multiple_stream_chunks(self):
        events = [
            {"choices": [{"text": "A", "token_ids": [10]}]},
            {"choices": [{"text": "BC", "token_ids": [11, 12]}]},
            {
                "choices": [],
                "usage": {
                    "prompt_tokens": 2,
                    "completion_tokens": 3,
                    "prompt_tokens_details": {"cached_tokens": 0},
                },
            },
        ]
        response = io.BytesIO(
            b"".join(
                b"data: " + json.dumps(event).encode() + b"\n\n" for event in events
            )
        )
        with patch("client.urlopen", return_value=response):
            result = complete(1, "chat", [100, 101], max_tokens=3)
        self.assertEqual(result["output_token_ids"], [10, 11, 12])
        self.assertEqual(result["completion_tokens"], 3)
        self.assertEqual(result["output"], "ABC")


if __name__ == "__main__":
    unittest.main()
