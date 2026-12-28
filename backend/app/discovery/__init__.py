"""Collectors: what the machine itself can see, and what answers on the network.

collect_local.py  reads this machine's interfaces and routes; contacts nothing
probe.py          connects to addresses inside an authorised scope
scope.py          decides which addresses those are
normalise.py      turns either result into a Snapshot
jobs.py           runs them in the background, with progress and a stop button
"""
