"""Local HTTP server for the orchestration UI. Binds to 127.0.0.1 only; standard library only."""
from __future__ import annotations

import json
import os
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .runs import RepoBusy, RunManager

PAGE = os.path.join(os.path.dirname(__file__), "page.html")


def _handler(manager: RunManager):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj) -> None:
            self._send(code, json.dumps(obj).encode())

        def do_GET(self):
            url = urllib.parse.urlparse(self.path)
            if url.path == "/":
                with open(PAGE, "rb") as f:
                    return self._send(200, f.read(), "text/html; charset=utf-8")
            if url.path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            if url.path == "/api/models":
                from ..model import installed_ollama_models

                return self._json(200, {"models": installed_ollama_models()})
            if url.path == "/api/runs":
                return self._json(200, manager.list())
            if url.path.startswith("/api/runs/"):
                try:
                    return self._json(200, manager.get(url.path.rsplit("/", 1)[1]))
                except KeyError:
                    return self._json(404, {"error": "no such run"})
            if url.path == "/api/compare":
                q = urllib.parse.parse_qs(url.query)
                try:
                    return self._json(200, manager.compare(q["a"][0], q["b"][0]))
                except (KeyError, IndexError):
                    return self._json(404, {"error": "unknown run"})
            self._json(404, {"error": "not found"})

        def do_POST(self):
            path = urllib.parse.urlparse(self.path).path
            try:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, json.JSONDecodeError) as e:
                return self._json(400, {"error": str(e)})
            if path == "/api/runs":
                try:
                    run_id = manager.start(
                        body["repo"], body["task"], body.get("check") or None, model=body.get("model", ""),
                        max_steps=int(body.get("max_steps", 30)), max_repairs=int(body.get("max_repairs", 2)),
                        hitl=bool(body.get("hitl", False)))
                except RepoBusy as e:
                    return self._json(409, {"error": str(e)})
                except (KeyError, ValueError, TypeError, RuntimeError) as e:
                    return self._json(400, {"error": str(e)})
                return self._json(201, {"id": run_id})
            parts = path.strip("/").split("/")
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "runs":
                run_id, action = parts[2], parts[3]
                try:
                    if action == "pause":
                        return self._json(202, manager.pause(run_id))
                    if action == "resume":
                        return self._json(202, manager.resume(
                            run_id,
                            approved=bool(body.get("approved", True)),
                            message=body.get("message", ""),
                            permissions=body.get("permissions") or [],
                        ))
                    if action == "steer":
                        return self._json(202, manager.steer(
                            run_id, body.get("message", ""), body.get("permissions") or []
                        ))
                except KeyError:
                    return self._json(404, {"error": "no such run"})
                except RepoBusy as e:
                    return self._json(409, {"error": str(e)})
                except (ValueError, TypeError) as e:
                    return self._json(400, {"error": str(e)})
            self._json(404, {"error": "not found"})

        def log_message(self, fmt, *args):  # keep the terminal quiet
            pass

    return Handler


def make_server(manager: RunManager, port: int = 8765, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    if host != "127.0.0.1":
        raise ValueError("the UI only binds to 127.0.0.1")
    return ThreadingHTTPServer((host, port), _handler(manager))
