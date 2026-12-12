import uuid
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase, override_settings
from screening.decisions import aggregate, validate_result
from screening.models import HumanJudgment, ModelAttempt, Resume, ScreeningRun, Workspace
from screening.services import save_criterion


class DecisionTests(SimpleTestCase):
    def setUp(self):
        self.criteria = [{"id": "strict", "revisions": [{"strict": True}]},
                         {"id": "advisory", "revisions": [{"strict": False}]}]

    def test_strict_rule_and_advisory_answers(self):
        for answer, expected in [("Yes", "Include"), ("Maybe", "Maybe"), ("No", "Exclude")]:
            for advisory in ("Yes", "Maybe", "No"):
                self.assertEqual(aggregate(self.criteria, {"strict": answer, "advisory": advisory}), expected)
        self.criteria[1]["revisions"][0]["strict"] = True
        self.assertEqual(aggregate(self.criteria, {"strict": "Maybe", "advisory": "No"}), "Exclude")
        self.criteria[0]["revisions"][0]["strict"] = False
        self.criteria[1]["revisions"][0]["strict"] = False
        self.assertIsNone(aggregate(self.criteria, {"strict": "No", "advisory": "Maybe"}))
        self.assertIsNone(aggregate([], {}))

    def test_invalid_and_incomplete_results_never_become_maybe(self):
        valid = {"criteria": {key: {"answer": "Yes", "rationale": "Evidence."} for key in ["strict", "advisory"]},
                 "score": 1, "rationale": "Evidence quality."}
        for score in [1, 5]:
            self.assertEqual(validate_result(self.criteria, {**valid, "score": score})["decision"], "Include")
        for result in [None, {}, {**valid, "score": True}, {**valid, "score": 0}, {**valid, "score": 6},
                       {**valid, "score": 2.5}, {**valid, "rationale": ""}, {**valid, "decision": "Exclude"},
                       {**valid, "criteria": {}}, {**valid, "criteria": {**valid["criteria"], "extra": {}}},
                       {**valid, "criteria": {"strict": {"answer": "error", "rationale": "x"}, "advisory": valid["criteria"]["advisory"]}}]:
            with self.subTest(result=result), self.assertRaises(ValueError):
                validate_result(self.criteria, result)


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=False, FAKE_PROVIDER_ENABLED=True, SCREENING_PROVIDER="fake")
class RunWorkflowTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="dev")
        self.workspace = Workspace.objects.create(owner=self.user)
        self.client.force_login(self.user)
        self.criterion = save_criterion(self.workspace, {"name": "Outcomes", "instruction": "Original instruction", "strict": True})
        self.resumes = [Resume.objects.create(workspace=self.workspace, source_key=str(i), name=f"Resume {i}", resume_text=f"Original resume_text {i}") for i in range(3)]
        self.creation = {"count": 2, "request_id": str(uuid.uuid4())}
        self.value = {"decision": "Include", "score": 4, "notes": "Independent notes"}

    def post(self, path, data):
        return self.client.post(path, data, content_type="application/json")

    def launch(self):
        response = self.post("/api/runs/", self.creation)
        self.assertEqual(response.status_code, 201)
        run = response.json()
        self.path = f'/api/runs/{run["id"]}/'
        self.judgment_path = f'{self.path}items/{run["items"][0]["id"]}/judgment/'
        self.override_path = f'{self.path}items/{run["items"][0]["id"]}/overrides/'
        return run

    def test_creation_retry_and_frozen_inputs(self):
        original = self.launch()
        self.assertEqual(original["results"], [None, None])
        self.assertEqual([i["resume"]["name"] for i in original["items"]], ["Resume 0", "Resume 1"])
        self.assertEqual(original["settings"]["provider"], "fake")
        save_criterion(self.workspace, {"name": "New name", "instruction": "Changed", "strict": True, "expected_version": 1}, self.criterion.pk)
        Resume.objects.filter(pk=self.resumes[0].pk).update(resume_text="Changed evidence")
        replay = self.post("/api/runs/", self.creation)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json(), original)
        self.assertEqual(self.client.get(self.path).json(), original)
        self.assertEqual(ScreeningRun.objects.count(), 1)
        self.assertEqual(ModelAttempt.objects.count(), 2)
        self.assertEqual(self.post("/api/runs/", {**self.creation, "count": 1}).status_code, 409)
        later = self.post("/api/runs/", {**self.creation, "request_id": str(uuid.uuid4())}).json()
        self.assertTrue(later["criteria"][0]["revisions"][0]["strict"])
        self.assertEqual(later["items"][0]["resume"]["resume_text"], "Changed evidence")

    def test_blind_payloads_submission_reveal_and_immutable_original(self):
        original = self.launch()
        sentinel = "HIDDEN MODEL RATIONALE"
        for attempt in ModelAttempt.objects.all():
            attempt.result["rationale"] = sentinel
            attempt.save()
        for path in [self.path, "/api/runs/", "/api/resumes/", f'/api/resumes/{self.resumes[0].pk}/']:
            self.assertNotIn(sentinel, self.client.get(path).content.decode())
        self.assertEqual(self.post(self.override_path, {"expected_version": 0}).status_code, 409)
        invalid = self.post(self.judgment_path, {**self.value, "score": 0})
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(HumanJudgment.objects.count(), 0)
        response = self.post(self.judgment_path, self.value)
        self.assertEqual(response.status_code, 200)
        revealed = response.json()
        self.assertEqual(revealed["results"][0]["result"]["rationale"], sentinel)
        self.assertIsNone(revealed["results"][1])
        self.assertTrue(revealed["judgments"][0]["revealed_at"])
        self.assertEqual(self.post(self.judgment_path, self.value).status_code, 200)
        self.assertEqual(HumanJudgment.objects.count(), 1)
        self.assertEqual(self.post(self.judgment_path, {**self.value, "decision": "Exclude"}).status_code, 409)
        fresh = Client(); fresh.force_login(self.user)
        self.assertEqual(fresh.get(self.path).json()["judgments"], revealed["judgments"])
        self.assertNotIn("results", fresh.get("/api/runs/").json()["runs"][0])
        self.assertEqual(original["criteria"], revealed["criteria"])

    def test_optional_blind_criterion_judgments_are_saved_with_original(self):
        run = self.launch()
        cid = run["criteria"][0]["id"]
        for mapping in [None, [], {"other": "Yes"}, {cid: ""}, {cid: "Exclude"}, {cid: 1}]:
            self.assertEqual(self.post(self.judgment_path, {**self.value, "criterion_judgments": mapping}).status_code, 400)
        self.assertEqual(HumanJudgment.objects.count(), 0)
        blind = {**self.value, "criterion_judgments": {cid: "No"}}
        response = self.post(self.judgment_path, blind)
        self.assertEqual(response.status_code, 200)
        saved = response.json()["judgments"][0]
        self.assertEqual(saved["decision"], "Include")
        self.assertEqual(saved["criterion_judgments"], {cid: "No"})
        self.assertEqual(self.client.get(self.path).json()["judgments"][0]["criterion_judgments"], {cid: "No"})
        self.assertEqual(self.post(self.judgment_path, blind).status_code, 200)
        self.assertEqual(self.post(self.judgment_path, {**blind, "criterion_judgments": {cid: "Yes"}}).status_code, 409)

    def test_overrides_saved_separately_and_retries_or_stale_edits(self):
        run = self.launch()
        self.post(self.judgment_path, self.value)
        cid = run["criteria"][0]["id"]
        patch_data = {"overall_override": "Exclude", "overrides": {cid: "No"}, "feedback": {cid: "Different interpretation"}, "expected_version": 0}
        self.assertEqual(self.post(self.override_path, patch_data).status_code, 200)
        saved = HumanJudgment.objects.get()
        self.assertEqual(saved.decision, "Include")
        self.assertEqual(saved.notes, "Independent notes")
        self.assertEqual(saved.score, 4)
        self.assertEqual(saved.overall_override, "Exclude")
        self.assertEqual(saved.override_version, 1)
        stamp = saved.overrides_updated_at
        self.assertEqual(self.post(self.override_path, patch_data).status_code, 200)
        saved.refresh_from_db()
        self.assertEqual(saved.overrides_updated_at, stamp)
        self.assertEqual(self.post(self.override_path, {**patch_data, "overall_override": "Maybe"}).status_code, 409)
        for bad in [{"overrides": {"other": "No"}}, {"overrides": {cid: "invalid"}}, {"feedback": {cid: None}}, {"overall_override": "Yes"}]:
            self.assertEqual(self.post(self.override_path, {**patch_data, **bad, "expected_version": 1}).status_code, 400)
        cleared = self.post(self.override_path, {"expected_version": 1}).json()["judgments"][0]
        self.assertEqual(cleared["overrides"], {})
        self.assertEqual(cleared["decision"], "Include")

    def test_pending_and_failed_outputs_remain_unset_until_completion(self):
        self.launch()
        attempt = ModelAttempt.objects.order_by("run_resume__position").first()
        completed = attempt.result
        attempt.status = "pending"; attempt.result = None; attempt.save()
        pending = self.post(self.judgment_path, self.value).json()
        self.assertEqual(pending["results"][0]["status"], "pending")
        self.assertIsNone(pending["results"][0]["result"])
        self.assertIsNone(HumanJudgment.objects.get().revealed_at)
        self.assertEqual(self.post(self.override_path, {"expected_version": 0}).status_code, 409)
        attempt.status = "failed"; attempt.save()
        failed = self.client.get(self.path).json()
        self.assertEqual(failed["results"][0]["status"], "failed")
        self.assertIsNone(failed["results"][0]["result"])
        attempt.status = "completed"; attempt.result = completed; attempt.save()
        self.assertEqual(self.client.get(self.path).json()["results"][0]["result"], completed)
        self.assertIsNotNone(HumanJudgment.objects.get().revealed_at)

    def test_workspace_isolation_and_csrf(self):
        run = self.launch()
        other = get_user_model().objects.create_user(username="other")
        Workspace.objects.create(owner=other)
        self.client.force_login(other)
        self.assertEqual(self.client.get("/api/runs/").json(), {"runs": []})
        self.assertEqual(self.client.get(self.path).status_code, 404)
        self.assertEqual(self.post(self.judgment_path, self.value).status_code, 404)
        self.assertEqual(self.post(self.override_path, {"expected_version": 0}).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(self.path).status_code, 401)
        csrf = Client(enforce_csrf_checks=True); csrf.force_login(self.user)
        self.assertEqual(csrf.post(self.judgment_path, self.value, content_type="application/json").status_code, 403)
        token = csrf.get("/api/session/").json()["csrfToken"]
        self.assertEqual(csrf.post(self.judgment_path, self.value, content_type="application/json", HTTP_X_CSRFTOKEN=token).status_code, 200)

    def test_invalid_creation_and_judgments(self):
        for bad in [{"count": 0}, {"count": 51}, {"count": True}, {"count": 4}, {"request_id": "bad"}]:
            self.assertEqual(self.post("/api/runs/", {**self.creation, **bad}).status_code, 400)
        self.assertEqual(ScreeningRun.objects.count(), 0)
        self.launch()
        for bad in [{"decision": "Yes"}, {"decision": []}, {"score": True}, {"score": 2.5}, {"notes": None}]:
            self.assertEqual(self.post(self.judgment_path, {**self.value, **bad}).status_code, 400)
        self.workspace.criteria.all().delete()
        self.assertEqual(self.post("/api/runs/", {**self.creation, "request_id": str(uuid.uuid4())}).status_code, 400)

    def test_fake_provider_disabled_outside_development(self):
        self.launch()
        for setting in [{"DEBUG": False}, {"FAKE_PROVIDER_ENABLED": False}]:
            with self.subTest(setting=setting), self.settings(**setting):
                self.assertEqual(self.post("/api/runs/", {**self.creation, "request_id": str(uuid.uuid4())}).status_code, 400)
                self.assertEqual(self.client.get(self.path).status_code, 400)
                self.assertEqual(self.post(self.judgment_path, self.value).status_code, 400)

    def test_simulation_failure_is_recorded_without_losing_run(self):
        with patch("screening.runs.screen", side_effect=ValueError("Malformed simulated output")):
            self.launch()
        self.assertEqual(ModelAttempt.objects.filter(status="failed").count(), 2)
        result = self.post(self.judgment_path, self.value).json()["results"][0]
        self.assertEqual(result["status"], "failed")
        self.assertIsNone(result["result"])
