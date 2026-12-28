"""Health check endpoint.

Deliberately the only real endpoint in Phase 1. Its job is to prove the
application boots, reads configuration, and responds -- not to report on
any domain state, since no domain models exist yet (that is Phase 2).
"""
from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "rhyftwalker-backend"}
