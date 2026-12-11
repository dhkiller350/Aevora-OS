import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


MODULE_PATH = Path(__file__).parents[1] / "services" / "search-indexer" / "search_indexer.py"
SPEC = importlib.util.spec_from_file_location("aevora_search_indexer", MODULE_PATH)
SEARCH_INDEXER = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(SEARCH_INDEXER)


class SearchIndexTests(unittest.TestCase):
    def test_indexes_real_registry_and_files_without_placeholder_results(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "apps").mkdir()
            (root / "docs").mkdir()
            (root / "apps" / "registry.json").write_text(
                json.dumps(
                    {
                        "apps": [
                            {
                                "id": "real-app",
                                "name": "Real App",
                                "description": "An installed app",
                                "category": "System",
                                "entryPoint": "apps/real/index.html",
                                "version": "0.1.0",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (root / "docs" / "real-note.md").write_text("A real local architecture note.", encoding="utf-8")

            index = SEARCH_INDEXER.SearchIndex(root / "search.db", root)
            indexed = index.rebuild()

            self.assertGreaterEqual(indexed, 2)
            self.assertTrue(any(row["type"] == "application" for row in index.search("Real App")))
            self.assertEqual(index.search("real architecture note")[0]["path"], "docs/real-note.md")
            self.assertEqual(index.search("this record does not exist"), [])


if __name__ == "__main__":
    unittest.main()