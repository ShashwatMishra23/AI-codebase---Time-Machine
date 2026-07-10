from fastapi import APIRouter
from ..services.git_parser import clone_repo

router = APIRouter()

@router.get("/root")
def getrepo(url:str):
    return clone_repo(url)