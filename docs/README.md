#what is the problem
We often times don't understand why code was written a certain way. To understand this it is essential to understand the lifecycle of that code. What my project does is it give us this context by summarising various commits to understand why a certain change was made between commits. So if i want to know why a certain line was added to auth.py i'll just trace its origin, get the changes(git diff) parse it to legible text for a llm convert it to embeddings to give context to llm and then llm can answer the questions

## How It Works

The application helps users explore a GitHub repository’s development history through natural-language questions. It uses retrieval-augmented generation (RAG) to find relevant code changes and provide an LLM with evidence for its answers.

The workflow consists of two stages: **repository indexing** and **question answering**.

### 1. Repository Indexing

Indexing prepares the repository’s history for search.

1. **Clone the repository**  
   The user provides a GitHub repository URL. The `clone_repo()` method in `git_parser` clones it into a local directory on the backend.

2. **Retrieve commit history**  
   The `get_commits()` method retrieves commits within the selected indexing scope, such as a branch, date range, or recent history.

3. **Extract commit diffs**  
   Each commit is compared with its parent to identify changes. The initial commit is compared against an empty tree. Merge commits require a consistent parent-comparison policy.

4. **Parse the diffs**  
   Raw diffs are converted into structured objects:
   
   - `ParsedCommit`: commit information and changed files.
   - `ParsedFile`: file information and its diff hunks.
   - `ParsedHunk`: a group of changes with surrounding context.
   - `ParsedLine`: an added, removed, or unchanged context line.

5. **Create chunks**  
   Parsed changes are divided into focused units for retrieval. A diff hunk is the starting unit; large hunks may be split, while related small hunks may be combined. Added and removed lines are kept together where possible to preserve the meaning of the change.

   Each chunk contains its diff content and metadata, including:
   
   - Repository ID and URL.
   - Commit hash, message, and timestamp.
   - File path.
   - Hunk identifier and old/new line ranges.

6. **Prepare text for embedding**  
   The `chunk_to_text()` method converts each chunk into readable text containing useful context, such as the file path, commit message, and diff. The original structured chunk and metadata are retained.

7. **Generate and store embeddings**  
   An embedding model converts each chunk’s text into a vector representing its semantic content. The application stores the vector alongside—or linked to—the chunk’s original content and metadata using a unique chunk ID.

### 2. Question Answering

Once a repository is indexed, its stored chunks can be reused across questions.

1. **Receive the question**  
   The user asks a question such as:  
   “What changed in token-expiration handling?”

2. **Identify search constraints**  
   Explicit references to files, commit hashes, or dates are used as metadata filters or direct-lookup criteria. Retrieval is restricted to the selected repository.

3. **Embed the question**  
   The question is converted into a vector using the same embedding model used during indexing.

4. **Retrieve relevant chunks**  
   Similarity search identifies chunks related to the question. The application retrieves a limited set of relevant chunks, including their readable content and metadata.

5. **Build the LLM context**  
   The original question and retrieved evidence are combined into a prompt. The LLM receives the actual diff text and metadata, not the embedding vectors.

6. **Generate an evidence-based answer**  
   The LLM explains the relevant changes and references their commits and files. If the available evidence does not establish the reason behind a change, the answer should state that limitation.

### 3. Repository Updates

Embeddings are reused rather than regenerated for every question. When the repository is refreshed, the application fetches updates, identifies commits that have not yet been indexed, and processes their changes.

Changes to the embedding model or chunking strategy may require reindexing existing content.

### Evidence and Limitations

Diffs establish **what changed**, while commit messages may provide evidence of **why it changed**. The application’s answers depend on the indexed history and the quality of that evidence. It should distinguish documented intent from inference and acknowledge when the retrieved context is insufficient.


query->similarity search->return ids->i retrive chunks using those ids->convert to text->pass to llm

## Persistent repository search

Install the backend dependencies from <code>Backend/requirements.txt</code>. Start PostgreSQL with <code>docker compose up -d db</code> from the project root, or set <code>DATABASE_URL</code> for an existing PostgreSQL database. The Compose setup and backend both read <code>POSTGRES_USER</code>, <code>POSTGRES_PASSWORD</code>, and <code>POSTGRES_DB</code> from the root <code>.env</code>. The backend creates the index tables on first use.

Use the repository ID returned by <code>POST /repo/upload</code>.

1. Start the initial build with <code>POST /repo/{repo_id}/index</code>.
2. Poll <code>GET /repo/{repo_id}/index</code> for status, the last indexed commit, and the stored chunk count.
3. Search with <code>GET /repo/{repo_id}/search?q=your+query</code>.
4. Fetch and index new commits with <code>POST /repo/{repo_id}/index/refresh</code>.

The first search after a backend restart rebuilds FAISS from the vectors stored in PostgreSQL. A refresh publishes its new checkpoint and chunks together. If refresh fails, the last successful index stays available and the status includes the failure. A branch that no longer contains the saved commit requires a fresh index.

## Cited answers

Set `OPENAI_API_KEY` in the environment or the root `.env`. The default model is `gpt-4.1-mini`. Set `OPENAI_MODEL` to use another Responses API model that supports Structured Outputs. The question and relevant diff excerpts and commit messages are sent to the configured provider.

Once an index is ready, send `POST /repo/{repo_id}/ask` with a JSON body such as `{"question":"What changed in src/login.py?"}`. You can also send `file_path` or `commit_hash` to filter explicitly. A unique abbreviated commit hash of at least seven characters is accepted.

The response includes an answer and citations with the commit hash, file path, and inclusive line ranges on each side of the diff. GitHub sources include a commit link. The response status is `insufficient_evidence` when the indexed history cannot answer the question.
