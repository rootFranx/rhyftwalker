"""What the engagement allows to be contacted, and when.

The one place that answers this. Accepting a range for scanning, starting a
scan and carrying one out all ask here, so the interface only repeats what
would be refused anyway.
"""
import enum
import ipaddress
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Optional

from app.discovery.scope import MAPPED, IpNetwork, ScopeError, ScopeRules
from app.models.operation import Operation

#: A date in a contract does not say in which time zone. A scan is only refused
#: once it is outside the engagement everywhere on Earth.
_FIRST_MIDNIGHT, _LAST_MIDNIGHT = timezone(timedelta(hours=14)), timezone(timedelta(hours=-12))


class ScopeStanding(str, enum.Enum):
    """How a range stands to the engagement, worst first."""

    EXCLUDED = "excluded"
    OUTSIDE = "outside"
    PARTLY_OUTSIDE = "partly_outside"
    #: The rest of it may be contacted. The excluded part never is.
    PARTLY_EXCLUDED = "partly_excluded"
    INCLUDED = "included"
    #: Nobody recorded what is included.
    UNSTATED = "unstated"


STANDINGS = list(ScopeStanding)
#: Those that stop a scan.
REFUSED = (ScopeStanding.EXCLUDED, ScopeStanding.OUTSIDE, ScopeStanding.PARTLY_OUTSIDE)


class Window(str, enum.Enum):
    UNSET = "unset"
    BEFORE = "before"
    OPEN = "open"
    AFTER = "after"


def canonical_range(value: str) -> str:
    """"10.0.0.0/24" or a single address. Raises ValueError with a message to show."""
    network = ipaddress.ip_network(value.strip(), strict=True)
    if network.version == 6 and network.overlaps(MAPPED):
        raise ValueError(f"{network} is IPv4 written as IPv6. Enter the IPv4 range.")
    return str(network)


def _overlapping(range_: IpNetwork, others: Iterable[IpNetwork]) -> tuple[IpNetwork, ...]:
    return tuple(item for item in others if item.version == range_.version and item.overlaps(range_))


def _covered(range_: IpNetwork, others: Iterable[IpNetwork]) -> bool:
    """Whether they hold all of it, together if need be."""
    same: list[Any] = list(_overlapping(range_, others))
    # Ranges that fill a larger one collapse into it, so one of them is enough.
    return any(range_.subnet_of(item) for item in ipaddress.collapse_addresses(same))


@dataclass(frozen=True)
class Engagement:
    included: tuple[IpNetwork, ...] = ()
    excluded: tuple[IpNetwork, ...] = ()
    starts_on: Optional[date] = None
    ends_on: Optional[date] = None

    @classmethod
    def of(cls, operation: Operation) -> "Engagement":
        return cls(
            tuple(ipaddress.ip_network(item) for item in operation.included_ranges),
            tuple(ipaddress.ip_network(item) for item in operation.excluded_ranges),
            operation.starts_on,
            operation.ends_on,
        )

    def standing(self, range_: IpNetwork) -> ScopeStanding:
        if _covered(range_, self.excluded):
            return ScopeStanding.EXCLUDED
        if self.included and not _covered(range_, self.included):
            some = _overlapping(range_, self.included)
            return ScopeStanding.PARTLY_OUTSIDE if some else ScopeStanding.OUTSIDE
        if _overlapping(range_, self.excluded):
            return ScopeStanding.PARTLY_EXCLUDED
        return ScopeStanding.INCLUDED if self.included else ScopeStanding.UNSTATED

    def window(self, now: datetime) -> Window:
        if self.starts_on is None and self.ends_on is None:
            return Window.UNSET
        if self.starts_on and now < datetime.combine(self.starts_on, time(), _FIRST_MIDNIGHT):
            return Window.BEFORE
        if self.ends_on and now >= datetime.combine(self.ends_on, time(), _LAST_MIDNIGHT) + timedelta(days=1):
            return Window.AFTER
        return Window.OPEN

    def why_not_range(self, range_: IpNetwork) -> Optional[str]:
        """Why nothing in a range may be scanned, or all of it may not. None if it may."""
        standing = self.standing(range_)
        if standing is ScopeStanding.EXCLUDED:
            return f"{range_} is excluded from this engagement."
        if standing is ScopeStanding.OUTSIDE:
            return f"{range_} is outside the ranges included in this engagement."
        if standing is ScopeStanding.PARTLY_OUTSIDE:
            within = ", ".join(str(item) for item in _overlapping(range_, self.included)[:3])
            return f"Only part of {range_} is included in this engagement: {within}."
        return None

    def why_not_now(self, now: datetime) -> Optional[str]:
        window = self.window(now)
        if window is Window.BEFORE:
            return f"This engagement only starts on {self.starts_on}."
        if window is Window.AFTER:
            return f"This engagement ended on {self.ends_on}."
        return None

    def rules(self, cidr: str, exclusions: list[str]) -> ScopeRules:
        """The addresses of a scan range that may be contacted. Raises ScopeError if none may."""
        own = ScopeRules.parse(cidr, exclusions)
        if (problem := self.why_not_range(own.network)) is not None:
            raise ScopeError(problem)
        limited = ScopeRules(
            own.network,
            own.exclusions + _overlapping(own.network, self.excluded),
            _overlapping(own.network, self.included) if self.included else None,
        )
        if next(limited.addresses(), None) is None:
            raise ScopeError(f"Every address of {own.network} is excluded.")
        return limited
