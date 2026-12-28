"""Ligolo-ng, through the HTTP API its proxy serves (v0.8 and later).

Read-only: signs in, then reads agents, listeners and TUN interfaces.

The API lists every agent seen since the proxy started and does not say which
are still there. So only `Running`, which Ligolo clears when the session drops,
is taken to mean that a tunnel is up. An idle agent is reported as alive only
if one of its listeners is online, since that is the one place Ligolo says so.
"""
import re
import uuid
from datetime import datetime
from typing import Any, Optional

import httpx
from pydantic import BaseModel, Field, TypeAdapter, ValidationError

from app.ingest.records import (
    ObservedHost,
    ObservedInterface,
    ObservedRoute,
    ObservedTunnel,
    Snapshot,
    interface_details,
    route_destination,
)
from app.integrations.base import AdapterContext, AdapterError, AdapterResult, request
from app.models.host import HostRole
from app.models.tunnel import TunnelState, TunnelTechnology, TunnelType

PROXY = "proxy"


class AgentInterface(BaseModel):
    name: str = Field(alias="Name")
    mac: Optional[str] = Field(default=None, alias="HardwareAddr")
    addresses: Optional[list[str]] = Field(default=None, alias="Addresses")


class Agent(BaseModel):
    name: str = Field(alias="Name")
    session_id: str = Field(alias="SessionID", min_length=1)
    network: Optional[list[AgentInterface]] = Field(default=None, alias="Network")
    remote_address: Optional[str] = Field(default=None, alias="RemoteAddr")
    interface: str = Field(default="", alias="Interface")
    running: bool = Field(alias="Running")


class TunRoute(BaseModel):
    destination: str = Field(alias="Destination")
    active: bool = Field(alias="Active")


class TunInterface(BaseModel):
    routes: Optional[list[TunRoute]] = Field(default=None, alias="Routes")
    active: bool = Field(alias="Active")


class Listener(BaseModel):
    session_id: str = Field(alias="SessionID")
    network: str = Field(alias="Network")
    listen_address: str = Field(alias="ListenerAddr")
    redirect_address: str = Field(alias="RedirectAddr")
    online: Optional[bool] = Field(default=None, alias="Online")


_AGENTS = TypeAdapter(dict[str, Agent])
_TUNS = TypeAdapter(dict[str, TunInterface])
_LISTENERS = TypeAdapter(Optional[list[Listener]])

#: Sign-in tokens, kept in memory only. They last an hour, so a token is tied to
#: every setting it was obtained with: a changed one has to prove itself at once.
_tokens: dict[tuple[uuid.UUID, str, str, str], str] = {}


def _sign_in(client: httpx.Client, context: AdapterContext) -> str:
    password = context.file(context.config["password_file"]).read_text("utf-8").strip()
    response = request(
        client, "POST", "/api/auth",
        json={"Username": context.config["username"], "Password": password},
    )  # fmt: skip
    # Ligolo answers a wrong password with a 500, so the body has to be read too.
    if response.status_code in (401, 403) or "invalid credentials" in response.text[:500]:
        raise AdapterError("Ligolo-ng refused the user name or password")
    try:
        token = response.json()["token"]
    except (ValueError, KeyError, TypeError):
        token = None
    if response.status_code != 200 or not isinstance(token, str):
        raise AdapterError(
            f"{client.base_url} did not answer like a Ligolo-ng API (HTTP {response.status_code}). "
            "It needs version 0.8 or later with web.enabled set to true."
        )
    return token


def _read(client: httpx.Client, context: AdapterContext, path: str, shape: TypeAdapter[Any]) -> Any:
    config = context.config
    key = (context.integration_id, config["url"], config["username"], config["password_file"])
    for attempt in range(2):
        token = _tokens.get(key)
        if token is None:
            token = _tokens[key] = _sign_in(client, context)
        response = request(client, "GET", path, headers={"Authorization": token})
        if response.status_code == 401 and attempt == 0:
            del _tokens[key]
            continue
        break
    if response.status_code != 200:
        raise AdapterError(f"Ligolo-ng answered {path} with HTTP {response.status_code}")
    try:
        return shape.validate_json(response.content)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"])
        raise AdapterError(
            f"Ligolo-ng's answer to {path} is not in a known form ({where or 'body'}: {first['msg']})"
        ) from error


def _mac(value: Optional[str]) -> Optional[str]:
    """None for devices without one, such as loopback and TUN."""
    if not value or not re.fullmatch(r"[0-9a-fA-F]{2}(:[0-9a-fA-F]{2}){5}", value):
        return None
    return None if value == "00:00:00:00:00:00" else value.lower()


def _host(address: str) -> Optional[str]:
    return address.rpartition(":")[0].strip("[]")[:255] or None


