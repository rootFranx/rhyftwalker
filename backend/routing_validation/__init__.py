"""Checks the route engine against a packet simulator that shares no code with it.

For developers only: the deployed image contains `app` and nothing of this.

    python -m routing_validation              the extended run, on random networks
    pytest tests/test_routing_validation.py   the short one, part of every test run

`records`, `simulator`, `expected`, `generator` and `scenarios` import nothing
from `app`, and a test keeps it so. Only `engine` asks the application.
See docs/routing-validation.md.
"""
