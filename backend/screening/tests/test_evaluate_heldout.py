import csv
import io
import json
import tempfile
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from screening.management.commands import evaluate_heldout as ev
from screening.providers.types import ProviderError, ProviderResponse

COLUMNS = ["openalex_id", "label", "abstract_label", "final_label", "abstract_source",
           "Title", "Authors", "Year", "Venue", "DOI", "Abstract"]


def write_heldout(path, n=6):
    """Studies 0–2 are abstract-stage includes; only 0 and 1 survive full text."""
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, COLUMNS)
        writer.writeheader()
        for i in range(n):
            abstract = "1" if i < 3 else "0"
            writer.writerow({"openalex_id": f"https://openalex.org/w{i}", "label": abstract, "abstract_label": abstract,
                             "final_label": "1" if i < 2 else "0", "abstract_source": "openalex",
                             "Title": f"Study {i} &amp; more", "Authors": "A; B", "Year": "2020", "Venue": "J",
                             "DOI": f"10.1/{i}", "Abstract": f"Abstract of study {i}."})


class MetricsTests(SimpleTestCase):
    def test_binary_metrics(self):
        m = ev.binary({"tp": 8, "fp": 4, "fn": 2, "tn": 26})
        self.assertEqual((m["recall"], m["precision"], m["specificity"]), (0.8, 0.6667, 0.8667))
        # po = 34/40, pe = (12*10 + 28*30)/1600 = 0.6, kappa = (0.85 - 0.6)/0.4
        self.assertEqual(m["kappa"], 0.625)
        self.assertEqual(m["wss"], round(28 / 40 - 0.2, 4))

    def test_score_counts_maybe_both_ways_per_stage_and_skips_failures(self):
        def row(decision, final, abstract):
            return {"decision": decision, "labels": {"final": final, "abstract": abstract}}
        rows = [row("Include", 1, 1), row("Maybe", 0, 1), row("Maybe", 0, 0), row("Exclude", 0, 0), row(None, 1, 1)]
        s = ev.score(rows)
        self.assertEqual((s["studies"], s["screened"], s["failed"], s["sent_to_full_text"], s["workload"]), (5, 4, 1, 3, 0.75))
        self.assertEqual((s["final"]["included"], s["abstract"]["included"]), (1, 2))
        self.assertEqual(s["abstract"]["decisions_by_label"]["1"], {"Include": 1, "Maybe": 1, "Exclude": 0})
        self.assertEqual((s["final"]["maybe_included"]["recall"], s["final"]["maybe_included"]["fp"]), (1.0, 2))
        self.assertEqual((s["abstract"]["maybe_excluded"]["tp"], s["abstract"]["maybe_excluded"]["fn"]), (1, 1))

    def test_stage_without_labels_scores_none(self):
        self.assertIsNone(ev.score([{"decision": "Include", "labels": {"final": None, "abstract": 1}}])["final"])

    def test_authors_reference_scores_their_abstract_decisions_against_final_labels(self):
        studies = [{"labels": {"abstract": a, "final": f}} for a, f in ((1, 1), (1, 0), (1, 0), (0, 0))]
        ref = ev.authors_reference(studies)
        self.assertEqual((ref["sent_to_full_text"], ref["workload"]), (3, 0.75))
        self.assertEqual(ref["final"]["maybe_included"]["recall"], 1.0)
        self.assertEqual(ref["final"]["maybe_included"]["precision"], 0.3333)

    def test_empty_metrics_are_none_not_errors(self):
        self.assertIsNone(ev.binary({"tp": 0, "fp": 0, "fn": 0, "tn": 0})["recall"])


