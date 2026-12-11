from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from screening.models import Workspace


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=False, LOCAL_KEY_SETUP_ENABLED=True)
class LocalSettingsTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        settings = override_settings(LOCAL_DIR=self.directory)
        settings.enable()
        self.addCleanup(settings.disable)
        self.path = self.directory / "openai-api-key"
        self.owner = get_user_model().objects.create_user(username="owner")
        Workspace.objects.create(owner=self.owner)
        self.client = Client(enforce_csrf_checks=True, HTTP_HOST="127.0.0.1:8000")
        self.client.force_login(self.owner)
        self.token = self.client.get("/api/session/").json()["csrfToken"]

    def save(self, key="sk-test-only-secret", **headers):
        return self.client.post("/api/settings/", {"api_key": key}, content_type="application/json",
                                HTTP_X_CSRFTOKEN=self.token, **headers)

    def test_save_replace_and_status_never_return_key(self):
        self.assertTrue(self.client.get("/api/session/").json()["canManageSettings"])
        self.assertFalse(self.client.get("/api/settings/").json()["apiKeyConfigured"])
        for key in ["sk-test-only-secret", "sk-replacement-secret"]:
            response = self.save(key)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(self.path.read_text(), key + "\n")
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            for result in [response, self.client.get("/api/settings/")]:
                self.assertTrue(result.json()["apiKeyConfigured"])
                self.assertEqual(set(result.json()), {"apiKeyConfigured", "provider", "model", "demoEnabled"})
                self.assertNotIn(key, result.content.decode())
                self.assertIn("no-store", result["Cache-Control"])
        self.assertEqual(list(self.directory.iterdir()), [self.path])

    def test_csrf_and_invalid_input_cannot_replace_saved_key(self):
        self.save()
        response = self.client.post("/api/settings/", {"api_key": "sk-another-secret"}, content_type="application/json")
        self.assertEqual(response.status_code, 403)
        for value in [None, 123, "", "not-a-key", "sk-with a space", "sk-" + "x" * 1024]:
            self.assertEqual(self.save(value).status_code, 400)
        self.assertEqual(self.path.read_text(), "sk-test-only-secret\n")

    def test_nonlocal_or_forwarded_requests_cannot_read_or_write(self):
        for headers in [{"REMOTE_ADDR": "192.0.2.1"}, {"HTTP_X_FORWARDED_FOR": "127.0.0.1"},
                        {"HTTP_FORWARDED": "for=127.0.0.1"}, {"HTTP_X_FORWARDED_PROTO": "https"}]:
            self.assertEqual(self.client.get("/api/settings/", **headers).status_code, 403)
            self.assertEqual(self.save(**headers).status_code, 403)
            self.assertFalse(self.client.get("/api/session/", **headers).json()["canManageSettings"])
        with override_settings(ALLOWED_HOSTS=["shared.example"]):
            self.assertEqual(self.client.get("/api/settings/", HTTP_HOST="shared.example").status_code, 403)
        self.assertFalse(self.path.exists())

    def test_authentication_and_owner_scope_and_disable_switch(self):
        for config in [{"DEBUG": False}, {"LOCAL_KEY_SETUP_ENABLED": False}]:
            with override_settings(**config):
                self.assertEqual(self.save().status_code, 403)
                self.assertFalse(self.client.get("/api/session/").json()["canManageSettings"])
        other = get_user_model().objects.create_user(username="collaborator")
        Workspace.objects.create(owner=other)
        self.assertEqual(self.save().status_code, 403)
        self.client.force_login(other)
        self.token = self.client.get("/api/session/").json()["csrfToken"]
        self.assertEqual(self.save().status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get("/api/settings/").status_code, 401)
        self.assertFalse(self.path.exists())

    def test_write_errors_are_sanitized_and_atomic(self):
        self.save()
        secret = "sk-sensitive-error-content"
        with patch("screening.credentials.os.replace", side_effect=OSError(secret)):
            response = self.save(secret)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn(secret, response.content.decode())
        self.assertEqual(self.path.read_text(), "sk-test-only-secret\n")
        self.assertEqual(list(self.directory.iterdir()), [self.path])
        for error in [ValueError(secret), RuntimeError(secret)]:
            with patch("screening.settings_views.save_openai_key", side_effect=error):
                self.assertNotIn(secret, self.save(secret).content.decode())

    def test_reset_clears_only_current_rubric_and_preserves_history(self):
        from screening.models import Resume, ScreeningRun
        from screening.services import save_criterion
        import uuid

        workspace = Workspace.objects.get(owner=self.owner)
        workspace.review_question = "Old question"
        workspace.question_version = 3
        workspace.save()
        criterion = save_criterion(workspace, {"name": "Evidence", "instruction": "Uses data.", "strict": True})
        resume = Resume.objects.create(workspace=workspace, source_key="reset-test", name="Source", resume_text="Evidence.")
        run = ScreeningRun.objects.create(workspace=workspace, request_id=uuid.uuid4(), total=1,
                                          rubric_snapshot=[{"id": str(criterion.pk)}], settings_snapshot={"provider": "fake"})
        other = Workspace.objects.create(owner=self.owner, kind="evidence", review_question="Other question")
        other_criterion = save_criterion(other, {"name": "Other", "instruction": "Keep.", "strict": True})
        payload = {"workspace_id": str(workspace.pk)}
        endpoint = "/api/settings/reset-workspace/"
        self.assertEqual(self.client.post(endpoint, payload, content_type="application/json").status_code, 403)
        response = self.client.post(endpoint, {"workspace_id": str(other.pk)}, content_type="application/json", HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(response.status_code, 409)
        response = self.client.post(endpoint, payload, content_type="application/json", HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(response.status_code, 200)
        workspace.refresh_from_db()
        criterion.refresh_from_db()
        other.refresh_from_db()
        other_criterion.refresh_from_db()
        self.assertEqual((workspace.review_question, workspace.question_version), ("", 4))
        self.assertFalse(criterion.active)
        self.assertEqual(other.review_question, "Other question")
        self.assertTrue(other_criterion.active)
        self.assertTrue(Resume.objects.filter(pk=resume.pk).exists())
        self.assertEqual(ScreeningRun.objects.get(pk=run.pk).rubric_snapshot, [{"id": str(criterion.pk)}])
        self.assertEqual(self.client.post("/api/question/", {"text": "Stale edit", "expected_version": 3},
                                          content_type="application/json", HTTP_X_CSRFTOKEN=self.token).status_code, 409)
        self.assertEqual(self.client.post(endpoint, payload, content_type="application/json", HTTP_X_CSRFTOKEN=self.token,
                                          REMOTE_ADDR="192.0.2.1").status_code, 403)
