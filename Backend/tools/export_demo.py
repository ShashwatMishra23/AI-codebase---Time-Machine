"""Package the published Codebase Timemachine history for the Vercel demo."""

import argparse
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from git import Repo

from app.schemas.deltaschema import ParsedCommit
from app.services import git_parser
from app.services.chunk_parser import parsed_commit_to_chunks, split_chunk
from app.services.delta_parser import parse_diff
from app.services.demo_history import DEMO_REPO_ID, SNAPSHOT


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", default="origin/main")
    revision = parser.parse_args().revision
    root = Path(__file__).resolve().parents[2]
    with Repo(root) as source:
        head = source.commit(revision)
        if not source.is_ancestor(head, source.commit("origin/main")):
            parser.error("Choose a revision already published on origin/main.")
        dates = {commit.hexsha: commit.committed_datetime.isoformat()
                 for commit in source.iter_commits(head.hexsha, max_count=100)}
    chunks = []
    with TemporaryDirectory() as checkout_root:
        git_parser.REPOS_DIR = checkout_root
        with Repo.clone_from(str(root), Path(checkout_root) / DEMO_REPO_ID, no_checkout=True):
            for sha in dates:
                delta = git_parser.get_parent_delta(DEMO_REPO_ID, sha)
                parsed = ParsedCommit(
                    commit_hash=sha, commit_message=delta.commit_message,
                    files=[entry for file in delta.files for entry in parse_diff(file["patch"])],
                )
                chunks.extend(
                    part.model_dump(mode="json")
                    for chunk in parsed_commit_to_chunks(parsed)
                    for part in split_chunk(chunk, lambda value: len(value.content) <= 1000)
                )
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"head": head.hexsha, "dates": dates, "chunks": chunks}, separators=(",", ":"))
    SNAPSHOT.write_bytes(gzip.compress(payload.encode("utf-8"), mtime=0))
    print(f"Exported {len(dates)} commits and {len(chunks)} chunks ({SNAPSHOT.stat().st_size:,} bytes).")


if __name__ == "__main__":
    main()
