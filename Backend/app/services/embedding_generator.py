from __future__ import annotations

from threading import Lock
from typing import TYPE_CHECKING

import numpy as np

from app.schemas.chunkschema import Chunk
from app.services.chunk_to_text import chunk_to_text

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"
_model: SentenceTransformer | None = None
_model_lock = Lock()


def _get_model() -> SentenceTransformer:
    global _model
    with _model_lock:
        if _model is None:
            from sentence_transformers import SentenceTransformer

            _model = SentenceTransformer(MODEL_NAME)
        return _model


def _embedding_text(chunk: Chunk, model: SentenceTransformer) -> str:
    header = chunk_to_text(chunk.model_copy(update={"content": ""}))
    tokenizer = model.tokenizer
    header_limit = model.max_seq_length // 3
    header_ids = tokenizer.encode(header, add_special_tokens=False, verbose=False)
    if len(header_ids) > header_limit:
        header = tokenizer.decode(header_ids[:header_limit])
    return f"{header}\n{chunk.content}"


def chunk_fits_embedding(chunk: Chunk) -> bool:
    model = _get_model()
    token_ids = model.tokenizer.encode(_embedding_text(chunk, model), verbose=False)
    return len(token_ids) <= model.max_seq_length


def chunk_to_embedding(chunks: list[Chunk]) -> np.ndarray:
    model = _get_model()
    texts = [_embedding_text(chunk, model) for chunk in chunks]
    return model.encode(texts, convert_to_numpy=True, normalize_embeddings=True)


def query_to_embedding(query: str) -> np.ndarray:
    return _get_model().encode(query, convert_to_numpy=True, normalize_embeddings=True)
