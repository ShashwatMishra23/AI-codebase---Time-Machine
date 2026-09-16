from typing import Literal

from sqlmodel import SQLModel


class Delta(SQLModel):
    commit_hash:str
    commit_message:str
    files:list[dict]

class ParsedLine(SQLModel):
    change_type: Literal["added","unchanged","removed"]
    old_line:int|None
    new_line:int|None
    content:str

class ParsedHunk(SQLModel):
    old_start:int
    new_start:int
    old_count:int
    new_count:int
    lines:list[ParsedLine]

class ParsedFile(SQLModel):
    path:str
    change_type:Literal["added","removed","modified","renamed"]
    hunks:list[ParsedHunk]

class ParsedCommit(SQLModel):
    commit_hash:str
    commit_message:str
    files:list[ParsedFile]

