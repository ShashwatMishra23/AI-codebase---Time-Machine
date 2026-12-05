from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient
from git import Actor, Repo

from app.main import app
from app.schemas.deltaschema import Delta, ParsedCommit
from app.services import git_parser
from app.services.chunk_parser import parsed_commit_to_chunks
from app.services.delta_parser import parse_diff
from app.services.vector_store import VectorStore


class DeltaRetrievalTest(TestCase):
    def setUp(self):
        repos_dir = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(git_parser, "REPOS_DIR", repos_dir))
        repo_path = Path(repos_dir) / "fixture"
        repo_path.mkdir()
        self.repo = self.enterContext(Repo.init(repo_path))
        self.client = self.enterContext(TestClient(app))
        self.author = Actor("Fixture Author", "fixture@example.invalid")

    def test_retrieved_chunk_keeps_commit_provenance_and_diff(self):
        repo_path = Path(self.repo.working_dir)
        auth_file = repo_path / "auth.py"
        settings_file = repo_path / "settings.py"
        auth_file.write_text("def login(user):\n    return True\n", encoding="utf-8")
        settings_file.write_text("DEBUG = True\n", encoding="utf-8")
        self.repo.index.add(["auth.py", "settings.py"])
        self.repo.index.commit("Initial files", author=self.author, committer=self.author)

        auth_file.write_text(
            "def login(user):\n    return validate_user(user)\n", encoding="utf-8"
        )
        settings_file.write_text("DEBUG = False\n", encoding="utf-8")
        self.repo.index.add(["auth.py", "settings.py"])
        message = "Validate login attempts\n\nRequire validation before granting access."
        commit = self.repo.index.commit(message, author=self.author, committer=self.author)

        response = self.client.get(f"/repo/fixture/{commit.hexsha}/getdelta")
        self.assertEqual(response.status_code, 200, response.text)
        delta = Delta.model_validate(response.json())
        parsed_commit = ParsedCommit(
            commit_hash=delta.commit_hash,
            commit_message=delta.commit_message,
            files=[parsed for file in delta.files for parsed in parse_diff(file["patch"])],
        )
        chunks = parsed_commit_to_chunks(parsed_commit)
        self.assertEqual(len(chunks), 2)

        # Fixed test vectors exercise FAISS ranking without loading an embedding model.
        query_vector = np.array([1, 0], dtype=np.float32)
        other_vector = np.array([0, 1], dtype=np.float32)
        embeddings = np.stack([
            query_vector if "validate_user(user)" in chunk.content else other_vector
            for chunk in chunks
        ])
        store = VectorStore(2)
        store.add_embeddings(embeddings, chunks)
        results = store.search(query_vector, k=1)

        self.assertEqual(len(results), 1)
        retrieved = results[0]["chunk"]
        self.assertEqual(retrieved.commit_hash, commit.hexsha)
        self.assertEqual(retrieved.commit_message, message)
        self.assertEqual(retrieved.file_path, "auth.py")
        self.assertEqual(
            retrieved.content.splitlines(),
            [" def login(user):", "-    return True", "+    return validate_user(user)"],
        )

    def test_unknown_commit_returns_404(self):
        missing_hash = "f" * 40
        response = self.client.get(f"/repo/fixture/{missing_hash}/getdelta")
        self.assertEqual(response.status_code, 404, response.text)
        self.assertIn(missing_hash, response.json()["detail"])
