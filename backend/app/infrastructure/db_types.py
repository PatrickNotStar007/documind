"""SQLAlchemy types needed before a pgvector adapter is chosen."""

from __future__ import annotations

from sqlalchemy.types import UserDefinedType


class Vector(UserDefinedType[list[float]]):
    """``pgvector`` column type rendered as ``vector(<dim>)``.

    Phase 2 only creates the column. Distance operators and bind processing arrive
    with retrieval (phase 4), which may replace this type with the pgvector adapter.
    """

    cache_ok = True

    def __init__(self, dim: int) -> None:
        if dim <= 0:
            raise ValueError("vector dimension must be positive")
        self.dim = dim

    def get_col_spec(self, **kw: object) -> str:
        return f"vector({self.dim})"

    def __repr__(self) -> str:
        return f"Vector({self.dim})"
