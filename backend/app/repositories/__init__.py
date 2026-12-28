"""Query layer; every repository here is scoped by passing operation_id
(or another FK) as a filter to .list(...) -- see app.repositories.base.
Real content as of Phase 2; ConnectivityProbe/Snapshot repositories
arrive with their owning modules in Phase 6/7."""
