from app.schemas.deltaschema import *
from app.services.chunk_parser import parsed_commit_to_chunks
from app.services.delta_parser import parse_diff
from app.services.git_parser import get_commits, get_parent_delta,clone_repo
from app.services.chunk_to_text import chunk_to_text
from app.services.embedding_generator import chunk_to_embedding,query_to_embedding
from app.services.vector_store import VectorStore
from app.schemas.chunkschema import Chunk

clone_repo("https://github.com/ShashwatMishra23/AI-codebase---Time-Machine")

commits = get_commits("AI-codebase---Time-Machine")
parent_deltas = []
for commit in commits:
    parent_delta = get_parent_delta("AI-codebase---Time-Machine",f"{commit["hash"]}")
    parent_deltas.append(parent_delta)

chunks = []
for parent_delta in parent_deltas:
    parsed_files = []   
    for file in parent_delta.files:
        parsed = parse_diff(file["patch"])
        parsed_files.extend(parsed)

    parsed_commit = ParsedCommit(
        commit_hash = parent_delta.commit_hash,
        commit_message = parent_delta.commit_message,
        files = parsed_files
    )
    chunk:list[Chunk] = parsed_commit_to_chunks(parsed_commit)
    chunks += chunk

embeddings = chunk_to_embedding(chunks)

vc = VectorStore(384)
vc.add_embeddings(embeddings,chunks)

query = "when was delta_parser added"
query_embedding = query_to_embedding(query)

results = vc.search(query_embedding)

prompts = []

for result in results:
    print(result["score"])
    chunk:Chunk = result["chunk"]
    prompt = chunk_to_text(chunk)
    prompts.append(prompt)
    print(prompt)
    print(chunk.file_path+'\n'+chunk.commit_hash+'\n'+chunk.commit_message+'\n')
    print("_"*25)
    print('\n')







