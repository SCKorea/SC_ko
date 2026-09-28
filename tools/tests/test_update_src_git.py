import sys
import tempfile
import unittest
from pathlib import Path

from git import Repo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from update_src import prepare_repository, publish_generated


class SourceGitTest(unittest.TestCase):
    def test_unchanged_source_skips_commit_and_changed_source_pushes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            remote = Repo.init(root / "remote.git", bare=True)
            repo = Repo.init(root / "work")
            with repo.config_writer() as config:
                config.set_value("user", "name", "Source Test")
                config.set_value("user", "email", "source-test@example.invalid")
            source = root / "work/source.ini"
            source.write_text("key=old\n", encoding="utf-8")
            repo.index.add(["source.ini"])
            repo.index.commit("initial")
            repo.git.branch("-M", "main")
            repo.create_remote("origin", str(remote.git_dir))
            repo.git.push("-u", "origin", "main")

            branch = prepare_repository(repo)
            initial = repo.head.commit.hexsha
            self.assertFalse(publish_generated(repo, ["source.ini"], branch, "update"))
            self.assertEqual(initial, repo.head.commit.hexsha)
            self.assertEqual(initial, remote.commit("main").hexsha)

            source.write_text("key=new\n", encoding="utf-8")
            self.assertTrue(publish_generated(repo, ["source.ini"], branch, "update"))
            self.assertNotEqual(initial, repo.head.commit.hexsha)
            self.assertEqual(repo.head.commit.hexsha, remote.commit("main").hexsha)


if __name__ == "__main__":
    unittest.main()
