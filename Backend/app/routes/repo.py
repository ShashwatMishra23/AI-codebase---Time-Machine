from fastapi import APIRouter,HTTPException
from ..services.git_parser import clone_repo,get_commits,get_single_commit,get_files,get_file_content

router = APIRouter(prefix="/repo")

@router.post("/upload")
def postrepo(url:str)->str:
    return clone_repo(url)

@router.get("/commits/{repo_name}")
def getcommits(repo_name:str)->list[dict]:
    try:
        return get_commits(repo_name)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404,detail=str(e))

@router.get("/commits/{repo_name}/{hash}")
def getsinglecommit(repo_name:str,hash:str)->dict:
    try:
        return get_single_commit(repo_name,hash)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404,detail=str(e))
    
@router.get("/{repo_name}/files")
def getAllFiles(repo_name:str)->list[str]:
    try:
        return get_files(repo_name)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404,detail=str(e))
    
@router.get("/{repo_name}/{file_path}/content")
def getFileContent(repo_name:str,file_path:str):
    try:
        return get_file_content(repo_name,file_path)
    except ValueError as e:
        raise HTTPException(status_code=404,detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404,detail=str(e))
        