import uuid

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from screening.demo import DEMO_CRITERIA, DEMO_QUESTIONS, DEMO_SOURCES
from screening.demo_presets import defend
from screening.models import DiscussionMessage, ModelAttempt, Resume, Workspace


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=False, LOCAL_KEY_SETUP_ENABLED=True,
                   FAKE_PROVIDER_ENABLED=True, SCREENING_PROVIDER="fake")
class DemoModeTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username="owner")
        self.live = Workspace.objects.create(owner=self.owner, kind="resume", name="My work")
        Resume.objects.create(workspace=self.live, source_key="live-cv", name="Real CV", resume_text="Private source")
        self.client.force_login(self.owner)

    def post(self, url, data):
        return self.client.post(url, data, content_type="application/json", HTTP_HOST="127.0.0.1:8000")

    def add_paper_criteria(self):
        for name, instruction in DEMO_CRITERIA["evidence"]:
            response = self.post("/api/criteria/", {"name": name, "instruction": instruction, "strict": True})
            self.assertEqual(response.status_code, 201)

    def test_toggle_isolates_live_work_and_restarts_from_fresh_sources(self):
        self.assertFalse(self.client.get("/api/session/").json()["demoEnabled"])
        enabled = self.post("/api/settings/", {"demo": True})
        self.assertEqual(enabled.status_code, 200)
        self.assertTrue(enabled.json()["demoEnabled"])
        first_session = self.client.get("/api/session/").json()
        self.assertEqual(first_session["workspace"]["kind"], "evidence")
        self.assertEqual(self.client.get("/api/criteria/").json()["criteria"], [])
        self.assertEqual(ModelAttempt.objects.count(), 0)
        self.assertEqual(Workspace.objects.filter(owner=self.owner).count(), 4)
        for kind in ("resume", "evidence", "trajectory"):
            selected = self.post("/api/workspace/", {"kind": kind}).json()
            self.assertTrue(selected["demoEnabled"])
            self.assertEqual(selected["workspace"]["review_question"], DEMO_QUESTIONS[kind])
            self.assertEqual(selected["workspace"]["question_version"], 1)
            sources = self.client.get("/api/resumes/").json()["resumes"]
            self.assertEqual([s["name"] for s in sources], [s["name"] for s in DEMO_SOURCES[kind]])
            criteria = self.client.get("/api/criteria/").json()["criteria"]
            self.assertEqual(len(criteria), 0 if kind == "evidence" else 3)
            self.assertEqual([(revision["name"], revision["instruction"], revision["strict"])
                              for criterion in criteria for revision in criterion["revisions"]],
                             [] if kind == "evidence" else [(name, instruction, True) for name, instruction in DEMO_CRITERIA[kind]])
        self.assertEqual(self.post("/api/settings/", {"demo": False}).status_code, 200)
        session = self.client.get("/api/session/").json()
        self.assertFalse(session["demoEnabled"])
        self.assertEqual(session["workspace"]["id"], str(self.live.pk))
        self.assertEqual(self.client.get("/api/resumes/").json()["resumes"][0]["name"], "Real CV")
        self.post("/api/settings/", {"demo": True})
        self.assertNotEqual(self.client.get("/api/session/").json()["workspace"]["id"], first_session["workspace"]["id"])
        self.assertEqual(self.client.get("/api/session/").json()["workspace"]["kind"], "evidence")
        self.assertEqual(self.client.get("/api/criteria/").json()["criteria"], [])
        self.assertEqual(ModelAttempt.objects.count(), 0)

    def test_demo_pilots_use_fixed_sources_for_each_allowed_count(self):
        self.post("/api/settings/", {"demo": True})
        self.assertEqual(self.post("/api/runs/", {"count": 2, "request_id": str(uuid.uuid4())}).status_code, 400)
        for kind in ("resume", "evidence", "trajectory"):
            self.post("/api/workspace/", {"kind": kind})
            if kind == "evidence":
                self.add_paper_criteria()
            self.assertEqual(self.post("/api/runs/", {"count": 3, "request_id": str(uuid.uuid4())}).status_code, 400)
            for count in ((1, 2) if kind != "resume" else (2,)):
                runs = []
                for _ in range(2):
                    response = self.post("/api/runs/", {"count": count, "routing": True, "request_id": str(uuid.uuid4())})
                    self.assertEqual(response.status_code, 201)
                    runs.append(response.json())
                self.assertEqual([[item["resume"]["name"] for item in run["items"]] for run in runs],
                                 [[source["name"] for source in DEMO_SOURCES[kind][:count]]] * 2)
                self.assertTrue(all(run["settings"]["demo"] and run["target"] == count for run in runs))
                self.assertTrue(all(run["settings"]["review_question"]["text"] == DEMO_QUESTIONS[kind] for run in runs))
                if kind == "evidence":
                    for run in runs:
                        self.assertFalse(run["judgments"][0]["submitted"])
                        self.assertTrue(all(judgment["initial_comments"] == [] for judgment in run["judgments"]))
            if kind == "resume":
                self.assertEqual(self.post("/api/runs/", {"count": 1, "request_id": str(uuid.uuid4())}).status_code, 400)

    def test_demo_browses_live_papers_without_sampling_them(self):
        live_papers = Workspace.objects.create(owner=self.owner, kind="evidence", name="My papers")
        first = Resume.objects.create(workspace=live_papers, source_key="live-paper-one",
                                      name="Live study one", resume_text="Original live abstract")
        Resume.objects.create(workspace=live_papers, source_key="live-paper-two",
                              name="Live study two", resume_text="Another live abstract")
        self.post("/api/settings/", {"demo": True})

        first_page = self.client.get("/api/resumes/?limit=2").json()
        self.assertEqual(first_page["total"], 4)
        self.assertEqual([source["name"] for source in first_page["resumes"]],
                         [source["name"] for source in DEMO_SOURCES["evidence"]])
        second_page = self.client.get("/api/resumes/?offset=2&limit=2").json()
        self.assertEqual([source["name"] for source in second_page["resumes"]],
                         ["Live study one", "Live study two"])
        self.assertEqual(self.client.get("/api/resumes/?q=Live").json()["total"], 2)
        self.assertEqual(self.client.get(f"/api/resumes/{first.pk}/").json()["resume_text"],
                         "Original live abstract")

        other = get_user_model().objects.create_user(username="other")
        other_workspace = Workspace.objects.create(owner=other, kind="evidence", name="Other papers")
        private = Resume.objects.create(workspace=other_workspace, source_key="other-paper",
                                        name="Private study", resume_text="Other owner's abstract")
        self.assertEqual(self.client.get(f"/api/resumes/{private.pk}/").status_code, 404)

        self.add_paper_criteria()
        pilot = self.post("/api/runs/", {"count": 2, "request_id": str(uuid.uuid4())})
        self.assertEqual(pilot.status_code, 201)
        self.assertEqual([item["resume"]["name"] for item in pilot.json()["items"]],
                         [source["name"] for source in DEMO_SOURCES["evidence"]])

    def test_presentation_preset_saves_real_review_and_regression_records(self):
        self.post("/api/settings/", {"demo": True})
        self.add_paper_criteria()
        launched = self.post("/api/runs/", {"count": 1, "request_id": str(uuid.uuid4()),
                                             "presentation": True}).json()
        self.assertEqual(launched["settings"]["provider"], "demo_preset")
        self.assertIsNone(launched["results"][0])
        run_id, item_id = launched["id"], launched["items"][0]["id"]
        ids = [criterion["id"] for criterion in launched["criteria"]]
        judged = self.post(f"/api/runs/{run_id}/items/{item_id}/judgment/", {
            "decision": "Maybe", "score": 3, "notes": "", "criterion_judgments": {
                ids[0]: "No", ids[1]: "Yes", ids[2]: "Maybe"},
            "initial_comments": [{"content": "Is one office enough?", "quotes": [], "criterion_ids": [ids[2]]}],
        })
        self.assertEqual(judged.status_code, 200)
        self.assertEqual(judged.json()["results"][0]["result"]["decision"], "Include")
        self.assertEqual(judged.json()["results"][0]["result"]["score"], 4)
        for row in judged.json()["results"][0]["result"]["criteria"].values():
            detail = row["detail"]
            self.assertTrue(detail["introduction"]["citations"])
            self.assertTrue(detail["synthesis"]["citations"])
            self.assertTrue(detail["claims"])
            for quote in (detail["introduction"]["citations"] + detail["synthesis"]["citations"]
                          + [claim["quote"] for claim in detail["claims"]]):
                self.assertIn(quote, DEMO_SOURCES["evidence"][0]["text"])
        url = f"/api/runs/{run_id}/items/{item_id}/discussion/conversation/messages/"
        question = "Processing time improved, but do we know whether residents actually received benefits?"
        concession = "I overlooked faster processing as an outcome for people using the service. I agree it counts, so this criterion is met."
        self.assertEqual(self.post(url, {"content": question, "quotes": [], "criterion_ids": [ids[0]]}).status_code, 200)
        for _ in range(2):
            self.assertEqual(self.post(url, {"demo_concession": True, "content": concession, "criterion_ids": [ids[0]]}).status_code, 200)
        self.assertEqual(DiscussionMessage.objects.filter(content=concession).count(), 1)
        discussed = self.post(f"/api/runs/{run_id}/items/{item_id}/discussion/conversation/messages/", {
            "content": "Does the abstract show shared infrastructure?", "quotes": [], "criterion_ids": [ids[2]],
        })
        self.assertEqual(discussed.status_code, 200)
        self.assertIn("one municipal benefits office", discussed.json()["discussions"][0]["conversation"]["messages"][-1]["content"])
        finished = self.post(f"/api/runs/{run_id}/items/{item_id}/discussion/conversation/finish/", {"outcome": "model_conceded"})
        self.assertEqual(finished.status_code, 200)
        overridden = self.post(f"/api/runs/{run_id}/items/{item_id}/overrides/", {
            "overall_override": "Exclude", "overrides": {ids[2]: "No"}, "feedback": {}, "expected_version": 0,
        })
        self.assertEqual(overridden.status_code, 200)
        current = overridden.json()
        revisions = [{"id": criterion["id"], **criterion["revisions"][-1]} for criterion in current["criteria"]]
        revisions[2]["instruction"] = "Shared digital infrastructure beyond one office is required."
        messages = {f"{mode}:{message['id']}": message["content"]
                    for mode, discussion in current["discussions"][0].items() if discussion
                    for message in discussion["messages"] if message["role"] == "reviewer"}
        adjusted = self.post(f"/api/runs/{run_id}/adjustment/", {
            "version": 0, "criteria": revisions, "reflection": "Clarified the scale threshold.",
            "resumes": [{"id": item_id, "notes": "", "feedback": {}, "messages": messages}],
        })
        self.assertEqual(adjusted.status_code, 200)
        tested = self.post(f"/api/runs/{run_id}/test/", {})
        self.assertEqual(tested.status_code, 201)
        self.assertEqual(tested.json()["test"]["items"][0]["result"]["decision"], "Exclude")
        self.assertEqual(ModelAttempt.objects.filter(run_resume_id=item_id).first().provider, "demo_preset")

    def test_scripted_discussion_uses_the_selected_criterion(self):
        source = {"filename": DEMO_SOURCES["evidence"][0]["filename"],
                  "resume_text": DEMO_SOURCES["evidence"][0]["text"]}
        outcome = defend(source, ["Empirical public outcomes"], "Does this portal show resident outcomes?")
        concession = defend(source, ["Empirical public outcomes"], "I overlooked faster processing, but I agree it counts.")
        self.assertEqual(concession["understand_reply"]["kind"], "acknowledgment")
        self.assertIn("Agreed", concession["understand_reply"]["response"]["text"])
        research = defend(source, ["Original empirical research"], "Is the portal comparison causal?")
        infrastructure = defend(source, ["Digital public infrastructure relevance"], "Does this portal count?")
        self.assertIn("applicants received benefits", outcome["understand_reply"]["response"]["text"])
        self.assertIn("staffing and eligibility", research["understand_reply"]["response"]["text"])
        self.assertIn("broader deployment", infrastructure["understand_reply"]["response"]["text"])
        for reply in (outcome, research, infrastructure):
            for quote in reply["understand_reply"]["response"]["citations"]:
                self.assertIn(quote, source["resume_text"])

    def test_imported_trajectories_do_not_displace_curated_demo_examples(self):
        self.post("/api/settings/", {"demo": True})
        self.post("/api/workspace/", {"kind": "trajectory"})
        workspace = Workspace.objects.get(owner=self.owner, kind="trajectory")
        Resume.objects.create(workspace=workspace, source_key=f"malt:{workspace.pk}:default:public:0",
                              name="Imported MALT run", resume_text="An imported trajectory")
        self.assertEqual(self.client.get("/api/resumes/").json()["total"], 3)
        for count in (1, 2):
            response = self.post("/api/runs/", {"count": count, "request_id": str(uuid.uuid4())})
            self.assertEqual(response.status_code, 201)
            self.assertEqual([item["resume"]["name"] for item in response.json()["items"]],
                             [source["name"] for source in DEMO_SOURCES["trajectory"][:count]])

    def test_demo_starts_without_comments_and_saves_reviewer_added_comment(self):
        self.post("/api/settings/", {"demo": True})
        self.post("/api/workspace/", {"kind": "evidence"})
        self.add_paper_criteria()
        pilot = self.post("/api/runs/", {"count": 1, "request_id": str(uuid.uuid4())}).json()
        self.assertEqual(pilot["judgments"][0]["initial_comments"], [])
        criterion_names = {criterion["id"]: criterion["revisions"][0]["name"] for criterion in pilot["criteria"]}
        criterion_id = next(id for id, name in criterion_names.items() if name == "Empirical public outcomes")
        comments = [{"content": "Benefit receipt is unreported.", "quotes": [], "criterion_ids": [criterion_id]}]
        self.assertEqual(self.client.get(f"/api/runs/{pilot['id']}/").json()["judgments"][0]["initial_comments"], [])
        item_id = pilot["items"][0]["id"]
        saved = self.post(f"/api/runs/{pilot['id']}/items/{item_id}/judgment/",
                          {"decision": "Maybe", "score": 3, "notes": "", "criterion_judgments": {},
                           "initial_comments": comments})
        self.assertEqual(saved.status_code, 200)
        self.assertTrue(saved.json()["judgments"][0]["submitted"])
        self.assertEqual(saved.json()["judgments"][0]["initial_comments"], comments)
        self.assertEqual(DiscussionMessage.objects.count(), 1)
