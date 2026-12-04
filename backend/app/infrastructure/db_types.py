"""SQLAlchemy type for a ``pgvector`` column.

Only text serialization is implemented here: phase 3 writes vectors, and phase 4
will add distance operators on top of the same type. Keeping the adapter local
avoids depending on a vendor package before retrieval needs it.
"""

from __future__ import annotations

from typing import Any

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

    def __repr__(self) -> str:
        return f"Vector({self.dim})"
