from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.routes import index, repo
from app.services.repository_indexer import RepositoryIndexer


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.indexer = RepositoryIndexer()
    yield


app = FastAPI(lifespan=lifespan)
app.include_router(repo.router)
app.include_router(index.router)
