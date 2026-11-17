"""External speech HTTP boundary for isolated browser tests, never production."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading


@contextmanager
def speech_stub():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.reply({"state": "ready", "backend": "sensevoice", "long_audio": True, "test_stub": True})

        def do_POST(self):
            remaining = int(self.headers["Content-Length"])
            while remaining:
                remaining -= len(self.rfile.read(min(remaining, 1024 * 1024)))
            self.reply({"text": "测试转写，保留原文。", "segments": [
                {"speaker": "SPK0", "start_ms": 0, "end_ms": 500, "text": "测试转写，保留原文。"},
                {"speaker": "SPK1", "start_ms": 500, "end_ms": 1000, "text": "明确追加，不覆盖笔记。"},
            ]})

        def reply(self, value):
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(value).encode())

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/transcribe-long"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
