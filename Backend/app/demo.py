from typing import Annotated

from fastapi import FastAPI, HTTPException, Query

from app.schemas.answer_schema import RepositoryAnswer, RepositoryQuestion
from app.schemas.index_schema import IndexStatus, SearchResult
from app.services.answer_model import (
    AnswerModelError,
    AnswerModelRateLimited,
    AnswerModelTimeout,
    AnswerModelUnavailable,
    generate_demo_answer,
)
from app.services.demo_history import DEMO_REPO_ID, load_demo_index
from app.services.repository_answers import answer_repository_question

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/")
@app.get("/api/demo")
def read_demo(q: Annotated[str | None, Query(min_length=1, max_length=1200)] = None) -> IndexStatus | list[SearchResult]:
    index = load_demo_index()
    if q is None:
        return index.status(DEMO_REPO_ID)
    if not q.strip():
        raise HTTPException(422, "Search query must contain text.")
    return [SearchResult.model_validate(row) for row in index.search(DEMO_REPO_ID, q, 5)]


@app.post("/")
@app.post("/api/demo")
def ask_demo(question: RepositoryQuestion) -> RepositoryAnswer:
    if len(question.question) > 1200:
        raise HTTPException(422, "Use at most 1,200 characters in a demo question.")
    try:
        answer = answer_repository_question(DEMO_REPO_ID, question, load_demo_index(), generate=generate_demo_answer)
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
