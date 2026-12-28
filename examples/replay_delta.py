"""Exercise the installed CLI against a loopback fixture. No external model or employee data."""

import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from sysconfig import get_path
from threading import Thread

import tiktoken

CODEC = tiktoken.get_encoding("o200k_base")
FORECAST = "核对运费"


def size(text):
    return len(CODEC.encode_ordinary(text))


def task(total):
    messages = []
    for i in range(1, 11):
        instruction = (
            "审核报价。" if i == 1 else f"继续。查运输费用。合同第{i}条最低价为{100 + i}元。"
        )
        user = instruction + " user" * (total // 100 - size(instruction))
        messages.extend(
            [
                {"id": f"u{i}", "role": "user", "content": user},
                {"id": f"a{i}", "role": "assistant", "content": " text" * (9 * total // 100)},
            ]
        )
    assert sum(size(m["content"]) for m in messages) == total
    return {"id": f"sim-{total}", "messages": messages}


class Replay(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        assert self.path == "/v1/chat/completions"
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        messages = payload["messages"]
        judge = "response_format" in payload
        prefix = messages[:-2] if judge else messages[:-1]
        # Only count a hit on a byte-for-byte role/content prefix of a known trace.
        assert any(prefix == s[: len(prefix)] for s in self.server.warm_traces)
        assert prefix[-1]["role"] == ("user" if judge else "assistant")
        response = FORECAST
        if judge:
            assert messages[-2] == {"role": "assistant", "content": FORECAST}
            clause = prefix[-1]["content"].split("。")[2]
            response = json.dumps(
                {
                    "d": [
                        ["继续", "op"],
                        ["查运输费用", "ai", "核对运费"],
                        [clause, "new", 2, "新增可核对的价格下限"],
                    ]
                },
                ensure_ascii=False,
                separators=(",", ":"),
            )
        assert size(response) <= payload["max_tokens"]
        # Explicit simulation: 4 tokens per message, 3 for the reply header.
        costs = [size(m["content"]) + 4 for m in messages]
        hit = sum(costs[: len(prefix)]) // self.server.block * self.server.block
        body = json.dumps(
            {
                "model": "synthetic",
                "choices": [{"message": {"content": response}, "finish_reason": "stop"}],
                "usage": {
                    "prompt_tokens": sum(costs) + 3,
                    "completion_tokens": size(response),
                    "prompt_tokens_details": {"cached_tokens": hit},
                },
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def run():
    cases = [task(n) for n in (20000, 25000, 30000)]
    lines = "".join(json.dumps(s) + "\n" for s in cases)
    with HTTPServer(("127.0.0.1", 0), Replay) as server:
        server.warm_traces = [
            [{"role": m["role"], "content": m["content"]} for m in s["messages"]] for s in cases
        ]
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        env = {
            **os.environ,
            "TITL_API_KEY": "fixture",
            "TITL_MODEL": "synthetic",
            "TITL_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
        }
        cli = Path(get_path("scripts")) / ("titl-delta.exe" if os.name == "nt" else "titl-delta")
        try:
            for mode, block, args in [
                ("budget", 1, []),
                ("all", 1, ["--budget-tokens", "5000"]),
                ("blocks", 128, ["--budget-tokens", "5000"]),
            ]:
                server.block = block
                result = subprocess.run(
                    [str(cli), "-", "--jsonl", "--run", *args],
                    input=lines,
                    env=env,
                    capture_output=True,
                    encoding="utf-8",
                    timeout=60,
                    check=True,
                )
                reports = [json.loads(line) for line in result.stdout.splitlines()]
                assert len(reports) == len(cases)
                for r in reports:
                    use, data, plan = r["evaluation_usage"], r["delta"], r["plan"]
                    n = data["resolved_turns"]
                    assert r["status"] == "ok" and n > 0 and n == data["new_points"]
                    assert n == 9 or mode == "budget"
                    assert use["fresh_tokens"] <= plan["budget_tokens"]
                    assert use["fresh_tokens"] + use["cached_input_tokens"] == use["extra_tokens"]
                    print(
                        mode,
                        use["original_tokens"],
                        f"{n}/9",
                        "gross",
                        use["extra_tokens"],
                        "cached",
                        use["cached_input_tokens"],
                        "fresh",
                        use["fresh_tokens"],
                        f"({use['fresh_pct']:.2f}%)",
                    )
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    run()
