"""Offline tests for fulltext_split.py: pool, stratified split, ablation rotations, frozen output."""
import importlib.util
import tempfile
import unittest
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("fulltext_split", HERE / "fulltext_split.py")
fs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fs)

FIELDS = ["set", "openalex_id", "final_label", "Title", "DOI"]
AUDIT = ["openalex_id", "status", "text_file"]


def fixture(folder, n=315, includes=97, missing=(), review=()):
    selection, extraction = [], []
    for i in range(n):
        oid = f"https://openalex.org/w{1000 + i}"
        selection.append({"set": "heldout" if i % 2 else "dev", "openalex_id": oid,
                          "final_label": "1" if i < includes else "0", "Title": f"Paper {i}", "DOI": f"10.1/{i}"})
        status = "missing" if i in missing else "review" if i in review else "ok"
        extraction.append({"openalex_id": oid, "status": status, "text_file": "" if status == "missing" else f"W{1000 + i}.txt"})
    (folder / "selection.csv").write_text(fs.csv_text(FIELDS, selection))
    (folder / "extraction.csv").write_text(fs.csv_text(AUDIT, extraction))


class PoolTests(unittest.TestCase):
    def test_pool_keeps_ok_and_accepted_review_rows_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fixture(folder, n=10, includes=3, missing=(0,), review=(1, 2))
            rows = fs.pool(fs.read_csv(folder / "selection.csv"), fs.read_csv(folder / "extraction.csv"), {"W1001"})
            self.assertEqual(len(rows), 8)
            self.assertEqual({r["audit_status"] for r in rows if r["openalex_id"].endswith("w1001")}, {"review"})
            with self.assertRaisesRegex(ValueError, "not 'review'"):
                fs.pool(fs.read_csv(folder / "selection.csv"), fs.read_csv(folder / "extraction.csv"), {"W1003"})
            with self.assertRaisesRegex(ValueError, "outside the selection"):
                fs.pool(fs.read_csv(folder / "selection.csv"), fs.read_csv(folder / "extraction.csv"), {"W9"})


class SplitTests(unittest.TestCase):
    def setUp(self):
        self.rows = [{"openalex_id": f"w{i:03}", "final_label": "1" if i < 97 else "0"} for i in range(315)]

    def test_split_is_stratified_disjoint_and_reproducible(self):
        test, dev = fs.split(self.rows, 165, "R", 0)
        self.assertEqual((len(test), sum(r["final_label"] == "1" for r in test)), (165, 51))
        self.assertEqual((len(dev), sum(r["final_label"] == "1" for r in dev)), (150, 46))
        self.assertFalse({r["openalex_id"] for r in test} & {r["openalex_id"] for r in dev})
        self.assertEqual((test, dev), fs.split(self.rows, 165, "R", 0))
        self.assertNotEqual(test, fs.split(self.rows, 165, "R", 1)[0])

    def test_ablation_sets_hit_targets_and_overlap_minimally(self):
        _, dev = fs.split(self.rows, 165, "R", 0)
        sets = fs.ablation(dev, "R", 0)
        by_set = {}
        for row in sets:
            by_set.setdefault(row["dev_set"], []).append(row)
        self.assertEqual(len(by_set), 9)
        for name, rows in by_set.items():
            self.assertEqual(len(rows), 50)
            self.assertEqual(len({r["openalex_id"] for r in rows}), 50)
            self.assertEqual(sum(r["final_label"] == "1" for r in rows), rows[0]["include_target"])
        # 40% needs 60 includes from 46: each include is used at most twice.
        uses = Counter(r["openalex_id"] for r in sets if r["dev_set"].startswith("r40") and r["final_label"] == "1")
        self.assertEqual(max(uses.values()), 2)
        self.assertEqual(len(uses), 46)

    def test_rotations_wrap_around(self):
        self.assertEqual(fs.rotations([1, 2, 3, 4, 5], 2, 3), [[1, 2], [3, 4], [5, 1]])
        with self.assertRaises(ValueError):
            fs.rotations([1], 2, 1)


class FrozenOutputTests(unittest.TestCase):
    def test_rerun_is_unchanged_and_a_different_split_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            fixture(folder)
            files, manifest = fs.plan(folder, "R", 0, set())
            self.assertEqual(manifest["test"], {"papers": 165, "final_includes": 51})
            out = folder / "split"
            self.assertEqual(fs.write(out, files), "written")
            self.assertEqual(fs.write(out, fs.plan(folder, "R", 0, set())[0]), "unchanged")
            with self.assertRaisesRegex(ValueError, "frozen"):
                fs.write(out, fs.plan(folder, "R", 1, set())[0])


if __name__ == "__main__":
    unittest.main()
