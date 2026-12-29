"""What is recorded about a network, in plain values.

Nothing is worked out here. What a tunnel can carry, or where a forward leads,
is for the engine and the simulator to conclude, each in its own way.
"""
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Optional


@dataclass
class Interface:
    id: str
    host: str
    network: Optional[str]
    address: str
    name: Optional[str] = None
    #: Last seen by its tool longer ago than a record stays current.
    old: bool = False


@dataclass
class Tunnel:
    id: str
    source: str
    target: Optional[str]
    #: "socks", "port_forward", "reverse_tunnel" or "other".
    kind: str = "socks"
    technology: str = "manual"
    #: "connected", "reachable", "unknown" or "disconnected".
    state: str = "connected"
    old: bool = False
    #: Whether a tool reported the tunnel, as opposed to a person.
    by_tool: bool = False
    listens: Optional[str] = None
    port: Optional[int] = None
    protocol: Optional[str] = None
    leads_to: Optional[str] = None
    #: Tunnels it is recorded as depending on.
    needs: list[str] = field(default_factory=list)


@dataclass
class Entry:
    """A line of a host's routing table."""

    id: str
    host: str
    destination: str
    gateway: Optional[str] = None
    tunnel: Optional[str] = None
    interface: Optional[str] = None
    network: Optional[str] = None
    metric: Optional[int] = None
    old: bool = False
    #: "tcp" or "udp" when nothing else gets through by it.
    protocol: Optional[str] = None


@dataclass
class Records:
    #: Hostname by host, and range by network.
    hosts: dict[str, Optional[str]] = field(default_factory=dict)
    networks: dict[str, str] = field(default_factory=dict)
    interfaces: list[Interface] = field(default_factory=list)
    tunnels: list[Tunnel] = field(default_factory=list)
    entries: list[Entry] = field(default_factory=list)

    def to_json(self) -> str:
        """One record on each line, without what is not set."""

        def line(item: Any) -> str:
            return json.dumps({k: v for k, v in asdict(item).items() if v is not None and v is not False and v != []})

        parts = [f'"hosts": {json.dumps(self.hosts)}', f'"networks": {json.dumps(self.networks)}']
        for name in ("interfaces", "tunnels", "entries"):
            items = ",\n    ".join(line(item) for item in getattr(self, name))
            parts.append(f'"{name}": [\n    {items}\n  ]' if items else f'"{name}": []')
        return "{\n  " + ",\n  ".join(parts) + "\n}"

    @classmethod
    def from_json(cls, text: str) -> "Records":
        data = json.loads(text)
        return cls(
            data["hosts"],
            data["networks"],
            [Interface(**{"network": None, **item}) for item in data["interfaces"]],
            [Tunnel(**{"target": None, **item}) for item in data["tunnels"]],
            [Entry(**item) for item in data["entries"]],
        )
