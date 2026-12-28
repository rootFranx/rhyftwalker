"""Aggregates all v1 routers. Health (Phase 1) plus operations, hosts,
tunnels, dependencies, routes and events (Phase 2, Section 7 of the
architecture review), networks with their interfaces (Phase 4), and
provenance, discovery and tool integrations (Phase 5)."""
from fastapi import APIRouter

from app.api.v1 import (
    dependencies,
    discovery,
    events,
    health,
    hosts,
    integrations,
    networks,
    operations,
    provenance,
    routes,
    tunnels,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(operations.router)
api_router.include_router(hosts.router)
api_router.include_router(networks.router)
api_router.include_router(tunnels.router)
api_router.include_router(dependencies.router)
api_router.include_router(routes.router)
api_router.include_router(events.router)
api_router.include_router(provenance.router)
api_router.include_router(discovery.router)
api_router.include_router(integrations.router)
