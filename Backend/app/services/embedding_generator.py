import numpy as np
from app.schemas.chunkschema import Chunk
from app.schemas.deltaschema import ParsedFile, ParsedHunk, ParsedLine
from app.services.chunk_parser import parsed_files_to_chunks
from app.services.chunk_to_text import chunk_to_text
from sentence_transformers import SentenceTransformer


from app.services.vector_store import VectorStore
from app.services.chunk_to_text import chunk_to_text

model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")

def chunk_to_embedding(chunks:list[Chunk])->list[np.ndarray]:
    texts = [chunk_to_text(chunk) for chunk in chunks]
    embedding = model.encode(texts,convert_to_numpy=True,normalize_embeddings=True)
    return embedding


parsed_file = [ParsedFile(path='app.py', change_type='modified', hunks=[ParsedHunk(old_start=1, new_start=1, old_count=10, new_count=12, lines=[ParsedLine(change_type='unchanged', old_line=1, new_line=1, content='def greet():'), ParsedLine(change_type='removed', old_line=2, new_line=None, content='    print("Hello")'), ParsedLine(change_type='added', old_line=None, new_line=2, content='    print("Hello, world!")'), ParsedLine(change_type='unchanged', old_line=3, new_line=3, content='def add(a, b):'), ParsedLine(change_type='unchanged', old_line=4, new_line=4, content='    return a + b'), ParsedLine(change_type='added', old_line=None, new_line=5, content='def multiply(a, b):'), ParsedLine(change_type='added', old_line=None, new_line=6, content='    return a * b'), ParsedLine(change_type='added', old_line=None, new_line=7, content=''), ParsedLine(change_type='unchanged', old_line=5, new_line=8, content='def main():'), ParsedLine(change_type='unchanged', old_line=6, new_line=9, content='    greet()'), ParsedLine(change_type='unchanged', old_line=7, new_line=10, content='    print(add(2, 3))')])]), ParsedFile(path='utils.py', change_type='modified', hunks=[ParsedHunk(old_start=1, new_start=1, old_count=8, new_count=10, lines=[ParsedLine(change_type='unchanged', old_line=1, new_line=1, content='def calculate_average(numbers):'), ParsedLine(change_type='removed', old_line=2, new_line=None, content='    return sum(numbers) / len(numbers)'), ParsedLine(change_type='added', old_line=None, new_line=2, content='    if not numbers:'), ParsedLine(change_type='added', old_line=None, new_line=3, content='        return 0'), ParsedLine(change_type='added', old_line=None, new_line=4, content='    return sum(numbers) / len(numbers)'), ParsedLine(change_type='unchanged', old_line=3, new_line=5, content='def maximum(numbers):'), ParsedLine(change_type='unchanged', old_line=4, new_line=6, content='    return max(numbers)')])]), ParsedFile(path='config.py', change_type='modified', hunks=[ParsedHunk(old_start=1, new_start=0, old_count=5, new_count=0, lines=[ParsedLine(change_type='removed', old_line=1, new_line=None, content='DEBUG = True'), ParsedLine(change_type='removed', old_line=2, new_line=None, content='PORT = 8000'), ParsedLine(change_type='removed', old_line=3, new_line=None, content='DATABASE_URL = "sqlite:///app.db"'), ParsedLine(change_type='removed', old_line=4, new_line=None, content=''), ParsedLine(change_type='removed', old_line=5, new_line=None, content='print("Configuration loaded")')])]), ParsedFile(path='logger.py', change_type='modified', hunks=[ParsedHunk(old_start=0, new_start=1, old_count=0, new_count=8, lines=[ParsedLine(change_type='added', old_line=None, new_line=1, content='import logging'), ParsedLine(change_type='added', old_line=None, new_line=2, content=''), ParsedLine(change_type='added', old_line=None, new_line=3, content='logger = logging.getLogger(__name__)'), ParsedLine(change_type='added', old_line=None, new_line=4, content=''), ParsedLine(change_type='added', old_line=None, new_line=5, content='def log_message(message):'), ParsedLine(change_type='added', old_line=None, new_line=6, content='    logger.info(message)'), ParsedLine(change_type='added', old_line=None, new_line=7, content=''), ParsedLine(change_type='added', old_line=None, new_line=8, content='def log_error(error):'), ParsedLine(change_type='added', old_line=None, new_line=9, content='    logger.error(error)')])])]
chunks = parsed_files_to_chunks(parsed_file)

embeddings:list[np.ndarray] = chunk_to_embedding(chunks)
print(embeddings.shape)
# for embedding in embeddings:
#     print(embedding)
#     print(embedding.shape)
#     print("-"*20)

first = VectorStore(384)
first.add_embeddings(embeddings,chunks)
query = "Where is the arithmetic operations performed?"
query_embedding = model.encode(query,normalize_embeddings=True,convert_to_numpy=True)
results = first.search(query_embedding)

for result in results:
    chunk:Chunk = chunk_to_text(result["chunk"])
    similarty_score = result["score"]
    print("content : "+chunk)
    print(similarty_score)
    print("-"*25)




