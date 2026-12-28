"""Stand in for OpenAI, so that CI can test real runs without a key or any cost.

Point OPENAI_BASE_URL at it. It replies to the cases in demo.yaml from a script.
"""

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from scripted_run import SCRIPT, TESTS

from breakmcp.cases import load_cases

CASES = load_cases(TESTS / "cases" / "demo.yaml")
REPLIES = {case.intent: reply for case, reply in zip(CASES, SCRIPT, strict=True)}


class FakeOpenAI(BaseHTTPRequestHandler):
    def do_GET(self):
        self.reply({"status": "ready"})

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        call, answer = REPLIES[request["input"][0]["content"]]
        if request["input"][-1].get("type") == "function_call_output":
            text = {"type": "output_text", "text": answer, "annotations": []}
            item = {"type": "message", "id": "m", "role": "assistant"}
            item |= {"status": "completed", "content": [text]}
        else:
            item = {"type": "function_call", "id": "f", "call_id": call.id}
            item |= {"name": call.name, "arguments": call.arguments}
        usage = {
            "input_tokens": 10,
            "input_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0},
            "output_tokens": 5,
            "output_tokens_details": {"reasoning_tokens": 0},
            "total_tokens": 15,
        }
        self.reply(
            {
                "id": "r",
                "object": "response",
                "created_at": 0,
                "status": "completed",
                "model": request["model"],
                "output": [item],
                "usage": usage,
            }
        )

    def reply(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), FakeOpenAI).serve_forever()
