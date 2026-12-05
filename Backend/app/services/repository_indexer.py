import logging
from threading import Lock

from app.schemas.deltaschema import ParsedCommit
from app.schemas.index_schema import IndexStatus
from app.services import embedding_generator, git_parser
from app.services.chunk_parser import parsed_commit_to_chunks, split_chunk
from app.services.delta_parser import parse_diff
from app.services.vector_store import VectorStore

INDEX_COMMIT_LIMIT = 100
logger = logging.getLogger(__name__)


class RepositoryIndexer:
    """Build and publish one in-memory search index per repository."""

    def __init__(self):
        self._statuses: dict[str, IndexStatus] = {}
        self._indexes: dict[str, VectorStore] = {}
        self._lock = Lock()

    def status(self, repo_id: str) -> IndexStatus:
        with self._lock:
            return self._statuses.get(repo_id) or IndexStatus(status="not_indexed")

    def enqueue(self, repo_id: str) -> tuple[IndexStatus, bool]:
        with self._lock:
            current = self._statuses.get(repo_id)
            if current is not None and current.status in {"queued", "indexing", "ready"}:
                return current, False
            queued = IndexStatus(status="queued")
            self._statuses[repo_id] = queued
            return queued, True

    def build(self, repo_id: str) -> None:
        with self._lock:
            self._statuses[repo_id] = IndexStatus(status="indexing")

        try:
            commits = git_parser.get_commits(repo_id, max_count=INDEX_COMMIT_LIMIT)
            index = None
            chunk_count = 0
            for commit in commits:
                delta = git_parser.get_parent_delta(repo_id, commit["hash"])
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
                if chunks:
                    embeddings = embedding_generator.chunk_to_embedding(chunks)
                    if index is None:
                        index = VectorStore(embeddings.shape[1])
                    index.add_embeddings(embeddings, chunks)
                    chunk_count += len(chunks)
        except Exception:
            logger.exception("Index build failed for repository %s", repo_id)
            with self._lock:
                self._statuses[repo_id] = IndexStatus(
                    status="failed",
                    error="Could not finish indexing the repository. See the server logs for details.",
                )
            return

        with self._lock:
            if index is not None:
                self._indexes[repo_id] = index
            self._statuses[repo_id] = IndexStatus(
                status="ready", commits_indexed=len(commits), chunk_count=chunk_count
            )

    def search(self, repo_id: str, query: str, limit: int) -> list[dict] | None:
        with self._lock:
            current = self._statuses.get(repo_id)
            if current is None or current.status != "ready":
                return None
            index = self._indexes.get(repo_id)
        if index is None:
            return []
        return index.search(embedding_generator.query_to_embedding(query), k=limit)
