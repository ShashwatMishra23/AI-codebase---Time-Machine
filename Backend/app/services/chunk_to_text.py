from app.schemas.chunkschema import Chunk

def chunk_to_text(chunk: Chunk) -> str:
    return f"""
        File: {chunk.file_path}
        Change type: {chunk.change_type}

        {chunk.content}
        """.strip()