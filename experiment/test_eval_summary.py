"""Offline tests for eval_summary.py."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("eval_summary", HERE / "eval_summary.py")
summary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(summary)


def stage(included, tp, recall):
    return {"included": included, "maybe_included": {"tp": tp, "recall": recall, "precision": 0.5, "kappa": 0.1}}


def write(folder, name, recall):
    (folder / name).mkdir(parents=True)
    authors = {"screened": 67, "failed": 0, "sent_to_full_text": 30, "workload": 0.45,
               "final": stage(12, 12, 1.0), "abstract": stage(30, 30, 1.0)}
    (folder / name / "metrics.json").write_text(json.dumps({
        "screened": 67, "failed": 0, "sent_to_full_text": 20, "workload": 0.3,
        "final": stage(12, round(12 * recall), recall), "abstract": None, "usage": {}, "authors": authors}))


class SummaryTests(unittest.TestCase):
    def test_authors_row_first_then_published_then_by_size_and_rep(self):
        folder = Path(tempfile.mkdtemp())
        for name, recall in (("k3-r0", 0.5), ("k2-r1", 0.75), ("published", 0.25), ("k2-r0", 1.0), ("extra", 0.0)):
            write(folder, name, recall)
        rows = summary.collect(folder)
        self.assertEqual([r["rubric"] for r in rows], ["authors", "published", "k2-r0", "k2-r1", "k3-r0", "extra"])
        self.assertEqual((rows[0]["final_kept"], rows[0]["workload"]), (12, 0.45))
        text = summary.table(rows)
        self.assertIn("12/12", text.splitlines()[2])
        self.assertIn("  –  ", text)  # a missing abstract stage prints as a dash

    def test_only_published_and_drafted_rubrics_are_evaluated(self):
        rubrics = Path(tempfile.mkdtemp())
        for name in ("k3-r0", "published", "k2-r1", "scratch"):
            (rubrics / name).mkdir()
            (rubrics / name / "criteria.json").write_text("[]")
        (rubrics / "k9-r9").mkdir()  # no criteria.json
        self.assertEqual(summary.rubric_names(rubrics), ["published", "k2-r1", "k3-r0"])


if __name__ == "__main__":
    unittest.main()
