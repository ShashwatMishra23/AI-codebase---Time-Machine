# Git Summariser

Git Summariser indexes Git commit diffs and answers questions about a repository's history. Answers cite the commit, file, and changed lines so you can check the evidence yourself.

## Run from a clean checkout

You'll need Python 3.13, Git, and Docker with Compose. The first indexing run downloads the MiniLM embedding model. Live answers also require an OpenAI API key.

Run these commands from the project root in PowerShell.

~~~powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
docker compose up -d --wait db
docker compose ps db

Set-Location Backend
$gitSummariserVenv = Join-Path $env:USERPROFILE '.venvs\gitsum'
python -m venv $gitSummariserVenv
$gitSummariserPython = Join-Path $gitSummariserVenv 'Scripts\python.exe'
& $gitSummariserPython -m pip install -r requirements.txt
& $gitSummariserPython -m alembic upgrade head
& $gitSummariserPython -m alembic current
& $gitSummariserPython -m uvicorn app.main:app --host 127.0.0.1 --port 8000
~~~

The short virtual environment path avoids Windows path-length errors when installing PyTorch. On macOS or Linux, use `cp -n .env.example .env`, `python3.13 -m venv .venv`, and `.venv/bin/python` for the backend commands.

The example configuration exposes PostgreSQL on `127.0.0.1:5433`. If you already have a database, set `DATABASE_URL` in the root `.env` or in the environment before running Alembic. The initial migration also records the schema version for databases created by earlier releases and preserves their existing indexes.

To enable live answers, set `OPENAI_API_KEY` in the root `.env`. The default provider is OpenAI with `gpt-4.1-mini`. You can set `OPENAI_MODEL` to a different Responses API model that supports Structured Outputs. The question and selected commit messages and diff excerpts are sent to the configured provider.

## Try it in Swagger

Open [Swagger UI](http://127.0.0.1:8000/docs). Expand each endpoint, click **Try it out**, enter the values, and click **Execute**.

1. **Upload.** Use `POST /repo/upload` with the [public simplecalculator repository](https://github.com/KasRoudra/simplecalculator) in the `url` field. Copy the returned `repo-…` ID. Use that ID in `repo_name` for the remaining calls.
2. **Index.** Call `POST /repo/{repo_name}/index`, then poll `GET /repo/{repo_name}/index` until the response says `ready` and `chunk_count` is greater than zero. The initial build covers up to 100 recent commits.
3. **Search.** Call `GET /repo/{repo_name}/search` with `q` set to `calculator learning purposes for new Java learners`. Look for the `README.md` change in commit `894d10f`.
4. **Ask.** Call `POST /repo/{repo_name}/ask` with the JSON body below.

   ~~~json
   {
     "question": "Who was the calculator developed for, according to this README change?",
     "commit_hash": "894d10f",
     "file_path": "README.md"
   }
   ~~~

   Expect `status: "answered"`. The citation should include line 22 in `new_lines`. Open `commit_url` to check that line in the GitHub diff. To check the fallback, submit `{"question":"What changed in this file?","file_path":"missing.py"}`. Expect `insufficient_evidence` and an empty citation list.

5. **Restart.** Stop Uvicorn with **Ctrl+C** and run the same start command. Repeat the search or question with the same ID. The backend rebuilds FAISS from stored vectors.
6. **Refresh.** Record `chunk_count` from the status endpoint. Call `POST /repo/{repo_name}/index/refresh`, wait for `ready`, and repeat. If the repository has no new commits, the count stays the same. The automated test also adds a commit and verifies that it appears exactly once.

## Run the tests

Run the regression suite from `Backend`.

~~~powershell
$gitSummariserPython = Join-Path $env:USERPROFILE '.venvs\gitsum\Scripts\python.exe'
& $gitSummariserPython -m unittest discover -s tests -v
~~~

The tests use temporary Git repositories and SQLite by default. They exercise real FAISS search with fixed vectors and simulated model responses, so they can run offline. Set `INDEX_TEST_DATABASE_URL` to a disposable PostgreSQL database to run the persistence and cited-answer tests against PostgreSQL as well. The tests create and populate index tables in that database.

[Project architecture](docs/README.md)
