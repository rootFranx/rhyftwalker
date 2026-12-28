"""Chisel, from its health check and its server log.

Chisel has no management API. What it does offer is GET /health, GET /version,
and, since v1.12.0, one log line when a client session opens and one when it
closes. A tunnel is connected only while both hold: the server is answering,
and its log shows the session open since the server last started.
"""
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from app.ingest.records import ObservedHost, ObservedTunnel, Snapshot
from app.integrations.base import AdapterContext, AdapterError, AdapterResult, request
from app.models.host import HostRole
from app.models.tunnel import TunnelState, TunnelTechnology, TunnelType

SERVER = "server"
FIRST_VERSION_WITH_SESSION_LOG = (1, 12)
#: Only the end of a very large log is read.
MAX_LOG_BYTES = 20 * 1024 * 1024

_LINE = re.compile(r"(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d) server: (.*?)\s*$")
_OPEN = re.compile(r"session#(\d+): Open \(user=(\S+) addr=(\S+) remotes=(.*)\)$")
_CLOSE = re.compile(r"session#(\d+): Close \(")
_HOST = r"\[[^\]]+\]|[^:]*"
_REMOTE = re.compile(
    rf"(?P<reverse>R:)?(?P<local_host>{_HOST}):(?P<local_port>\d+):(?P<remote>.+)$"
)


@dataclass(frozen=True)
class Session:
    number: int
    opened: str
    user: Optional[str]
    address: str
    remotes: tuple[str, ...]

    @property
    def client(self) -> str:
        host = self.address.rpartition(":")[0].strip("[]") or self.address
        return f"{self.user}@{host}" if self.user else host


@dataclass
class LogState:
    sessions: list[Session]
    #: Whether the log shows when the server started.
    start_seen: bool


def parse_log(lines: list[str]) -> LogState:
    """Sessions still open, according to the log's last server run."""
    sessions: dict[int, Session] = {}
    start_seen = False
    for line in lines:
        found = _LINE.search(line)
        if found is None:
            continue
        at, message = found.groups()
        if message.startswith("Listening on "):
            # Numbering restarts with the process, and a killed server logs no closes.
            sessions.clear()
            start_seen = True
        elif opened := _OPEN.match(message):
            number, user, address, remotes = opened.groups()
            sessions[int(number)] = Session(
                number=int(number),
                opened=at,
                user=None if user == "-" else user,
                address=address,
                remotes=tuple(item for item in remotes.split(",") if item and item != "-"),
            )
        elif closed := _CLOSE.match(message):
            sessions.pop(int(closed.group(1)), None)
    return LogState(list(sessions.values()), start_seen)


def read_tail(path: Path) -> tuple[list[str], bool]:
    """The log's lines, and whether its beginning had to be left out."""
    with path.open("rb") as file:
        size = file.seek(0, 2)
        cut = size > MAX_LOG_BYTES
        file.seek(size - MAX_LOG_BYTES if cut else 0)
        lines = file.read(MAX_LOG_BYTES).decode("utf-8", "replace").splitlines()
    return (lines[1:] if cut else lines), cut


def _version(text: str) -> Optional[tuple[int, int]]:
    found = re.match(r"v?(\d+)\.(\d+)", text)
    return (int(found[1]), int(found[2])) if found else None


