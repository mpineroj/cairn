import uuid
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from screening.fake_provider import screen as fake_screen
from screening.models import Resume, RubricTest, RubricTestAttempt, ScreeningRun, Workspace
from screening.providers.types import ProviderError, ProviderResponse
from screening.services import save_criterion
from screening.worker import process_test_next


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=False, FAKE_PROVIDER_ENABLED=True, SCREENING_PROVIDER="fake")
class RubricTestTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="rubric-tester")
        workspace = Workspace.objects.create(owner=user)
        self.client.force_login(user)
        save_criterion(workspace, {"name": "Research", "instruction": "Original criterion", "strict": True})
        for index in range(2):
            Resume.objects.create(workspace=workspace, source_key=f"test-{index}", name=f"Study {index + 1}", resume_text=f"Evidence {index + 1}")
        response = self.post("/api/runs/", {"count": 2, "request_id": str(uuid.uuid4())})
        self.assertEqual(response.status_code, 201, response.content)
        self.run = response.json()
        self.path = f"/api/runs/{self.run['id']}/"
        self.test_path = self.path + "test/"
        for item in self.run["items"]:
            response = self.post(self.path + f"items/{item['id']}/judgment/", {"decision": "Include", "score": 4, "notes": "Reviewed"})
            self.assertEqual(response.status_code, 200, response.content)
        self.draft = {"version": 0, "criteria": [
            {"id": criterion["id"], **criterion["revisions"][-1]} for criterion in self.run["criteria"]
        ], "resumes": [{"id": item["id"], "notes": "Reviewed", "feedback": {}, "messages": {}}
                       for item in self.run["items"]]}
        self.draft["criteria"][0]["instruction"] = "Revised research criterion"
        response = self.post(self.path + "adjustment/", self.draft)
        self.assertEqual(response.status_code, 200, response.content)
        self.saved = response.json()

    def post(self, path, data=None):
        return self.client.post(path, data or {}, content_type="application/json")

    def test_explicit_test_covers_all_frozen_items_without_changing_pilot_results(self):
        self.assertIsNone(self.client.get(self.test_path).json()["test"])
        original = self.client.get(self.path).json()
        response = self.post(self.test_path)
        self.assertEqual(response.status_code, 201, response.content)
        result = response.json()["test"]
        self.assertEqual(len(result["items"]), 2)
        self.assertEqual(result["criteria"][0]["revisions"][0]["instruction"], "Revised research criterion")
        for item in result["items"]:
            self.assertEqual(item["status"], "completed")
            self.assertIn(item["result"]["decision"], ["Include", "Maybe", "Exclude"])
            self.assertIn(result["criteria"][0]["id"], item["result"]["criteria"])
            self.assertTrue(item["result"]["rationale"])
        self.assertEqual(self.post(self.test_path).status_code, 200)
        self.assertEqual(RubricTest.objects.count(), 1)
        current = self.client.get(self.path).json()
        self.assertEqual(current["criteria"], original["criteria"])
        self.assertEqual(current["results"], original["results"])

    def test_revised_version_gets_new_test_and_other_owner_cannot_read(self):
        self.post(self.test_path)
        next_draft = self.saved["adjustment"]
        next_draft["criteria"][0]["instruction"] = "Another revised criterion"
        response = self.post(self.path + "adjustment/", next_draft)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertIsNone(self.client.get(self.test_path).json()["test"])
        self.assertEqual(self.post(self.test_path).status_code, 201)
        self.assertEqual(RubricTest.objects.count(), 2)
        other = get_user_model().objects.create_user(username="other-rubric-tester")
        Workspace.objects.create(owner=other)
        self.client.force_login(other)
        self.assertEqual(self.client.get(self.test_path).status_code, 404)

    def test_openai_worker_uses_frozen_revised_rubric_and_explicit_retry(self):
        run = ScreeningRun.objects.get(pk=self.run["id"])
        run.settings_snapshot = {**run.settings_snapshot, "provider": "openai", "model": "test-model"}
        run.save(update_fields=["settings_snapshot"])
        with patch("screening.rubric_tests.worker_running", return_value=True):
            response = self.post(self.test_path)
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual([item["status"] for item in response.json()["test"]["items"]], ["pending", "pending"])
        expected = fake_screen(response.json()["test"]["criteria"],
                               run.items.order_by("position").first().input_snapshot)
        with patch("screening.worker.openai.screen", return_value=ProviderResponse(expected, model="test-model")) as model:
            completed = process_test_next("local-test-key", run.pk)
        self.assertEqual(completed.status, "completed")
        self.assertEqual(model.call_args.args[0][0]["revisions"][0]["instruction"], "Revised research criterion")
        self.assertEqual(model.call_args.args[1], run.items.order_by("position").first().input_snapshot)
        self.assertEqual(model.call_args.args[2], response.json()["test"]["settings"])
        with patch("screening.worker.openai.screen", side_effect=ProviderError("rate_limit", "Rate limited")):
            failed = process_test_next("local-test-key", run.pk)
        self.assertEqual(failed.status, "failed")
        self.assertIsNone(process_test_next("local-test-key", run.pk))
        retry_path = self.test_path + f"items/{failed.run_resume_id}/retry/"
        self.assertEqual(self.post(retry_path).status_code, 200)
        self.assertEqual(RubricTestAttempt.objects.filter(run_resume=failed.run_resume, test=failed.test).count(), 2)
        self.assertEqual(self.post(retry_path).status_code, 400)
