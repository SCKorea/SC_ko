import scini.getter
from scini.getter import SC_Channel
import scini.parser
from git import Repo
import datetime
import requests
import os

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

sc_channel = SC_Channel.PTU
use_autocommit = False
skip_datacore = True
inipath = scini.getter.get_global(sc_channel)
if inipath.endswith("_newer.ini"):
    print("The Game data did not updated! aborting updates data.")
    exit(0)

# Extract DataForge cache (for mission-reward BP enhancements)
if not skip_datacore:
    scini.getter.get_datacore(sc_channel)

orig_data = scini.parser.read_from_source_file(sectioned=True)          # this line can be executed manually by calling make_sections.py
file_updated = scini.parser.write_file_for_weblate(data=orig_data)[3:]  # exclude '../'
file_source = str(scini.parser.PATH_LOC / scini.parser.LANG_LOC_SRC)[3:]

# datefmt = datetime.date.today().isoformat()
# weblate_query = f"added:{datefmt} or (changed:{datefmt} and change_action:\"Source string changed\")"
weblate_query = f"added:today or (changed:today and change_action:\"Source string changed\")"       # recent weblate feature: today alias added:today or (changed:today and change_action:"Source string changed")
print(f"Weblate query: \n{weblate_query}")

# Git operations
try:
    commit_message = f'Update source text to {scini.getter.get_versioninfo(sc_channel)}'
    if use_autocommit:
        repo = Repo('../')
        repo.git.pull()
        repo.git.add(file_updated)
        repo.git.add(file_source)
        repo.git.commit('-m', commit_message)
except Exception as e:
    print(f"Git operation failed: {e}")

print(f'Commit message: {commit_message}')
# repo.git.push('origin','orig') # Uncomment to push

# Weblate API call
# token = get_weblate_token()
# add_weblate_label(token, weblate_query)   # no api to add label. ai hallucination
