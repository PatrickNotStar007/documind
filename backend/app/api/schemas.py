"""Pydantic schemas describing HTTP responses."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class ErrorBody(BaseModel):
    """Machine-readable error payload (SPEC section 11)."""

    model_config = ConfigDict(frozen=True)

    code: str
    message: str


class ErrorResponse(BaseModel):
    """Envelope used by every API error response."""

    model_config = ConfigDict(frozen=True)

    error: ErrorBody


class HealthResponse(BaseModel):
    """Health payload returned when both the app and the database answer."""

    model_config = ConfigDict(frozen=True)

    status: Literal["ok"]
    database: Literal["ok"]
    version: str
