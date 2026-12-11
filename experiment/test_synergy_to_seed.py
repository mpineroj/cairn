"""Offline tests for synergy_to_seed.py: a small fake review folder, never the network."""
import csv
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import zipfile

SCRIPT = Path(__file__).with_name("synergy_to_seed.py")
spec = importlib.util.spec_from_file_location("synergy_to_seed", SCRIPT)
converter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(converter)


def inverted(text):
    index = {}
    for position, word in enumerate(text.split()):
        index.setdefault(word, []).append(position)
    return index


def work(number, abstract="", doi=None, title=None):
    return {"id": f"https://openalex.org/W{number}", "display_name": f"Study {number}" if title is None else title,
            "publication_year": 2020, "doi": f"https://doi.org/10.1/{number}" if doi is None else doi,
            "authorships": [{"author": {"display_name": "Ada Lovelace"}}],
            "primary_location": {"source": {"display_name": "Journal"}},
            "abstract_inverted_index": inverted(abstract) if abstract else None}


def make_review(folder, works, labels, criteria="Include RCTs."):
    """labels: {work number: abstract-stage label ('0', '1' or '')}; final label mirrors it."""
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "labels.csv", "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, ["openalex_id", "label_abstract_included", "label_included"])
        writer.writeheader()
        for number, label in labels.items():
            writer.writerow({"openalex_id": f"https://openalex.org/W{number}",
                             "label_abstract_included": label, "label_included": label or "0"})
    (folder / "metadata.json").write_text(json.dumps({"publication": {"eligibility_criteria": criteria}}))
    with zipfile.ZipFile(folder / "works_1.zip", "w") as bundle:
        bundle.writestr("works.json", json.dumps(works))
    return folder


class TextTests(unittest.TestCase):
    def test_abstract_is_rebuilt_in_order_and_prefers_cleaned_index(self):
        self.assertEqual(converter.abstract_text({"abstract_inverted_index": inverted("a b a c")}), "a b a c")
        cleaned = {"abstract_inverted_index": inverted("raw"), "abstract_inverted_index_cleaned": inverted("clean text")}
        self.assertEqual(converter.abstract_text(cleaned), "clean text")
        self.assertEqual(converter.abstract_text({}), "")

    def test_clean_abstract_strips_tags_entities_and_heading(self):
        self.assertEqual(converter.clean_abstract("<jats:p>Abstract: Results &amp; <b>methods</b></jats:p>"),
                         "Results & methods")
        self.assertEqual(converter.clean_abstract(None), "")

    def test_study_row_truncates_authors_and_strips_doi_prefix(self):
        many = work(1, "text")
        many["authorships"] = [{"author": {"display_name": f"A{i}"}} for i in range(12)]
        row = converter.study_row(many)
        self.assertTrue(row["Authors"].endswith("A9; et al."))
        self.assertEqual(row["DOI"], "10.1/1")
        self.assertEqual(row["Venue"], "Journal")


