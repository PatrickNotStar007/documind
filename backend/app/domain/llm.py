"""LLM provider port and its structured-output contract (SPEC FR-10, section 7.4).

The application layer depends only on this protocol. A concrete vendor SDK adapter
belongs in ``app.infrastructure`` so replacing the provider does not change retrieval,
prompt construction or the HTTP contract.

``response_schema`` is a JSON Schema: a provider with native structured output can
force the shape, while the application still parses and validates the returned text.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class LLMRequest:
    """One grounded generation request.

    Prompts are fully built by the application; the provider never sees retrieval
    objects, chunk ids or the citation alias map.
    """

    system_prompt: str
    user_prompt: str
    response_schema: Mapping[str, Any]

    def __post_init__(self) -> None:
        if not self.system_prompt.strip():
            raise ValueError("system_prompt must not be empty")
        if not self.user_prompt.strip():
            raise ValueError("user_prompt must not be empty")


@dataclass(frozen=True, slots=True)
class LLMResponse:
    """Raw model output, expected to be one JSON document matching the schema."""

    content: str


class LLMProvider(Protocol):
    """Provider-independent generation with structured output (FR-10)."""

    @property
    def model_name(self) -> str:
        """Non-secret provider/model identifier used in logs."""
        ...

    async def generate(self, request: LLMRequest) -> LLMResponse:
        """Generate one response; expected failures are ``LLM_PROVIDER_ERROR``."""
        ...
