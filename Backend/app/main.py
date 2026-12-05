from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import URL
from sqlalchemy.exc import SQLAlchemyError

from app.routes import index, repo
from app.services.index_store import IndexDatabaseUnavailable, IndexStore, configured_database_url
from app.services.repository_indexer import RepositoryIndexer


def create_app(database_url: URL | str | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store = IndexStore(database_url if database_url is not None else configured_database_url())
        app.state.indexer = RepositoryIndexer(store)
        try:
            yield
        finally:
            store.close()

    app = FastAPI(lifespan=lifespan)

    @app.get("/healthz", include_in_schema=False)
    def health(request: Request) -> dict[str, str]:
        request.app.state.indexer.store.check_health()
        return {"status": "ok"}

    @app.exception_handler(SQLAlchemyError)
    @app.exception_handler(IndexDatabaseUnavailable)
    async def database_unavailable(request: Request, error: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={"detail": "The index database is unavailable. Check the connection and run database migrations."},
        )

    app.include_router(repo.router)
    app.include_router(index.router)
    return app


app = create_app()
