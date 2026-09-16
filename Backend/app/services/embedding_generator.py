import numpy as np
from app.schemas.chunkschema import Chunk
from app.services.chunk_to_text import chunk_to_text
from sentence_transformers import SentenceTransformer

model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")

#converts chunks to vector embeddings
def chunk_to_embedding(chunks:list[Chunk])->np.ndarray:
    texts = [chunk_to_text(chunk) for chunk in chunks]
    embeddings = model.encode(texts,convert_to_numpy=True,normalize_embeddings=True)
    return embeddings

def query_to_embedding(query:str)->np.ndarray:
    return model.encode(query,convert_to_numpy=True,normalize_embeddings=True)






