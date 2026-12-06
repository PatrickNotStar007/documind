"""Calibrate retrieval thresholds and chunking on the real e5 model.

Run inside the backend Docker image with the project's ``model-cache`` volume::

    docker run --rm -v <repo>:/repo -w /repo/backend \
      -v documind_model-cache:/app/.cache/huggingface \
      -e HF_HUB_OFFLINE=1 -e TRANSFORMERS_OFFLINE=1 \
      --entrypoint python documind-backend -m tests.evaluation.calibrate

The corpus is the project's own documentation (SPEC, README, decisions, plan). Gold
relevance is a unique marker phrase inside a known file, so the script can build
chunks at several sizes and measure retrieval without another annotation pass.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from app.domain.entities import Source, SourceType
from app.infrastructure.chunking import TextChunker
from app.infrastructure.embeddings import SentenceTransformerEmbeddingProvider
from app.infrastructure.parsers.markdown import MarkdownDocumentParser

DEFAULT_CORPUS = Path(__file__).with_name("calibration_corpus.json")
DEFAULT_ROOT = Path(__file__).resolve().parents[3]
CANDIDATE_CHUNKS = ((200, 40), (300, 60), (400, 80))
TOP_K_VALUES = (3, 5, 6, 8)


@dataclass(frozen=True, slots=True)
class Chunk:
    file: str
    content: str


@dataclass(frozen=True, slots=True)
class Query:
    id: str
    category: str
    query: str
    file: str | None
    marker: str | None


@dataclass(frozen=True, slots=True)
class QueryScore:
    query: Query
    relevant_best: float
    best_rank: int | None
    negative_max: float | None


@dataclass(frozen=True, slots=True)
class QueryDetail:
    id: str
    category: str
    best_rank: int | None
    best_score: float


@dataclass(frozen=True, slots=True)
class ChunkConfigResult:
    chunk_size: int
    overlap: int
    chunk_count: int
    recall_by_k: dict[int, float]
    mrr: float
    positive_min: float
    negative_max: float
    threshold: float
    tpr: float
    fpr: float
    safe_interval: tuple[float, float] | None
    details: tuple[QueryDetail, ...] = ()


def _load_corpus(path: Path) -> dict[str, Any]:
    payload: Any = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("calibration corpus must be a JSON object")
    documents = payload.get("documents")
    queries = payload.get("queries")
    if not isinstance(documents, list) or not isinstance(queries, list):
        raise ValueError("calibration corpus needs 'documents' and 'queries' lists")
    return payload


def _build_chunks(
    root: Path,
    document_paths: list[str],
    *,
    chunk_size: int,
    overlap: int,
) -> list[Chunk]:
    parser = MarkdownDocumentParser()
    chunker = TextChunker(chunk_size_tokens=chunk_size, overlap_tokens=overlap)
    chunks: list[Chunk] = []
    for relative in document_paths:
        path = root / relative
        text = path.read_text(encoding="utf-8")
        source = Source.create(
            technology_id=uuid4(),
            source_type=SourceType.MARKDOWN,
            title=path.name,
            file_name=path.name,
        )
        document = parser.parse(text.encode("utf-8"), source=source)
        for draft in chunker.chunk(document):
            if draft.content.strip():
                chunks.append(Chunk(file=relative, content=draft.content))
    return chunks


def _queries(payload: dict[str, Any]) -> list[Query]:
    result: list[Query] = []
    for raw in payload["queries"]:
        if not isinstance(raw, dict):
            raise ValueError("each query must be an object")
        result.append(
            Query(
                id=str(raw["id"]),
                category=str(raw["category"]),
                query=str(raw["query"]),
                file=raw.get("file"),
                marker=raw.get("marker"),
            )
        )
    return result


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        raise ValueError("embedding dimensions do not match")
    return sum(a * b for a, b in zip(left, right, strict=True))


def _threshold(
    positive_scores: list[float],
    negative_scores: list[float],
) -> tuple[float, float, float, tuple[float, float] | None]:
    """Pick a threshold and return ``(threshold, tpr, fpr, safe_interval)``."""
    positive_min = min(positive_scores)
    negative_max = max(negative_scores) if negative_scores else 0.0
    safe_interval = (negative_max, positive_min) if positive_min > negative_max else None

    if safe_interval is not None:
        threshold = round((safe_interval[0] + safe_interval[1]) / 2, 2)
    else:
        # No threshold separates the two sets. Use the highest value that still keeps
        # every positive with a 1% margin, and report the resulting false-positive
        # rate instead of pretending the threshold is a sufficiency classifier.
        threshold = max(0.0, round(positive_min - 0.01, 2))

    tpr = sum(score >= threshold for score in positive_scores) / len(positive_scores)
    fpr = (
        sum(score >= threshold for score in negative_scores) / len(negative_scores)
        if negative_scores
        else 0.0
    )
    return threshold, tpr, fpr, safe_interval


async def _calibrate(
    root: Path,
    payload: dict[str, Any],
    *,
    model_name: str,
    dimension: int,
) -> tuple[ChunkConfigResult, ...]:
    provider = SentenceTransformerEmbeddingProvider(model_name=model_name, dimension=dimension)
    queries = _queries(payload)
    query_vectors = [await provider.embed_query(query.query) for query in queries]

    results: list[ChunkConfigResult] = []
    for chunk_size, overlap in CANDIDATE_CHUNKS:
        chunks = _build_chunks(
            root,
            list(payload["documents"]),
            chunk_size=chunk_size,
            overlap=overlap,
        )
        chunk_vectors = await provider.embed_documents([chunk.content for chunk in chunks])
        scores = [
            [_cosine(query_vector, chunk_vector) for chunk_vector in chunk_vectors]
            for query_vector in query_vectors
        ]

        relevant_scores: list[float] = []
        ranks: list[int] = []
        negative_max_scores: list[float] = []
        details: list[QueryDetail] = []
        for query, row in zip(queries, scores, strict=True):
            ranked = sorted(range(len(row)), key=lambda index: row[index], reverse=True)
            if query.category == "negative":
                negative_max = max(row) if row else 0.0
                negative_max_scores.append(negative_max)
                details.append(
                    QueryDetail(
                        id=query.id,
                        category=query.category,
                        best_rank=None,
                        best_score=negative_max,
                    )
                )
                continue
            if not query.marker or not query.file:
                raise ValueError(f"positive query {query.id} needs file and marker")
            marker = query.marker.casefold()
            relevant = [
                index
                for index, chunk in enumerate(chunks)
                if chunk.file == query.file and marker in chunk.content.casefold()
            ]
            if not relevant:
                raise ValueError(f"marker for {query.id} does not occur in {query.file}")
            best_relevant = max(row[index] for index in relevant)
            best_rank = min(ranked.index(index) + 1 for index in relevant)
            relevant_scores.append(best_relevant)
            ranks.append(best_rank)
            details.append(
                QueryDetail(
                    id=query.id,
                    category=query.category,
                    best_rank=best_rank,
                    best_score=best_relevant,
                )
            )

        if not relevant_scores:
            raise ValueError("the corpus has no positive queries")
        recall_by_k = {
            top_k: sum(rank <= top_k for rank in ranks) / len(ranks) for top_k in TOP_K_VALUES
        }
        mrr = sum(1.0 / rank for rank in ranks) / len(ranks)
        threshold, tpr, fpr, safe_interval = _threshold(relevant_scores, negative_max_scores)
        results.append(
            ChunkConfigResult(
                chunk_size=chunk_size,
                overlap=overlap,
                chunk_count=len(chunks),
                recall_by_k=recall_by_k,
                mrr=mrr,
                positive_min=min(relevant_scores),
                negative_max=max(negative_max_scores) if negative_max_scores else 0.0,
                threshold=threshold,
                tpr=tpr,
                fpr=fpr,
                safe_interval=safe_interval,
                details=tuple(details),
            )
        )
    return tuple(results)


def _print(results: tuple[ChunkConfigResult, ...]) -> None:
    print(
        f"{'chunk':>7} {'overlap':>7} {'chunks':>6} {'R@3':>5} {'R@5':>5} "
        f"{'R@6':>5} {'R@8':>5} {'MRR':>5} {'pos_min':>8} {'neg_max':>8} "
        f"{'thr':>5} {'TPR':>4} {'FPR':>4}"
    )
    for result in results:
        print(
            f"{result.chunk_size:>7} {result.overlap:>7} {result.chunk_count:>6} "
            f"{result.recall_by_k[3]:>5.2f} {result.recall_by_k[5]:>5.2f} "
            f"{result.recall_by_k[6]:>5.2f} {result.recall_by_k[8]:>5.2f} "
            f"{result.mrr:>5.2f} {result.positive_min:>8.3f} "
            f"{result.negative_max:>8.3f} {result.threshold:>5.2f} "
            f"{result.tpr:>4.2f} {result.fpr:>4.2f}"
        )
    print("\nSafe intervals (negative_max < threshold < positive_min):")
    for result in results:
        if result.safe_interval is None:
            print(f"  {result.chunk_size}/{result.overlap}: none (scores overlap)")
        else:
            print(
                f"  {result.chunk_size}/{result.overlap}: "
                f"({result.safe_interval[0]:.3f}, {result.safe_interval[1]:.3f})"
            )


def _print_details(results: tuple[ChunkConfigResult, ...]) -> None:
    for result in results:
        print(f"\nDetails for {result.chunk_size}/{result.overlap}:")
        for detail in result.details:
            rank = "-" if detail.best_rank is None else str(detail.best_rank)
            print(
                f"  {detail.id:<28} {detail.category:<8} "
                f"rank={rank:<3} score={detail.best_score:.3f}"
            )


def _recommend(results: tuple[ChunkConfigResult, ...]) -> dict[str, Any]:
    # Prefer recall at 6, then MRR, then the larger context that keeps the same score.
    best = max(
        results,
        key=lambda result: (
            result.recall_by_k[6],
            result.mrr,
            result.chunk_size,
        ),
    )
    # Choose the smallest K that keeps the best recall (within one query's worth).
    target = best.recall_by_k[6]
    top_k = next(
        (k for k in (3, 5, 6, 8) if best.recall_by_k[k] >= target - 1e-9),
        6,
    )
    return {
        "chunk_size_tokens": best.chunk_size,
        "chunk_overlap_tokens": best.overlap,
        "retrieval_top_k": top_k,
        "retrieval_min_score": best.threshold,
        "positive_min": best.positive_min,
        "negative_max": best.negative_max,
        "recall_at_top_k": best.recall_by_k[top_k],
        "mrr": best.mrr,
        "safe_interval": best.safe_interval,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Calibrate retrieval on the real e5 model.")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--model", default="intfloat/multilingual-e5-small")
    parser.add_argument("--dimension", type=int, default=384)
    parser.add_argument("--json", action="store_true", help="Print machine-readable results.")
    parser.add_argument("--details", action="store_true", help="Print per-query ranks and scores.")
    args = parser.parse_args()

    payload = _load_corpus(args.corpus)
    results = asyncio.run(
        _calibrate(
            args.root,
            payload,
            model_name=args.model,
            dimension=args.dimension,
        )
    )
    recommendation = _recommend(results)
    if args.json:
        print(
            json.dumps(
                {
                    "results": [
                        {
                            "chunk_size": result.chunk_size,
                            "overlap": result.overlap,
                            "chunk_count": result.chunk_count,
                            "recall_by_k": {
                                str(key): value for key, value in result.recall_by_k.items()
                            },
                            "mrr": result.mrr,
                            "positive_min": result.positive_min,
                            "negative_max": result.negative_max,
                            "threshold": result.threshold,
                            "tpr": result.tpr,
                            "fpr": result.fpr,
                            "safe_interval": result.safe_interval,
                            "details": [
                                {
                                    "id": detail.id,
                                    "category": detail.category,
                                    "best_rank": detail.best_rank,
                                    "best_score": detail.best_score,
                                }
                                for detail in result.details
                            ],
                        }
                        for result in results
                    ],
                    "recommendation": recommendation,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        _print(results)
        if args.details:
            _print_details(results)
        print("\nRecommendation:")
        print(json.dumps(recommendation, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
