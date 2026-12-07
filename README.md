# Git Summariser

Git Summariser indexes Git commit diffs and answers questions about a repository's history. Answers cite the commit, file, and changed lines so you can check the evidence yourself.

## Run with Docker

From the project root, copy `.env.example` to `.env` if you have no `.env` yet. Keep the existing PostgreSQL settings when reusing a database volume. Set `OPENAI_API_KEY` if you want to use OpenAI for cited answers.

~~~sh
docker compose up --build -d --wait
~~~

Open the [React app](http://127.0.0.1:8081) or [Swagger UI](http://127.0.0.1:8081/docs). The frontend serves both through a single port. Set `APP_PORT` in `.env` if port 8081 is occupied.

FastAPI applies database migrations before accepting requests. Compose stores PostgreSQL data, Git checkouts, and downloaded model weights in named volumes. If a repository was indexed using the native backend, upload the same URL from the Docker app to restore its checkout and reuse the saved index.

Use `docker compose ps` to check service health and `docker compose down` to stop the stack while keeping its data.

### Use a free local model

Use the local-model Compose override to run Qwen2.5-1.5B-Instruct on your machine with llama.cpp. It downloads the public Q4_K_M weights from Hugging Face on first start and caches them in a Docker volume. The weights are about 1.12 GB. Answer generation runs locally and needs no OpenAI or Hugging Face key. [Model card](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF)

~~~sh
docker compose -f compose.yaml -f compose.local-model.yaml up --build -d --wait --wait-timeout 360
~~~

Open the same [React app](http://127.0.0.1:8081) and use **Ask**. Indexing and citations use the same repository data. Keep any provider keys in the root `.env` or in deployment secrets. Public `.env.example` files should contain placeholders only.

## Deploy the public demo on Vercel

The Vercel build opens the pre-indexed Codebase Time Machine project after guest entry. Visitors can add a public GitHub repository as another project and start multiple chats per project. Added projects use text diffs from up to six recent commits and are subject to GitHub API limits. A refresh starts a new guest session with only the demo project. The function uses [Groq's free-tier Qwen model](https://console.groq.com/docs/rate-limits) for generated answers.

1. Import this GitHub repository into a Vercel Hobby project. Leave the root directory at the repository root. The checked-in `vercel.json` builds React in demo mode and deploys the Python function.
2. Create a key in [Groq Console](https://console.groq.com/keys) on its Free plan. Add it to the Vercel project's **Environment Variables** as `GROQ_API_KEY`. Store it in Vercel's server environment.
3. Deploy and open the resulting URL in a private window. Ask **When was the frontend first introduced?** to verify the packaged history and **How does commit 7196ce1 turn parsed hunks into chunks in Backend/app/services/chunk_parser.py?** to verify the live model.

To refresh the demo history after publishing new commits, run `git fetch origin` and run `python -m tools.export_demo` from `Backend` with the backend environment active. Commit the updated `Backend/data/demo-history.json.gz` and redeploy.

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

Open [Swagger UI for Docker](http://127.0.0.1:8081/docs) or [Swagger UI for the native backend](http://127.0.0.1:8000/docs). Expand each endpoint, click **Try it out**, enter the values, and click **Execute**.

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

5. **Restart.** Run `docker compose restart backend` from the root for Docker. For the native backend, stop Uvicorn with **Ctrl+C** and run the same start command. After the backend is ready, repeat the search or question with the same ID. The backend rebuilds FAISS from stored vectors.
6. **Refresh.** Record `chunk_count` from the status endpoint. Call `POST /repo/{repo_name}/index/refresh`, wait for `ready`, and repeat. If the repository has no new commits, the count stays the same. The automated test also adds a commit and verifies that it appears exactly once.

## Run the tests

Run the regression suite from `Backend`.

~~~powershell
$gitSummariserPython = Join-Path $env:USERPROFILE '.venvs\gitsum\Scripts\python.exe'
& $gitSummariserPython -m unittest discover -s tests -v
~~~

The tests use temporary Git repositories and SQLite by default. They exercise real FAISS search with fixed vectors and simulated model responses, so they can run offline. Set `INDEX_TEST_DATABASE_URL` to a disposable PostgreSQL database to run the persistence and cited-answer tests against PostgreSQL as well. The tests create and populate index tables in that database.

[Project architecture](docs/README.md)

## Demo

A 69-second walkthrough of Git indexing, a live Qwen answer, and a citation verified against the original diff on GitHub.

https://github.com/user-attachments/assets/6998c033-5c87-4e34-8fc4-9b1bbeffb8c9



