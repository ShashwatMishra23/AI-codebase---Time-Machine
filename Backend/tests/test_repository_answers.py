import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import httpx
import numpy as np
from fastapi.testclient import TestClient
from git import Actor, Repo

from app.main import create_app
from app.services import answer_model, embedding_generator, git_parser
from database_fixture import upgrade_database


class RepositoryAnswersTest(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.repos = root / "repos"
        self.repos.mkdir()
        self.enterContext(patch.object(git_parser, "REPOS_DIR", self.repos))
        database_url = os.getenv("INDEX_TEST_DATABASE_URL") or f"sqlite:///{(root / 'answer.db').as_posix()}"
        upgrade_database(database_url)
        self.client = self.enterContext(TestClient(create_app(database_url)))
        self.actor = Actor("Fixture Author", "fixture@example.invalid")
        self.alpha_id = f"alpha-{root.name}"
        self.beta_id = f"beta-{root.name}"
        self.enterContext(patch.object(embedding_generator, "chunk_fits_embedding", return_value=True))
        self.enterContext(patch.object(embedding_generator, "chunk_to_embedding", side_effect=self.vectors))
        self.query_embed = self.enterContext(patch.object(
            embedding_generator, "query_to_embedding", return_value=np.array([1, 0])
        ))

        with Repo.init(self.repos / self.alpha_id, mkdir=True) as repo:
            self.commit_file(
                repo, "src/login.py",
                'def check(user):\n    allowed = True\n    record_access()\n    reason = "always"\n    return allowed\n',
                "Initial login",
            )
            self.commit_file(repo, "config.py", "login_config = default_config()\n", "Add config")
            self.alpha_commit = self.commit_file(
                repo, "src/login.py",
                'def check(user):\n    allowed = validate_user(user)\n    record_access()\n'
                '    reason = "validated"\n    return allowed\n',
                "Validate login",
            )
        with Repo.init(self.repos / self.beta_id, mkdir=True) as repo:
            self.beta_commit = self.commit_file(
                repo, "src/login.py", "use_unrelated_repo_validation()\n", "Unrelated repository change"
            )

        for repo_id in (self.alpha_id, self.beta_id):
            self.assertEqual(self.client.post(f"/repo/{repo_id}/index").status_code, 202)
            self.assertEqual(self.client.get(f"/repo/{repo_id}/index").json()["status"], "ready")

        self.calls = []
        self.reply = {"status": "answered", "answer": "Login now validates the user [E1].", "citation_ids": ["E1"]}
        self.enterContext(patch.dict(os.environ, {
            "OPENAI_API_KEY": "fixture-key",
            "OPENAI_MODEL": "fixture-model",
            "OPENAI_BASE_URL": "https://answers.example.invalid/v1",
        }))
        http_client = self.enterContext(httpx.Client(transport=httpx.MockTransport(self.respond)))
        self.enterContext(patch.object(answer_model.httpx, "post", side_effect=http_client.post))

    @staticmethod
    def vectors(chunks):
        return np.array([
            [1, 0] if chunk.commit_message in {"Validate login", "Add config", "Unrelated repository change"}
            else [0, 1]
            for chunk in chunks
        ], dtype=np.float32)

    def commit_file(self, repo, relative_path, content, message):
        file = Path(repo.working_dir) / relative_path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding="utf-8", newline="\n")
        repo.index.add([relative_path])
        return repo.index.commit(message, author=self.actor, committer=self.actor).hexsha

    def respond(self, request):
        self.assertEqual(str(request.url), "https://answers.example.invalid/v1/responses")
        self.assertEqual(request.headers["Authorization"], "Bearer fixture-key")
        payload = json.loads(request.content)
        context = json.loads(payload["input"][1]["content"])
        self.assertFalse(payload["store"])
        self.assertEqual(
            payload["text"]["format"]["schema"]["properties"]["citation_ids"]["items"]["enum"],
            [entry["id"] for entry in context["evidence"]],
        )
        self.calls.append(context)
        return httpx.Response(200, json={
            "status": "completed",
            "output": [{"type": "message", "role": "assistant",
                        "content": [{"type": "output_text", "text": json.dumps(self.reply)}]}],
        })

    def ask(self, question, **filters):
        response = self.client.post(f"/repo/{self.alpha_id}/ask", json={
            "question": question, **filters,
        })
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_exact_commit_and_file_citation_uses_changed_line_ranges(self):
        with patch.object(git_parser, "get_repository_source", return_value="https://github.com/example/alpha.git"):
            result = self.ask(f"What did {self.alpha_commit[:8]} change in src/login.py?")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["answer"], self.reply["answer"])
        citation, = result["citations"]
        self.assertEqual(citation["commit_hash"], self.alpha_commit)
        self.assertEqual(citation["file_path"], "src/login.py")
        self.assertEqual(citation["commit_message"], "Validate login")
        self.assertEqual(citation["old_lines"], [{"start": 2, "end": 2}, {"start": 4, "end": 4}])
        self.assertEqual(citation["new_lines"], citation["old_lines"])
        self.assertEqual(citation["commit_url"], f"https://github.com/example/alpha/commit/{self.alpha_commit}")
        self.query_embed.assert_not_called()

    def test_semantic_search_filters_files_and_stays_within_repository(self):
        result = self.ask("What changed in login.py?")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["citations"][0]["commit_hash"], self.alpha_commit)
        evidence = self.calls[-1]["evidence"]
        self.assertEqual({item["file_path"] for item in evidence}, {"src/login.py"})
        self.assertNotIn(self.beta_commit, {item["commit_hash"] for item in evidence})
        self.query_embed.assert_called_once()

        self.ask("What changed in this repository?")
        evidence = self.calls[-1]["evidence"]
        self.assertIn("config.py", {item["file_path"] for item in evidence})
        self.assertNotIn(self.beta_commit, {item["commit_hash"] for item in evidence})
        self.assertNotIn("use_unrelated_repo_validation", json.dumps(evidence))

    def test_missing_evidence_and_unsupported_rationale(self):
        result = self.ask("What changed in this commit?", commit_hash=self.beta_commit)
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(result["citations"], [])
        self.assertIn("isn't enough evidence", result["answer"])
        self.assertFalse(self.calls)

        self.assertEqual(
            self.ask("What changed?", file_path="missing.py")["status"], "insufficient_evidence"
        )
        self.assertFalse(self.calls)

        self.reply = {"status": "insufficient_evidence", "answer": "", "citation_ids": []}
        result = self.ask("Why did the author choose this exact validation design?", commit_hash=self.alpha_commit)
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(result["citations"], [])
        self.assertEqual(len(self.calls), 1)

    def test_provider_cannot_forge_a_citation(self):
        self.reply = {"status": "answered", "answer": "Unverified change [E99].", "citation_ids": ["E99"]}
        result = self.ask("What changed?", commit_hash=self.alpha_commit)
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(result["citations"], [])
        self.assertNotIn("Unverified change", result["answer"])
