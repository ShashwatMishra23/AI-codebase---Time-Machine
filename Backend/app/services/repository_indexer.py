import logging
from datetime import datetime
from threading import Lock

import numpy as np
from sqlalchemy.exc import SQLAlchemyError

from app.schemas.chunkschema import Chunk
from app.schemas.deltaschema import ParsedCommit
from app.schemas.index_records import IndexedChunk, RepositoryIndex
from app.schemas.index_schema import IndexStatus
from app.services import embedding_generator, git_parser
from app.services.chunk_parser import parsed_commit_to_chunks, split_chunk
from app.services.delta_parser import parse_diff
from app.services.index_store import IndexStore
from app.services.vector_store import VectorStore

INDEX_COMMIT_LIMIT = 100
logger = logging.getLogger(__name__)


def _saved_status(checkpoint: RepositoryIndex | None) -> IndexStatus:
    if checkpoint is None:
        return IndexStatus(status="not_indexed")
    available = checkpoint.version > 0
    return IndexStatus(
        status="failed" if checkpoint.error else ("ready" if available else "not_indexed"),
        commits_indexed=checkpoint.commits_indexed,
        chunk_count=checkpoint.chunk_count,
        indexed_head=checkpoint.head_sha,
        search_available=available,
        error=checkpoint.error,
    )


class RepositoryIndexer:
    """Index commit history in PostgreSQL and cache searchable FAISS snapshots."""

    def __init__(self, store: IndexStore):
        self.store = store
        self._active: dict[str, IndexStatus] = {}
        self._indexes: dict[str, tuple[int, VectorStore | None]] = {}
        self._lock = Lock()

    def status(self, repo_id: str) -> IndexStatus:
        with self._lock:
            return self._active.get(repo_id) or _saved_status(self.store.checkpoint(repo_id))

    @staticmethod
    def repository_source(repo_id: str) -> str:
        return git_parser.get_repository_source(repo_id)

    @staticmethod
    def commit_dates(repo_id: str, commit_hashes: list[str]) -> dict[str, datetime]:
        return git_parser.get_commit_dates(repo_id, commit_hashes)

    def enqueue(self, repo_id: str, *, refresh: bool = False) -> tuple[IndexStatus, bool]:
        with self._lock:
            if active := self._active.get(repo_id):
                return active, False
            saved = _saved_status(self.store.checkpoint(repo_id))
            if saved.search_available != refresh:
                return saved, False
            queued = saved.model_copy(update={"status": "queued", "error": None})
            self._active[repo_id] = queued
            return queued, True

    def build(self, repo_id: str, *, refresh: bool = False) -> None:
        before = None
        try:
            before = self.store.checkpoint(repo_id)
            if before is None:
                source = git_parser.get_repository_source(repo_id)
                before = self.store.register(repo_id, source)
            if before.version > 0 and not refresh:
                return

            with self._lock:
                self._active[repo_id] = _saved_status(before).model_copy(
                    update={"status": "indexing", "error": None}
                )

            head, commits = git_parser.get_index_commits(
                repo_id, before.head_sha, fetch=refresh,
                initial_limit=INDEX_COMMIT_LIMIT if before.version == 0 else None,
            )
            dimension, chunks = self._embed_commits(repo_id, commits, before.vector_dimension)
            self.store.publish(before, head, len(commits), dimension, chunks)
        except Exception:
            logger.exception("Index build failed for repository %s", repo_id)
            if before is not None:
                try:
                    self.store.record_failure(
                        before, "Could not finish indexing the repository. See the server logs for details."
                    )
                except SQLAlchemyError:
                    logger.exception("Could not persist indexing failure for repository %s", repo_id)
        finally:
            with self._lock:
                self._active.pop(repo_id, None)

    @staticmethod
    def _embed_commits(repo_id: str, commits: list[str], dimension: int) -> tuple[int, list[IndexedChunk]]:
        records = []
        for commit_hash in commits:
            delta = git_parser.get_parent_delta(repo_id, commit_hash)
            parsed = ParsedCommit(
                commit_hash=delta.commit_hash,
                commit_message=delta.commit_message,
                files=[item for file in delta.files for item in parse_diff(file["patch"])],
            )
            chunks = [
                part
                for chunk in parsed_commit_to_chunks(parsed)
                for part in split_chunk(chunk, embedding_generator.chunk_fits_embedding)
            ]
            if not chunks:
                continue
            embeddings = np.asarray(embedding_generator.chunk_to_embedding(chunks), dtype="<f4")
            if embeddings.ndim != 2 or len(chunks) != len(embeddings) or not embeddings.shape[1]:
                raise ValueError("The embedding model returned an unexpected shape")
            if dimension and embeddings.shape[1] != dimension:
                raise ValueError("The new embeddings do not match the stored vector dimension")
            if not np.isfinite(embeddings).all():
                raise ValueError("The embedding model returned a non-finite value")
            dimension = embeddings.shape[1]
            records.extend(
                IndexedChunk(
                    repository_id=repo_id,
                    commit_hash=commit_hash,
                    position=position,
                    payload=chunk.model_dump(mode="json"),
                    embedding=embedding.tobytes(),
                )
                for position, (chunk, embedding) in enumerate(zip(chunks, embeddings, strict=True))
            )
        return dimension, records

    def search(
        self, repo_id: str, query: str, limit: int, *, file_paths: tuple[str, ...] = ()
    ) -> list[dict] | None:
        checkpoint = self.store.checkpoint(repo_id)
        if checkpoint is None or checkpoint.version == 0:
            return None
        if file_paths:
            _, index = self._load_index(repo_id, file_paths=file_paths)
            if index is None:
                return []
            return index.search(embedding_generator.query_to_embedding(query), k=limit)
        with self._lock:
            cached = self._indexes.get(repo_id)
            if cached is None or cached[0] != checkpoint.version:
                cached = self._indexes[repo_id] = self._load_index(repo_id)
        index = cached[1]
        if index is None:
            return []
        return index.search(embedding_generator.query_to_embedding(query), k=limit)

    def _load_index(
        self, repo_id: str, *, file_paths: tuple[str, ...] = ()
    ) -> tuple[int, VectorStore | None]:
        version, dimension, records = self.store.snapshot(repo_id, file_paths=file_paths)
        if not records:
            return version, None
        index = VectorStore(dimension)
        embeddings = np.stack([np.frombuffer(record.embedding, dtype="<f4") for record in records])
        chunks = [Chunk.model_validate(record.payload) for record in records]
        index.add_embeddings(embeddings, chunks)
        return version, index
