import json
import os
from unittest import TestCase
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.demo import app
from app.services import answer_model, github_projects


class ServerlessDemoTest(TestCase):
    def setUp(self):
        self.client = self.enterContext(TestClient(app))

    def test_fastapi_question_consistently_cites_the_first_indexed_import(self):
        with patch.object(answer_model.httpx, "post") as provider:
            replies = [
                self.client.post("/api/demo", json={"question": question})
                for question in ("when was fastapi added", "when was fastapi added", "When did FastAPI first appear?")
            ]
        provider.assert_not_called()
        self.assertTrue(all(reply.status_code == 200 for reply in replies))
        first, second, variation = (reply.json() for reply in replies)
        self.assertEqual(first, second)
        self.assertEqual(first["status"], "answered")
        self.assertIn("2026-07-10", first["answer"])
        source, = first["citations"]
        self.assertEqual(source["commit_hash"], "1315a778ce7acaa0f0f4c6ad0643392a99652450")
        self.assertEqual(source["file_path"], "Backend/app/main.py")
        self.assertEqual(source["new_lines"], [{"start": 1, "end": 1}])
        self.assertEqual(variation["citations"], first["citations"])

    def test_added_project_uses_its_own_history_and_citations(self):
        project = "example/timeline"
        sha = "a" * 40

        def github(request):
            self.assertEqual(request.url.host, "api.github.com")
            self.assertTrue(request.url.path.startswith(f"/repos/{project}/commits"))
            if request.url.path.endswith("/commits"):
                return httpx.Response(200, json=[{"sha": sha}])
            self.assertTrue(request.url.path.endswith("/" + sha))
            return httpx.Response(200, json={
                "commit": {"message": "Add timeline search", "committer": {"date": "2026-12-01T00:00:00Z"}},
                "files": [{
                    "filename": "src/timeline.js",
                    "status": "added",
                    "patch": "@@ -0,0 +1,2 @@\n+export const timeline = [];\n+export const title = 'Timeline';",
                }],
            })

        github_projects._load_project.cache_clear()
        self.addCleanup(github_projects._load_project.cache_clear)
        client = httpx.Client(
            base_url=f"https://api.github.com/repos/{project}/",
            transport=httpx.MockTransport(github),
        )
        with patch.object(github_projects.httpx, "Client", return_value=client) as github_client:
            status = self.client.get("/api/demo", params={"project": project})
            self.assertEqual(status.status_code, 200, status.text)
            self.assertEqual(status.json()["indexed_head"], sha)
            diffs = self.client.get("/api/demo", params={"project": project, "q": "timeline"})
            self.assertEqual(diffs.json()[0]["chunk"]["file_path"], "src/timeline.js")
            answer = self.client.post("/api/demo", params={"project": project}, json={
                "question": "When was src/timeline.js first added?",
            }).json()
            self.assertEqual(answer["status"], "answered")
            source, = answer["citations"]
            self.assertEqual(source["commit_hash"], sha)
            self.assertEqual(source["new_lines"], [{"start": 1, "end": 2}])
            self.assertEqual(source["commit_url"], f"https://github.com/{project}/commit/{sha}")
            bundled = self.client.post("/api/demo", json={"question": f"What did commit {sha} add?"}).json()
            self.assertEqual(bundled["status"], "insufficient_evidence")
            invalid = self.client.get("/api/demo", params={"project": "https://example.invalid/repository"})
            self.assertEqual(invalid.status_code, 422)
            github_client.assert_called_once()

    def test_public_snapshot_answers_dates_and_route_locations_without_a_model(self):
        with patch.object(answer_model.httpx, "post") as provider:
            status = self.client.get("/api/demo").json()
            date = self.client.post("/api/demo", json={"question": "When was the frontend first introduced?"}).json()
            route = self.client.post("/api/demo", json={
                "question": "Which file defines the getdelta route added in commit 7196ce1?",
            }).json()
        self.assertTrue(status["search_available"])
        self.assertIn("2026-12-05", date["answer"])
        self.assertEqual(date["citations"][0]["file_path"], "Frontend/src/main.jsx")
        source, = route["citations"]
        self.assertEqual(source["file_path"], "Backend/app/routes/repo.py")
        self.assertEqual(source["new_lines"], [{"start": 40, "end": 40}])
        provider.assert_not_called()
        self.assertEqual(self.client.post("/repo/upload", params={"url": "https://example.invalid"}).status_code, 404)

    def test_live_question_passes_scoped_diffs_to_the_model_and_validates_the_citation(self):
        question = {"question": "How does commit 7196ce1 turn parsed hunks into chunks in Backend/app/services/chunk_parser.py?"}

        def respond(url, **request):
            self.assertEqual(url, "https://api.groq.com/openai/v1/chat/completions")
            payload = request["json"]
            self.assertTrue(payload["response_format"]["json_schema"]["strict"])
            evidence = json.loads(payload["messages"][1]["content"])["evidence"]
            self.assertTrue(evidence)
            self.assertTrue(all(item["commit_hash"].startswith("7196ce1") for item in evidence))
            self.assertTrue(all(item["file_path"] == "Backend/app/services/chunk_parser.py" for item in evidence))
            cite = next(item["id"] for item in evidence if "for hunk in parsed_file.hunks" in item["diff"])
            reply = {"status": "answered", "answer": f"It iterates over the parsed hunks [{cite}].", "citation_ids": [cite]}
            return httpx.Response(200, request=httpx.Request("POST", url), json={"choices": [{
                "finish_reason": "stop", "message": {"content": json.dumps(reply)},
            }]})

        with (
            patch.dict(os.environ, {"GROQ_API_KEY": "fixture-key"}),
            patch.object(answer_model.httpx, "post", side_effect=respond),
        ):
            result = self.client.post("/api/demo", json=question)
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["status"], "answered")
        source, = result.json()["citations"]
        self.assertEqual(source["file_path"], "Backend/app/services/chunk_parser.py")
        self.assertTrue(source["new_lines"])

    def test_chunk_parser_diff_prefixes_are_reported_literally_with_exact_lines(self):
        with patch.object(answer_model.httpx, "post") as provider:
            response = self.client.post("/api/demo", json={
                "question": "In commit 7196ce1, how does Backend/app/services/chunk_parser.py mark added, removed, "
                            "and unchanged lines before building a chunk? Cite the lines that implement this.",
            })
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["status"], "answered")
        self.assertIn("added lines with `+`, removed lines with `-`, and unchanged lines with a space", result["answer"])
        source, = result["citations"]
        self.assertTrue(source["commit_hash"].startswith("7196ce1"))
        self.assertEqual(source["file_path"], "Backend/app/services/chunk_parser.py")
        self.assertEqual(source["old_lines"], [])
        self.assertEqual(source["new_lines"], [
            {"start": 16, "end": 17}, {"start": 19, "end": 20}, {"start": 22, "end": 24},
        ])
        provider.assert_not_called()

    def test_frontend_date_with_mount_evidence_cites_the_changed_render_call(self):
        with patch.object(answer_model.httpx, "post") as provider:
            response = self.client.post("/api/demo", json={
                "question": "When was the React frontend first introduced in this repository? "
                            "Cite the commit and the changed lines that show the React app being mounted.",
            })
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["status"], "answered")
        self.assertIn("2026-12-05", result["answer"])
        source, = result["citations"]
        self.assertTrue(source["commit_hash"].startswith("95a1d0b"))
        self.assertEqual(source["file_path"], "Frontend/src/main.jsx")
        self.assertEqual(source["new_lines"], [{"start": 6, "end": 10}])
        provider.assert_not_called()

    def test_model_quota_does_not_disable_diff_search(self):
        with (
            patch.dict(os.environ, {"GROQ_API_KEY": "fixture-key"}),
            patch.object(answer_model.httpx, "post", return_value=httpx.Response(429)),
        ):
            answer = self.client.post("/api/demo", json={"question": "How are chunks generated in commit 7196ce1?"})
        self.assertEqual(answer.status_code, 429)
        self.assertIn("quota", answer.json()["detail"])
        result = self.client.get("/api/demo", params={"q": "getdelta"}).json()
        self.assertTrue(any(row["chunk"]["file_path"] == "Backend/app/routes/repo.py" for row in result))
