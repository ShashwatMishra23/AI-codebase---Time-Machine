from contextlib import closing

from app.services.git_parser import clone_repo
from app.services.index_store import IndexStore, configured_database_url
from app.services.repository_indexer import RepositoryIndexer


def main():
    repo_id = clone_repo("https://github.com/ShashwatMishra23/AI-codebase---Time-Machine")
    with closing(IndexStore(configured_database_url())) as store:
        indexer = RepositoryIndexer(store)
        indexer.build(repo_id)
        status = indexer.status(repo_id)
        if status.status == "failed":
            raise SystemExit(status.error)
        results = indexer.search(repo_id, "when was delta_parser added", limit=5) or []

    for result in results:
        chunk = result["chunk"]
        print(result["score"])
        print(f"{chunk.file_path}\n{chunk.commit_hash}\n{chunk.commit_message}\n{chunk.content}")
        print("_" * 25)


if __name__ == "__main__":
    main()
