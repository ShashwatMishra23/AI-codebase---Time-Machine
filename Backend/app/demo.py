from typing import Annotated

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request

from app.schemas.answer_schema import RepositoryAnswer, RepositoryQuestion
from app.schemas.index_schema import IndexStatus, SearchResult
from app.services.answer_model import (
    AnswerModelError,
    AnswerModelRateLimited,
    AnswerModelTimeout,
    AnswerModelUnavailable,
    generate_demo_answer,
)
from app.services.demo_history import DEMO_REPO_ID
from app.services.github_projects import project_index
from app.services.repository_answers import answer_repository_question

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
router = APIRouter(include_in_schema=False)


@app.get("/")
@router.get("/api/demo")
def read_demo(
    q: Annotated[str | None, Query(min_length=1, max_length=1200)] = None,
    project: Annotated[str, Query(max_length=140)] = DEMO_REPO_ID,
) -> IndexStatus | list[SearchResult]:
    index = project_index(project)
    if q is None:
        return index.status(index.repo_id)
    if not q.strip():
        raise HTTPException(422, "Search query must contain text.")
    return [SearchResult.model_validate(row) for row in index.search(index.repo_id, q, 5)]


@app.post("/")
@router.post("/api/demo")
def ask_demo(
    request: Request,
    question: RepositoryQuestion,
    project: Annotated[str, Query(max_length=140)] = DEMO_REPO_ID,
) -> RepositoryAnswer:
    if len(question.question) > 1200:
        raise HTTPException(422, "Use at most 1,200 characters in a demo question.")
    try:
        index = project_index(project)
        generate = getattr(request.app.state, "demo_generate", generate_demo_answer)
        answer = answer_repository_question(index.repo_id, question, index, generate=generate)
        if answer is None:
            raise HTTPException(503, "The demo index is unavailable.")
        return answer
    except AnswerModelRateLimited as error:
        raise HTTPException(429, str(error)) from error
    except AnswerModelUnavailable as error:
        raise HTTPException(503, str(error)) from error
    except AnswerModelTimeout as error:
        raise HTTPException(504, str(error)) from error
    except AnswerModelError as error:
        raise HTTPException(502, str(error)) from error


app.include_router(router)
