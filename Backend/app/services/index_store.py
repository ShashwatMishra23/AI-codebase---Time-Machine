import os
from pathlib import Path

from dotenv import dotenv_values
from sqlalchemy import URL, func, make_url, or_, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, create_engine, select

from app.schemas.chunkschema import Chunk
from app.schemas.index_records import IndexedChunk, RepositoryIndex
from app.schemas.Repository import Repository


class IndexDatabaseUnavailable(RuntimeError):
    pass


def configured_database_url() -> URL | None:
    values = {**dotenv_values(Path(__file__).resolve().parents[3] / ".env"), **os.environ}
    if database_url := values.get("DATABASE_URL"):
        url = make_url(database_url)
        if url.drivername in {"postgres", "postgresql"}:
            return url.set(drivername="postgresql+psycopg")
        return url

    user, password, database = (values.get(f"POSTGRES_{key}") for key in ("USER", "PASSWORD", "DB"))
    if not (user and password and database):
        return None
    return URL.create(
        "postgresql+psycopg",
        username=user,
        password=password,
        database=database,
        host=values.get("POSTGRES_HOST") or "127.0.0.1",
        port=int(values.get("POSTGRES_PORT") or 5432),
    )


class IndexStore:
    def __init__(self, database_url: URL | str | None):
        self.engine = (
            create_engine(database_url, pool_pre_ping=True, hide_parameters=True)
            if database_url is not None else None
        )

    def close(self) -> None:
        if self.engine is not None:
            self.engine.dispose()

    def _session(self) -> Session:
        if self.engine is None:
            raise IndexDatabaseUnavailable("Configure the index database before using the indexing API")
        return Session(self.engine)

    def checkpoint(self, repo_id: str) -> RepositoryIndex | None:
        with self._session() as session:
            return session.get(RepositoryIndex, repo_id)

    def check_health(self) -> None:
        with self._session() as session:
            session.exec(select(RepositoryIndex.repository_id).limit(1)).first()

    def register(self, repo_id: str, source: str) -> RepositoryIndex:
        try:
            with self._session() as session:
                repository = session.get(Repository, repo_id)
                if repository is None:
                    session.add(Repository(id=repo_id, url=source))
                    session.flush()
                session.add(RepositoryIndex(repository_id=repo_id))
                session.commit()
        except IntegrityError:
            # A worker may have registered the same checkout concurrently.
            if (checkpoint := self.checkpoint(repo_id)) is None:
                raise
            return checkpoint
        return RepositoryIndex(repository_id=repo_id)

    def publish(
        self,
        before: RepositoryIndex,
        head_sha: str | None,
        commit_count: int,
        dimension: int,
        chunks: list[IndexedChunk],
    ) -> None:
        with self._session() as session, session.begin():
            changed = before.version == 0 or before.head_sha != head_sha
            result = session.execute(
                self._checkpoint_update(before).values(
                    version=before.version + int(changed),
                    head_sha=head_sha,
                    commits_indexed=before.commits_indexed + commit_count,
                    chunk_count=before.chunk_count + len(chunks),
                    vector_dimension=dimension,
                    error=None,
                )
            )
            if result.rowcount == 1:
                session.add_all(chunks)

    def record_failure(self, before: RepositoryIndex, error: str) -> None:
        with self._session() as session, session.begin():
            session.execute(self._checkpoint_update(before).values(error=error))

    @staticmethod
    def _checkpoint_update(before: RepositoryIndex):
        return update(RepositoryIndex).where(
            RepositoryIndex.repository_id == before.repository_id,
            RepositoryIndex.version == before.version,
        )

    def file_paths(self, repo_id: str) -> list[str]:
        with self._session() as session:
            return list(session.exec(
                select(IndexedChunk.payload["file_path"].as_string())
                .where(IndexedChunk.repository_id == repo_id)
                .distinct()
            ).all())

    def chunks_mentioning(self, repo_id: str, file_paths: tuple[str, ...], text: str) -> list[Chunk]:
        statement = select(IndexedChunk.payload).where(
            IndexedChunk.repository_id == repo_id,
            IndexedChunk.payload["file_path"].as_string().in_(file_paths),
            func.lower(IndexedChunk.payload["content"].as_string()).contains(text, autoescape=True),
        )
        with self._session() as session:
            return [Chunk.model_validate(payload) for payload in session.exec(statement)]

    def path_additions(self, repo_id: str, path: str) -> dict[str, list[str]]:
        file_path = IndexedChunk.payload["file_path"].as_string()
        statement = (
            select(IndexedChunk.commit_hash, file_path)
            .where(
                IndexedChunk.repository_id == repo_id,
                IndexedChunk.payload["change_type"].as_string() == "added",
                or_(file_path == path, func.substr(file_path, 1, len(path) + 1) == path + "/"),
            )
            .distinct()
        )
        additions: dict[str, list[str]] = {}
        with self._session() as session:
            for commit, file in session.exec(statement):
                additions.setdefault(commit, []).append(file)
        return additions

    def matching_commits(self, repo_id: str, prefix: str) -> list[str]:
        with self._session() as session:
            return list(session.exec(
                select(IndexedChunk.commit_hash)
                .where(IndexedChunk.repository_id == repo_id, IndexedChunk.commit_hash.startswith(prefix))
                .distinct()
                .limit(2)
            ).all())

    def commit_chunks(
        self, repo_id: str, commit_hash: str, file_paths: tuple[str, ...], limit: int | None,
        *, content_contains: str | None = None,
    ) -> list[dict]:
        statement = select(IndexedChunk.payload).where(
            IndexedChunk.repository_id == repo_id, IndexedChunk.commit_hash == commit_hash
        )
        if file_paths:
            statement = statement.where(IndexedChunk.payload["file_path"].as_string().in_(file_paths))
        if content_contains is not None:
            statement = statement.where(IndexedChunk.payload["content"].as_string().contains(content_contains, autoescape=True))
        with self._session() as session:
            return list(session.exec(statement.order_by(IndexedChunk.position).limit(limit)).all())

    def snapshot(
        self, repo_id: str, *, file_paths: tuple[str, ...] = ()
    ) -> tuple[int, int, list[IndexedChunk]]:
        matching_chunks = IndexedChunk.repository_id == RepositoryIndex.repository_id
        if file_paths:
            matching_chunks &= IndexedChunk.payload["file_path"].as_string().in_(file_paths)
        # Read the version and its chunks in one statement so a concurrent refresh
        # cannot pair an earlier version with a newer set of rows.
        with self._session() as session:
            rows = session.exec(
                select(RepositoryIndex, IndexedChunk)
                .outerjoin(IndexedChunk, matching_chunks)
                .where(RepositoryIndex.repository_id == repo_id)
                .order_by(IndexedChunk.commit_hash, IndexedChunk.position)
            ).all()
            checkpoint = rows[0][0]
            return checkpoint.version, checkpoint.vector_dimension, [
                chunk for _, chunk in rows if chunk is not None
            ]
