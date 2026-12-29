"""Every endpoint. Anything not listed as open here needs a session or token."""
from fastapi import APIRouter, Depends

from app.api.v1 import (
    access,
    alerts,
    dependencies,
    discovery,
    events,
    exports,
    health,
    hosts,
    integrations,
    networks,
    notes,
    operations,
    provenance,
    records,
    routes,
    routing_entries,
    topology,
    tunnels,
)

protected = APIRouter(dependencies=[Depends(access.require_access)])
for module in (
    operations,
    hosts,
    networks,
    tunnels,
    dependencies,
    records,
    routing_entries,
    routes,
    events,
    alerts,
    provenance,
    notes,
    topology,
    exports,
    discovery,
    integrations,
):
    protected.include_router(module.router)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(access.router)
api_router.include_router(protected)