def read(context: AdapterContext, now: datetime) -> AdapterResult:
    with context.client() as client:
        health = request(client, "GET", "/health")
        if health.status_code != 200 or health.text.strip() != "OK":
            raise AdapterError(
                f"{client.base_url}/health did not answer like Chisel (HTTP {health.status_code}). "
                "A server started with --backend hides it."
            )
        answer = request(client, "GET", "/version")
    version = answer.text.strip()[:100] if answer.status_code == 200 else None
    warnings: list[str] = []
    parsed = _version(version or "")
    if parsed is None or parsed == (0, 0):
        warnings.append("Chisel did not give a release version, so its log format cannot be checked.")
    elif parsed < FIRST_VERSION_WITH_SESSION_LOG:
        raise AdapterError(f"Chisel {version} does not log its sessions. Version 1.12 or later does.")

    try:
        lines, cut = read_tail(context.file(context.config["log_file"]))
    except OSError as error:
        raise AdapterError(f"The Chisel log cannot be read: {error.strerror}") from error
    state = parse_log(lines)
    if cut:
        warnings.append("The log is very large, so only its last 20 MB was read. Older sessions may be missing.")
    elif not state.start_seen:
        warnings.append(
            "The log does not show the server starting, so it may not belong to this server. "
            "Its sessions are reported as unknown."
        )
    trusted = state.start_seen or cut
    return AdapterResult(to_snapshot(context, now, state.sessions, trusted), version, warnings)


def _remote(text: str) -> dict[str, Any]:
    """Split one remote as Chisel logs it, such as R:127.0.0.1:1080:socks."""
    found = _REMOTE.match(text)
    if found is None:
        return {"reverse": text.startswith("R:"), "port": None, "protocol": None, "to": text, "listen": None,
                "address": None}
    remote = found["remote"]
    return {
        "reverse": bool(found["reverse"]),
        "port": int(found["local_port"]) if 0 < int(found["local_port"]) < 65536 else None,
        "protocol": "udp" if remote.endswith("/udp") else "tcp",
        "to": remote,
        "address": found["local_host"].strip("[]")[:255] or None,
        "listen": f"{found['local_host']}:{found['local_port']}",
    }


def to_snapshot(
    context: AdapterContext, now: datetime, sessions: list[Session], trusted: bool
) -> Snapshot:
    snapshot = Snapshot(
        source=context.source,
        observed_at=now,
        hosts=[ObservedHost(key=SERVER, host_id=context.host_id, details={"runs": "Chisel server"})],
    )
    clients: dict[str, list[Session]] = defaultdict(list)
    for session in sessions:
        clients[session.client].append(session)
    for client, own in clients.items():
        remotes: dict[str, list[Session]] = defaultdict(list)
        for session in own:
            for text in session.remotes:
                remotes[text].append(session)
        snapshot.hosts.append(
            ObservedHost(
                key=client,
                observed_name=f"Chisel client {client}",
                # A reverse remote has the client relaying traffic into its own network.
                role=HostRole.PIVOT if any(text.startswith("R:") for text in remotes) else None,
                details={
                    # Possibly a NAT gateway rather than the client itself, which
                    # is why it is not recorded as one of the host's interfaces.
                    "connects_from": sorted({session.address for session in own}),
                    "user": own[0].user,
                },
            )
        )
        for text, holding in remotes.items():
            remote = _remote(text)
            socks = remote["to"] in ("socks", "udpsocks")
            plain = TunnelType.REVERSE_TUNNEL if remote["reverse"] else TunnelType.PORT_FORWARD
            # Traffic enters at the listening side: the server for a reverse remote.
            ends = (SERVER, client) if remote["reverse"] else (client, SERVER)
            snapshot.tunnels.append(
                ObservedTunnel(
                    key=f"{client}/{text}",
                    technology=TunnelTechnology.CHISEL,
                    tunnel_type=TunnelType.SOCKS if socks else plain,
                    source_host_key=ends[0],
                    target_host_key=ends[1],
                    state=TunnelState.CONNECTED if trusted else TunnelState.UNKNOWN,
                    listener_port=remote["port"],
                    listener_protocol=remote["protocol"],
                    listener_address=remote["address"],
                    forwards_to=None if socks else remote["to"][:255],
                    details={
                        "listens_on": remote["listen"],
                        "forwards_to": remote["to"],
                        "sessions": [
                            # The server's own clock, which has no time zone in the log.
                            {"number": s.number, "opened_server_time": s.opened, "address": s.address}
                            for s in holding
                        ],
                    },
                )
            )
    return snapshot
