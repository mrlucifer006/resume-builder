"""Local threaded HTTP fake server for testing LLM clients."""

import json
import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse


@dataclass
class RecordedRequest:
    method: str
    path: str
    query: Dict[str, List[str]]
    headers: Dict[str, str]
    body: bytes
    json_body: Any = None


ResponseSpec = Tuple[int, Dict[str, str], bytes]


class FakeServer:
    """Context-managed threaded HTTP server that records requests and serves canned responses."""

    def __init__(self) -> None:
        self.requests: List[RecordedRequest] = []
        self._lock = threading.Lock()
        self._queue: List[ResponseSpec] = []
        self._default: ResponseSpec = (200, {"Content-Type": "application/json"}, b"{}")
        self._handler: Optional[Callable[[RecordedRequest], ResponseSpec]] = None
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def url(self) -> str:
        assert self._server is not None, "Server not started"
        host, port = self._server.server_address
        return f"http://{host}:{port}"

    def set_json(self, data: Any, status: int = 200, headers: Optional[Dict[str, str]] = None) -> None:
        hdrs = {"Content-Type": "application/json"}
        if headers:
            hdrs.update(headers)
        self._default = (status, hdrs, json.dumps(data).encode("utf-8"))

    def set_raw(
        self,
        body: bytes | str,
        status: int = 200,
        content_type: str = "application/json",
    ) -> None:
        raw = body.encode("utf-8") if isinstance(body, str) else body
        self._default = (status, {"Content-Type": content_type}, raw)

    def enqueue_json(self, data: Any, status: int = 200) -> None:
        self._queue.append((status, {"Content-Type": "application/json"}, json.dumps(data).encode("utf-8")))

    def set_handler(self, fn: Optional[Callable[[RecordedRequest], ResponseSpec]]) -> None:
        self._handler = fn

    def clear_requests(self) -> None:
        with self._lock:
            self.requests.clear()

    def _handle_request(self, req: RecordedRequest) -> ResponseSpec:
        with self._lock:
            self.requests.append(req)
            if self._queue:
                return self._queue.pop(0)
            handler = self._handler
            default = self._default
        if handler is not None:
            return handler(req)
        return default

    def __enter__(self) -> "FakeServer":
        parent = self

        class _Handler(BaseHTTPRequestHandler):
            def _dispatch(self) -> None:
                length = int(self.headers.get("Content-Length", "0") or "0")
                body = self.rfile.read(length) if length > 0 else b""
                parsed = urlparse(self.path)
                json_body = None
                if body:
                    try:
                        json_body = json.loads(body.decode("utf-8"))
                    except Exception:
                        json_body = None
                req = RecordedRequest(
                    method=self.command,
                    path=parsed.path,
                    query=parse_qs(parsed.query),
                    headers={k.lower(): v for k, v in self.headers.items()},
                    body=body,
                    json_body=json_body,
                )
                status, hdrs, resp_bytes = parent._handle_request(req)
                self.send_response(status)
                for k, v in hdrs.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(resp_bytes)))
                self.end_headers()
                self.wfile.write(resp_bytes)

            def do_GET(self) -> None:  # noqa: N802
                self._dispatch()

            def do_POST(self) -> None:  # noqa: N802
                self._dispatch()

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            kwargs={"poll_interval": 0.05},
            daemon=True,
        )
        self._thread.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)
