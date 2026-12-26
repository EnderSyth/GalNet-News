"""One short-lived MCP endpoint per editor invocation. No GalNet web routes."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import secrets
import threading


VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


def dispatch(research, message):
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return dict(jsonrpc="2.0", id=None, error=dict(code=-32600, message="Invalid request"))
    if "id" not in message:
        return None
    reply = dict(jsonrpc="2.0", id=message["id"])
    method, params = message["method"], message.get("params", {})
    if not isinstance(params, dict):
        return dict(reply, error=dict(code=-32602, message="Invalid parameters"))
    if method == "initialize":
        v = params.get("protocolVersion")
        result = dict(protocolVersion=v if v in VERSIONS else VERSIONS[0], capabilities={"tools": {}},
                      serverInfo=dict(name="galnet", version="1.0"))
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": research.tools}
    elif method == "tools/call":
        data, failed = research.call(params.get("name"), params.get("arguments", {}))
        result = dict(content=[dict(type="text", text=json.dumps(data, ensure_ascii=False, separators=(",", ":")))],
                      isError=failed)
    else:
        return dict(reply, error=dict(code=-32601, message="Method not found"))
    return dict(reply, result=result)


class Handler(BaseHTTPRequestHandler):
    # Close after each response. No event stream, browser clients or persistent sessions.
    timeout = 2

    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/mcp" or self.headers.get("Host") != self.server.host or "Origin" in self.headers:
            return self.send_error(403)
        auth = self.headers.get("Authorization", "")
        if not auth.isascii() or not secrets.compare_digest(auth, self.server.auth):
            return self.send_error(403)
        if self.headers.get_content_type() != "application/json" or "Transfer-Encoding" in self.headers:
            return self.send_error(415)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 32768:
                return self.send_error(413)
            request = json.loads(self.rfile.read(length))
        except (ValueError, RecursionError):
            return self.send_error(400)
        response = dispatch(self.server.research, request)
        body = json.dumps(response).encode() if response is not None else b""
        self.send_response(200 if body else 202)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.send_error(405)

    do_DELETE = do_GET


@contextmanager
def serve(research, directory):
    """The random port and one-use credential never enter the prompt, argv or logs."""
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.host = "127.0.0.1:" + str(server.server_port)
        server.auth = "Bearer " + secrets.token_urlsafe(32)
        server.research = research
        config = Path(directory) / "galnet-mcp.json"
        endpoint = dict(type="http", url=f"http://{server.host}/mcp", headers={"Authorization": server.auth})
        config.write_text(json.dumps({"mcpServers": {"galnet": endpoint}}), encoding="utf-8")
        thread = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True, name="GalNet-MCP")
        thread.start()
        try:
            yield str(config)
        finally:
            server.shutdown()
            thread.join()
            config.unlink(missing_ok=True)
