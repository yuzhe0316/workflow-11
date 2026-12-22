"""Check persistence and validation of the new-project default in an isolated workspace."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from workflow.control_store import ControlStore
from workflow.preferences import preferences


class RequestPreferenceTests(unittest.TestCase):
    def test_rail_aliases_are_reversible_and_workspace_local(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "a.sqlite3"
            store = ControlStore(path)
            prior = preferences(store, {"projectNames": {"wb-project": "闲置市集"}, "pinned": ["wb-project"]})
            self.assertEqual(preferences(ControlStore(path)), prior)
            self.assertEqual(preferences(ControlStore(Path(folder) / "b.sqlite3")), {})
            for names in (None, [], {"../bad": "name"}, {"wb-project": 1}, {"abc": "a\nb"},
                          {"abc": " "}, {"abc": "a" * 61}, {str(n): "name" for n in range(501)}):
                with self.assertRaises(ValueError):
                    preferences(store, {"projectNames": names, "pinned": []})
                self.assertEqual(preferences(store), prior)
            self.assertEqual(preferences(store, {"projectNames": {}}), {"projectNames": {}, "pinned": ["wb-project"]})

    def test_limits_survive_reopen_and_other_preference_changes(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test.sqlite3"
            store = ControlStore(path)
            for value in (1, 37, 1000):
                preferences(store, {"requestLimit": value})
                preferences(store, {"theme": "dark"})
                self.assertEqual(preferences(ControlStore(path)), {"requestLimit": value, "theme": "dark"})

    def test_invalid_patch_does_not_change_budget_or_other_preferences(self):
        with TemporaryDirectory() as folder:
            store = ControlStore(Path(folder) / "test.sqlite3")
            prior = preferences(store, {"requestLimit": 24, "participation": "manual"})
            for bad in (None, True, 0, -1, 1001, 1.5, "50"):
                with self.subTest(value=bad), self.assertRaises(ValueError):
                    preferences(store, {"participation": "auto", "requestLimit": bad})
                self.assertEqual(preferences(store), prior)


if __name__ == "__main__":
    unittest.main()
