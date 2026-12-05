from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response

from app.schemas.answer_schema import RepositoryAnswer, RepositoryQuestion
from app.schemas.index_schema import IndexStatus, SearchResult
from app.services.answer_model import AnswerModelError, AnswerModelTimeout, AnswerModelUnavailable
from app.services.git_parser import create_repo_object
from app.services.repository_answers import answer_repository_question
from app.services.repository_indexer import INDEX_COMMIT_LIMIT, RepositoryIndexer

router = APIRouter(prefix="/repo")


def get_indexer(repo_name: str, request: Request) -> RepositoryIndexer:
    try:
        with create_repo_object(repo_name):
            return request.app.state.indexer
    except FileNotFoundError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error


Indexer = Annotated[RepositoryIndexer, Depends(get_indexer)]


@router.post(
    "/{repo_name}/index",
    status_code=202,
    responses={200: {"model": IndexStatus, "description": "Index already ready"}},
    description=f"Index up to {INDEX_COMMIT_LIMIT} recent commits reachable from the local HEAD.",
)
def start_index(
    repo_name: str, indexer: Indexer, background_tasks: BackgroundTasks, response: Response
) -> IndexStatus:
    status, queued = indexer.enqueue(repo_name)
    if queued:
        background_tasks.add_task(indexer.build, repo_name)
    elif status.search_available and status.status not in {"queued", "indexing"}:
        response.status_code = 200
    return status


@router.post(
    "/{repo_name}/index/refresh",
    status_code=202,
    description="Fetch the tracked branch and index commits discovered since the last successful run.",
)
def refresh_index(repo_name: str, indexer: Indexer, background_tasks: BackgroundTasks) -> IndexStatus:
    status, queued = indexer.enqueue(repo_name, refresh=True)
    if queued:
        background_tasks.add_task(indexer.build, repo_name, refresh=True)
    elif status.status not in {"queued", "indexing"}:
        raise HTTPException(status_code=409, detail="Build the initial index before refreshing")
    return status


@router.get("/{repo_name}/index")
def index_status(repo_name: str, indexer: Indexer) -> IndexStatus:
    return indexer.status(repo_name)


@router.get("/{repo_name}/search", response_model=list[SearchResult])
def search_index(
    repo_name: str,
    indexer: Indexer,
    q: Annotated[str, Query(min_length=1, max_length=4096)],
    limit: Annotated[int, Query(ge=1, le=50)] = 5,
) -> list[dict]:
    if not q.strip():
        raise HTTPException(status_code=422, detail="Search query must contain text")
    results = indexer.search(repo_name, q, limit)
    if results is None:
        raise HTTPException(status_code=409, detail="Repository index is not ready")
    return results


@router.post("/{repo_name}/ask")
def ask_repository(
    repo_name: str, question: RepositoryQuestion, indexer: Indexer
) -> RepositoryAnswer:
    try:
        answer = answer_repository_question(repo_name, question, indexer)
    except AnswerModelUnavailable as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except AnswerModelTimeout as error:
        raise HTTPException(status_code=504, detail=str(error)) from error
    except AnswerModelError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error
    if answer is None:
        raise HTTPException(status_code=409, detail="Repository index is not ready")
    return answer
