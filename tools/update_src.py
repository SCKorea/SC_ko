import scini.getter
from scini.getter import SC_Channel
import scini.parser
from git import Repo
import datetime

sc_channel = SC_Channel.EPTU
inipath = scini.getter.get_global(sc_channel)
if inipath.endswith("_newer.ini"):
    print("The Game data did not updated! aborting updates data.")
    exit(0)
orig_data = scini.parser.read_from_source_file(sectioned=True)
file_updated = scini.parser.write_file_for_weblate(data=orig_data)[3:]  # exclude '../'
file_source = str(scini.parser.PATH_LOC / scini.parser.LANG_LOC_SRC)[3:]

datefmt = datetime.date.today().isoformat()
print(f"Please Bulk edit -> add label")
print(f"added:{datefmt} or (changed:{datefmt} and change_action:\"Source string changed\")")

# TODO: add argv options
repo = Repo('../')
repo.git.pull()
repo.git.add(file_updated)
repo.git.add(file_source)
# repo.git.commit('-m', f'Update source text to {scini.getter.get_versioninfo(sc_channel)}')
print(f'Commit message: Update source text to {scini.getter.get_versioninfo(sc_channel)}')
# repo.git.push('origin','orig')

# TODO:
# weblate API to pull repo, labeling
