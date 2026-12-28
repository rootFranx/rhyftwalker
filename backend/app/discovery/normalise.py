"""Turns collector output into Snapshots."""
import uuid
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.discovery.collect_local import FORMAT
from app.discovery.probe import ProbeReport
from app.ingest.records import (
    ObservedHost,
    ObservedInterface,
    ObservedRoute,
    Snapshot,
    Source,
    interface_details,
    route_destination,
)
from app.models.provenance import EntityType, SourceKind


class ReportedInterface(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    mac: Optional[str] = Field(default=None, pattern=r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")
    up: Optional[bool] = None
    addresses: list[str] = Field(max_length=256)

    @field_validator("mac", mode="before")
    @classmethod
    def _blank_mac(cls, value: Any) -> Any:
        """Tunnel and loopback devices report no MAC, or one that is all zeros."""
        return None if value in ("", "00:00:00:00:00:00") else value


class ReportedRoute(BaseModel):
    destination: str = Field(max_length=64)
    gateway: Optional[str] = Field(default=None, max_length=64)
    interface: Optional[str] = Field(default=None, max_length=100)
    metric: Optional[int] = Field(default=None, ge=0, le=2**32)


class LocalReport(BaseModel):
    """The file collect_local.py writes."""

    model_config = ConfigDict(extra="ignore")

    format: Literal["rhyftwalker-interfaces/1"]
    collected_at: AwareDatetime
    machine_id: str = Field(min_length=1, max_length=100)
    hostname: Optional[str] = Field(default=None, max_length=255)
    platform: str = Field(max_length=50)
    interfaces: list[ReportedInterface] = Field(max_length=1000)
    routes: list[ReportedRoute] = Field(max_length=5000)


assert LocalReport.model_fields["format"].annotation == Literal[FORMAT]  # type: ignore[valid-type]


def local_snapshot(
    report: LocalReport,
    *,
    host_id: Optional[uuid.UUID] = None,
    machine: Optional[str] = None,
    observed_at: Optional[datetime] = None,
) -> Snapshot:
    key = machine or report.machine_id
    name = f"interfaces of {report.hostname or 'an unnamed machine'}"
    snapshot = Snapshot(
        source=Source(SourceKind.DISCOVERY, f"local:{key}", name),
        observed_at=observed_at or report.collected_at,
        hosts=[
            ObservedHost(
                key=key,
                hostname=report.hostname,
                host_id=host_id,
                details={"collection": "local interfaces", "platform": report.platform},
            )
        ],
    )
    for item in report.interfaces:
        for value in item.addresses:
            try:
                parsed = interface_details(value)
            except ValueError:
                snapshot.warnings.append(f"Ignored an unreadable address on {item.name}: {value}")
                continue
            if parsed is not None:
                address, cidr = parsed
                snapshot.interfaces.append(
                    ObservedInterface(
                        host_key=key,
                        address=address,
                        name=item.name,
                        mac=item.mac,
                        cidr=cidr,
                        details={} if item.up is None else {"up": item.up},
                    )
                )
    own = {str(item.address) for item in snapshot.interfaces}
    seen: set[tuple[str, Optional[str], Optional[str]]] = set()
    for route in report.routes:
        try:
            destination = route_destination(route.destination)
        except ValueError:
            snapshot.warnings.append(f"Ignored an unreadable route: {route.destination}")
            continue
        # Windows lists every address it owns, and each broadcast address, as a route.
        address, _, prefix = (destination or "").partition("/")
        host_route = prefix in ("32", "128")
        if destination is None or (host_route and (address in own or route.gateway is None)):
            continue
        identity = (destination, route.gateway, route.interface)
        if identity not in seen:
            seen.add(identity)
            snapshot.routes.append(
                ObservedRoute(
                    host_key=key,
                    destination=destination,
                    gateway=route.gateway,
                    interface_name=route.interface,
                    metric=route.metric,
                )
            )
    return snapshot


def probe_snapshot(
    report: ProbeReport, *, scope_id: uuid.UUID, cidr: str, network_id: uuid.UUID, observed_at: datetime
) -> Snapshot:
    probed = report.probed

    def covers(type_: EntityType, key: str) -> bool:
        # Addresses that were never reached say nothing about whether a host left.
        return type_ in (EntityType.HOST, EntityType.INTERFACE) and key.rsplit("/", 1)[-1] in probed

    snapshot = Snapshot(
        source=Source(SourceKind.DISCOVERY, f"scope:{scope_id}", f"scan of {cidr}"),
        observed_at=observed_at,
        covers=covers,
        warnings=list(report.warnings),
    )
    for item in report.results:
        details = {
            "collection": "remote discovery",
            "open_ports": item.open_ports,
            "refused_ports": item.refused_ports,
        }
        if item.reverse_name:
            details["reverse_dns"] = item.reverse_name
        snapshot.hosts.append(
            # A reverse DNS name is what a name server says, not what the host
            # calls itself, so it is a label and not a hostname.
            ObservedHost(
                key=item.address,
                observed_name=item.reverse_name or item.address,
                details=details,
            )
        )
        snapshot.interfaces.append(
            ObservedInterface(host_key=item.address, address=item.address, network_id=network_id)
        )
    return snapshot
