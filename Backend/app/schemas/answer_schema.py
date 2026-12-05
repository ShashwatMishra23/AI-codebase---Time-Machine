from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class RepositoryQuestion(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=4096)
    commit_hash: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{7,64}$")
    file_path: str | None = Field(default=None, min_length=1, max_length=4096)


class LineRange(BaseModel):
    start: int
    end: int


class Citation(BaseModel):
    id: str
    commit_hash: str
    commit_message: str
    file_path: str
    old_lines: list[LineRange]
    new_lines: list[LineRange]
    commit_url: str | None = None


class RepositoryAnswer(BaseModel):
    status: Literal["answered", "insufficient_evidence"]
    answer: str
    citations: list[Citation]


class ModelAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["answered", "insufficient_evidence"]
    answer: str
    citation_ids: list[str]
