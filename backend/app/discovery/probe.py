"""Finds hosts by opening ordinary TCP connections.

A host counts as present only if it answered: it accepted a connection, or
actively refused one. No raw packets, so no special privileges, and nothing
is sent after connecting. An open port is recorded as an open port; it is not
taken as evidence of an operating system, a service or a role.
"""
import asyncio
import errno
import ipaddress
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Optional

from app.discovery.scope import IpAddress, ScopeRules

DEFAULT_PORTS = (22, 80, 135, 139, 443, 445, 3389, 8080)
#: Below this many addresses, uniform answers are not suspicious.
_MIDDLEBOX_MINIMUM = 16
_MIDDLEBOX_SHARE = 0.9
_STOP_CHECK_SECONDS = 0.2


@dataclass(frozen=True)
class ProbeSettings:
    ports: tuple[int, ...] = DEFAULT_PORTS
    timeout_seconds: float = 1.0
    concurrency: int = 32
    connections_per_second: int = 100
    resolve_names: bool = False


@dataclass
class ProbeResult:
    address: str
    open_ports: list[int] = field(default_factory=list)
    refused_ports: list[int] = field(default_factory=list)
    reverse_name: Optional[str] = None

    @property
    def answered(self) -> bool:
        return bool(self.open_ports or self.refused_ports)


@dataclass
class ProbeReport:
    results: list[ProbeResult] = field(default_factory=list)
    probed: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)
    stopped: bool = False


class _Pacer:
    """Spaces connections evenly, across all workers."""

    def __init__(self, per_second: int, should_stop: Callable[[], bool]) -> None:
        self._gap = 1 / per_second
        self._next = 0.0
        self._should_stop = should_stop

    async def wait(self) -> None:
        now = asyncio.get_running_loop().time()
        slot = max(now, self._next)
        self._next = slot + self._gap
        # At a slow rate the last worker's turn is many seconds away. Sleeping it
        # out in one go would keep a stopped scan alive that long.
        while (left := slot - asyncio.get_running_loop().time()) > 0 and not self._should_stop():
            await asyncio.sleep(min(left, _STOP_CHECK_SECONDS))


async def connect(address: str, port: int, timeout: float) -> str:
    """"open", "refused" or "silent"."""
    try:
        async with asyncio.timeout(timeout):
            _, writer = await asyncio.open_connection(address, port)
    except ConnectionRefusedError:
        return "refused"
    except (TimeoutError, OSError) as error:
        if isinstance(error, OSError) and error.errno in (errno.EMFILE, errno.ENFILE):
            raise
        return "silent"
    writer.close()
    try:
        await writer.wait_closed()
    except OSError:
        pass
    return "open"


async def _reverse_name(address: str) -> Optional[str]:
    loop = asyncio.get_running_loop()
    try:
        async with asyncio.timeout(3):
            name, _ = await loop.getnameinfo((address, 0), 0)
    except (TimeoutError, OSError):
        return None
    return None if name == address else name


async def probe_scope(
    rules: ScopeRules,
    settings: ProbeSettings,
    *,
    on_progress: Callable[[int], None] = lambda _done: None,
    should_stop: Callable[[], bool] = lambda: False,
    targets: Optional[Iterable[IpAddress]] = None,
) -> ProbeReport:
    report = ProbeReport()
    pacer = _Pacer(settings.connections_per_second, should_stop)
    queue = iter(rules.addresses() if targets is None else targets)

    async def probe_address(address: IpAddress) -> Optional[ProbeResult]:
        result = ProbeResult(str(address))
        for port in settings.ports:
            await pacer.wait()
            if should_stop():
                return None
            # The scope is checked again here, right before anything is sent.
            if not rules.allows(address):
                raise PermissionError(f"{address} is outside the authorised scope")
            outcome = await connect(result.address, port, settings.timeout_seconds)
            if outcome == "open":
                result.open_ports.append(port)
            elif outcome == "refused":
                result.refused_ports.append(port)
        if result.answered and settings.resolve_names:
            result.reverse_name = await _reverse_name(result.address)
        return result

    async def worker() -> None:
        for address in queue:
            if should_stop():
                return
            result = await probe_address(address)
            if result is None:
                return
            report.probed.add(result.address)
            if result.answered:
                report.results.append(result)
            on_progress(len(report.probed))

    async with asyncio.TaskGroup() as group:
        for _ in range(settings.concurrency):
            group.create_task(worker())
    report.stopped = should_stop()
    report.results.sort(key=lambda item: ipaddress.ip_address(item.address))
    _discard_middlebox_answers(report)
    return report


def _discard_middlebox_answers(report: ProbeReport) -> None:
    """Firewalls, proxies and NAT can answer for a whole range. If nearly every
    address gave the same answer, that answer is not evidence of a host."""
    if len(report.probed) < _MIDDLEBOX_MINIMUM or not report.results:
        return

    def signature(item: ProbeResult) -> tuple[tuple[int, ...], tuple[int, ...]]:
        return tuple(item.open_ports), tuple(item.refused_ports)

    common, count = Counter(map(signature, report.results)).most_common(1)[0]
    if count < _MIDDLEBOX_SHARE * len(report.probed):
        return
    report.results = [item for item in report.results if signature(item) != common]
    report.warnings.append(
        f"{count} of {len(report.probed)} addresses gave the identical answer, which usually means "
        "a firewall, proxy or NAT is replying for them. Those were not recorded as hosts."
    )
