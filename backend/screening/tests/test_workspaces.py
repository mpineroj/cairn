import csv
import json
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from screening.imports import import_elicit
from screening.models import Resume, SourceRecord, Workspace
from screening.prompts import (EVIDENCE_PROMPT_VERSION, FULLTEXT_PROMPT_VERSION, FULLTEXT_V2_PROMPT_VERSION, FULLTEXT_INSTRUCTIONS, PROMPT_VERSION,
                               build_discussion_input, build_input, citation_format_instructions, citation_passages, discussion_prompt,
                               resolve_result_citations, result_schema)
from screening.providers import run_settings
from screening.services import save_criterion


def write_elicit_csv(path, rows):
    columns = ["Title", "Abstract", "Authors", "DOI", "Venue", "Citation count", "Year", "Screening judgement"]
    with open(path, "w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


STUDY = {"Title": "Digital ID and benefit exclusion", "Abstract": "We measured exclusion from cash transfers over two years.",
         "Authors": "A. Author", "DOI": "https://doi.org/10.1000/xyz", "Venue": "Journal", "Citation count": "4", "Year": "2024",
         "Screening judgement": "Include"}


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=False, FAKE_PROVIDER_ENABLED=True, SCREENING_PROVIDER="fake")
class WorkspaceKindTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="owner")
        self.resumes = Workspace.objects.create(owner=self.user)
        self.client.force_login(self.user)
        save_criterion(self.resumes, {"name": "Python", "instruction": "Production Python", "strict": True})
        Resume.objects.create(workspace=self.resumes, source_key="cv", name="Resume", resume_text="Built Python services.")
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.csv = Path(self.directory.name) / "elicit.csv"

    def select(self, kind):
        return self.client.post("/api/workspace/", {"kind": kind}, content_type="application/json")

    def test_session_lists_both_kinds_and_selection_creates_and_switches(self):
        session = self.client.get("/api/session/").json()
        self.assertEqual(session["workspace"]["kind"], "resume")
        self.assertEqual([(w["kind"], w["id"] is not None) for w in session["workspaces"]],
                         [("resume", True), ("evidence", False), ("trajectory", False)])
        selected = self.select("evidence").json()
        self.assertEqual(selected["workspace"]["kind"], "evidence")
        self.assertEqual(selected["workspace"]["name"], "Evidence screening")
        self.assertEqual(Workspace.objects.filter(owner=self.user).count(), 2)
        self.assertEqual(self.client.get("/api/session/").json()["workspace"]["kind"], "evidence")
        self.assertEqual(self.select("evidence").json()["workspace"]["id"], selected["workspace"]["id"])
        self.assertEqual(self.select("other").status_code, 400)
        self.assertEqual(self.select("resume").json()["workspace"]["id"], str(self.resumes.pk))

    def test_libraries_rubrics_and_uploads_stay_in_their_workspace(self):
        self.select("evidence")
        self.assertEqual(self.client.get("/api/resumes/").json()["total"], 0)
        self.assertEqual(self.client.get("/api/criteria/").json()["criteria"], [])
        cv = Resume.objects.get(source_key="cv")
        self.assertEqual(self.client.get(f"/api/resumes/{cv.pk}/").status_code, 404)
        with Path(__file__).open("rb") as file:
            upload = self.client.post("/api/resumes/upload/", {"files": [file]})
        self.assertEqual(upload.status_code, 400)
        self.assertIn("resume workspace", upload.json()["error"])
        self.assertEqual(self.client.post("/api/resumes/format/").status_code, 400)
        self.select("resume")
        self.assertEqual(self.client.get("/api/resumes/").json()["total"], 1)

    def test_elicit_import_creates_study_records_and_hides_elicit_screening(self):
        write_elicit_csv(self.csv, [STUDY])
        result = import_elicit(self.csv)
        self.assertEqual((result["rows"], result["created"]), (1, 1))
        self.assertEqual(import_elicit(self.csv)["already_imported"], True)
        evidence = Workspace.objects.get(owner=self.user, kind="evidence")
        study = Resume.objects.get(workspace=evidence)
        self.assertEqual((study.source_key, study.name, study.resume_text), ("doi:10.1000/xyz", STUDY["Title"], STUDY["Abstract"]))
        self.assertEqual(study.metadata, {"authors": "A. Author", "year": "2024", "venue": "Journal", "doi": "https://doi.org/10.1000/xyz", "citation_count": "4"})
        self.assertEqual(SourceRecord.objects.get(resume=study).raw["Screening judgement"], "Include")
        self.select("evidence")
        listed = self.client.get("/api/resumes/").json()["resumes"]
        self.assertEqual(listed[0]["metadata"]["year"], "2024")
        self.assertNotIn("Include", json.dumps(listed))
        with self.assertRaises(ValueError):
            import_elicit(self.csv, self.resumes)

    def test_elicit_import_decodes_html_entities_in_text_and_metadata(self):
        write_elicit_csv(self.csv, [{**STUDY, "Title": "Finance &amp; governance", "Venue": "Research &amp; Technology",
                                     "Abstract": "Costs &lt; benefits were measured."}])
        import_elicit(self.csv)
        study = Resume.objects.get(source_key="doi:10.1000/xyz")
        self.assertEqual((study.name, study.resume_text, study.metadata["venue"]),
                         ("Finance & governance", "Costs < benefits were measured.", "Research & Technology"))
        self.assertEqual(SourceRecord.objects.get(resume=study).raw["Venue"], "Research &amp; Technology")

    def test_evidence_pilot_freezes_kind_and_metadata_and_routes_within_the_workspace(self):
        write_elicit_csv(self.csv, [STUDY, {**STUDY, "Title": "Second study", "DOI": "10.1000/abc", "Abstract": "Mobile money adoption rose."}])
        import_elicit(self.csv)
        self.select("evidence")
        criterion = self.client.post("/api/criteria/", {"name": "Outcomes", "instruction": "Reports measured outcomes", "strict": True},
                                     content_type="application/json")
        self.assertEqual(criterion.status_code, 201)
        run = self.client.post("/api/runs/", {"count": 2, "request_id": str(uuid.uuid4())}, content_type="application/json").json()
        snapshots = [item["resume"] for item in run["items"]]
        self.assertEqual({s["kind"] for s in snapshots}, {"evidence"})
        self.assertEqual({s["name"] for s in snapshots}, {STUDY["Title"], "Second study"})
        self.assertIn("venue", snapshots[0]["metadata"])
        routed = self.client.post("/api/runs/", {"count": 2, "request_id": str(uuid.uuid4()), "routing": True}, content_type="application/json").json()
        candidates = self.client.get(f"/api/runs/{routed['id']}/candidates/", {"q": "Built Python services"}).json()["resumes"]
        self.assertEqual(candidates, [])

    @override_settings(SCREENING_PROVIDER="openai", SCREENING_MODEL="test-model", SCREENING_REASONING_EFFORT="low",
                       SCREENING_MAX_OUTPUT_TOKENS=4096, SCREENING_TIMEOUT_SECONDS=60)
    def test_openai_settings_freeze_the_prompt_for_the_workspace_kind(self):
        self.assertEqual(run_settings()["prompt"], PROMPT_VERSION)
        evidence = run_settings("evidence")
        self.assertEqual((evidence["prompt"], evidence["evidence"]), (EVIDENCE_PROMPT_VERSION, "study-record"))


