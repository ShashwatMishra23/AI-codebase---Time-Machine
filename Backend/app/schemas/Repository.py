from uuid import uuid4

from sqlmodel import Field, SQLModel


class Repository(SQLModel,table=True):
    id : str = Field(
        default_factory= lambda : str(uuid4()),
        primary_key=True
    )
    url: str = Field(
        unique=True,
        index=True
    )