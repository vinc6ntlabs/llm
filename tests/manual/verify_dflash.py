"""Verify DFlash activity and normal API behavior on a running service.

Run: python3 tests/manual/verify_dflash.py --backend-port <vLLM internal port>
The internal port is visible in vLLM's startup arguments. No service is started.
"""
import argparse
import json
import re

from verify_gpt_oss import CLIENT, main as verify_api

METRICS = ("vllm:spec_decode_num_drafts_total",
           "vllm:spec_decode_num_draft_tokens_total",
           "vllm:spec_decode_num_accepted_tokens_total")


def counters(port):
    with CLIENT.open(f"http://127.0.0.1:{port}/metrics", timeout=10) as response:
        lines = response.read().decode().splitlines()
    values = {}
    for metric in METRICS:
        pattern = re.compile(re.escape(metric) + r"(?:\{[^}]*\})?\s+([0-9.eE+-]+)$")
        samples = [float(match.group(1)) for line in lines
                   if (match := pattern.fullmatch(line))]
        assert samples, f"Missing DFlash metric: {metric}"
        values[metric] = sum(samples)
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend-port", type=int, required=True)
    args = parser.parse_args()
    before = counters(args.backend_port)
    verify_api()
    after = counters(args.backend_port)
    delta = {name: after[name] - before[name] for name in METRICS}
    assert all(value > 0 for value in delta.values()), delta
    print(json.dumps({"speculation_counter_increases": delta}), flush=True)


if __name__ == "__main__":
    main()
