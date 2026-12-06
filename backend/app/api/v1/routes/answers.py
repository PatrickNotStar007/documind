"""Grounded answer endpoint (FR-06..FR-09, SPEC section 9)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import (
    get_answer_service,
    get_technology_repository,
    rate_limit_answers,
)
from app.api.schemas import (
    AnswerCreate,
    AnswerResponse,
    AnswerSourceResponse,
    ErrorResponse,
)
from app.application.answering import AnswerService
from app.domain.repositories import TechnologyRepository

router = APIRouter(tags=["answers"])


@router.post(
    "/answers",
    response_model=AnswerResponse,
    summary="Answer a question from the selected documentation",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid question"},
        404: {"model": ErrorResponse, "description": "Unknown technology"},
        409: {"model": ErrorResponse, "description": "No indexed documents"},
        502: {
            "model": ErrorResponse,
            "description": "The LLM or embedding provider failed",
        },
        503: {"model": ErrorResponse, "description": "The database is unavailable"},
    },
)
async def answer_endpoint(
    payload: AnswerCreate,
    _rate_limit: Annotated[None, Depends(rate_limit_answers)],
    technologies: Annotated[TechnologyRepository, Depends(get_technology_repository)],
    answering: Annotated[AnswerService, Depends(get_answer_service)],
) -> AnswerResponse:
    """Answer one independent question; history is never read or written."""
    technology = await technologies.get_by_id(payload.technology_id)
    if technology is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    result = await answering.answer(technology=technology, question=payload.question)
    return AnswerResponse(
        answer=result.answer,
        insufficient_context=result.insufficient_context,
        limitations=list(result.limitations),
        sources=[AnswerSourceResponse.model_validate(source) for source in result.sources],
    )
