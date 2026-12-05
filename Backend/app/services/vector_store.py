import faiss
import numpy as np
from app.schemas.chunkschema import Chunk


class VectorStore:

    def __init__(self, dimension: int):
        self.index = faiss.IndexFlatIP(dimension)
        self.chunks = []

    def add_embeddings(self, embeddings:np.ndarray, chunks:list[Chunk]):
        embeddings = np.asarray(embeddings, dtype=np.float32)

        if len(embeddings) != len(chunks):
            raise ValueError("Number of embeddings and chunks must match")

        self.index.add(embeddings)
        self.chunks.extend(chunks)

    def search(self, query_embedding:np.ndarray, k=5):
        query_embedding = np.asarray(
            [query_embedding],
            dtype=np.float32
        )

        scores, indices = self.index.search(query_embedding, k)

        results = []

        for score, index in zip(scores[0], indices[0]):
            if index != -1:
                results.append({
                    "chunk": self.chunks[index],
                    "score": float(score)
                })

        return results