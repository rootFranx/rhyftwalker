"""Turns what collectors and tunnel adapters report into records.

records.py   the source-neutral form every source is normalised into
reconcile.py matches a snapshot to existing records, and creates or updates them
review.py    operator decisions: accept, reject, settle a conflict, merge
"""
