"""Indexing orchestration: version lifecycle, failures and metadata attachment."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import UUID, uuid4

from app.application.indexing import IndexingService
from app.domain.entities import (
    DocumentChunk,
    IndexVersion,
    IndexVersionStatus,
    Source,
    SourceType,
)
from app.domain.errors import AppError, ErrorCode
from app.domain.ingestion import (
    ChunkDraft,
    Chunker,
    ContentType,
    EmbeddingProvider,
    ParsedBlock,
    ParsedDocument,
    SourceLoader,
)
from app.infrastructure.embeddings import FakeEmbeddingProvider


def _source() -> Source:
    return Source.create(
        technology_id=uuid4(),
        source_type=SourceType.MARKDOWN,
        title="guide.md",
        file_name="guide.md",
    )


def _document() -> ParsedDocument:
    return ParsedDocument(
        title="Guide",
        blocks=(
            ParsedBlock(
                text="Install",
                heading_path=("Guide", "Install"),
                title="Guide",
                content_type=ContentType.TEXT,
            ),
            ParsedBlock(
                text="Run pip install example.",
                heading_path=("Guide", "Install"),
                title="Guide",
                content_type=ContentType.TEXT,
            ),
        ),
    )


class StaticLoader:
    def __init__(
        self,
        *,
        document: ParsedDocument | None = None,
        error: AppError | None = None,
    ) -> None:
        self.document = document
        self.error = error
        self.calls = 0

    async def load(self, source: Source) -> ParsedDocument:
        del source
        self.calls += 1
        if self.error is not None:
            raise self.error
        assert self.document is not None
        return self.document


class ExplodingLoader:
    async def load(self, source: Source) -> ParsedDocument:
        del source
        raise RuntimeError("boom")


class FakeStore:
    def __init__(self, source: Source) -> None:
        self.source = source
        self.versions: list[IndexVersion] = []
        self.chunks: list[DocumentChunk] = []
        self.activated: list[dict[str, object]] = []
        self.failures: list[tuple[UUID, str]] = []
        self.begin_calls = 0
        self.events: list[str] = []

    async def get_source(self, source_id: UUID) -> Source | None:
        return self.source if source_id == self.source.id else None

    async def begin_indexing(
        self,
        source_id: UUID,
        *,
        embedding_model: str,
    ) -> IndexVersion | None:
        if source_id != self.source.id:
            return None
        self.begin_calls += 1
        self.events.append("begin")
        version = IndexVersion(
            id=uuid4(),
            source_id=source_id,
            status=IndexVersionStatus.STAGING,
            embedding_model=embedding_model,
            chunk_count=0,
            error_message=None,
            created_at=datetime.now(UTC),
            completed_at=None,
        )
        self.versions.append(version)
        return version

    async def add_chunks(self, chunks: Sequence[DocumentChunk]) -> None:
        self.events.append("chunks")
        self.chunks.extend(chunks)

    async def activate(
        self,
        version_id: UUID,
        *,
        chunk_count: int,
        title: str | None,
        indexed_at: datetime,
    ) -> None:
        self.events.append("activate")
        self.activated.append(
            {
                "version_id": version_id,
                "chunk_count": chunk_count,
                "title": title,
                "indexed_at": indexed_at,
            }
        )

    async def fail(self, version_id: UUID, *, error_message: str) -> None:
        self.events.append("fail")
        self.failures.append((version_id, error_message))

    async def recover_unfinished(self):  # type: ignore[no-untyped-def]
        raise AssertionError("not used")


class BrokenEmbeddingProvider:
    model_name = "broken"
    dimension = 4

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        del texts
        raise RuntimeError("vendor exploded")

    async def embed_query(self, text: str) -> list[float]:
        del text
        raise RuntimeError("vendor exploded")


class SingleChunkChunker:
    def chunk(self, document: ParsedDocument) -> list[ChunkDraft]:
        del document
        return [
            ChunkDraft(
                chunk_index=0,
                content="Install\n\nRun pip install example.",
                metadata={"heading": "Guide > Install", "url": None, "page": None},
            )
        ]


class NoChunkChunker:
    def chunk(self, document: ParsedDocument) -> list[ChunkDraft]:
        del document
        return []


def _service(
    store: FakeStore,
    loader: SourceLoader,
    chunker: Chunker,
    *,
    embedding_provider: EmbeddingProvider | None = None,
) -> IndexingService:
    return IndexingService(
        store=store,
        loaders={SourceType.MARKDOWN: loader},
        embedding_provider=embedding_provider
        or FakeEmbeddingProvider(model_name="fake", dimension=8),
        chunker=chunker,
    )


async def test_successful_indexing_stores_chunks_and_activates_the_version() -> None:
    source = _source()
    store = FakeStore(source)
    loader = StaticLoader(document=_document())
    service = _service(store, loader, SingleChunkChunker())

    await service.index_new_source(source.id)

    assert loader.calls == 1
    assert len(store.chunks) == 1
    assert store.chunks[0].metadata["index_version_id"] == str(store.versions[0].id)
    assert store.activated[0]["chunk_count"] == 1
    assert store.activated[0]["title"] == "Guide"
    assert store.failures == []
    # ``ready`` (activation) is only requested after chunks and embeddings exist.
    assert store.events == ["begin", "chunks", "activate"]


async def test_loader_failure_is_recorded_and_preserves_previous_state() -> None:
    source = _source()
    store = FakeStore(source)
    loader = StaticLoader(error=AppError(ErrorCode.DOCUMENT_PARSE_FAILED, "The document is empty."))
    service = _service(store, loader, SingleChunkChunker())

    await service.index_new_source(source.id)

    assert store.activated == []
    assert "activate" not in store.events
    assert store.events[-1] == "fail"
    assert len(store.failures) == 1
    _version_id, message = store.failures[0]
    assert message.startswith("DOCUMENT_PARSE_FAILED:")


async def test_embedding_provider_failure_is_recorded() -> None:
    source = _source()
    store = FakeStore(source)
    loader = StaticLoader(document=_document())
    service = _service(
        store,
        loader,
        SingleChunkChunker(),
        embedding_provider=BrokenEmbeddingProvider(),
    )

    await service.index_new_source(source.id)

    assert store.activated == []
    _version_id, message = store.failures[0]
    assert message.startswith("EMBEDDING_PROVIDER_ERROR:")


async def test_empty_chunker_output_is_a_parse_failure() -> None:
    source = _source()
    store = FakeStore(source)
    loader = StaticLoader(document=_document())
    service = _service(store, loader, NoChunkChunker())

    await service.index_new_source(source.id)

    assert store.activated == []
    _version_id, message = store.failures[0]
    assert message.startswith("DOCUMENT_PARSE_FAILED:")


async def test_unexpected_loader_error_becomes_safe_indexing_failure() -> None:
    source = _source()
    store = FakeStore(source)
    service = _service(store, ExplodingLoader(), SingleChunkChunker())

    await service.index_new_source(source.id)

    assert store.activated == []
    _version_id, message = store.failures[0]
    assert message.startswith("INDEXING_FAILED:")


async def test_unknown_source_does_not_begin_indexing() -> None:
    source = _source()
    store = FakeStore(source)
    service = _service(store, StaticLoader(document=_document()), SingleChunkChunker())

    await service.index_new_source(uuid4())

    assert store.begin_calls == 0


async def test_start_reindex_returns_staging_version() -> None:
    source = _source()
    store = FakeStore(source)
    service = _service(store, StaticLoader(document=_document()), SingleChunkChunker())

    version = await service.start_reindex(source.id)

    assert version is not None
    assert version.status is IndexVersionStatus.STAGING
    assert version.source_id == source.id