class EvidencePromptTests(TestCase):
    criteria = [{"id": "c", "revisions": [{"name": "Outcomes", "instruction": "Reports outcomes", "strict": True, "weight": "high"}]}]
    record = {"kind": "evidence", "name": "Digital ID study", "resume_text": "We measured exclusion over two years.",
              "metadata": {"authors": "A. Author", "year": "2024", "venue": "", "doi": "10.1/x"}}

    def test_evidence_input_sends_a_study_record_with_weights(self):
        supplied = json.loads(build_input(self.criteria, self.record, numbered_citations=True, version=EVIDENCE_PROMPT_VERSION))
        self.assertNotIn("resume", supplied)
        self.assertEqual(supplied["study_record"], {"title": "Digital ID study", "authors": "A. Author", "year": "2024",
                                                    "abstract": "We measured exclusion over two years."})
        self.assertEqual(supplied["rubric"][0]["weight"], "high")
        self.assertEqual(supplied["citation_passages"], [{"id": 1, "text": "We measured exclusion over two years."}])
        self.assertIn("frozen abstract", citation_format_instructions(EVIDENCE_PROMPT_VERSION))
        self.assertIn("frozen resume", citation_format_instructions(PROMPT_VERSION))

    def test_full_text_input_and_discussion_use_full_paper(self):
        record = {**self.record, "resume_text": "Methods.\n\nWe measured exclusion over two years.",
                  "metadata": {**self.record["metadata"], "text_scope": "full_text"}}
        supplied = json.loads(build_input(self.criteria, record, numbered_citations=True, version=FULLTEXT_PROMPT_VERSION))
        self.assertNotIn("abstract", supplied["study_record"])
        self.assertEqual(supplied["study_record"]["full_text"], record["resume_text"])
        self.assertIn("frozen full text", citation_format_instructions(FULLTEXT_PROMPT_VERSION))
        self.assertNotIn("abstract", FULLTEXT_INSTRUCTIONS)
        version, instructions = discussion_prompt("conversation", record)
        self.assertEqual(version, "evidence-fulltext-research-partner-v1")
        self.assertNotIn("abstract", instructions)

    def test_full_text_v2_sends_the_whole_paper_as_numbered_passages(self):
        paper = "\n\n".join(f"Paragraph {n} reports field sampling in plot {n}." for n in range(1, 301))
        record = {**self.record, "resume_text": paper, "metadata": {**self.record["metadata"], "text_scope": "full_text"}}
        self.assertEqual(citation_passages(record), [])  # v1 cap: longer papers fall back to literal quotes
        passages = citation_passages(record, FULLTEXT_V2_PROMPT_VERSION)
        self.assertEqual(len(passages), 300)
        supplied = json.loads(build_input(self.criteria, record, numbered_citations=True, version=FULLTEXT_V2_PROMPT_VERSION))
        self.assertNotIn("full_text", supplied["study_record"])
        self.assertEqual(supplied["citation_passages"][-1], {"id": 300, "text": "Paragraph 300 reports field sampling in plot 300."})
        schema = result_schema(self.criteria, FULLTEXT_V2_PROMPT_VERSION, record)
        claim = schema["properties"]["criteria"]["properties"][self.criteria[0]["id"]]["properties"]["detail"]["properties"]["claims"]["items"]
        self.assertEqual(claim["properties"]["quote"], {"type": "integer", "minimum": 1, "maximum": 300})
        resolved = resolve_result_citations({"criteria": {"c": {"detail": {"claims": [{"text": "T", "quote": 300}]}}}},
                                            record, FULLTEXT_V2_PROMPT_VERSION)
        self.assertEqual(resolved["criteria"]["c"]["detail"]["claims"][0]["quote"], passages[-1])
        self.assertIn("supplied only as the numbered", citation_format_instructions(FULLTEXT_V2_PROMPT_VERSION))
        self.assertEqual(run_settings("evidence", "full_text")["prompt"], FULLTEXT_V2_PROMPT_VERSION)
        # Unbroken text cannot be split into passages, so the paper is sent as literal text instead.
        odd = {**record, "resume_text": "x" * 600}
        supplied = json.loads(build_input(self.criteria, odd, numbered_citations=True, version=FULLTEXT_V2_PROMPT_VERSION))
        self.assertEqual(supplied["study_record"]["full_text"], "x" * 600)
        self.assertNotIn("citation_passages", supplied)

    def test_discussions_use_evidence_prompts_and_context_only_for_study_records(self):
        version, instructions = discussion_prompt("conversation", self.record)
        self.assertEqual(version, "evidence-research-partner-v1")
        self.assertNotIn("resume", instructions)
        margin_version, margin_instructions = discussion_prompt("margin", self.record)
        self.assertEqual(margin_version, "evidence-second-opinion-v1")
        self.assertNotIn("resume", margin_instructions)
        self.assertEqual(discussion_prompt("margin", {"name": "CV", "resume_text": "text"})[0], "resume-second-opinion-v5")
        result = {"decision": "Include", "score": 4, "rationale": "R", "criteria": {"c": {"answer": "Yes", "rationale": "Measured."}}}
        messages = [{"role": "reviewer", "content": "Why?", "quotes": [], "criterion_ids": []},
                    {"role": "model", "content": "Because.", "quotes": ["We measured exclusion"]}]
        turns = build_discussion_input(self.criteria, self.record, result, messages)
        context = json.loads(turns[0]["content"])
        self.assertEqual(context["study_record"]["title"], "Digital ID study")
        self.assertNotIn("resume", context)
        self.assertIn("Cited abstract passages", turns[2]["content"])


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=True)
class TwoWorkspaceAutoLoginTests(TestCase):
    def test_one_owner_with_both_kinds_still_signs_in_automatically(self):
        user = get_user_model().objects.create_user(username="dev")
        Workspace.objects.create(owner=user)
        Workspace.objects.create(owner=user, kind="evidence", name="Evidence screening")
        response = Client(HTTP_HOST="127.0.0.1:8000").get("/api/session/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user"], "dev")
