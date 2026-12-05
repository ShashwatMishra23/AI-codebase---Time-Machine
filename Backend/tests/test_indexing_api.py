from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient
from git import Actor, Repo

from app.main import create_app
from app.schemas.chunkschema import Chunk
from app.services import embedding_generator, git_parser
from app.services.chunk_parser import split_chunk
from database_fixture import upgrade_database


class IndexingAPITest(TestCase):
    def setUp(self):
        repos_dir = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(git_parser, "REPOS_DIR", repos_dir))
        self.repo_path = repos_dir / "fixture"
        self.repo_path.mkdir()
        self.repo = self.enterContext(Repo.init(self.repo_path))
        db_file = (repos_dir / "index.db").as_posix()
        database_url = f"sqlite:///{db_file}"
        upgrade_database(database_url)
        self.client = self.enterContext(TestClient(create_app(database_url)))
        self.author = Actor("Fixture Author", "fixture@example.invalid")
        self.index_url = "/repo/fixture/index"
        self.search_url = "/repo/fixture/search"
        self.enterContext(patch.object(
            embedding_generator, "chunk_fits_embedding", lambda chunk: len(chunk.content) <= 40
        ))
        self.embed = self.enterContext(patch.object(
            embedding_generator, "chunk_to_embedding", side_effect=self.embed_chunks
        ))
        self.enterContext(patch.object(
            embedding_generator, "query_to_embedding", return_value=np.array([1, 0])
        ))

    @staticmethod
    def embed_chunks(chunks):
        return np.array([
            [1, 0] if "validate_user" in chunk.content else [0, 1] for chunk in chunks
        ], dtype=np.float32)

    def commit_file(self, path, content, message):
        (self.repo_path / path).write_text(content, encoding="utf-8", newline="\n")
        self.repo.index.add([path])
        return self.repo.index.commit(message, author=self.author, committer=self.author)

    def test_index_becomes_ready_and_search_returns_split_chunk(self):
        self.commit_file("README.md", "History fixture\n", "Initial files")
        lines = [
            "def login(user):",
            "    read_config()",
            "    validate_user(user)",
            "    return True",
        ]
        commit = self.commit_file("auth.py", "\n".join(lines) + "\n", "Validate login")

        self.assertEqual(self.client.get(self.index_url).json()["status"], "not_indexed")
        self.assertEqual(self.client.get(self.search_url, params={"q": "login"}).status_code, 409)
        started = self.client.post(self.index_url)
        self.assertEqual(started.status_code, 202, started.text)
        self.assertEqual(started.json()["status"], "queued")
        ready = self.client.get(self.index_url).json()
        self.assertEqual(ready["status"], "ready")
        self.assertEqual(ready["commits_indexed"], 2)
        self.assertEqual(ready["chunk_count"], 4)

        response = self.client.get(self.search_url, params={"q": "login", "limit": 1})
        self.assertEqual(response.status_code, 200, response.text)
        result, = response.json()
        chunk = result["chunk"]
        self.assertEqual(chunk["commit_hash"], commit.hexsha)
        self.assertEqual(chunk["commit_message"], "Validate login")
        self.assertEqual(chunk["file_path"], "auth.py")
        self.assertEqual(chunk["content"], "+    validate_user(user)")
        self.assertEqual((chunk["new_start"], chunk["new_count"]), (3, 1))
        self.assertEqual((chunk["old_start"], chunk["old_count"]), (0, 0))

        repeated = self.client.post(self.index_url)
        self.assertEqual(repeated.status_code, 200, repeated.text)
        self.assertEqual(repeated.json(), ready)
        self.assertEqual(self.embed.call_count, 2)

    def test_failed_build_reports_a_status_and_can_be_retried(self):
        self.commit_file("auth.py", "validate_user(user)\n", "Add validation")
        self.embed.side_effect = RuntimeError("Fixture embedding failure")
        with self.assertLogs("app.services.repository_indexer", level="ERROR"):
            self.assertEqual(self.client.post(self.index_url).status_code, 202)
        failed = self.client.get(self.index_url).json()
        self.assertEqual(failed["status"], "failed")
        self.assertTrue(failed["error"])
        self.assertEqual(self.client.get(self.search_url, params={"q": "login"}).status_code, 409)

        self.embed.side_effect = self.embed_chunks
        self.assertEqual(self.client.post(self.index_url).status_code, 202)
        ready = self.client.get(self.index_url).json()
        self.assertEqual(ready["status"], "ready")
        self.assertIsNone(ready["error"])

    def test_empty_history_and_unknown_repository(self):
        self.assertEqual(self.client.post("/repo/missing/index").status_code, 404)
        self.assertEqual(self.client.get("/repo/missing/index").status_code, 404)
        self.assertEqual(self.client.post(self.index_url).status_code, 202)
        ready = self.client.get(self.index_url).json()
        self.assertEqual((ready["status"], ready["commits_indexed"], ready["chunk_count"]), ("ready", 0, 0))
        self.assertEqual(self.client.get(self.search_url, params={"q": "login"}).json(), [])
        self.embed.assert_not_called()


class ChunkSplittingTest(TestCase):
    def test_split_tracks_both_sides_and_preserves_a_single_long_line(self):
        original = Chunk(
            file_path="app.py",
            change_type="modified",
            old_start=5,
            old_count=3,
            new_start=5,
            new_count=3,
            content=" before\n-old\n+" + "new text " * 5 + "\n after",
            commit_message="Change a line",
            commit_hash="abcdef",
        )
        parts = list(split_chunk(original, lambda chunk: len(chunk.content) <= 16))
        self.assertEqual(parts[0].content, " before\n-old")
        self.assertEqual(
            (parts[0].old_start, parts[0].old_count, parts[0].new_start, parts[0].new_count),
            (5, 2, 5, 1),
        )
        self.assertEqual(parts[-1].content, " after")
        self.assertEqual((parts[-1].old_start, parts[-1].new_start), (7, 7))
        fragments = parts[1:-1]
        self.assertEqual("".join(part.content[1:] for part in fragments), "new text " * 5)
        for part in fragments:
            self.assertTrue(part.content.startswith("+"))
            self.assertLessEqual(len(part.content), 16)
            self.assertEqual((part.old_start, part.old_count, part.new_start, part.new_count), (6, 0, 6, 1))
            self.assertEqual(
                (part.file_path, part.commit_hash, part.commit_message),
                (original.file_path, original.commit_hash, original.commit_message),
            )
