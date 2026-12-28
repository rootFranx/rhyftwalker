"""Reads what running tunnelling tools say about themselves. Never controls them.

ligolo.py   Ligolo-ng's own HTTP API
chisel.py   Chisel's health check and its server log, as it has no management API
service.py  polls one integration and records the outcome, good or bad
poller.py   keeps every enabled integration up to date

Adding a tool means adding an adapter: a function from connection settings to
a Snapshot, raising AdapterError when it cannot tell what the state is.
"""
