"""How far a record can be trusted, and for how long.

Nothing here is a score. A basis says how something is known, freshness says how
long ago, and a route is only as good as the weakest of its steps.
"""
import enum
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Optional

from app.models.provenance import STALE_AFTER
from app.models.tunnel import TunnelState

#: How long a tool's own confirmation counts as verification. Tools are asked
#: every 15 seconds unless set otherwise.
VERIFIED_FOR = timedelta(minutes=5)
#: How long a report of a tunnel's state counts as current. Tunnels drop without notice.
STATE_CURRENT_FOR = timedelta(minutes=15)


class Basis(str, enum.Enum):
    """How something is known, strongest first."""

    #: The tool that carries the tunnel confirmed it a moment ago.
    VERIFIED = "verified"
    #: An integration or a collector said so.
    REPORTED = "reported"
    #: An operator entered it.
    CONFIGURED = "configured"
    #: Follows from other records, but nobody stated it.
    INFERRED = "inferred"
    UNKNOWN = "unknown"


class Freshness(str, enum.Enum):
    """How old the information is, best first."""

    CURRENT = "current"
    AGEING = "ageing"
    #: Entered by hand, so it has a date but no later check to go by.
    UNDATED = "undated"
    STALE = "stale"


BASIS_ORDER = list(Basis)
FRESHNESS_ORDER = list(Freshness)


@dataclass(frozen=True, slots=True)
class Trust:
    """Where a record came from, as every kind of record keeps it."""

    source: str
    recorded_at: datetime
    observed_at: Optional[datetime]
    stale_since: Optional[datetime]
    confirmed: bool


@dataclass(frozen=True, slots=True)
class Standing:
    basis: Basis
    freshness: Freshness
    as_of: Optional[datetime]

    @property
    def stale(self) -> bool:
        return self.freshness is Freshness.STALE


def standing_of_record(trust: Trust, now: datetime) -> Standing:
    """For interfaces and routing entries, which change rarely."""
    if trust.observed_at is None:
        return Standing(Basis.CONFIGURED, Freshness.UNDATED, trust.recorded_at)
    old = trust.stale_since is not None or now - trust.observed_at > STALE_AFTER
    return Standing(Basis.REPORTED, Freshness.STALE if old else Freshness.CURRENT, trust.observed_at)


def standing_of_state(
    state: TunnelState,
    reported_at: Optional[datetime],
    verified_at: Optional[datetime],
    stale_since: Optional[datetime],
    now: datetime,
) -> Standing:
    """For whether a tunnel is up."""
    by_tool = verified_at is not None and (reported_at is None or verified_at >= reported_at)
    as_of = verified_at if by_tool else reported_at
    age = now - as_of if as_of else None
    if age is None:
        freshness = Freshness.UNDATED
    elif stale_since is not None or age > STALE_AFTER:
        freshness = Freshness.STALE
    elif age > STATE_CURRENT_FOR:
        freshness = Freshness.AGEING
    else:
        freshness = Freshness.CURRENT
    if state is TunnelState.UNKNOWN or age is None:
        basis = Basis.UNKNOWN
    elif not by_tool:
        basis = Basis.CONFIGURED
    else:
        basis = Basis.VERIFIED if age <= VERIFIED_FOR and stale_since is None else Basis.REPORTED
    return Standing(basis, freshness, as_of)


def weakest(standings: list[Standing]) -> Standing:
    """A chain is as good as its worst basis, its worst age and its oldest date."""
    dates = [s.as_of for s in standings if s.as_of]
    return Standing(
        max((s.basis for s in standings), key=BASIS_ORDER.index),
        max((s.freshness for s in standings), key=FRESHNESS_ORDER.index),
        min(dates) if dates else None,
    )
