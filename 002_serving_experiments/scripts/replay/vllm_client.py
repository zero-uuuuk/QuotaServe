"""Send vLLM requests and measure streamed responses."""

import json
import time
from urllib.request import Request, urlopen


def request_json(url, body=None):
    data = None if body is None else json.dumps(body).encode()
    with urlopen(
        Request(url, data=data, headers={"Content-Type": "application/json"}),
        timeout=120,
    ) as response:
        raw = response.read()
        return json.loads(raw) if raw else None


def complete(port, app, tokens, max_tokens=1, timeout=120, session_id=None):
    body = {
        "model": "quotaserve",
        "prompt": tokens,
        "max_tokens": max_tokens,
        "temperature": 0,
        "ignore_eos": True,
        "return_token_ids": True,
        "stream": True,
        "stream_options": {"include_usage": True},
        "vllm_xargs": {"application_id": app},
    }
    if session_id is not None:
        body["vllm_xargs"]["session_id"] = session_id
    start = time.perf_counter()
    ttft = None
    usage = None
    output = ""
    output_token_ids = []
    with urlopen(
        Request(
            f"http://127.0.0.1:{port}/v1/completions",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json"},
        ),
        timeout=timeout,
    ) as response:
        for line in response:
            if not line.startswith(b"data: ") or line.strip() == b"data: [DONE]":
                continue
            event = json.loads(line[6:])
            if "error" in event:
                raise RuntimeError(event)
            for choice in event.get("choices", []):
                token_ids = choice.get("token_ids") or []
                if token_ids and ttft is None:
                    ttft = (time.perf_counter() - start) * 1000
                output_token_ids.extend(token_ids)
                output += choice.get("text", "")
            if event.get("usage"):
                usage = event["usage"]
    if (
        ttft is None
        or usage is None
        or usage.get("completion_tokens") != max_tokens
        or len(output_token_ids) != max_tokens
    ):
        raise RuntimeError(f"Missing first token/usage: {usage}, output={output!r}")
    # This vLLM completion endpoint omits details when cached_tokens == 0.
    # Startup verifies a repeated prompt reports a real nonzero hit.
    details = usage.get("prompt_tokens_details") or {"cached_tokens": 0}
    if usage["prompt_tokens"] != len(tokens):
        raise RuntimeError("Tokenized input length changed")
    return {
        "app": app,
        "ttft_ms": ttft,
        "prompt_tokens": len(tokens),
        "cached_tokens": details["cached_tokens"],
        "completion_tokens": usage["completion_tokens"],
        "output": output,
        "output_token_ids": output_token_ids,
        "e2e_ms": (time.perf_counter() - start) * 1000,
    }