def _port(address: str) -> Optional[int]:
    port = address.rpartition(":")[2]
    return int(port) if port.isdigit() and 0 < int(port) < 65536 else None


def read(context: AdapterContext, now: datetime) -> AdapterResult:
    with context.client() as client:
        agents = _read(client, context, "/api/v1/agents", _AGENTS)
        tuns = _read(client, context, "/api/v1/interfaces", _TUNS)
        listeners = _read(client, context, "/api/v1/listeners", _LISTENERS) or []
    return AdapterResult(to_snapshot(context, now, list(agents.values()), tuns, listeners))


def to_snapshot(
    context: AdapterContext,
    now: datetime,
    agents: list[Agent],
    tuns: dict[str, TunInterface],
    listeners: list[Listener],
) -> Snapshot:
    snapshot = Snapshot(
        source=context.source,
        observed_at=now,
        hosts=[
            ObservedHost(key=PROXY, host_id=context.host_id, details={"runs": "Ligolo-ng proxy"})
        ],
    )
    known = {agent.session_id for agent in agents}
    carrying = {agent.interface: agent.session_id for agent in agents if agent.running}
    for agent in agents:
        own = [item for item in listeners if item.session_id == agent.session_id]
        online = {item.online for item in own if item.online is not None}
        # None means Ligolo does not say.
        alive = True if agent.running else (next(iter(online)) if len(online) == 1 else None)
        _add_agent(snapshot, agent, alive)
    for listener in listeners:
        if listener.session_id in known:
            _add_listener(snapshot, listener)
    for name, tun in tuns.items():
        for route in tun.routes or []:
            # Inactive means it is only in Ligolo's configuration file.
            if not route.active:
                continue
            destination = route_destination(route.destination)
            if destination is not None:
                snapshot.routes.append(
                    ObservedRoute(
                        host_key=PROXY,
                        destination=destination,
                        interface_name=name,
                        tunnel_key=carrying.get(name),
                    )
                )
    return snapshot


def _add_agent(snapshot: Snapshot, agent: Agent, alive: Optional[bool]) -> None:
    key = agent.session_id
    _, separator, hostname = agent.name.rpartition("@")
    snapshot.hosts.append(
        ObservedHost(
            key=key,
            hostname=hostname if separator and hostname else None,
            observed_name=agent.name or f"Ligolo agent {key}",
            # Relaying a running tunnel is what makes a host a pivot.
            role=HostRole.PIVOT if agent.running else None,
            fresh=alive is True,
            details={
                "agent": agent.name,
                "session_id": key,
                "remote_address": agent.remote_address,
                "session_alive": alive,
            },
        )
    )
    for interface in agent.network or []:
        for value in interface.addresses or []:
            try:
                parsed = interface_details(value)
            except ValueError:
                snapshot.warnings.append(f"Ignored an unreadable address from {agent.name}: {value}")
                continue
            if parsed is not None:
                address, cidr = parsed
                snapshot.interfaces.append(
                    ObservedInterface(
                        host_key=key,
                        address=address,
                        name=interface.name,
                        mac=_mac(interface.mac),
                        cidr=cidr,
                    )
                )
    if agent.running:
        state, note = TunnelState.CONNECTED, "Ligolo reports the tunnel as running."
    elif alive:
        state, note = TunnelState.REACHABLE, "The agent is connected, but its tunnel is not started."
    else:
        state = TunnelState.DISCONNECTED
        note = "The tunnel is not running. Ligolo does not say whether the agent is still connected."
    snapshot.tunnels.append(
        ObservedTunnel(
            key=key,
            technology=TunnelTechnology.LIGOLO,
            tunnel_type=TunnelType.OTHER,
            source_host_key=PROXY,
            target_host_key=key,
            state=state,
            details={
                "session_id": key,
                "agent": agent.name,
                "agent_address": agent.remote_address,
                "tun_interface": agent.interface or None,
                "note": note,
            },
        )
    )


def _add_listener(snapshot: Snapshot, item: Listener) -> None:
    state = {True: TunnelState.CONNECTED, False: TunnelState.DISCONNECTED, None: TunnelState.UNKNOWN}
    snapshot.tunnels.append(
        ObservedTunnel(
            key=f"{item.session_id}/listener/{item.network}/{item.listen_address}/{item.redirect_address}",
            technology=TunnelTechnology.LIGOLO,
            tunnel_type=TunnelType.REVERSE_TUNNEL,
            # Connections enter at the agent and come out at the proxy.
            source_host_key=item.session_id,
            target_host_key=PROXY,
            state=state[item.online],
            listener_port=_port(item.listen_address),
            listener_protocol=item.network[:16],
            listener_address=_host(item.listen_address),
            forwards_to=item.redirect_address[:255] or None,
            details={
                "session_id": item.session_id,
                "listens_on": item.listen_address,
                "forwards_to": item.redirect_address,
            },
        )
    )
