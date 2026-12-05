from typing import Literal

from pydantic import BaseModel

from app.schemas.chunkschema import Chunk


class IndexStatus(BaseModel):
    status: Literal["not_indexed", "queued", "indexing", "ready", "failed"]
    commits_indexed: int = 0
    chunk_count: int = 0
    indexed_head: str | None = None
    search_available: bool = False
    error: str | None = None


class SearchResult(BaseModel):
    chunk: Chunk
    score: float
