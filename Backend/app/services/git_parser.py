import os
import re
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from git import NULL_TREE, Repo
from git.exc import BadName, BadObject, GitCommandError, InvalidGitRepositoryError

from app.schemas.deltaschema import Delta

REPOS_DIR = "repos"


def create_repo_object(repo_name: str) -> Repo:
    root = Path(REPOS_DIR).resolve()
    if not repo_name or repo_name in {".", ".."} or any(c in repo_name for c in "/\\:"):
        raise FileNotFoundError(f"Repository '{repo_name}' not found")
    repo_path = (root / repo_name).resolve()
    if repo_path.parent != root or not repo_path.is_dir():
        raise FileNotFoundError(f"Repository '{repo_name}' not found")
    try:
        return Repo(repo_path)
    except InvalidGitRepositoryError as e:
        raise FileNotFoundError(f"Repository '{repo_name}' not found") from e


def clone_repo(url: str) -> str:
    source = url.strip()
    if not source:
        raise FileNotFoundError("Repository source is empty")
    if os.path.exists(source):
        source = Path(source).resolve().as_posix()

    repo_id = "repo-" + sha256(source.encode("utf-8")).hexdigest()
    root = Path(REPOS_DIR).resolve()
    root.mkdir(parents=True, exist_ok=True)
    checkout = root / repo_id
    if not checkout.exists():
        with TemporaryDirectory(dir=root) as temp_dir:
            staged_checkout = Path(temp_dir) / "checkout"
            try:
                with Repo.clone_from(source, staged_checkout):
                    pass
            except GitCommandError as e:
                raise FileNotFoundError("Unable to clone repository from the supplied source") from e
            try:
                staged_checkout.rename(checkout)
            except OSError:
                if not checkout.is_dir():
                    raise
                # A concurrent clone may have published the checkout first.
    with create_repo_object(repo_id) as repo:
        origin = repo.remotes.origin.url if "origin" in repo.remotes else None
        if origin != source:
            raise FileNotFoundError(f"Repository '{repo_id}' has an unexpected origin")
    return repo_id


def get_commits(repo_name: str, max_count: int | None = None) -> list[dict]:
    with create_repo_object(repo_name) as repo:
        if not repo.head.is_valid():
            return []
        return [
            {
                "hash": commit.hexsha,
                "author": commit.author.name,
                "email": commit.author.email,
                "date": commit.committed_datetime.isoformat(),
                "message": commit.message.strip(),
            }
            for commit in repo.iter_commits(max_count=max_count)
        ]


def get_repository_source(repo_name: str) -> str:
    with create_repo_object(repo_name) as repo:
        if "origin" in repo.remotes:
            url = repo.remotes.origin.url
            if repo_name == "repo-" + sha256(url.encode("utf-8")).hexdigest():
                return url
        return Path(repo.working_dir).as_uri()


def get_index_commits(
    repo_name: str, previous_head: str | None, *, fetch: bool, initial_limit: int | None
) -> tuple[str | None, list[str]]:
    with create_repo_object(repo_name) as repo:
        target = repo.head
        if fetch and "origin" in repo.remotes:
            repo.remotes.origin.fetch(prune=True)
            if not repo.head.is_detached:
                tracking = repo.active_branch.tracking_branch()
                if tracking is not None:
                    target = tracking
        if not target.is_valid():
            if previous_head is not None:
                raise ValueError("The previously indexed branch is no longer available")
            return None, []

        head = target.commit.hexsha
        if previous_head is not None:
            if previous_head == head:
                return head, []
            if not repo.is_ancestor(previous_head, head):
                raise ValueError("The current branch no longer contains the indexed history")
            rev_range = f"{previous_head}..{head}"
            return head, [commit.hexsha for commit in repo.iter_commits(rev_range)]
        return head, [commit.hexsha for commit in repo.iter_commits(head, max_count=initial_limit)]


def get_single_commit(repo_name: str, commit_hash: str) -> dict:
    with create_repo_object(repo_name) as repo:
        try:
            commit = repo.commit(commit_hash)
        except (BadName, BadObject, ValueError) as e:
            raise FileNotFoundError(f"Commit '{commit_hash}' not found") from e
        return {
            "author": commit.author.name,
            "email": commit.author.email,
            "date": commit.committed_datetime.isoformat(),
            "message": commit.message.strip(),
        }


def get_commit_dates(repo_name: str, commit_hashes: list[str]) -> dict[str, datetime]:
    dates = {}
    with create_repo_object(repo_name) as repo:
        for commit_hash in commit_hashes:
            try:
                dates[commit_hash] = repo.commit(commit_hash).committed_datetime
            except (BadName, BadObject, ValueError):
                continue
    return dates


def get_files(repo_name: str) -> list[str]:
    with create_repo_object(repo_name) as repo:
        return [item.path for item in repo.head.commit.tree.traverse() if item.type == "blob"]


def get_file_content(repo_name: str, file_path: str) -> str:
    if any(part in {"", ".", ".."} for part in file_path.split("/")):
        raise FileNotFoundError(f"File '{file_path}' not found")
    with create_repo_object(repo_name) as repo:
        try:
            entry = repo.head.commit.tree / file_path
        except KeyError as e:
            raise FileNotFoundError(f"File '{file_path}' not found") from e
        if entry.type != "blob":
            raise FileNotFoundError(f"File '{file_path}' not found")
        return entry.data_stream.read().decode("utf-8")


def get_parent_delta(repo_name: str, commit_hash: str) -> Delta:
    with create_repo_object(repo_name) as repo:
        try:
            commit = repo.commit(commit_hash)
        except (BadName, BadObject, ValueError) as e:
            raise FileNotFoundError(f"Commit '{commit_hash}' not found") from e

        parents = commit.parents
        if parents:
            parent = parents[0]
            changes = parent.diff(commit, find_renames=True)
            revisions = [parent.hexsha, commit.hexsha]
        else:
            changes = commit.diff(NULL_TREE, find_renames=True)
            revisions = [commit.hexsha]

        # Diff the entire tree pair so Git can detect renames before splitting patches.
        patch = repo.git.diff_tree(
            "--root", "--no-commit-id", "-r", "-p", "--find-renames",
            "--no-color", "--no-ext-diff", "--no-textconv",
            "--src-prefix=a/", "--dst-prefix=b/", "--submodule=short", *revisions, "--",
        )
        file_patches = re.split(r"(?m)(?=^diff --git )", patch)[1:]
        files = []
        patch_index = 0
        for change in changes:
            # Git renders a file type change as a deletion followed by an addition.
            next_index = patch_index + (2 if change.change_type == "T" else 1)
            if next_index > len(file_patches):
                raise ValueError("Git returned fewer file patches than expected")
            files.append({
                "path": change.b_path or change.a_path,
                "change_type": change.change_type,
                "patch": "".join(file_patches[patch_index:next_index]),
            })
            patch_index = next_index
        if patch_index != len(file_patches):
            raise ValueError("Git returned more file patches than expected")
        return Delta(
            commit_hash=commit.hexsha,
            commit_message=commit.message if parents else commit.message.strip(),
            files=files,
        )
