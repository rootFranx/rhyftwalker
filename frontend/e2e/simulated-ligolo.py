"""A stand-in for a Ligolo-ng proxy, for the browser suite only.

It answers like the API in the source of Ligolo-ng v0.9.3. It is not Ligolo-ng
and proves nothing about a real one. POST /running with true or false plays the
part of a session coming up or dropping.
"""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

running = True


def answers() -> dict:
    return {
        "agents": {
            "1": {
                "Name": "svc@edge-07", "SessionID": "5f0c", "RemoteAddr": "203.0.113.7:50000",
                "Interface": "ligolo" if running else "", "Running": running, "Listeners": [],
                "Network": [
                    {"Index": 1, "Name": "lo", "HardwareAddr": "", "Addresses": ["127.0.0.1/8"]},
                    {"Index": 2, "Name": "eth0", "HardwareAddr": "00:1b:21:aa:bb:cc", "Addresses": ["10.44.0.5/24"]},
                    {"Index": 3, "Name": "eth1", "HardwareAddr": "00:1b:21:aa:bb:cd", "Addresses": ["10.55.0.5/24"]},
                ],
            }
        },
        "interfaces": {"ligolo": {"Active": running, "Routes": [{"Destination": "10.55.0.0/24", "Active": running}]}},
        "listeners": None,
    }  # fmt: skip


class Handler(BaseHTTPRequestHandler):
    def reply(self, status: int, body: object) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        global running
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/running":
            running = body
            return self.reply(200, running)
        if body == {"Username": "ligolo", "Password": "simulated"}:
            return self.reply(200, {"token": "t"})
        self.reply(500, {"error": "invalid credentials"})

    def do_GET(self) -> None:
        if self.headers.get("Authorization") != "t":
            return self.reply(401, {"error": "invalid token"})
        self.reply(200, answers()[self.path.removeprefix("/api/v1/")])

    def log_message(self, *_: object) -> None:
        pass


ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
