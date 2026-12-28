#!/usr/bin/env python3
"""Report this machine's own interfaces and routing table as JSON.

Contacts nothing: it only asks the operating system. Uses the standard
library alone, so it can be copied to any machine with Python 3.8 or later:

    python3 collect_local.py > interfaces.json

and the result imported on RHYFTWALKER's Discovery page.
"""
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
from datetime import datetime, timezone

FORMAT = "rhyftwalker-interfaces/1"
TIMEOUT_SECONDS = 20

_WINDOWS_SCRIPT = """
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$adapters = @(Get-NetAdapter -IncludeHidden | Select-Object ifIndex, MacAddress, @{n='Status';e={"$($_.Status)"}})
$addresses = @(Get-NetIPAddress | Select-Object ifIndex, InterfaceAlias, IPAddress, PrefixLength)
$routes = @(Get-NetRoute | Select-Object ifIndex, InterfaceAlias, DestinationPrefix, NextHop, RouteMetric)
@{adapters=$adapters; addresses=$addresses; routes=$routes} | ConvertTo-Json -Depth 4 -Compress
"""


class CollectionError(Exception):
    pass


def _run(command):
    try:
        done = subprocess.run(command, capture_output=True, timeout=TIMEOUT_SECONDS, check=False)
    except FileNotFoundError:
        raise CollectionError(f"{command[0]} is not installed on this machine") from None
    except subprocess.TimeoutExpired:
        raise CollectionError(f"{command[0]} did not finish in {TIMEOUT_SECONDS} seconds") from None
    if done.returncode != 0:
        detail = done.stderr.decode("utf-8", "replace").strip()[:300]
        raise CollectionError(f"{' '.join(command[:3])} failed: {detail or done.returncode}")
    return done.stdout.decode("utf-8", "replace")


def _parse(text, what):
    try:
        return json.loads(text) if text.strip() else []
    except ValueError:
        raise CollectionError(f"{what} did not return JSON; iproute2 is required") from None


def parse_linux(addresses, routes):
    """Combine `ip -j address` with `ip -j route` and `ip -j -6 route`."""
    interfaces = [
        {
            "name": link.get("ifname"),
            "mac": link.get("address") if link.get("link_type") == "ether" else None,
            "up": "UP" in link.get("flags", []),
            "addresses": [
                f"{item['local']}/{item['prefixlen']}"
                for item in link.get("addr_info", [])
                if "local" in item
            ],
        }
        for link in addresses
        if link.get("ifname")
    ]
    table = [
        {
            "destination": item["dst"],
            "gateway": item.get("gateway"),
            "interface": item.get("dev"),
            "metric": item.get("metric"),
        }
        for item in routes
        if "dst" in item and item.get("type", "unicast") == "unicast"
    ]
    return interfaces, table


def parse_windows(data):
    adapters = {item["ifIndex"]: item for item in data["adapters"]}
    names = {}
    grouped = {}
    for item in data["addresses"]:
        names[item["ifIndex"]] = item["InterfaceAlias"]
        address = item["IPAddress"].split("%")[0]
        grouped.setdefault(item["ifIndex"], []).append(f"{address}/{item['PrefixLength']}")
    interfaces = []
    for index, addresses in grouped.items():
        adapter = adapters.get(index, {})
        interfaces.append(
            {
                "name": names[index],
                "mac": (adapter.get("MacAddress") or "").replace("-", ":").lower() or None,
                "up": adapter.get("Status") == "Up" if adapter else None,
                "addresses": addresses,
            }
        )
    routes = [
        {
            "destination": item["DestinationPrefix"],
            "gateway": None if item["NextHop"] in ("0.0.0.0", "::") else item["NextHop"].split("%")[0],
            "interface": item["InterfaceAlias"],
            "metric": item["RouteMetric"],
        }
        for item in data["routes"]
    ]
    return interfaces, routes


def _machine_id():
    """A stable name for this machine. Hashed, because the raw value is sensitive."""
    raw = None
    if platform.system() == "Windows":
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography") as key:
            raw = winreg.QueryValueEx(key, "MachineGuid")[0]
    elif os.path.exists("/etc/machine-id"):
        with open("/etc/machine-id", encoding="ascii") as file:
            raw = file.read().strip()
    raw = raw or f"hostname:{socket.gethostname()}"
    return hashlib.sha256(f"rhyftwalker:{raw}".encode()).hexdigest()[:24]


def collect():
    system = platform.system()
    if system == "Linux":
        addresses = _parse(_run(["ip", "-j", "address", "show"]), "ip address")
        routes = _parse(_run(["ip", "-j", "route", "show"]), "ip route")
        if os.path.exists("/proc/net/if_inet6"):
            routes += _parse(_run(["ip", "-j", "-6", "route", "show"]), "ip -6 route")
        interfaces, table = parse_linux(addresses, routes)
    elif system == "Windows":
        command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_SCRIPT]
        interfaces, table = parse_windows(_parse(_run(command), "PowerShell"))
    else:
        raise CollectionError(f"{system or 'This system'} is not supported; use Linux or Windows")
    return {
        "format": FORMAT,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "machine_id": _machine_id(),
        "hostname": socket.gethostname(),
        "platform": system,
        "interfaces": interfaces,
        "routes": table,
    }


if __name__ == "__main__":
    try:
        json.dump(collect(), sys.stdout, indent=2)
        print()
    except CollectionError as error:
        sys.exit(f"error: {error}")
