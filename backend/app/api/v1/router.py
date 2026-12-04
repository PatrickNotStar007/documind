"""Aggregated router for ``/api/v1``."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1.routes import answers, health, sources, technologies

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(technologies.router)
api_router.include_router(sources.router)
api_router.include_router(answers.router)
