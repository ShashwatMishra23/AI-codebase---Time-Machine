from git import Repo
import os
from git.exc import BadName
from app.schemas.deltaschema import Delta

REPOS_DIR = "repos"

#to create repo object using repo name
def create_repo_object(repo_name:str)->Repo: 
    repo_path = os.path.join(REPOS_DIR,repo_name)

    if not os.path.exists(repo_path):
        raise FileNotFoundError(f"{repo_name} doesnt exist")

    repo = Repo(repo_path)

    return repo

#to clone repo into the repos folder
def clone_repo(url:str)->str:#

    repo_name = url.split("/")[-1].replace(".git","")
    repo_path = os.path.join(REPOS_DIR,repo_name)
    os.makedirs(REPOS_DIR,exist_ok=True)
    if not os.path.exists(repo_path):
        try:
            Repo.clone_from(url,repo_path)
        except Exception:
            raise FileNotFoundError("invalid url")
    return repo_name

#to get all the commits made for a repo
def get_commits(repo_name:str)->list[dict]:
    
    repo = create_repo_object(repo_name)

    commits = [
        {
            "hash": commit.hexsha,
            "author": commit.author.name,
            "email": commit.author.email,
            "date": commit.committed_datetime.isoformat(),
            "message": commit.message.strip(),
        }
        for commit in repo.iter_commits()
    ]

    return commits

#to get a specific commit in a repo using hash code 
def get_single_commit(repo_name:str,commit_hash:str)->dict:
    
    repo = create_repo_object(repo_name)

    try:
        commit = repo.commit(commit_hash)
        return {
            "author": commit.author.name,
            "email": commit.author.email,
            "date": commit.committed_datetime.isoformat(),
            "message": commit.message.strip(),
        }
    except(BadName):
        raise FileNotFoundError(f"hash {commit_hash} not found")

#to get all the files inside repo recursively
def get_files(repo_name:str)->list[str]:
    
    repo = create_repo_object(repo_name)

    head_commit = repo.head.commit

    tracked_files = [
        item.path for item in head_commit.tree.traverse() if item.type == 'blob'
    ]

    return tracked_files

#to get all the contents of a specific file  
def get_file_content(repo_name:str,file_path:str)->str:
    repo = create_repo_object(repo_name)
    repo_root:str = os.path.abspath(repo.working_tree_dir)
    absolute_path:str = os.path.abspath(os.path.join(repo.working_tree_dir, file_path))
    
    if not absolute_path.startswith(repo_root):
        raise ValueError("Invalid Path")

    if not os.path.isfile(absolute_path):
        raise FileNotFoundError(f"File '{file_path}' not found")
    
    with open(absolute_path,"r",encoding="utf-8") as f:
        content = f.read()
    
    return content

#to get delta for between a child and immediate parent, if parent doesnt exist just returns all changes made in the initial commit
def get_parent_delta(repo_name:str,commit_hash:str)->Delta:
    repo = create_repo_object(repo_name)
    commit = repo.commit(commit_hash)

    if not commit.parents:
        patch = repo.git.show(commit.hexsha)
        return Delta(
            commit_hash=commit.hexsha,
            commit_message=commit.message.strip(),
            files= [
                {
                    "path": None,
                    "change_type": "Initial Commit",
                    "patch": patch
                }
            ]
        )
    
    parent = commit.parents[0]
    diffs = parent.diff(commit)

    files = []

    for diff in diffs:
        path = diff.b_path if diff.b_path else diff.a_path

        patch = repo.git.diff(
            parent.hexsha,
            commit.hexsha,
            "--",
            path
        )

        files.append(
            {
                "path" : path,
                "change_type":diff.change_type,
                "patch":patch
            }
        )
    
    return Delta(
        commit_hash=commit.hexsha,
        commit_message=commit.message,
        files=files
    )

# def Diff_to_Parsed_Files(diff:str)->dict[ParsedFile]:
#     repo = create_repo_object(diff)