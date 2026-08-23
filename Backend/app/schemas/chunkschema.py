from pydantic import BaseModel

class Chunk(BaseModel):
    file_path: str
    change_type: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    content: str

