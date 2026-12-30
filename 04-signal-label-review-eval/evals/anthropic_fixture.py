"""A local fixture server that mimics the response SHAPES of the Anthropic Messages API (POST /v1/messages) as described
in the public docs: content blocks, usage token counts, 429 with retry-after, 529 overloaded, 400 errors.
It is NOT the live API and proves nothing about a real model; it tests the client's HTTP handling only.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Fixture:
    def __init__(self, script: list):
        self.script = list(script)
        self.requests: list[dict] = []
        fixture = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("content-length", 0)))
                fixture.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                                         "body": json.loads(body or b"{}")})
                step = fixture.script.pop(0) if fixture.script else ("ok", '{"code": "unclear", "quote": "", "confidence": 0.5}')
                kind = step[0]
                if kind == "slow":
                    time.sleep(step[1])
                    step = ("ok", step[2])
                    kind = "ok"
                if kind == "ok":
                    payload = {"id": "msg_fixture", "type": "message", "role": "assistant", "model": fixture.requests[-1]["body"].get("model"),
                               "content": [{"type": "text", "text": step[1]}], "stop_reason": "end_turn",
                               "usage": {"input_tokens": 180, "output_tokens": 25}}
                    self._send(200, json.dumps(payload).encode())
                elif kind == "429":
                    self._send(429, b'{"type":"error","error":{"type":"rate_limit_error","message":"rate limited"}}', {"retry-after": str(step[1])})
                elif kind == "529":
                    self._send(529, b'{"type":"error","error":{"type":"overloaded_error","message":"Overloaded"}}')
                elif kind == "400":
                    self._send(400, b'{"type":"error","error":{"type":"invalid_request_error","message":"bad"}}')
                elif kind == "bad_body":
                    self._send(200, b"<html>not json</html>")

            def _send(self, code, body, headers=None):
                self.send_response(code)
                self.send_header("content-type", "application/json")
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.server.handle_error = lambda *a: None  # a client that timed out closes the socket; that is expected here
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *a):
        self.server.shutdown()
        self.server.server_close()
