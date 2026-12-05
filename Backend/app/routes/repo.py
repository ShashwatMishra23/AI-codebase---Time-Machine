from fastapi import APIRouter,HTTPException
from ..schemas.deltaschema import Delta
from ..services.git_parser import clone_repo,get_commits,get_single_commit,get_files,get_file_content,get_parent_delta

router = APIRouter(prefix="/repo")

@router.post("/upload")
def postrepo(url:str)->str:
    try:
        return clone_repo(url)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e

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
    
@router.get("/{repo_name}/{file_path:path}/content")
def getFileContent(repo_name:str,file_path:str):
    try:
        return get_file_content(repo_name,file_path)
    except ValueError as e:
        raise HTTPException(status_code=404,detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=404,detail=str(e))
        
@router.get("/{repo_name}/{commit_hash}/getdelta")
def getParentDelta(repo_name: str, commit_hash: str) -> Delta:
    try:
        return get_parent_delta(repo_name, commit_hash)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
