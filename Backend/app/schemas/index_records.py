from sqlalchemy import JSON, LargeBinary
from sqlmodel import Field, SQLModel


class RepositoryIndex(SQLModel, table=True):
    __tablename__ = "repository_index"

    repository_id: str = Field(primary_key=True, foreign_key="repository.id")
    version: int = 0
    head_sha: str | None = None
    commits_indexed: int = 0
    chunk_count: int = 0
    vector_dimension: int = 0
    error: str | None = None


class IndexedChunk(SQLModel, table=True):
    __tablename__ = "indexed_chunk"

    repository_id: str = Field(primary_key=True, foreign_key="repository_index.repository_id")
    commit_hash: str = Field(primary_key=True)
    position: int = Field(primary_key=True)
    payload: dict = Field(sa_type=JSON)
    embedding: bytes = Field(sa_type=LargeBinary)
