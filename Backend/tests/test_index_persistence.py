import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient
from git import Actor, Repo
from sqlalchemy import func
from sqlmodel import Session, create_engine, select

from app.main import create_app
from app.schemas.index_records import IndexedChunk
from app.services import embedding_generator, git_parser


class IndexPersistenceTest(TestCase):
    def test_restart_and_incremental_refresh_preserve_one_copy_of_each_chunk(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        database_url = os.getenv("INDEX_TEST_DATABASE_URL") or f"sqlite:///{(root / 'index.db').as_posix()}"
        self.enterContext(patch.object(git_parser, "REPOS_DIR", root / "repos"))
        source = root / "source"
        source.mkdir()
        repo = self.enterContext(Repo.init(source))
        actor = Actor("Fixture Author", "fixture@example.invalid")
        (source / "auth.py").write_text("authenticate_user()\n", encoding="utf-8")
        repo.index.add(["auth.py"])
        original = repo.index.commit("Add authentication", author=actor, committer=actor)

        def vectors(chunks):
            return np.array([
                [0, 1] if "reject_expired_token" in chunk.content else [1, 0]
                for chunk in chunks
            ], dtype=np.float32)

        self.enterContext(patch.object(embedding_generator, "chunk_fits_embedding", return_value=True))
        embed = self.enterContext(patch.object(embedding_generator, "chunk_to_embedding", side_effect=vectors))
        self.enterContext(patch.object(
            embedding_generator, "query_to_embedding",
            side_effect=lambda query: np.array([0, 1] if query == "expiration" else [1, 0]),
        ))

        with TestClient(create_app(database_url)) as client:
            response = client.post("/repo/upload", params={"url": source.as_posix()})
            self.assertEqual(response.status_code, 200, response.text)
            repo_id = response.json()
            index_path = f"/repo/{repo_id}/index"
            search_path = f"/repo/{repo_id}/search"
            self.assertEqual(client.post(f"{index_path}/refresh").status_code, 409)
            self.assertEqual(client.post(index_path).status_code, 202)
            ready = client.get(index_path).json()
            self.assertEqual(
                (ready["status"], ready["indexed_head"], ready["chunk_count"]),
                ("ready", original.hexsha, 1),
            )
        embed.assert_called_once()

        with TestClient(create_app(database_url)) as restarted:
            response = restarted.get(search_path, params={"q": "authentication", "limit": 1})
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()[0]["chunk"]["commit_hash"], original.hexsha)
            embed.assert_called_once()

            (source / "tokens.py").write_text("reject_expired_token()\n", encoding="utf-8")
            repo.index.add(["tokens.py"])
            new_commit = repo.index.commit("Reject expired tokens", author=actor, committer=actor)
            embed.side_effect = RuntimeError("Simulated refresh failure")
            with self.assertLogs("app.services.repository_indexer", level="ERROR"):
                self.assertEqual(restarted.post(f"{index_path}/refresh").status_code, 202)
            failed = restarted.get(index_path).json()
            self.assertEqual(failed["status"], "failed")
            self.assertTrue(failed["search_available"])
            self.assertEqual(failed["indexed_head"], original.hexsha)
            self.assertEqual(failed["chunk_count"], 1)
            response = restarted.get(search_path, params={"q": "authentication", "limit": 1})
            self.assertEqual(response.json()[0]["chunk"]["commit_hash"], original.hexsha)

            embed.reset_mock(side_effect=True)
            embed.side_effect = vectors
            self.assertEqual(restarted.post(f"{index_path}/refresh").status_code, 202)
            refreshed = restarted.get(index_path).json()
            self.assertEqual(
                (refreshed["status"], refreshed["indexed_head"], refreshed["commits_indexed"],
                 refreshed["chunk_count"]),
                ("ready", new_commit.hexsha, 2, 2),
            )
            response = restarted.get(search_path, params={"q": "expiration", "limit": 1})
            self.assertEqual(response.json()[0]["chunk"]["commit_hash"], new_commit.hexsha)
            self.assertEqual(response.json()[0]["chunk"]["file_path"], "tokens.py")
            self.assertEqual(restarted.post(f"{index_path}/refresh").status_code, 202)
            self.assertEqual(restarted.get(index_path).json(), refreshed)
            self.assertEqual(embed.call_count, 1)

        engine = create_engine(database_url)
        self.addCleanup(engine.dispose)
        with Session(engine) as session:
            count = session.exec(select(func.count()).select_from(IndexedChunk).where(
                IndexedChunk.repository_id == repo_id
            )).one()
            self.assertEqual(count, 2)

        with TestClient(create_app(database_url)) as restarted_again:
            response = restarted_again.get(search_path, params={"q": "expiration", "limit": 1})
            self.assertEqual(response.json()[0]["chunk"]["commit_hash"], new_commit.hexsha)
