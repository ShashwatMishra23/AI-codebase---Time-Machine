from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
from git import Actor, Repo

from app.main import app
from app.services import git_parser
from app.services.delta_parser import parse_diff


class GitIngestionTest(TestCase):
    def setUp(self):
        self.workspace = Path(self.enterContext(TemporaryDirectory()))
        self.repos_dir = self.workspace / "repos"
        self.enterContext(patch.object(git_parser, "REPOS_DIR", self.repos_dir))
        self.repo = self.init_repo(self.repos_dir / "fixture")
        self.client = self.enterContext(TestClient(app))
        self.author = Actor("Fixture Author", "fixture@example.invalid")

    def init_repo(self, path):
        path.mkdir(parents=True)
        return self.enterContext(Repo.init(path))

    def stage_file(self, repo, name, content):
        path = Path(repo.working_dir) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="\n")
        repo.index.add([name])

    def commit(self, repo, message, **kwargs):
        return repo.index.commit(message, author=self.author, committer=self.author, **kwargs)

    def get_delta_files(self, commit):
        response = self.client.get(f"/repo/fixture/{commit.hexsha}/getdelta")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["commit_hash"], commit.hexsha)
        return {file["path"]: file for file in response.json()["files"]}

    def test_same_basename_repositories_get_distinct_stable_ids(self):
        ids = []
        for owner in ("first", "second"):
            source = self.init_repo(self.workspace / owner / "same-name")
            self.stage_file(source, "owner.txt", f"{owner}\n")
            self.commit(source, f"Initial files for {owner}")
            source_url = Path(source.working_dir).as_posix()

            response = self.client.post("/repo/upload", params={"url": source_url})
            self.assertEqual(response.status_code, 200, response.text)
            repo_id = response.json()
            ids.append(repo_id)
            repeated = self.client.post("/repo/upload", params={"url": source_url})
            self.assertEqual(repeated.status_code, 200, repeated.text)
            self.assertEqual(repeated.json(), repo_id)

        first_id, second_id = ids
        self.assertNotEqual(first_id, second_id)
        self.assertEqual(self.client.get(f"/repo/{first_id}/owner.txt/content").json(), "first\n")
        self.assertEqual(self.client.get(f"/repo/{second_id}/owner.txt/content").json(), "second\n")

    def test_nested_content_is_read_from_the_head_tree(self):
        self.stage_file(self.repo, "nested/helper.py", "answer = 42\n")
        self.commit(self.repo, "Add helper")
        nested = Path(self.repo.working_dir) / "nested"
        (nested / "helper.py").write_text("answer = 0\n", encoding="utf-8")
        (nested / "local.txt").write_text("untracked\n", encoding="utf-8")

        self.assertEqual(self.client.get("/repo/fixture/files").json(), ["nested/helper.py"])
        content = self.client.get("/repo/fixture/nested/helper.py/content")
        self.assertEqual(content.status_code, 200, content.text)
        self.assertEqual(content.json(), "answer = 42\n")
        self.assertEqual(self.client.get("/repo/fixture/nested/local.txt/content").status_code, 404)

    def test_root_diff_preserves_file_paths_and_additions(self):
        files = {
            "with space.txt": "spaced",
            "it's.txt": "apostrophe",
            "café.txt": "quoted",
        }
        for path, text in files.items():
            self.stage_file(self.repo, path, text + "\n")
        self.stage_file(self.repo, "empty file.txt", "")
        root = self.commit(self.repo, "Add initial files")

        delta_files = self.get_delta_files(root)
        self.assertEqual(delta_files.keys(), files.keys() | {"empty file.txt"})
        for path, delta_file in delta_files.items():
            with self.subTest(path=path):
                self.assertEqual(delta_file["change_type"], "A")
                parsed, = parse_diff(delta_file["patch"])
                self.assertEqual(parsed.path, path)
                self.assertEqual(parsed.change_type, "added")
                self.assertEqual(
                    [(line.change_type, line.content) for hunk in parsed.hunks for line in hunk.lines],
                    [("added", files[path])] if path in files else [],
                )

    def test_rename_preserves_both_paths(self):
        old_path = "it's old.txt"
        new_path = "b/it's new.txt"
        self.stage_file(self.repo, old_path, "same content\n")
        self.commit(self.repo, "Add file")
        (Path(self.repo.working_dir) / "b").mkdir()
        self.repo.git.mv(old_path, new_path)
        rename = self.commit(self.repo, "Rename file")

        delta_files = self.get_delta_files(rename)
        self.assertEqual(list(delta_files), [new_path])
        self.assertEqual(delta_files[new_path]["change_type"], "R")
        self.assertIn(f"rename from {old_path}", delta_files[new_path]["patch"])
        self.assertIn(f"rename to {new_path}", delta_files[new_path]["patch"])
        parsed, = parse_diff(delta_files[new_path]["patch"])
        self.assertEqual((parsed.path, parsed.change_type, parsed.hunks), (new_path, "renamed", []))

    def test_merge_delta_compares_with_first_parent(self):
        self.stage_file(self.repo, "base.txt", "base\n")
        self.commit(self.repo, "Root")
        self.stage_file(self.repo, "feature.txt", "feature\n")
        second_parent = self.commit(self.repo, "Add feature", head=False)
        self.repo.index.remove(["feature.txt"], working_tree=True, force=True)
        self.stage_file(self.repo, "main.txt", "main\n")
        first_parent = self.commit(self.repo, "Add main change")
        self.stage_file(self.repo, "feature.txt", "feature\n")
        merge = self.commit(self.repo, "Merge feature", parent_commits=[first_parent, second_parent])

        delta_files = self.get_delta_files(merge)
        self.assertEqual(list(delta_files), ["feature.txt"])
        parsed, = parse_diff(delta_files["feature.txt"]["patch"])
        self.assertEqual(parsed.change_type, "added")
        self.assertEqual([line.content for line in parsed.hunks[0].lines], ["feature"])

    def test_file_type_change_keeps_both_patch_sections(self):
        self.stage_file(self.repo, "reference.txt", "ordinary file\n")
        self.commit(self.repo, "Add regular file")
        blob = self.repo.head.commit.tree["reference.txt"]
        self.repo.git.update_index("--cacheinfo", f"120000,{blob.hexsha},reference.txt")
        changed = self.commit(self.repo, "Change regular file to a symlink")

        delta_files = self.get_delta_files(changed)
        self.assertEqual(list(delta_files), ["reference.txt"])
        change = delta_files["reference.txt"]
        self.assertEqual(change["change_type"], "T")
        self.assertEqual(
            [(file.path, file.change_type) for file in parse_diff(change["patch"])],
            [("reference.txt", "removed"), ("reference.txt", "added")],
        )
