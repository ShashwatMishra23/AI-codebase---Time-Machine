import gzip
import json
import re
from collections import Counter
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from app.schemas.chunkschema import Chunk
from app.schemas.index_schema import IndexStatus

DEMO_REPO_ID = "demo-timemachine"
DEMO_REPO_URL = "https://github.com/ShashwatMishra23/AI-codebase---Time-Machine"
SNAPSHOT = Path(__file__).resolve().parents[2] / "data" / "demo-history.json.gz"
COMMON_WORDS = set("a about add added an and are as at by commit did do does file for from get had has how in is it new of on or repo repository that the this to use was were what when where which why with".split())


def _terms(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{2,}", text.lower())) - COMMON_WORDS


class DemoIndex:
    """Searchable read-only history for a single project."""

    def __init__(self, snapshot: dict, repo_id: str = DEMO_REPO_ID, source: str = DEMO_REPO_URL):
        self.store = self
        self.repo_id = repo_id
        self.source = source
        self.head = snapshot["head"]
        self.dates = {sha: datetime.fromisoformat(value) for sha, value in snapshot["dates"].items()}
        self.chunks = [Chunk.model_validate(chunk) for chunk in snapshot["chunks"]]
        self.by_commit: dict[str, list[Chunk]] = {}
        self.search_terms = []
        self.term_counts: Counter[str] = Counter()
        for chunk in self.chunks:
            self.by_commit.setdefault(chunk.commit_hash, []).append(chunk)
            terms = _terms(chunk.content)
            labels = _terms(chunk.file_path + " " + chunk.commit_message)
            self.search_terms.append((terms, labels))
            self.term_counts.update(terms | labels)

    def status(self, repo_id: str) -> IndexStatus:
        if repo_id != self.repo_id:
            return IndexStatus(status="not_indexed")
        return IndexStatus(
            status="ready", search_available=True, indexed_head=self.head,
            commits_indexed=len(self.dates), chunk_count=len(self.chunks),
        )

    def repository_source(self, repo_id: str) -> str:
        return self.source if repo_id == self.repo_id else ""

    def commit_dates(self, repo_id: str, commit_hashes: list[str]) -> dict[str, datetime]:
        return {sha: self.dates[sha] for sha in commit_hashes if sha in self.dates} if repo_id == self.repo_id else {}

    def file_paths(self, repo_id: str) -> list[str]:
        return sorted({chunk.file_path for chunk in self.chunks}) if repo_id == self.repo_id else []

    def chunks_mentioning(self, repo_id: str, file_paths: tuple[str, ...], text: str) -> list[Chunk]:
        if repo_id != self.repo_id:
            return []
        paths = set(file_paths)
        return [chunk for chunk in self.chunks if chunk.file_path in paths and text in chunk.content.lower()]

    def matching_commits(self, repo_id: str, prefix: str) -> list[str]:
        return [sha for sha in self.by_commit if sha.startswith(prefix)][:2] if repo_id == self.repo_id else []

    def commit_chunks(
        self, repo_id: str, commit_hash: str, file_paths: tuple[str, ...], limit: int | None,
        *, content_contains: str | None = None,
    ) -> list[dict]:
        if repo_id != self.repo_id:
            return []
        chunks = [
            chunk.model_dump() for chunk in self.by_commit.get(commit_hash, [])
            if (not file_paths or chunk.file_path in file_paths)
            and (content_contains is None or content_contains in chunk.content)
        ]
        return chunks[:limit]

    def path_additions(self, repo_id: str, path: str) -> dict[str, list[str]]:
        additions: dict[str, set[str]] = {}
        if repo_id == self.repo_id:
            for chunk in self.chunks:
                if chunk.change_type == "added" and (chunk.file_path == path or chunk.file_path.startswith(path + "/")):
                    additions.setdefault(chunk.commit_hash, set()).add(chunk.file_path)
        return {sha: sorted(paths) for sha, paths in additions.items()}

    def search(self, repo_id: str, query: str, limit: int, *, file_paths: tuple[str, ...] = ()) -> list[dict]:
        if repo_id != self.repo_id:
            return []
        words = _terms(query)
        ranked = []
        for chunk, (terms, labels) in zip(self.chunks, self.search_terms, strict=True):
            if file_paths and chunk.file_path not in file_paths:
                continue
            score = sum(1 / self.term_counts[word] for word in words & terms)
            score += sum(2 / self.term_counts[word] for word in words & labels)
            if score or words & {"recent", "recently", "latest"}:
                ranked.append({"chunk": chunk, "score": score})
        ranked.sort(key=lambda item: item["score"], reverse=True)
        return ranked[:limit]


@lru_cache(maxsize=1)
def load_demo_index() -> DemoIndex:
    with gzip.open(SNAPSHOT, "rt", encoding="utf-8") as file:
        return DemoIndex(json.load(file))