class NetworkTests(unittest.TestCase):
    def test_server_errors_and_timeouts_are_retried_then_reported(self):
        import urllib.error
        outcomes = [urllib.error.HTTPError("u", 503, "busy", {}, None), TimeoutError(), b'{"ok": 1}']

        def fake_fetch(url, data=None):
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        with mock.patch.object(converter, "fetch", side_effect=fake_fetch):
            self.assertEqual(converter.fetch_json("u", wait=0), {"ok": 1})
        with mock.patch.object(converter, "fetch", side_effect=TimeoutError()):
            with self.assertRaises(converter.Unavailable):
                converter.fetch_json("u", wait=0)
        with mock.patch.object(converter, "fetch", side_effect=urllib.error.HTTPError("u", 404, "gone", {}, None)):
            self.assertIsNone(converter.fetch_json("u", wait=0))

    def test_backfill_keeps_answers_and_leaves_unreachable_dois_for_a_later_run(self):
        folder = Path(tempfile.mkdtemp())

        def europe_pmc(doi):
            if doi == "10.1/down":
                raise converter.Unavailable(doi)
            return "Found abstract." if doi == "10.1/epmc" else None

        with mock.patch.object(converter, "semantic_scholar", return_value=({"10.1/s2": "S2 abstract."}, set())), \
                mock.patch.object(converter, "europe_pmc", side_effect=europe_pmc), \
                mock.patch.object(converter, "crossref", return_value=None), \
                mock.patch.object(converter.time, "sleep"):
            result = converter.backfill(folder, ["10.1/s2", "10.1/epmc", "10.1/none", "10.1/down"])
        cache = json.loads((folder / "backfill.json").read_text())
        self.assertEqual(result["10.1/s2"]["source"], "semantic_scholar")
        self.assertEqual(result["10.1/epmc"]["source"], "europe_pmc")
        self.assertIsNone(cache["10.1/none"])          # every source answered: a real miss, cached
        self.assertNotIn("10.1/down", cache)           # a source was down: left for the next run

    def test_dois_in_an_unasked_semantic_scholar_batch_are_not_cached_as_misses(self):
        folder = Path(tempfile.mkdtemp())
        with mock.patch.object(converter, "semantic_scholar", return_value=({}, {"10.1/a"})), \
                mock.patch.object(converter, "europe_pmc", return_value=None), \
                mock.patch.object(converter, "crossref", return_value=None), \
                mock.patch.object(converter.time, "sleep"):
            converter.backfill(folder, ["10.1/a"])
        self.assertNotIn("10.1/a", json.loads((folder / "backfill.json").read_text()))


