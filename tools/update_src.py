import scini.getter
import scini.parser
from git import Repo

scini.getter.get_global()
orig_data = scini.parser.read_from_source_file(sectioned=True)
file_updated = scini.parser.write_file_for_weblate(data=orig_data)

repo = Repo('../')
repo.git.add(file_updated[3:])
repo.git.commit('-m', f'Update source text to {scini.getter.get_versioninfo()}')
# repo.git.push('origin/orig','orig')