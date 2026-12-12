import uuid
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from screening.models import ModelAttempt, Resume, Workspace
from screening.services import save_criterion


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=False, FAKE_PROVIDER_ENABLED=True, SCREENING_PROVIDER="fake")
class EvidenceRoutingTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="dev")
        workspace = Workspace.objects.create(owner=user)
        self.client.force_login(user)
        save_criterion(workspace, {"name": "Outcomes", "instruction": "Instruction", "strict": True})
        Resume.objects.create(workspace=workspace, source_key="0", name="Launch resume about identity", resume_text="Digital identity.")
        self.resumes = [Resume.objects.create(workspace=workspace, source_key=str(i), name=f"Mobile money resume {i}", resume_text="Kenya payments outcomes.") for i in range(1, 8)]
        self.name_match = Resume.objects.create(workspace=workspace, source_key="9", name="Candidate Nine", resume_text="Kenya payments identity work.")
        Resume.objects.create(workspace=workspace, source_key="99", name="Unrelated", resume_text="Nothing shared.")
        self.run = self.client.post("/api/runs/", {"count": 1, "request_id": str(uuid.uuid4())}, content_type="application/json").json()
        self.routed = self.client.post("/api/runs/", {"count": 2, "request_id": str(uuid.uuid4()), "routing": True}, content_type="application/json").json()
        self.path = f'/api/runs/{self.run["id"]}/'

    def test_candidates_rank_resume_text_matches_first_and_exclude_run_resumes(self):
        self.assertEqual(self.client.get(self.path + "candidates/?q=").status_code, 400)
        resumes = self.client.get(self.path + "candidates/", {"q": "Kenya payments and identity"}).json()["resumes"]
        self.assertEqual(len(resumes), 5)
        self.assertEqual(resumes[0]["id"], str(self.name_match.pk))
        self.assertNotIn("Launch resume about identity", [p["name"] for p in resumes])
        self.assertEqual(self.client.get(self.path + "candidates/", {"q": "zebra"}).json()["resumes"], [])

    def test_choosing_a_resume_appends_it_and_queues_screening_once(self):
        chosen = str(self.resumes[0].pk)
        for resume_id in ["", str(uuid.uuid4())]:
            self.assertEqual(self.client.post(self.path + "items/", {"resume_id": resume_id}, content_type="application/json").status_code, 400)
        run = self.client.post(self.path + "items/", {"resume_id": chosen}, content_type="application/json").json()
        self.assertEqual((run["index"], run["total"], run["items"][1]["resume"]["id"]), (1, 2, chosen))
        self.assertEqual(len(run["judgments"]), 2)
        again = self.client.post(self.path + "items/", {"resume_id": chosen}, content_type="application/json").json()
        self.assertEqual((again["index"], again["total"]), (1, 2))
        self.assertEqual(ModelAttempt.objects.filter(run_resume__run_id=self.run["id"], run_resume__resume_id=chosen, status="completed").count(), 1)
        self.assertNotIn(chosen, [p["id"] for p in self.client.get(self.path + "candidates/", {"q": "mobile money"}).json()["resumes"]])

    def test_routed_pilot_starts_with_a_random_resume_and_fills_to_its_target(self):
        self.assertEqual((self.routed["total"], self.routed["target"], len(self.routed["items"])), (1, 2, 1))
        self.assertEqual(self.routed["settings"]["resume_order"], "reviewer-routed")
        first = self.routed["items"][0]["resume"]["id"]
        self.assertIn(first, {str(p.pk) for p in Resume.objects.all()})
        path = f'/api/runs/{self.routed["id"]}/'
        self.assertNotIn(first, [p["id"] for p in self.client.get(path + "candidates/", {"q": "kenya payments identity unrelated"}).json()["resumes"]])
        chosen = next(p for p in [self.resumes[0], self.name_match] if str(p.pk) != first)
        second = self.client.post(path + "items/", {"resume_id": str(chosen.pk)}, content_type="application/json").json()
        self.assertEqual((second["index"], second["total"]), (1, 2))
        full = self.client.post(path + "items/", {"random": True}, content_type="application/json")
        self.assertEqual(full.status_code, 400)
        self.assertIn("already has its 2 resumes", full.json()["error"])
        self.assertIsNone(self.run["target"])

    def test_choose_for_me_adds_a_random_resume_not_already_in_the_run(self):
        added = set()
        for _ in range(4):
            run = self.client.post(self.path + "items/", {"random": True}, content_type="application/json").json()
            added.add(run["items"][run["index"]]["resume"]["id"])
        self.assertEqual(len(added), 4)
        self.assertEqual(len({i["resume"]["id"] for i in run["items"]}), run["total"])
        while run["total"] < Resume.objects.count():
            run = self.client.post(self.path + "items/", {"random": True}, content_type="application/json").json()
        empty = self.client.post(self.path + "items/", {"random": True}, content_type="application/json")
        self.assertEqual(empty.status_code, 400)
        self.assertIn("already in this pilot", empty.json()["error"])
