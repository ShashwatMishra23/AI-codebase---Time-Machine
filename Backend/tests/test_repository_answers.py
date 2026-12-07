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
            self.login_added = self.commit_file(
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
        self.assertEqual(payload["instructions"], answer_model.INSTRUCTIONS)
        context = json.loads(payload["input"][0]["content"])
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

    def test_python_dependency_date_cites_exact_requirements_line(self):
        with Repo(self.repos / self.alpha_id) as repo:
            commit = self.commit_file(
                repo, "requirements/dev.txt",
                "example-extra==1.2\n# Install the test dependencies\nexample_lib[tools]>=2\n",
                "Add dependencies for development",
            )
        self.assertEqual(self.client.post(f"/repo/{self.alpha_id}/index/refresh").status_code, 202)
        answer = self.ask("When was example-lib added?")
        self.assertEqual(answer["status"], "answered")
        source, = answer["citations"]
        self.assertEqual(source["commit_hash"], commit)
        self.assertEqual(source["file_path"], "requirements/dev.txt")
        self.assertEqual(source["new_lines"], [{"start": 3, "end": 3}])
        self.assertFalse(self.calls)
        self.query_embed.assert_not_called()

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

    def test_provider_can_return_verified_source_ids_without_inline_markers(self):
        self.reply = {"status": "answered", "answer": "The login validates the user.", "citation_ids": ["E1"]}
        result = self.ask("What changed?", commit_hash=self.alpha_commit, file_path="src/login.py")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["answer"], "The login validates the user. [E1]")
        self.assertEqual([citation["id"] for citation in result["citations"]], ["E1"])

        self.reply["citation_ids"] = ["E99"]
        result = self.ask("What changed?", commit_hash=self.alpha_commit, file_path="src/login.py")
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(result["citations"], [])

    def test_slow_answer_provider_uses_configured_timeout_and_returns_504(self):
        with (
            patch.dict(os.environ, {"ANSWER_MODEL_TIMEOUT_SECONDS": "90"}),
            patch.object(answer_model.httpx, "post", side_effect=httpx.ReadTimeout("timed out")) as post,
        ):
            response = self.client.post(f"/repo/{self.alpha_id}/ask", json={
                "question": "What changed?", "commit_hash": self.alpha_commit,
            })
        self.assertEqual(post.call_args.kwargs["timeout"], 90)
        self.assertEqual(response.status_code, 504)
        self.assertIn("took too long", response.json()["detail"])

    def test_keyword_question_prefers_direct_evidence_matches(self):
        self.ask("config")
        context = self.calls[-1]
        self.assertIn("changes related to 'config'", context["question"])
        self.assertEqual({item["file_path"] for item in context["evidence"]}, {"config.py"})

    def test_direct_commit_summary_uses_index_if_provider_cannot_answer(self):
        question = f"what did the commit {self.alpha_commit[:7]} add"
        self.reply = {"status": "insufficient_evidence", "answer": "", "citation_ids": []}
        with self.subTest(provider="insufficient evidence"):
            result = self.ask(question)
            self.assertEqual(result["status"], "answered")
            self.assertIn("Validate login", result["answer"])
            self.assertIn("src/login.py [E1]", result["answer"])
            citation, = result["citations"]
            self.assertEqual(citation["commit_hash"], self.alpha_commit)
            self.assertEqual(citation["new_lines"], [{"start": 2, "end": 2}, {"start": 4, "end": 4}])

        with patch.object(answer_model.httpx, "post", side_effect=httpx.ReadTimeout("timed out")):
            self.assertEqual(self.ask(question), result)

        missing = self.ask(f"what did the commit {self.beta_commit[:7]} add")
        self.assertEqual(missing["status"], "insufficient_evidence")
        self.assertEqual(missing["citations"], [])

    def test_why_follow_up_queries_the_selected_commit_and_reports_an_unverified_reason(self):
        self.reply = {"status": "insufficient_evidence", "answer": "", "citation_ids": []}
        result = self.ask("why was it changed", commit_hash=self.alpha_commit)
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertIn(self.alpha_commit[:7], result["answer"])
        self.assertIn("couldn't verify why", result["answer"])
        self.assertEqual(result["citations"], [])
        self.assertEqual({source["commit_hash"] for source in self.calls[-1]["evidence"]}, {self.alpha_commit})
        self.query_embed.assert_not_called()

        self.reply = {"status": "answered", "answer": "The author wanted stronger validation [E1].", "citation_ids": ["E1"]}
        self.assertEqual(self.ask("why was it changed", commit_hash=self.alpha_commit), result)
        self.reply["answer"] = 'The author wrote "prevent duplicate logins" [E1].'
        self.assertEqual(self.ask("why was it changed", commit_hash=self.alpha_commit), result)

        with patch.object(answer_model.httpx, "post", side_effect=httpx.ReadTimeout("timed out")):
            self.assertEqual(self.ask("why was it changed", commit_hash=self.alpha_commit), result)

    def test_date_of_file_or_directory_addition_comes_from_indexed_git_history(self):
        date = git_parser.get_single_commit(self.alpha_id, self.login_added)["date"][:10]
        for question in ("when was the SRC added", "When was `login.py` first introduced?"):
            with self.subTest(question=question):
                result = self.ask(question)
                self.assertEqual(result["status"], "answered")
                self.assertIn(date, result["answer"])
                citation, = result["citations"]
                self.assertEqual(citation["commit_hash"], self.login_added)
                self.assertEqual(citation["file_path"], "src/login.py")
                self.assertTrue(citation["new_lines"])
        self.assertFalse(self.calls)
        self.query_embed.assert_not_called()

    def test_frontend_date_prefers_added_entry_point_over_configuration(self):
        with Repo(self.repos / self.alpha_id) as repo:
            frontend = Path(repo.working_dir) / "Frontend"
            (frontend / "src").mkdir(parents=True)
            (frontend / ".gitignore").write_text("dist/\n", encoding="utf-8")
            (frontend / "src/main.jsx").write_text(
                "import { createRoot } from 'react-dom/client';\ncreateRoot(root).render(<App />);\n", encoding="utf-8"
            )
            repo.index.add(["Frontend/.gitignore", "Frontend/src/main.jsx"])
            commit = repo.index.commit("Add UI", author=self.actor, committer=self.actor).hexsha
        self.assertEqual(self.client.post(f"/repo/{self.alpha_id}/index/refresh").status_code, 202)

        for question, start in (
            ("When was the frontend first introduced?", 1),
            ("What date did the React UI first appear in this repository?", 1),
            ("Which commit introduced the React frontend, and on what date?", 1),
            ("When was the React frontend added? Show the lines that mount the React app.", 2),
        ):
            with self.subTest(question=question):
                result = self.ask(question)
                self.assertEqual(result["status"], "answered")
                citation, = result["citations"]
                self.assertEqual(citation["commit_hash"], commit)
                self.assertEqual(citation["file_path"], "Frontend/src/main.jsx")
                self.assertEqual(citation["new_lines"], [{"start": start, "end": 2}])
        self.assertFalse(self.calls)

    def test_route_lookup_cites_only_the_changed_declaration(self):
        with Repo(self.repos / self.alpha_id) as repo:
            commit = self.commit_file(
                repo, "src/routes.py", '# Routes\n@router.get("/health")\ndef health():\n    return "ok"\n',
                "Add health endpoint",
            )
        self.assertEqual(self.client.post(f"/repo/{self.alpha_id}/index/refresh").status_code, 202)
        result = self.ask(f"Which file defines the health route added in commit {commit[:7]}?")
        self.assertEqual(result["status"], "answered")
        citation, = result["citations"]
        self.assertEqual(citation["commit_hash"], commit)
        self.assertEqual(citation["file_path"], "src/routes.py")
        self.assertEqual(citation["new_lines"], [{"start": 2, "end": 2}])
        self.assertEqual(citation["old_lines"], [])
        self.assertFalse(self.calls)

    def test_model_cannot_support_a_named_file_with_only_a_different_files_citation(self):
        self.reply = {"status": "answered", "answer": "The change is in config.py [E1].", "citation_ids": ["E1"]}
        result = self.ask("What changed?", commit_hash=self.alpha_commit)
        self.assertEqual(result["status"], "insufficient_evidence")
        self.assertFalse(result["citations"])