class LoadTests(SimpleTestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_rubric_from_file_or_pack_and_snapshot_is_strict(self):
        criteria = [{"name": "Population", "instruction": "Adults.", "weight": "high"}]
        (self.tmp / "criteria.json").write_text(json.dumps(criteria))
        (self.tmp / "pack").mkdir()
        (self.tmp / "pack" / "seed.json").write_text(json.dumps({"version": "v", "workspaces": [
            {"kind": "evidence", "name": "x", "sources": "studies.csv", "criteria": criteria}]}))
        self.assertEqual(ev.load_rubric(self.tmp / "criteria.json"), ev.load_rubric(self.tmp / "pack"))
        snap = ev.snapshot(criteria)
        self.assertEqual(snap, [{"id": "1", "revisions": [{"version": 1, "name": "Population", "instruction": "Adults.",
                                                           "strict": True, "weight": "high"}]}])

    def test_bad_rubric_is_refused(self):
        (self.tmp / "bad.json").write_text(json.dumps([{"name": "x"}]))
        with self.assertRaises(CommandError):
            ev.load_rubric(self.tmp / "bad.json")

    def test_studies_are_parsed_like_an_elicit_import(self):
        write_heldout(self.tmp / "heldout.csv")
        studies = ev.load_studies(self.tmp / "heldout.csv")
        self.assertEqual(len(studies), 6)
        first = studies[0]
        self.assertEqual(first["label"], 1)
        self.assertEqual(studies[2]["labels"], {"final": 0, "abstract": 1})
        self.assertEqual(first["input"]["name"], "Study 0 & more")
        self.assertEqual(first["input"]["kind"], "evidence")
        self.assertEqual(first["input"]["metadata"]["doi"], "10.1/0")

    def test_full_text_input_needs_each_paper_but_not_an_abstract(self):
        path = self.tmp / "heldout.csv"
        write_heldout(path, n=2)
        with path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            row.pop("Abstract")
            row["Full Text"] = f"Full methods and results for {row['Title']}"
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        studies = ev.load_studies(path, "full_text")
        self.assertEqual(studies[0]["input"]["resume_text"], "Full methods and results for Study 0 &amp; more")
        self.assertEqual(studies[0]["input"]["metadata"]["text_scope"], "full_text")
        rows[1]["Full Text"] = ""
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        with self.assertRaisesRegex(CommandError, "row 2 needs full text"):
            ev.load_studies(path, "full_text")


@override_settings(DEBUG=True, FAKE_PROVIDER_ENABLED=True, SCREENING_PROVIDER="fake", STUDY_LOGGING=False)
class CommandTests(SimpleTestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        write_heldout(self.tmp / "heldout.csv")
        (self.tmp / "criteria.json").write_text(json.dumps([
            {"name": "Population", "instruction": "Adults.", "weight": "medium"},
            {"name": "Design", "instruction": "Trials.", "weight": "medium"}]))

    def run_command(self, out="out", rubric="criteria.json", **extra):
        call_command("evaluate_heldout", rubric=str(self.tmp / rubric), heldout=str(self.tmp / "heldout.csv"),
                     out=str(self.tmp / out), stdout=io.StringIO(), **extra)
        return self.tmp / out

    def test_writes_results_in_study_order_and_metrics(self):
        out = self.run_command(workers=3)
        rows = [json.loads(line) for line in (out / "results.jsonl").read_text().splitlines()]
        self.assertEqual([r["study"] for r in rows], [f"https://openalex.org/w{i}" for i in range(6)])
        self.assertTrue(all(r["decision"] in {"Include", "Maybe", "Exclude"} for r in rows))
        self.assertEqual(set(rows[0]["answers"]), {"Population", "Design"})
        metrics = json.loads((out / "metrics.json").read_text())
        self.assertEqual((metrics["studies"], metrics["screened"]), (6, 6))
        self.assertEqual((metrics["final"]["included"], metrics["abstract"]["included"]), (2, 3))
        self.assertEqual(metrics["authors"]["sent_to_full_text"], 3)
        self.assertEqual(rows[2]["labels"], {"final": 0, "abstract": 1})
        self.assertEqual(json.loads((out / "rubric.json").read_text())["settings"]["provider"], "fake")

    def test_rerun_rescores_saved_decisions_with_current_labels(self):
        out = self.run_command()
        before = json.loads((out / "metrics.json").read_text())["final"]["included"]
        text = (self.tmp / "heldout.csv").read_text().replace(",1,1,0,openalex", ",1,1,1,openalex")  # study 2 now a final include
        (self.tmp / "heldout.csv").write_text(text)
        with mock.patch("screening.fake_provider.screen") as spy:
            self.run_command()
        spy.assert_not_called()
        self.assertEqual(json.loads((out / "metrics.json").read_text())["final"]["included"], before + 1)

    def test_rerun_skips_done_studies_and_limit_works(self):
        out = self.run_command(limit=2)
        self.assertEqual(len((out / "results.jsonl").read_text().splitlines()), 2)
        with mock.patch("screening.fake_provider.screen", wraps=__import__("screening.fake_provider", fromlist=["screen"]).screen) as spy:
            self.run_command()
        self.assertEqual(spy.call_count, 4)
        self.assertEqual(len((out / "results.jsonl").read_text().splitlines()), 6)

    def test_other_rubric_in_same_folder_is_refused(self):
        self.run_command(limit=1)
        (self.tmp / "other.json").write_text(json.dumps([{"name": "Other", "instruction": "x"}]))
        with self.assertRaises(CommandError):
            self.run_command(rubric="other.json")

    def test_full_text_run_freezes_input_hash_and_reports_review_workload(self):
        path = self.tmp / "heldout.csv"
        with path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            row["Full Text"] = f"Methods and results for {row['Title']}"
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        out = self.run_command(out="fulltext", text_scope="full_text")
        metrics = json.loads((out / "metrics.json").read_text())
        self.assertEqual(metrics["text_scope"], "full_text")
        self.assertEqual(metrics["retained_for_review"], metrics["sent_to_full_text"])
        rows[0]["Full Text"] += " Corrected sentence."
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        with self.assertRaisesRegex(CommandError, "different rubric or settings"):
            self.run_command(out="fulltext", text_scope="full_text")

    @override_settings(SCREENING_PROVIDER="openai", SCREENING_MODEL="gpt-6-sol", SCREENING_REASONING_EFFORT="low",
                       SCREENING_MAX_OUTPUT_TOKENS=4096, SCREENING_TIMEOUT_SECONDS=120)
    def test_openai_path_records_failures_and_retries_them(self):
        def fake(criteria, resume, config, key):
            if resume["id"].endswith("w1"):
                raise ProviderError("rate_limit", "OpenAI rate limit reached.")
            rows = {c["id"]: {"answer": "Yes"} for c in criteria}
            return ProviderResponse(result={"criteria": rows, "score": 4, "decision": "Include"}, model="gpt-6-sol",
                                    usage={"input_tokens": 10, "output_tokens": 5})

        with mock.patch("screening.providers.openai.api_key", return_value="sk-test"), \
                mock.patch("screening.providers.openai.screen", side_effect=fake):
            out = self.run_command(workers=2)
        metrics = json.loads((out / "metrics.json").read_text())
        self.assertEqual((metrics["screened"], metrics["failed"]), (5, 1))
        self.assertEqual(metrics["usage"], {"input_tokens": 50, "output_tokens": 25})
        failed = [json.loads(l) for l in (out / "results.jsonl").read_text().splitlines() if '"decision": null' in l]
        self.assertEqual(failed[0]["error"]["code"], "rate_limit")
        with mock.patch("screening.providers.openai.api_key", return_value="sk-test"), \
                mock.patch("screening.providers.openai.screen", side_effect=lambda c, r, cfg, k: fake(c, {"id": "ok"}, cfg, k)) as retry:
            self.run_command(workers=2)
        self.assertEqual(retry.call_count, 1)
        self.assertEqual(json.loads((out / "metrics.json").read_text())["failed"], 0)
