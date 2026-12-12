import io
import json
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase, TransactionTestCase, override_settings

from screening.models import InteractionEvent, LLMCall, ModelAttempt, RequestLog, Resume, ResumeFormatJob, Workspace
from screening.runs import create_run
from screening.services import save_criterion
from screening.worker import process_next
from .test_phase4 import cited_output

KEY = "sk-test-study-log-secret-0123456789"
OPENAI = dict(DEBUG=False, DEV_AUTO_LOGIN=False, FAKE_PROVIDER_ENABLED=False, SCREENING_PROVIDER="openai", SCREENING_MODEL="gpt-6-sol",
              SCREENING_REASONING_EFFORT="low", SCREENING_MAX_OUTPUT_TOKENS=4096, SCREENING_TIMEOUT_SECONDS=120)


def transport(body):
    mock = MagicMock()
    mock.__enter__.return_value = mock
    mock.headers = {"x-request-id": "req_study"}
    mock.read.return_value = body if isinstance(body, bytes) else json.dumps(body).encode()
    return mock


def completed(criteria, result):
    return {"id": "resp_study", "model": "gpt-6-sol", "status": "completed", "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
            "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(result)}]}]}


@override_settings(**OPENAI)
class ProviderCallLogTests(TransactionTestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="P01")
        self.workspace = Workspace.objects.create(owner=self.user)
        save_criterion(self.workspace, {"name": "Outcomes", "instruction": "Measured outcomes", "strict": True})
        Resume.objects.create(workspace=self.workspace, source_key="1", name="Resume", resume_text="Evidence")
        self.run, _ = create_run(self.workspace, {"count": 1, "request_id": str(uuid.uuid4())})
        ResumeFormatJob.objects.filter(pk__in=self.run.items.values("format_job_id")).update(status="completed")
        self.criteria = self.run.rubric_snapshot

    def test_screening_call_keeps_exact_payload_response_and_links_without_the_key(self):
        response = completed(self.criteria, cited_output(self.criteria, quote=1))
        with patch("screening.providers.openai.urlopen", return_value=transport(response)) as send:
            attempt = process_next(KEY)
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, "completed")
        call = LLMCall.objects.get()
        item = self.run.items.get()
        self.assertEqual(call.request, json.loads(send.call_args.args[0].data))
        self.assertEqual(call.response, response)
        self.assertEqual((call.source, call.status, call.user_id), ("screening", "completed", self.user.pk))
        self.assertEqual((call.workspace_id, call.run_id, call.run_resume_id), (str(self.workspace.pk), str(self.run.pk), str(item.pk)))
        self.assertEqual(call.ref, {"attempt": "1"})
        self.assertEqual((call.request_id, call.response_id, call.usage["total_tokens"]), ("req_study", "resp_study", 15))
        self.assertIsNotNone(call.latency_ms)
        self.assertNotIn(KEY, json.dumps([call.request, call.response, call.error]))

    def test_output_rejected_by_validation_is_still_recorded(self):
        invalid = cited_output(self.criteria, quote=1)
        invalid["criteria"][self.criteria[0]["id"]]["detail"]["claims"][0]["quote"] = 999
        with patch("screening.providers.openai.urlopen", return_value=transport(completed(self.criteria, invalid))):
            attempt = process_next(KEY)
        attempt.refresh_from_db()
        self.assertEqual((attempt.status, attempt.error_code), ("failed", "invalid_output"))
        call = LLMCall.objects.get()
        self.assertEqual(call.status, "completed")  # Transport status; the attempt records the validation failure.
        self.assertIn("999", call.response["output"][0]["content"][0]["text"])

    def test_http_error_body_is_kept_with_keys_scrubbed(self):
        body = json.dumps({"error": {"code": "invalid_api_key", "message": f"Incorrect API key provided: {KEY}. Other: sk-another-leaked-value"}}).encode()
        error = HTTPError("https://api.openai.com/v1/responses", 401, "Unauthorized", {}, io.BytesIO(body))
        with patch("screening.providers.openai.urlopen", side_effect=error):
            process_next(KEY)
        call = LLMCall.objects.get()
        self.assertEqual((call.status, call.error_code), ("failed", "authentication"))
        self.assertEqual(call.response["error"]["code"], "invalid_api_key")
        stored = json.dumps(call.response)
        self.assertNotIn(KEY, stored)
        self.assertNotIn("sk-another-leaked-value", stored)

    def test_unreadable_body_is_kept_as_text(self):
        with patch("screening.providers.openai.urlopen", return_value=transport(b"<html>gateway</html>")):
            process_next(KEY)
        call = LLMCall.objects.get()
        self.assertEqual((call.status, call.error_code, call.response, call.response_text), ("failed", "invalid_response", None, "<html>gateway</html>"))

    @override_settings(STUDY_LOGGING=False)
    def test_logging_can_be_disabled(self):
        with patch("screening.providers.openai.urlopen", return_value=transport(completed(self.criteria, cited_output(self.criteria, quote=1)))):
            process_next(KEY)
        self.assertFalse(LLMCall.objects.exists())


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=False, FAKE_PROVIDER_ENABLED=True, SCREENING_PROVIDER="fake")
class RequestLogTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="P02", password="participant-password")
        self.workspace = Workspace.objects.create(owner=self.user)
        save_criterion(self.workspace, {"name": "Outcomes", "instruction": "Instruction", "strict": True})
        Resume.objects.create(workspace=self.workspace, source_key="1", name="Resume", resume_text="Outcomes were measured.")
        self.client.force_login(self.user)

    def post(self, path, data):
        return self.client.post(path, data, content_type="application/json")

    def test_state_changes_keep_body_response_and_participant_but_reads_do_not(self):
        run = self.post("/api/runs/", {"count": 1, "request_id": str(uuid.uuid4())}).json()
        item = f'/api/runs/{run["id"]}/items/{run["items"][0]["id"]}/'
        self.client.get("/api/runs/")
        payload = {"decision": "Include", "score": 4, "notes": "First reading"}
        self.post(item + "judgment/", payload)
        self.post(item + "judgment/", {**payload, "notes": "Resubmitted"})
        rows = list(RequestLog.objects.all())
        self.assertEqual([r.path for r in rows], ["/api/runs/", item + "judgment/", item + "judgment/"])
        self.assertTrue(all(r.method == "POST" and r.user_id == self.user.pk and r.workspace_id == str(self.workspace.pk) for r in rows))
        self.assertTrue(rows[0].session and len({r.session for r in rows}) == 1)
        self.assertEqual(rows[1].body, payload)
        self.assertEqual(rows[2].body["notes"], "Resubmitted")
        self.assertEqual(rows[1].status_code, 200, rows[1].response)
        self.assertEqual(rows[1].response["id"], run["id"])
        self.assertFalse(rows[1].response_truncated)

    def test_failed_requests_are_recorded_and_passwords_redacted(self):
        self.client.logout()
        self.post("/api/login/", {"username": "P02", "password": "wrong-password"})
        self.post("/api/login/", {"username": "P02", "password": "participant-password"})
        failed, signed_in = RequestLog.objects.all()
        self.assertEqual((failed.status_code, failed.user_id, failed.body["password"]), (401, None, "[redacted]"))
        self.assertEqual((signed_in.status_code, signed_in.user_id, signed_in.body["username"]), (200, self.user.pk, "P02"))
        self.assertNotIn("participant-password", json.dumps([failed.body, signed_in.body, signed_in.response]))

    @override_settings(DEBUG=True, LOCAL_KEY_SETUP_ENABLED=True)
    def test_api_key_is_redacted(self):
        with TemporaryDirectory() as directory, override_settings(LOCAL_DIR=Path(directory)):
            client = Client(HTTP_HOST="127.0.0.1:8000")
            client.force_login(self.user)
            self.assertEqual(client.post("/api/settings/", {"api_key": KEY}, content_type="application/json").status_code, 200)
        row = RequestLog.objects.get()
        self.assertEqual(row.body, {"api_key": "[redacted]"})
        self.assertNotIn(KEY, json.dumps([row.body, row.response]))

    def test_export_writes_jsonl_per_participant_and_never_overwrites(self):
        other = get_user_model().objects.create_user(username="P03")
        LLMCall.objects.create(source="screening", user_id=self.user.pk, request={"model": "m"}, status="completed", app_version="abc")
        LLMCall.objects.create(source="screening", user_id=other.pk, request={"model": "m"}, status="completed", app_version="abc")
        self.post("/api/runs/", {"count": 1, "request_id": str(uuid.uuid4())})
        self.post("/api/events/", {"page_id": "page-1", "events": [{"type": "item.viewed", "seq": 0, "data": {}}]})
        InteractionEvent.objects.create(page_id="other", seq=0, type="item.viewed", user_id=other.pk)
        with TemporaryDirectory() as directory:
            out = Path(directory) / "P02"
            call_command("export_study_log", str(out), username="P02", stdout=io.StringIO())
            calls = [json.loads(line) for line in (out / "llm_calls.jsonl").read_text().splitlines()]
            requests = [json.loads(line) for line in (out / "requests.jsonl").read_text().splitlines()]
            manifest = json.loads((out / "manifest.json").read_text())
            events = [json.loads(line) for line in (out / "interaction_events.jsonl").read_text().splitlines()]
            self.assertEqual([(c["username"], c["source"]) for c in calls], [("P02", "screening")])
            self.assertEqual([r["path"] for r in requests], ["/api/runs/"])
            self.assertEqual([(e["username"], e["type"]) for e in events], [("P02", "item.viewed")])
            self.assertEqual(manifest["counts"], {"llm_calls": 1, "requests": 1, "interaction_events": 1})
            with self.assertRaises(CommandError):
                call_command("export_study_log", str(out), stdout=io.StringIO())


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=False, FAKE_PROVIDER_ENABLED=True, SCREENING_PROVIDER="fake")
class InteractionEventTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="P04")
        self.workspace = Workspace.objects.create(owner=self.user)
        self.client.force_login(self.user)

    def send(self, events, page_id="0b7f5c3e-page"):
        return self.client.post("/api/events/", {"page_id": page_id, "events": events}, content_type="application/json")

    def test_valid_events_are_stored_with_participant_and_bad_ones_skipped(self):
        response = self.send([
            {"type": "item.viewed", "seq": 0, "at": "2026-11-15T10:00:00.000Z", "run": "11111111-2222-3333-4444-555555555555",
             "item": "66666666-7777-8888-9999-000000000000", "data": {"position": 0}},
            {"type": "judgment.edited", "seq": 1, "data": {"changes": {"decision": "Include"}}},
            {"type": "Bad Type", "seq": 2, "data": {}},
            {"type": "panel.comparison", "seq": -1, "data": {}},
            {"type": "comment.draft", "seq": 3, "data": {"text": "x" * 20000}},
            {"type": "item.viewed", "seq": 4, "run": "../../etc", "data": {}},
        ])
        self.assertEqual(response.json(), {"accepted": 3, "rejected": 3, "logging": True})
        first, second, third = InteractionEvent.objects.order_by("seq")
        self.assertEqual((first.user_id, first.workspace_id, first.page_id), (self.user.pk, str(self.workspace.pk), "0b7f5c3e-page"))
        self.assertEqual((first.run_id, first.run_resume_id, first.client_at.isoformat()),
                         ("11111111-2222-3333-4444-555555555555", "66666666-7777-8888-9999-000000000000", "2026-11-15T10:00:00+00:00"))
        self.assertTrue(first.session and first.session == second.session)
        self.assertEqual(second.data, {"changes": {"decision": "Include"}})
        self.assertEqual(third.run_id, "")  # An unsafe id is dropped, not stored.
        self.assertFalse(RequestLog.objects.filter(path="/api/events/").exists())

    def test_batches_are_bounded_and_require_sign_in(self):
        self.assertEqual(self.send([{"type": "a", "seq": i, "data": {}} for i in range(201)]).status_code, 400)
        self.assertEqual(self.send([], page_id="bad page").status_code, 400)
        self.client.logout()
        self.assertEqual(self.send([{"type": "a", "seq": 0, "data": {}}]).status_code, 401)
        self.assertFalse(InteractionEvent.objects.exists())

    def test_session_reports_logging_and_disabled_logging_stores_nothing(self):
        self.assertTrue(self.client.get("/api/session/").json()["studyLogging"])
        with override_settings(STUDY_LOGGING=False):
            self.assertFalse(self.client.get("/api/session/").json()["studyLogging"])
            self.assertEqual(self.send([{"type": "a", "seq": 0, "data": {}}]).json()["accepted"], 0)
        self.assertFalse(InteractionEvent.objects.exists())
