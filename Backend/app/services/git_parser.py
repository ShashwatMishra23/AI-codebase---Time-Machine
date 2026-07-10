from git import Repo


def clone_repo(url:str):
    print(url)
    
    repo = Repo.clone_from(url,r"C:/Users/Admin/Desktop/Git summariser/Backend/repos/requests")

    return [
        {
            "hash":commit.hexsha,
            "date":commit.committed_date,
            "message":commit.message
        }
        for commit in repo.iter_commits()
    ]