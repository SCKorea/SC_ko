import scini.getter
from scini.getter import SC_Channel
import scini.parser
from git import Repo
import requests
from pathlib import Path

from sc_config import SC_CHANNEL
from sc_config import USE_AUTOCOMMIT as use_autocommit
from sc_config import SKIP_DATACORE as skip_datacore

# Weblate configuration
WEBLATE_URL = "https://cat.galaxyhub.kr"
PROJECT_SLUG = "sckorea_auroraES"
COMPONENT_SLUG = "testini"
LABEL_TO_ADD = "PTU"

def get_weblate_token():
    try:
        with open(".weblate_token", "r") as f:
            return f.read().strip()
    except FileNotFoundError:
        print("Error: .weblate_token file not found. Please create it with your Weblate API token.")
        exit(1)

def add_weblate_label(token, query):
    headers = {
        "Authorization": f"Token {token}",
        "Content-Type": "application/json"
    }
    url = f"{WEBLATE_URL}/api/components/{PROJECT_SLUG}/{COMPONENT_SLUG}/strings/"
    data = {
        "q": query,
        "add_labels": [LABEL_TO_ADD]
    }
    response = requests.post(url, headers=headers, json=data)
    if response.status_code == 200:
        print("Successfully added label in Weblate.")
    else:
        print(f"Error adding label in Weblate: {response.status_code} - {response.text}")



def prepare_repository(repo):
    """Fast-forward the configured branch before touching generated files."""
    # if repo.head.is_detached or repo.is_dirty(untracked_files=False):
    #     raise RuntimeError("Commit or stash tracked changes before updating the source")
    branch = repo.active_branch
    upstream = branch.tracking_branch()
    if upstream is None:
        raise RuntimeError(f"Branch {branch.name} has no upstream")
    remote, remote_branch = upstream.name.split("/", 1)
    repo.git.fetch(remote, remote_branch)
    repo.git.merge("--ff-only", upstream.name)
    return remote, branch.name


def publish_generated(repo, paths, remote_branch, commit_message):
    """Commit only generated files, and push only when their contents changed."""
    repo.index.add(paths)
    if not repo.index.diff("HEAD", paths=paths):
        print("Source content unchanged; no commit or push")
        return False
    repo.index.commit(commit_message)
    remote, branch = remote_branch
    repo.git.push(remote, f"HEAD:{branch}")
    print(f"Pushed {branch} to {remote}")
    return True


def main():
    repo = Repo(Path(__file__).resolve().parent.parent)
    remote_branch = prepare_repository(repo) if use_autocommit else None
    version = scini.getter.get_versioninfo(SC_CHANNEL)
    # Comment out a below block when source edited manually and proceed to commit 
    inipath = scini.getter.get_global(SC_CHANNEL)
    if not inipath:
        raise RuntimeError("global.ini extraction failed")
    if inipath.endswith("_newer.ini"):
        print(f"Source archive already exists for {version}; no update")
        return
    print(f"Source archive: {inipath}")

    if not skip_datacore:
        scini.getter.get_datacore(SC_CHANNEL)
        print(f"DataForge cache checked for {version}")

    orig_data = scini.parser.read_from_source_file(sectioned=True)
    generated = Path(scini.parser.write_file_for_weblate(data=orig_data))
    source = scini.parser.PATH_LOC / scini.parser.LANG_LOC_SRC / "global.ini"
    paths = [
        str((Path.cwd() / path).resolve().relative_to(repo.working_tree_dir))
        for path in (generated, source)
    ]
    commit_message = f"Update source text to {version}"
    print(f"Commit message: {commit_message}")
    print(f"Please update weblate tags:\n added:>=today or (changed:>=today and change_action:>=\"Source string changed\")")
    if not use_autocommit:
        return

    publish_generated(repo, paths, remote_branch, commit_message)


if __name__ == "__main__":
    main()
