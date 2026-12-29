"""Turns advice into forms that are filled in as far as the records allow.

Nothing is guessed: a value is only given when the advice itself names it.
"""
from typing import Optional

from app.routing.facts import EntryFact, InterfaceFact, NetworkFact, TunnelFact
from app.schemas.action import Action, Form


def _form(label: str, form: Form, **values: Optional[str | int]) -> Action:
    return Action(label=label, form=form, values={name: value for name, value in values.items() if value is not None})


def route(
    label: str, host: str, destination: Optional[str] = None, *, tunnel: Optional[str] = None,
    network: Optional[str] = None, protocol: Optional[str] = None,
) -> Action:  # fmt: skip
    return _form(label, "route", host_id=host, destination=destination, tunnel_id=tunnel, network_id=network, protocol=protocol)


def edit_route(entry: EntryFact, label: str = "Correct the route", *, network: Optional[str] = None) -> Action:
    return _form(label, "route-edit", id=entry.id, network_id=network)


def tunnel(
    label: str, *, source: Optional[str] = None, target: Optional[str] = None, type_: Optional[str] = None,
    technology: Optional[str] = None,
) -> Action:  # fmt: skip
    return _form(label, "tunnel", source_host_id=source, target_host_id=target, tunnel_type=type_, technology=technology)


def routed_tunnel(source: Optional[str], target: Optional[str]) -> Action:
    """Of the kinds that can be recorded, a Ligolo-ng agent's own tunnel is the one that takes routes."""
    return tunnel("Record a routed tunnel", source=source, target=target, type_="other", technology="ligolo")


def edit_tunnel(item: TunnelFact, label: str = "Correct the tunnel") -> Action:
    return _form(label, "tunnel-edit", id=item.id)


def report_state(item: TunnelFact, label: str = "Report its state") -> Action:
    return _form(label, "tunnel-state", id=item.id)


def interface(
    who: Optional[str], *, host: Optional[str] = None, network: Optional[str] = None, name: Optional[str] = None
) -> Action:
    label = f"Record an interface of {who}" if who else "Record an interface on it"
    return _form(label, "interface", host_id=host, network_id=network, interface_name=name)


def edit_interface(item: InterfaceFact, label: Optional[str] = None) -> Action:
    return _form(label or f"Correct the interface {item.address.text}", "interface-edit", id=item.id)


def host_at(address: str, network: Optional[str]) -> Action:
    return _form(f"Record the host at {address}", "host", ip_address=address, network_id=network, primary_role="pivot")


def merge(keep: NetworkFact, duplicate: NetworkFact) -> Action:
    return _form("Merge the two networks", "network-merge", id=keep.id, duplicate_id=duplicate.id)
