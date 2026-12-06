import json
import os
from unittest import TestCase
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.demo import app
from app.services import answer_model


class ServerlessDemoTest(TestCase):
    def setUp(self):
        self.client = self.enterContext(TestClient(app))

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
