# Git Summariser frontend

A React workspace for indexing a repository, asking questions about its history, and browsing cited diffs. Repositories and chat history are saved in this browser.

For the full stack, follow the [Docker Compose setup](../README.md#run-with-docker) and open [the app on port 8081](http://127.0.0.1:8081).

## Run locally

Start the [FastAPI backend and PostgreSQL](../README.md#run-from-a-clean-checkout). Then run these commands from `Frontend` with Node.js 22.12 or newer.

~~~sh
npm ci
npm run dev
~~~

Open [http://127.0.0.1:5173](http://127.0.0.1:5173) and connect a GitHub repository. You can also paste an ID returned by the API to reuse an existing checkout. Wait for **Indexed**, then choose **Ask** for cited answers or **Search diffs** to inspect matching chunks. **Ask** requires the backend's OpenAI key.

The Vite server proxies the API to `http://127.0.0.1:8000`. To use another address in development or preview, put `API_TARGET=http://127.0.0.1:8001` in `Frontend/.env.local`.

## Build

~~~sh
npm run build
npm run preview
~~~

The production files are in `dist/`. In a hosted deployment, serve them and route `/repo`, `/docs`, and `/openapi.json` to FastAPI on the same origin.
