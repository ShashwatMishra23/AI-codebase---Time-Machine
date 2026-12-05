from pydantic import BaseModel


class Chunk(BaseModel):
    file_path: str
    change_type: str
    old_start: int
    old_count: int
    new_start: int
    new_count: int
    content: str
    #this is the chunk metadata to tell where the change occured exactly
    commit_message:str
    commit_hash:str

