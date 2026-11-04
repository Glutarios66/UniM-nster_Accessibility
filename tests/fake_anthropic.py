"""TEST-ONLY stand-in for the Anthropic Messages HTTP endpoint.

It lets the test-suite exercise the real ``anthropic`` SDK client, the provider
adapter, the gateway (schema validation, accounting) and the grounding logic of
the GenAI stage adapters without credentials.  It is never registered as a
production provider; responses are scripted per prompt purpose.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable


class FakeAnthropic:
    def __init__(self, responder: Callable[[dict[str, Any]], dict[str, Any]]):
        self.responder = responder
        self.requests: list[dict[str, Any]] = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):  # silence
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                outer.requests.append({"path": self.path, "headers": dict(self.headers), "body": body})
                obj = outer.responder(body)
                if obj.get("_refusal"):
                    payload = {"id": "msg_fake", "type": "message", "role": "assistant", "model": body["model"],
                               "content": [], "stop_reason": "refusal", "stop_sequence": None,
                               "stop_details": {"type": "refusal", "category": None, "explanation": "test"},
                               "usage": {"input_tokens": 10, "output_tokens": 0}}
                else:
                    payload = {"id": "msg_fake", "type": "message", "role": "assistant", "model": body["model"],
                               "content": [{"type": "text", "text": json.dumps(obj)}], "stop_reason": "end_turn",
                               "stop_sequence": None, "usage": {"input_tokens": 1000, "output_tokens": 200}}
                data = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("request-id", "req_fake")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
