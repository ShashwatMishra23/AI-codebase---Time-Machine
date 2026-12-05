from app.schemas.chunkschema import Chunk


def chunk_to_text(chunk: Chunk) -> str:
    return f"""
        File: {chunk.file_path}
        Change type: {chunk.change_type}
        Commit message : {chunk.commit_message}
        {chunk.content}
        """.strip()