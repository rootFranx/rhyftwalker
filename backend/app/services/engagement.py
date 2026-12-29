"""Changing the details of an engagement, and seeing what they mean for the records."""
import ipaddress
import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.discovery.engagement import STANDINGS, Engagement, ScopeStanding
from app.discovery.scope import MAX_ADDRESSES, ScopeError
from app.events.bus import record_event
from app.ingest.reconcile import jsonable
from app.models.discovery import DiscoveryScope
from app.models.event import EventSource
from app.models.host import Host, HostRole, NetworkInterface
from app.models.network import Network
from app.models.operation import Operation
from app.models.provenance import ReviewStatus
from app.schemas.operation import ScopeCheck, ScopeItem, ScopeReport

DETAILS = (
    "client", "reference", "description", "starts_on", "ends_on", "rules_of_engagement", "notes",
    "included_ranges", "excluded_ranges",
)  # fmt: skip


class EngagementError(Exception):
    """The details contradict each other; the message says how."""


def check_dates(starts_on: Any, ends_on: Any) -> None:
    if starts_on and ends_on and ends_on < starts_on:
        raise EngagementError("The engagement cannot end before it starts.")


def update_details(session: Session, operation: Operation, values: dict[str, Any]) -> None:
    changed = {name: value for name, value in values.items() if name in DETAILS and getattr(operation, name) != value}
    if not changed:
        return
    check_dates(changed.get("starts_on", operation.starts_on), changed.get("ends_on", operation.ends_on))
    previous = {name: jsonable(getattr(operation, name)) for name in changed}
    for name, value in changed.items():
        setattr(operation, name, value)
    session.flush()
    record_event(
        session,
        operation_id=operation.id,
        event_type="engagement_updated",
        source=EventSource.USER,
        about=operation,
        payload={"changes": {name: jsonable(value) for name, value in changed.items()}, "previous": previous},
    )


#: What there is nothing to say about.
_PLAIN = (ScopeStanding.INCLUDED, ScopeStanding.UNSTATED)


def report(session: Session, operation: Operation) -> ScopeReport:
    """Every record that is outside the engagement, wholly or in part."""
    engagement = Engagement.of(operation)

    def ranges(model: Any, *conditions: Any) -> list[ScopeItem]:
        rows: Any = session.execute(select(model.id, model.cidr).where(model.operation_id == operation.id, *conditions))
        found = [ScopeItem(id=row[0], standing=engagement.standing(ipaddress.ip_network(row[1]))) for row in rows]
        return [item for item in found if item.standing not in _PLAIN]

    standings: dict[uuid.UUID, set[ScopeStanding]] = defaultdict(set)
    addresses = session.execute(
        select(Host.id, Host.primary_role, NetworkInterface.ip_address)
        .join(NetworkInterface, NetworkInterface.host_id == Host.id)
        .where(
            Host.operation_id == operation.id,
            Host.review_status != ReviewStatus.REJECTED,
            NetworkInterface.review_status != ReviewStatus.REJECTED,
        )
    )
    for host_id, role, address in addresses:
        standing = engagement.standing(ipaddress.ip_network(address.split("%")[0]))
        # The operator's own machine is rarely part of what is assessed.
        if role is not HostRole.OPERATOR or standing is ScopeStanding.EXCLUDED:
            standings[host_id].add(standing)
    hosts = []
    for host_id, found in standings.items():
        worst = min(found, key=STANDINGS.index)
        # With another address inside, the host itself is part of the engagement.
        if worst is ScopeStanding.EXCLUDED or found == {ScopeStanding.OUTSIDE}:
            hosts.append(ScopeItem(id=host_id, standing=worst))
    return ScopeReport(
        window=engagement.window(datetime.now(timezone.utc)),
        networks=ranges(Network, Network.review_status != ReviewStatus.REJECTED),
        hosts=hosts,
        scan_ranges=ranges(DiscoveryScope),
    )


def check(operation: Operation, cidr: str, exclusions: list[str]) -> ScopeCheck:
    """What would happen to a scan of this range. Raises ScopeError if it is not one."""
    engagement, now = Engagement.of(operation), datetime.now(timezone.utc)
    network = ipaddress.ip_network(cidr.strip(), strict=True)
    refusal, addresses = engagement.why_not_now(now), 0
    try:
        rules = engagement.rules(cidr, exclusions)
        addresses = sum(1 for _ in rules.addresses())
    except ScopeError as error:
        refusal = str(error)
    assert addresses <= MAX_ADDRESSES
    return ScopeCheck(
        standing=engagement.standing(network), window=engagement.window(now), allowed=refusal is None,
        detail=refusal, addresses=addresses,
    )  # fmt: skip
