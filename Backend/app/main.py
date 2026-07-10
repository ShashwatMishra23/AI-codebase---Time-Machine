from fastapi import FastAPI
from app.routes import repo

app = FastAPI()

app.include_router(repo.router)