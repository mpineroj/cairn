"""Offline tests for fulltext_manifest.py: no network, no downloads."""
import importlib.util
from pathlib import Path
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("fulltext_manifest", HERE / "fulltext_manifest.py")
manifest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manifest)


def rows(n, finals, prefix):
    return [{"openalex_id": f"{prefix}{i}", "final_label": "1" if i < finals else "0", "DOI": f"10.1/{prefix}{i}",
             "Title": f"T{i}"} for i in range(n)]


class SelectTests(unittest.TestCase):
    def test_keeps_every_heldout_final_and_stratifies_dev_reproducibly(self):
        held, dev = manifest.select(rows(100, 20, "h"), rows(200, 40, "d"), 50, 50, "R", 0)
        self.assertEqual(len(held), 50)
        self.assertEqual(sum(r["final_label"] == "1" for r in held), 20)
        self.assertEqual(len(dev), 50)
        self.assertEqual(sum(r["final_label"] == "1" for r in dev), 10)  # 40/200 of 50
        self.assertEqual((held, dev), manifest.select(rows(100, 20, "h"), rows(200, 40, "d"), 50, 50, "R", 0))
        self.assertNotEqual(dev, manifest.select(rows(100, 20, "h"), rows(200, 40, "d"), 50, 50, "R", 1)[1])

    def test_sample_sizes_are_capped_by_what_exists(self):
        held, dev = manifest.select(rows(10, 2, "h"), rows(5, 1, "d"), 100, 100, "R", 0)
        self.assertEqual((len(held), len(dev)), (10, 5))

    def test_heldout_target_cannot_discard_final_includes(self):
        with self.assertRaisesRegex(ValueError, "drop 1 final includes"):
            manifest.select(rows(10, 3, "h"), rows(5, 1, "d"), 2, 4, "R", 0)

    def test_selection_keeps_no_abstract_records_and_uses_final_labels(self):
        studies = [{"openalex_id": f"w{i}", "label": int(i < 4),
                    "labels": {"final": int(i < 4), "abstract": ""},
                    "abstract_source": "openalex", "row": {"Title": f"Paper {i}", "Authors": "A", "Year": "2020",
                    "Venue": "J", "DOI": f"10.1/{i}", "Abstract": ""}} for i in range(20)]
        with mock.patch.object(manifest.converter, "load_review", return_value=(studies,
                {"no_work": [0, 0], "no_title_or_abstract": [0, 0]}, 0)) as load:
            selected, population = manifest.selection("R", Path("unused"), 6, 5, 0)
        load.assert_called_once_with(Path("unused"), "label_included", use_backfill=False, require_abstract=False)
        self.assertEqual(len(selected), 11)
        self.assertTrue(all(not row["Abstract"] for row in selected))
        self.assertEqual(population["missing_abstract"], 20)
        self.assertEqual(sum(row["set"] == "heldout" and row["final_label"] == 1 for row in selected), 1)


class SourceTests(unittest.TestCase):
    def test_candidates_prefer_europe_pmc_then_openalex_then_s2_without_duplicates(self):
        cache = {"epmc:10.1/a": "https://ebi/PMC1/fullTextXML"}
        work = {"best_oa_location": {"pdf_url": "https://x/a.pdf"},
                "locations": [{"pdf_url": "https://x/a.pdf"}, {"pdf_url": "https://y/a.pdf"}, {"pdf_url": None}]}
        found = manifest.candidates("10.1/a", work, cache, {"10.1/a": "https://y/a.pdf"})
        self.assertEqual(found, [("europe_pmc", "https://ebi/PMC1/fullTextXML"), ("openalex", "https://x/a.pdf"),
                                 ("openalex", "https://y/a.pdf")])

    def test_unavailable_lookup_is_not_cached(self):
        cache = {}

        def down():
            raise manifest.converter.Unavailable("x")

        self.assertIsNone(manifest.cached(cache, "epmc:10.1/b", down))
        self.assertEqual(cache, {})
        self.assertEqual(manifest.cached(cache, "epmc:10.1/b", lambda: ""), "")
        self.assertEqual(cache, {"epmc:10.1/b": ""})

    def test_offline_candidates_use_cache_without_requesting_sources(self):
        with mock.patch.object(manifest, "europe_pmc_xml", side_effect=AssertionError("network")):
            found = manifest.candidates("10.1/a", {"locations": [{"pdf_url": "https://example/a.pdf"}]},
                                        {}, {}, offline=True)
        self.assertEqual(found, [("openalex", "https://example/a.pdf")])

    def test_summary_counts_only_reachable_links(self):
        data = [
            {"set": "heldout", "final_label": "1", "best_url": "u1", "best_source": "europe_pmc", "head_status": 200, "size_bytes": "1000000"},
            {"set": "heldout", "final_label": "1", "best_url": "u2", "best_source": "openalex", "head_status": 403, "size_bytes": ""},
            {"set": "heldout", "final_label": "0", "best_url": "", "best_source": "", "head_status": "", "size_bytes": ""},
            {"set": "dev", "final_label": "0", "best_url": "u3", "best_source": "openalex", "head_status": "200", "size_bytes": ""},
        ]
        s = manifest.summarize(data)
        self.assertEqual((s["heldout"]["with_free_source"], s["heldout"]["reachable"], s["heldout"]["finals_reachable"]), (2, 1, 1))
        self.assertEqual(s["heldout"]["blocked_or_failed"], 1)
        self.assertEqual(s["dev"]["by_source"]["openalex"], 1)
        self.assertEqual((s["reachable_size_mb_known"], s["reachable_with_known_size"]), (1.0, 1))


if __name__ == "__main__":
    unittest.main()
