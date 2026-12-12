"""Offline tests for recall_check.py: a fake review and a stubbed model, never the network."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parent


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


recall = load("recall_check", HERE / "recall_check.py")
fixtures = load("test_synergy_to_seed", HERE / "test_synergy_to_seed.py")


class MatchTests(unittest.TestCase):
    records = {"w1": {"title": "Personalised persuasion in mHealth: a trial", "year": "2020", "abstract_label": 1, "final_label": 1},
               "w2": {"title": "Step counts and reinforcement learning", "year": "2021", "abstract_label": 0, "final_label": 0}}

    def test_match_ignores_case_and_punctuation_but_not_different_titles(self):
        self.assertEqual(recall.best_match("PERSONALISED persuasion in mHealth - a trial.", self.records)[0], "w1")
        self.assertIsNone(recall.best_match("Persuasion in health apps", self.records)[0])
        self.assertIsNone(recall.best_match("", self.records)[0])

    def test_score_counts_hits_by_label_and_skips_duplicates(self):
        answer = {"included_studies": [
            {"first_author": "A", "year": "2020", "title": "Personalised persuasion in mHealth: a trial"},
            {"first_author": "A", "year": "2020", "title": "Personalised persuasion in mHealth: a trial"},
            {"first_author": "B", "year": "2021", "title": "Step counts and reinforcement learning"},
            {"first_author": "C", "year": "2019", "title": "An invented paper"}]}
        result = recall.score(answer, self.records)
        self.assertEqual((result["listed"], result["matched"], result["unmatched"]), (4, 2, 1))
        self.assertEqual(result["abstract_stage"], {"included": 1, "excluded": 1, "pool": {"records": 2, "included": 1}})
        self.assertTrue(result["matches"][1]["duplicate"])


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        works = [fixtures.work(i, f"abstract {i}") for i in range(1, 5)] + [fixtures.work(5)]
        self.folder = fixtures.make_review(self.tmp / "Fake_2024", works, {1: "1", 2: "1", 3: "0", 4: "0", 5: "1", 6: "0"})
        (self.folder / "review.json").write_text(json.dumps({"doi": "10.1/r", "title": "A fake review"}))

    def test_labeled_records_keep_records_without_abstracts(self):
        records = recall.labeled_records(self.folder)
        self.assertEqual(len(records), 5)  # record 6 has no OpenAlex work
        self.assertEqual(records["https://openalex.org/w5"]["abstract_label"], 1)

    def test_run_writes_samples_and_summary_and_records_failures(self):
        calls = []

        def asker(model, title, effort, max_tokens):
            calls.append((model, title, effort))
            if model == "refuser":
                return None, {"stop_reason": "refusal"}
            return {"recognition": "unsure", "recognition_note": "", "criteria": [{"name": "Population", "definition": "Adults"}],
                    "included_studies": [{"first_author": "L", "year": "2020", "title": "Study 1"},
                                         {"first_author": "L", "year": "2020", "title": "Study 5"}]}, {"stop_reason": "end_turn"}

        out = self.tmp / "out"
        summary = recall.run("Fake_2024", self.folder, out, ["model-a", "refuser"], 2, "high", 1000, asker=asker)
        self.assertEqual(calls[0], ("model-a", "A fake review", "high"))
        self.assertEqual(len(calls), 4)
        first = summary["models"]["model-a"][0]
        self.assertEqual((first["matched"], first["abstract_stage"]["included"]), (2, 2))
        self.assertIn("failed", summary["models"]["refuser"][0])
        self.assertEqual(summary["published_criteria"], "Include RCTs.")
        saved = json.loads((out / "model-a" / "sample-1.json").read_text())
        self.assertEqual(saved["prompt_version"], recall.PROMPT_VERSION)
        self.assertEqual(first["matched_ids"], ["https://openalex.org/w1", "https://openalex.org/w5"])
        # A later run of another model adds to the summary instead of replacing it.
        later = recall.run("Fake_2024", self.folder, out, ["model-b"], 1, "high", 1000, asker=asker)
        self.assertEqual(sorted(later["models"]), ["model-a", "model-b", "refuser"])
        self.assertEqual(len(later["models"]["model-a"]), 2)
        self.assertEqual(later["recognized_records"]["model-a"], ["https://openalex.org/w1", "https://openalex.org/w5"])

    def test_prompt_contains_only_the_title(self):
        self.assertEqual(recall.prompt_text("A fake review"), 'Systematic review title: "A fake review"')
        self.assertNotIn("{", recall.instructions())

    def test_schema_is_strict_everywhere(self):
        def check(node):
            if node.get("type") == "object":
                self.assertFalse(node["additionalProperties"])
                self.assertEqual(set(node["required"]), set(node["properties"]))
                for child in node["properties"].values():
                    check(child)
            if node.get("type") == "array":
                check(node["items"])
        check(recall.SCHEMA)


if __name__ == "__main__":
    unittest.main()
