"""Which addresses may be contacted. Everything that connects asks here first."""
import ipaddress
from collections.abc import Iterator
from dataclasses import dataclass

IpAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
IpNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

#: The largest range one scope may cover: a /20 of IPv4.
MAX_ADDRESSES = 4096
#: IPv4 addresses written as IPv6. A connection to one goes to the IPv4 address,
#: past every rule that names it.
MAPPED = ipaddress.IPv6Network("::ffff:0:0/96")


_NEVER = tuple(
    ipaddress.ip_network(item)
    for item in (
        "0.0.0.0/8", "127.0.0.0/8", "169.254.0.0/16", "224.0.0.0/3",
        "::/127", "fe80::/10", "ff00::/8",
    )
)  # fmt: skip


class ScopeError(ValueError):
    pass


@dataclass(frozen=True)
class ScopeRules:
    network: IpNetwork
    exclusions: tuple[IpNetwork, ...] = ()
    #: What the engagement includes of it. None if that was never recorded.
    within: tuple[IpNetwork, ...] | None = None

    @classmethod
    def parse(cls, cidr: str, exclusions: list[str]) -> "ScopeRules":
        try:
            network = ipaddress.ip_network(cidr.strip(), strict=True)
            excluded = tuple(ipaddress.ip_network(item.strip(), strict=False) for item in exclusions)
        except ValueError as error:
            raise ScopeError(str(error)) from error
        if network.num_addresses > MAX_ADDRESSES:
            raise ScopeError(
                f"{network} has {network.num_addresses:,} addresses; "
                f"a scope can cover {MAX_ADDRESSES:,} at most. Split it into smaller ranges."
            )
        if any(network.version == item.version and network.overlaps(item) for item in _NEVER):
            raise ScopeError(f"{network} overlaps a loopback, link-local or multicast range")
        if network.version == 6 and network.overlaps(MAPPED):
            raise ScopeError(f"{network} is IPv4 written as IPv6. Enter the IPv4 range.")
        for item in excluded:
            if item.version != network.version or not item.overlaps(network):
                raise ScopeError(f"The exclusion {item} is outside {network}")
        return cls(network, excluded)

    def allows(self, address: IpAddress) -> bool:
        if address not in self.network or any(address in item for item in self.exclusions):
            return False
        return self.within is None or any(address in item for item in self.within)

    def addresses(self) -> Iterator[IpAddress]:
        return (address for address in self.network.hosts() if self.allows(address))
