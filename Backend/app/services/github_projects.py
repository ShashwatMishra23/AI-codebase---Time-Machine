import re
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from itertools import islice
from time import monotonic

import httpx
from fastapi import HTTPException

from app.schemas.deltaschema import ParsedCommit
from app.services.chunk_parser import parsed_commit_to_chunks, split_chunk
from app.services.delta_parser import parse_diff
from app.services.demo_history import DEMO_REPO_ID, DEMO_REPO_URL, DemoIndex, load_demo_index


REPOSITORY_SLUG = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?/[a-z0-9_.-]{1,100}", re.ASCII)
COMMIT_SHA = re.compile(r"[0-9a-f]{40}")
RECENT_COMMITS = 6
CHANGE_TYPES = {"added": "added", "removed": "removed", "modified": "modified", "renamed": "renamed"}


def project_index(project: str) -> DemoIndex:
    slug = project.lower()
    if slug == DEMO_REPO_ID or f"https://github.com/{slug}" == DEMO_REPO_URL.lower():
        return load_demo_index()
    if not REPOSITORY_SLUG.fullmatch(slug) or slug.rsplit("/", 1)[1] in {".", ".."}:
        raise HTTPException(422, "Use a public GitHub repository in owner/repository format.")
    try:
        return _load_project(slug, int(monotonic() // 300))
    except (httpx.RequestError, KeyError, TypeError, ValueError) as error:
        raise HTTPException(502, "GitHub did not return usable repository history. Try again.") from error


def _github_json(client: httpx.Client, path: str, **params):
    response = client.get(path, params=params)
    if response.status_code in {403, 429}:
        raise HTTPException(429, "GitHub’s request limit was reached. Try again later.")
    if response.status_code == 404:
        raise HTTPException(404, "GitHub could not find that public repository or commit.")
    if response.status_code == 409:
        raise HTTPException(422, "This repository has no commits to index.")
    if response.is_redirect:
        raise HTTPException(404, "GitHub moved this repository. Use its current URL.")
    if not response.is_success:
        raise HTTPException(502, "GitHub is temporarily unavailable. Try again.")
    return response.json()


@lru_cache(maxsize=12)
def _load_project(slug: str, _cache_window: int) -> DemoIndex:
    with httpx.Client(
        base_url=f"https://api.github.com/repos/{slug}/",
        headers={"Accept": "application/vnd.github+json"},
        timeout=4,
        trust_env=False,
    ) as client:
        commits = _github_json(client, "commits", per_page=RECENT_COMMITS)[:RECENT_COMMITS]
        hashes = [item["sha"] for item in commits]
        if not hashes:
            raise HTTPException(422, "This repository has no commits to index.")
        if not all(COMMIT_SHA.fullmatch(sha) for sha in hashes):
            raise ValueError("Invalid commit hash from GitHub.")
        with ThreadPoolExecutor(max_workers=RECENT_COMMITS) as workers:
            details = list(workers.map(lambda sha: _github_json(client, f"commits/{sha}", per_page=30), hashes))

    dates = {}
    chunks = []
    for sha, detail in zip(hashes, details, strict=True):
        metadata = detail["commit"]
        dates[sha] = metadata["committer"]["date"]
        files = []
        for file in detail["files"][:30]:
            patch = file.get("patch")
            change_type = CHANGE_TYPES.get(file["status"])
            if not patch or not change_type or len(patch) > 48_000:
                continue
            # GitHub provides the hunk body separately from the original filename and status.
            parsed, = parse_diff(f"diff --git a/file b/file\n--- a/file\n+++ b/file\n{patch}")
            files.append(parsed.model_copy(update={"path": file["filename"], "change_type": change_type}))
        commit = ParsedCommit(commit_hash=sha, commit_message=metadata["message"], files=files)
        parts = (
            part.model_dump()
            for chunk in parsed_commit_to_chunks(commit)
            for part in split_chunk(chunk, lambda item: len(item.content) <= 1000)
        )
        chunks.extend(islice(parts, 80))
    if not chunks:
        raise HTTPException(422, "No text changes were found in the recent commits.")
    return DemoIndex({"head": hashes[0], "dates": dates, "chunks": chunks}, slug, f"https://github.com/{slug}")
