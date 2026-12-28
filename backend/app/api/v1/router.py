"""Aggregates all v1 routers. Health (Phase 1) plus operations, hosts,
tunnels, dependencies, routes and events (Phase 2, Section 7 of the
architecture review), and networks with their interfaces (Phase 4)."""
from fastapi import APIRouter

from app.api.v1 import dependencies, events, health, hosts, networks, operations, routes, tunnels

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(operations.router)
api_router.include_router(hosts.router)
api_router.include_router(networks.router)
api_router.include_router(tunnels.router)
api_router.include_router(dependencies.router)
api_router.include_router(routes.router)
api_router.include_router(events.router)