class SplitTests(unittest.TestCase):
    def studies(self, included, excluded):
        return [{"openalex_id": f"w{i}", "label": int(i < included)} for i in range(included + excluded)]

    def test_split_is_stratified_and_depends_only_on_seed(self):
        studies = self.studies(10, 30)
        dev, heldout = converter.split(studies, 0.3, seed=0)
        self.assertEqual((len(heldout), sum(s["label"] for s in heldout)), (12, 3))
        self.assertEqual((len(dev), sum(s["label"] for s in dev)), (28, 7))
        self.assertEqual(converter.split(studies, 0.3, seed=0), (dev, heldout))
        self.assertNotEqual(converter.split(studies, 0.3, seed=1), (dev, heldout))


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        works = [work(i, f"abstract {i}") for i in range(1, 9)]
        works += [work(9), work(10, doi=""), work(11, "has abstract", title="")]  # need backfill; no DOI; no title
        labels = {i: "1" if i <= 3 else "0" for i in range(1, 12)}
        labels[12] = "1"   # labeled but no OpenAlex work
        labels[13] = ""    # no abstract-stage label
        self.folder = make_review(self.tmp / "cache" / "Fake_2024", works, labels)

    def test_load_review_backfills_from_cache_and_counts_drops(self):
        (self.folder / "backfill.json").write_text(json.dumps(
            {"10.1/9": {"abstract": "filled in", "source": "crossref"}}))
        with mock.patch.object(converter, "semantic_scholar", side_effect=AssertionError("network")):
            kept, dropped, unlabeled = converter.load_review(self.folder, "label_abstract_included")
        self.assertEqual(unlabeled, 1)
        self.assertEqual(dropped, {"no_work": [0, 1], "no_title_or_abstract": [2, 0]})
        by_id = {s["openalex_id"]: s for s in kept}
        self.assertEqual(len(kept), 9)
        self.assertEqual(by_id["https://openalex.org/w9"]["abstract_source"], "crossref")
        self.assertEqual(by_id["https://openalex.org/w9"]["row"]["Abstract"], "filled in")
        self.assertEqual([s["openalex_id"] for s in kept], sorted(by_id))

    def test_load_review_without_backfill_drops_missing_abstracts(self):
        kept, dropped, _ = converter.load_review(self.folder, "label_abstract_included", use_backfill=False)
        self.assertEqual(len(kept), 8)
        self.assertEqual(dropped["no_title_or_abstract"], [3, 0])

    def test_full_text_pool_keeps_titled_records_without_abstracts(self):
        kept, dropped, _ = converter.load_review(self.folder, "label_included", use_backfill=False,
                                                 require_abstract=False)
        self.assertEqual(len(kept), 10)
        self.assertEqual(dropped["no_title_or_abstract"], [1, 0])
        self.assertIn("https://openalex.org/w10", {item["openalex_id"] for item in kept})

    def test_build_writes_unlabeled_pack_gold_and_manifest(self):
        out = self.tmp / "out"
        manifest = converter.build("Fake_2024", self.folder, out, "abstract", 0.3, 0, use_backfill=False)
        seed = json.loads((out / "pack" / "seed.json").read_text())
        workspace = seed["workspaces"][0]
        self.assertEqual(workspace["kind"], "evidence")
        self.assertEqual(workspace["criteria"][0]["instruction"], "Include RCTs.")
        with open(out / "pack" / "studies.csv", newline="") as handle:
            studies = list(csv.DictReader(handle))
        with open(out / "gold" / "dev.csv", newline="") as handle:
            gold = list(csv.DictReader(handle))
        with open(out / "gold" / "heldout.csv", newline="") as handle:
            heldout = list(csv.DictReader(handle))
        self.assertEqual(list(studies[0]), converter.STUDY_COLUMNS)  # no label column in the pack
        self.assertEqual([int(g["position"]) for g in gold], list(range(len(studies))))
        self.assertEqual(len(studies) + len(heldout), 8)
        self.assertEqual(manifest["dev"]["studies"], len(studies))
        self.assertEqual(manifest["heldout"]["included"], sum(int(h["label"]) for h in heldout))
        self.assertEqual(manifest["abstract_sources"], {"openalex": {"excluded": 5, "included": 3}})
        # Both label stages are kept in the gold files; the fixture's final label mirrors the abstract label.
        self.assertEqual(list(heldout[0])[:5], ["openalex_id", "label", "abstract_label", "final_label", "abstract_source"])
        self.assertTrue(all(g["final_label"] == g["label"] for g in gold))
        self.assertEqual(manifest["dev"]["final_included"] + manifest["heldout"]["final_included"], 3)

    def test_final_label_differs_from_abstract_label_when_review_says_so(self):
        with open(self.folder / "labels.csv", newline="") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            if row["openalex_id"].endswith("W2"):
                row["label_included"] = "0"  # included on the abstract, excluded on the full text
        with open(self.folder / "labels.csv", "w", newline="") as handle:
            writer = csv.DictWriter(handle, list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        manifest = converter.build("Fake_2024", self.folder, self.tmp / "out", "abstract", 0.3, 0, use_backfill=False)
        self.assertEqual(manifest["dev"]["abstract_included"] + manifest["heldout"]["abstract_included"], 3)
        self.assertEqual(manifest["dev"]["final_included"] + manifest["heldout"]["final_included"], 2)

    def test_custom_criteria_replace_published(self):
        criteria = [{"name": "Population", "instruction": "Adults.", "weight": "high"}]
        converter.build("Fake_2024", self.folder, self.tmp / "out", "abstract", 0.3, 0, criteria, use_backfill=False)
        seed = json.loads((self.tmp / "out" / "pack" / "seed.json").read_text())
        self.assertEqual(seed["workspaces"][0]["criteria"], criteria)

    def test_build_is_reproducible(self):
        first, second = self.tmp / "a", self.tmp / "b"
        for out in (first, second):
            converter.build("Fake_2024", self.folder, out, "abstract", 0.3, 0, use_backfill=False)
        for name in ("pack/seed.json", "pack/studies.csv", "gold/dev.csv", "gold/heldout.csv", "manifest.json"):
            self.assertEqual((first / name).read_bytes(), (second / name).read_bytes(), name)

    def test_main_refuses_to_overwrite_existing_output(self):
        out = self.tmp / "out"
        out.mkdir()
        (out / "manifest.json").write_text("{}")
        with self.assertRaisesRegex(SystemExit, "already exists"):
            converter.main(["Fake_2024", "--out", str(out), "--cache", str(self.tmp / "cache")])


if __name__ == "__main__":
    unittest.main()
