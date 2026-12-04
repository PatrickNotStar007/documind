"""SQLAlchemy type for a ``pgvector`` column.

The type serializes vectors for writes and exposes the cosine-distance operator
used by retrieval (SPEC 7.3). Keeping the adapter local avoids depending on a
vendor package before retrieval needs it.
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from sqlalchemy.types import UserDefinedType


class Vector(UserDefinedType[list[float]]):
    """``pgvector`` column type rendered as ``vector(<dim>)``."""

    cache_ok = True

    def __init__(self, dim: int) -> None:
        if dim <= 0:
            raise ValueError("vector dimension must be positive")
        self.dim = dim

    def get_col_spec(self, **kw: object) -> str:
        return f"vector({self.dim})"

    def bind_processor(self, dialect: Any) -> Any:
        """Serialize a Python list as pgvector's text input format."""
        expected = self.dim

        def process(value: list[float] | tuple[float, ...] | None) -> str | None:
            if value is None:
                return None
            if len(value) != expected:
                raise ValueError(f"expected a vector of dimension {expected}, got {len(value)}")
            return "[" + ",".join(repr(float(item)) for item in value) + "]"

        return process

    def result_processor(self, dialect: Any, coltype: Any) -> Any:
        """Parse pgvector's text output back into a list of floats."""

        def process(value: str | None) -> list[float] | None:
            if value is None:
                return None
            if isinstance(value, list):  # already decoded by a driver plugin
                return value
            return [float(item) for item in value.strip("[]").split(",") if item.strip()]

        return process

    class comparator_factory(UserDefinedType.Comparator[Any]):  # noqa: N801 - SQLAlchemy API name
        """Operators available on a ``vector`` column."""

        def cosine_distance(self, other: Any) -> Any:
            """Return ``column <=> other`` (pgvector cosine distance)."""
            return self.op("<=>", return_type=sa.Float)(other)

    def __repr__(self) -> str:
        return f"Vector({self.dim})"
