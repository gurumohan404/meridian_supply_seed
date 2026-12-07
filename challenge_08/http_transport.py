from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import sys

from challenge_08.server import MCP_PROTOCOL_VERSION, handle_jsonrpc_message, invoke_tool_structured
from challenge_08.store import init_and_seed

DEFAULT_READ_TOKEN = "tok-read-meridian-2026"
DEFAULT_WRITE_TOKEN = "tok-write-meridian-2026"


def _resolve_scopes(auth_header: str | None) -> set[str] | None:
    if not auth_header or not auth_header.startswith("Bearer "):
        return None
    token = auth_header.removeprefix("Bearer ").strip()
    read_tok = os.getenv("MERIDIAN_READ_TOKEN", DEFAULT_READ_TOKEN)
    write_tok = os.getenv("MERIDIAN_WRITE_TOKEN", DEFAULT_WRITE_TOKEN)
    if token == write_tok:
        return {"read", "write"}
    if token == read_tok:
        return {"read"}
    return None


def make_handler(instance_id: str = "meridian-ops-http-1"):
    class StatelessMCPHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args) -> None:
            sys.stderr.write(f"[{instance_id}] " + (format % args) + "\n")

        def _send_json(self, status_code: int, payload: dict, extra_headers: dict[str, str] | None = None) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("MCP-Protocol-Version", MCP_PROTOCOL_VERSION)
            self.send_header("X-MCP-Instance", instance_id)
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            if self.path == "/health":
                self._send_json(200, {"status": "ok", "instance": instance_id, "stateless": True})
                return
            self._send_json(405, {"error": "Method Not Allowed (stateless POST-only MCP endpoint)"})

        def do_DELETE(self) -> None:
            self._send_json(405, {"error": "Method Not Allowed (no sessions in stateless MCP 2026-07-28)"})

        def do_POST(self) -> None:
            if self.path != "/mcp":
                self._send_json(404, {"error": "Not Found"})
                return

            origin = self.headers.get("Origin")
            if origin and origin not in ("http://localhost", "http://127.0.0.1", "null"):
                self._send_json(403, {"error": "Forbidden Origin"})
                return

            scopes = _resolve_scopes(self.headers.get("Authorization"))
            if scopes is None:
                self._send_json(401, {"error": "Unauthorized: valid Bearer token required"})
                return

            content_len = int(self.headers.get("Content-Length", "0") or "0")
            raw_body = self.rfile.read(content_len) if content_len > 0 else b"{}"
            try:
                msg = json.loads(raw_body.decode("utf-8"))
            except Exception as exc:
                self._send_json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}})
                return

            if isinstance(msg, dict) and msg.get("method") == "tools/call":
                params = msg.get("params") or {}
                t_name = str(params.get("name", ""))
                t_args = params.get("arguments") or {}
                res_obj = invoke_tool_structured(t_name, t_args if isinstance(t_args, dict) else {}, token_scopes=scopes)
                if not res_obj.get("ok") and res_obj.get("error") == "FORBIDDEN_SCOPE":
                    self._send_json(403, {
                        "jsonrpc": "2.0",
                        "id": msg.get("id"),
                        "error": {"code": -32003, "message": res_obj.get("message", "Forbidden scope")},
                    })
                    return

            resp = handle_jsonrpc_message(msg, token_scopes=scopes, instance_id=instance_id)
            if resp is None:
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.send_header("X-MCP-Instance", instance_id)
                self.end_headers()
                return

            mcp_method = str(msg.get("method", "request"))
            mcp_name = str(((msg.get("params") or {}).get("name") or (msg.get("params") or {}).get("uri") or mcp_method))
            self._send_json(
                200,
                resp,
                extra_headers={
                    "Mcp-Method": mcp_method,
                    "Mcp-Name": mcp_name,
                },
            )

    return StatelessMCPHandler


def serve_http(host: str = "127.0.0.1", port: int = 8081, instance_id: str = "meridian-ops-http-1") -> None:
    init_and_seed()
    server = ThreadingHTTPServer((host, port), make_handler(instance_id=instance_id))
    print(f"Stateless Streamable HTTP MCP server [{instance_id}] listening on http://{host}:{port}/mcp (spec 2026-07-28)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
