"""Offline tests for draft_rubric.py: a fake review and a stubbed participant model, never the network."""
import importlib.util
import itertools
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


drafter = load("draft_rubric", HERE / "draft_rubric.py")
fixtures = load("test_synergy_to_seed", HERE / "test_synergy_to_seed.py")

PUBLISHED = ("Studies were included if they met the following criteria: (1) Articles: peer-reviewed articles or "
             "protocols; (2) Language: English; (3) Machine learning (ML) technique: supervised ML, or reinforcement "
             "learning; and (4) Health behavior: physical activity. Studies were excluded if they (1) Articles: "
             "reviews; (2) Language: all other languages; (3) ML technique: rule-based systems, or robotics.")
NAMES = ["Articles", "Language", "Machine learning (ML) technique", "Health behavior"]


class ParseTests(unittest.TestCase):
    def test_parse_matches_inclusion_and_exclusion_by_number(self):
        parsed = drafter.parse_criteria(PUBLISHED)
        self.assertEqual([c["name"] for c in parsed], NAMES)
        self.assertEqual(parsed[0], {"name": "Articles", "include": "peer-reviewed articles or protocols",
                                     "exclude": "reviews"})
        self.assertEqual(parsed[2]["exclude"], "rule-based systems, or robotics")
        self.assertEqual(parsed[3], {"name": "Health behavior", "include": "physical activity", "exclude": ""})

    def test_unnumbered_text_gives_no_criteria(self):
        self.assertEqual(drafter.parse_criteria("Randomized trials in adults were eligible."), [])


class SampleTests(unittest.TestCase):
    def test_reps_are_distinct_ordered_and_reproducible(self):
        draws = [drafter.sample(NAMES, 2, rep, "R") for rep in range(6)]
        self.assertEqual(len({tuple(d) for d in draws}), 6)  # all C(4,2) subsets before any repeats
        self.assertTrue(all(d == sorted(d, key=NAMES.index) for d in draws))
        self.assertEqual(draws, [drafter.sample(NAMES, 2, rep, "R") for rep in range(6)])
        self.assertEqual(drafter.sample(NAMES, 2, 6, "R"), draws[0])

    def test_size_out_of_range_is_refused(self):
        with self.assertRaises(SystemExit):
            drafter.sample(NAMES, 5, 0, "R")


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        works = [fixtures.work(i, f"abstract {i}") for i in range(1, 9)]
        self.folder = fixtures.make_review(self.tmp / "Fake_2024", works, {i: "1" if i <= 3 else "0" for i in range(1, 9)},
                                           criteria=PUBLISHED)
        self.base = self.tmp / "Fake_2024-s0"
        self.published = drafter.parse_criteria(PUBLISHED)
        self.calls = []

    def asker(self, model, system, user, schema, effort, max_tokens):
        self.calls.append(user)
        names = [line.split(". ", 1)[1] for line in user.splitlines() if line[:1].isdigit()]
        return {"criteria": [{"name": n.upper(), "definition": f"Definition of {n}."} for n in names]}, {"usage": {}}

    def run_draft(self, size=2, rep=0):
        return drafter.draft("Fake_2024", self.folder, self.base, self.published, NAMES, size, rep, "model", "high",
                             1000, "A fake review", 0, "abstract", 0.3, asker=self.asker)

    def test_draft_freezes_criteria_and_builds_matching_pack(self):
        record, new = self.run_draft()
        self.assertTrue(new)
        out = self.base / "rubrics" / "k2-r0"
        criteria = json.loads((out / "criteria.json").read_text())
        self.assertEqual([c["name"] for c in criteria], record["sampled"])
        self.assertEqual(criteria[0]["weight"], "medium")
        self.assertEqual(set(record["sampled"]) | set(record["omitted"]), set(NAMES))
        self.assertIn('Review title: "A fake review"', self.calls[0])
        for omitted in record["omitted"]:
            self.assertNotIn(omitted, self.calls[0])
        seed = json.loads((out / "pack" / "seed.json").read_text())
        self.assertEqual(seed["workspaces"][0]["criteria"], criteria)
        self.assertEqual(seed["version"], "synergy-Fake_2024-abstract-s0-k2r0")
        # Same studies and order as the base pack built without these criteria.
        fixtures.converter.build("Fake_2024", self.folder, self.tmp / "base", "abstract", 0.3, 0, use_backfill=False)
        self.assertEqual((out / "pack" / "studies.csv").read_bytes(), (self.tmp / "base" / "pack" / "studies.csv").read_bytes())

    def test_existing_rubric_is_kept_not_redrafted(self):
        self.run_draft()
        record, new = self.run_draft()
        self.assertFalse(new)
        self.assertEqual(len(self.calls), 1)

    def test_renamed_or_missing_criteria_are_rejected(self):
        with self.assertRaises(ValueError):
            drafter.to_criteria({"criteria": [{"name": "Articles", "definition": "x"}]}, ["Articles", "Language"])
        with self.assertRaises(ValueError):
            drafter.to_criteria({"criteria": [{"name": "Article", "definition": "x"}]}, ["Articles"])

    def test_published_rubric_has_one_criterion_per_name_and_its_own_pack(self):
        out = drafter.write_published("Fake_2024", self.folder, self.base, self.published, 0, "abstract", 0.3)
        criteria = json.loads((out / "criteria.json").read_text())
        self.assertEqual([c["name"] for c in criteria], NAMES)
        self.assertEqual(criteria[0]["instruction"], "Include: peer-reviewed articles or protocols. Exclude: reviews.")
        self.assertEqual(criteria[3]["instruction"], "Include: physical activity.")
        self.assertEqual(json.loads((out / "pack" / "seed.json").read_text())["version"], "synergy-Fake_2024-abstract-s0-pub")
        self.assertEqual(self.calls, [])

    def test_hand_mapping_file_wins_over_parsing_and_exclude_only_criteria_read_cleanly(self):
        mapping = self.tmp / "mapping.json"
        mapping.write_text(json.dumps({"criteria": [
            {"name": "Field data", "include": "real-life samples", "exclude": "greenhouse studies"},
            {"name": "Statistics", "include": "", "exclude": "no significance testing"}]}))
        criteria = drafter.load_criteria("Fake_2024", self.folder, mapping)
        self.assertEqual([c["name"] for c in criteria], ["Field data", "Statistics"])
        self.assertEqual([c["instruction"] for c in drafter.published_rubric(criteria)],
                         ["Include: real-life samples. Exclude: greenhouse studies.", "Exclude: no significance testing."])
        # Without a mapping file the numbered text is parsed.
        self.assertEqual([c["name"] for c in drafter.load_criteria("Fake_2024", self.folder, self.tmp / "none.json")], NAMES)

    def test_cozim_melges_mapping_covers_every_published_item(self):
        data = json.loads((HERE / "criteria" / "Cozim-Melges_2024.json").read_text())
        sources = sorted(s for c in data["criteria"] for s in c["sources"])
        self.assertEqual(set(sources), {f"I{i}" for i in range(1, 8)} | {f"E{i}" for i in range(1, 6)})
        self.assertTrue(all(c["include"] or c["exclude"] for c in data["criteria"]))

    def test_index_lists_every_rubric_in_order(self):
        for size, rep in itertools.product((3, 2), (1, 0)):
            self.run_draft(size, rep)
        rows = drafter.write_index(self.base)
        self.assertEqual([r["rubric"] for r in rows], ["k2-r0", "k2-r1", "k3-r0", "k3-r1"])


if __name__ == "__main__":
    unittest.main()
