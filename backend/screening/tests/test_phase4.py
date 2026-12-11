import io
import json
import socket
import ssl
import os
import uuid
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import SimpleTestCase, TransactionTestCase, override_settings
from screening.decisions import validate_result
from screening.explanation_refresh import fixed_schema
from screening.models import HumanJudgment, ModelAttempt, Resume, ResumeFormatJob, Workspace
from screening.providers import run_settings
from screening.providers.openai import screen, api_key
from screening.providers.types import ProviderError, ProviderResponse
from screening.prompts import citation_passages, in_resume, result_schema
from screening.runs import create_run, serialize_run, submit_judgment
from screening.services import save_criterion
from screening.worker import process_next, recover_interrupted, retry_item, worker_lock


def output(criteria):
    return {"criteria": {c["id"]: {"answer": "Yes", "rationale": "Measured outcomes."} for c in criteria}, "score": 4, "rationale": "Evidence supports the assessment."}


def cited_output(criteria, quote="Evidence"):
    return {"criteria": {c["id"]: {"answer": "Yes", "overview": "The resume documents evidence supporting this criterion, with a clearly cited example.",
                                 "detail": {"introduction": {"text": "The resume documents relevant evidence.", "citations": [quote]},
                                            "claims": [{"text": "The applicant provides evidence.", "quote": quote}],
                                            "synthesis": {"text": "This supports a Yes answer.", "citations": [quote]}}}
                         for c in criteria}, "score": 4, "rationale": "Evidence supports the assessment."}


@override_settings(SCREENING_PROVIDER="openai", SCREENING_MODEL="gpt-6-sol", SCREENING_REASONING_EFFORT="low", SCREENING_MAX_OUTPUT_TOKENS=4096, SCREENING_TIMEOUT_SECONDS=120)
class AdapterTests(SimpleTestCase):
    def setUp(self):
        self.criteria = [{"id": "c", "revisions": [{"name": "Outcomes", "instruction": "Measured outcomes", "strict": True}]}]
        self.resume = {"name": "Resume", "resume_text": "Evidence", "authors": "DO NOT SEND", "historical": "DO NOT SEND"}
        self.config = run_settings()
        self.response = {"id": "resp_test", "model": "gpt-6-sol", "status": "completed", "usage": {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120, "output_tokens_details": {"reasoning_tokens": 5}},
                         "output": [{"type": "reasoning"}, {"type": "message", "content": [{"type": "output_text", "text": json.dumps(cited_output(self.criteria, quote=1))}]}]}

    def transport(self, response):
        mock = MagicMock()
        mock.__enter__.return_value = mock
        mock.headers = {"x-request-id": "req_test"}
        mock.read.return_value = json.dumps(response).encode()
        return mock

    def test_request_uses_only_frozen_rubric_and_name_resume_text(self):
        with patch("screening.providers.openai.urlopen", return_value=self.transport(self.response)) as send:
            result = screen(self.criteria, self.resume, self.config, "test-key")
        self.assertEqual(send.call_count, 1)
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, "https://api.openai.com/v1/responses")
        body = json.loads(request.data)
        self.assertEqual(body["model"], "gpt-6-sol")
        self.assertFalse(body["store"])
        self.assertEqual(body["reasoning"], {"effort": "low"})
        self.assertEqual(send.call_args.kwargs["timeout"], 120)
        self.assertNotIn("DO NOT SEND", json.dumps(body))
        self.assertEqual(set(json.loads(body["input"])["resume"]), {"resume_text"})
        schema = body["text"]["format"]["schema"]
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(schema["properties"]["criteria"]["required"], ["c"])
        self.assertEqual(json.loads(body['input'])['citation_passages'], [{'id': 1, 'text': 'Evidence'}])
        detail = schema["properties"]["criteria"]["properties"]["c"]["properties"]["detail"]["properties"]
        self.assertEqual(detail["claims"]["minItems"], 1)
        self.assertEqual(detail["claims"]["maxItems"], 5)
        self.assertEqual(detail["claims"]["items"]["properties"]["quote"], {"type": "integer", "minimum": 1, "maximum": 1})
        self.assertEqual(detail["introduction"]["properties"]["citations"]["maxItems"], 3)
        self.assertEqual(result.result["decision"], "Include")
        self.assertEqual(result.result["criteria"]["c"]["detail"]["claims"][0]["quote"], "Evidence")
        self.assertIn("evidence", result.result["criteria"]["c"]["rationale"])
        self.assertEqual(result.request_id, "req_test")
        self.assertEqual(result.response_id, "resp_test")
        self.assertEqual(result.usage["output_tokens_details"]["reasoning_tokens"], 5)

    def test_citation_passages_preserve_source_and_bound_schema_size(self):
        resume = {"resume_text": "Research\n\n" + "A documented result with exact punctuation; " * 40 + "\n\nTeaching."}
        passages = citation_passages(resume)
        self.assertGreater(len(passages), 2)
        self.assertTrue(all(len(quote) <= 500 and in_resume(quote, resume) for quote in passages))
        # Oversized documents use bounded string citations instead of an oversized enum.
        self.assertEqual(citation_passages({"resume_text": "\n\n".join(f"Unique passage {n}." for n in range(251))}), [])

    def test_schema_avoids_unsupported_string_lengths_and_large_regex_bounds(self):
        schema = result_schema(self.criteria, resume=self.resume)
        encoded = json.dumps(schema)
        self.assertNotIn('"minLength"', encoded)
        self.assertNotIn('"maxLength"', encoded)
        self.assertNotIn('"pattern"', encoded)
        overview = schema['properties']['criteria']['properties']['c']['properties']['overview']
        self.assertIn('at most 300 characters', overview['description'])
        invalid = cited_output(self.criteria)
        invalid['criteria']['c']['overview'] = 'x' * 301
        with self.assertRaisesRegex(ValueError, 'at most 300 characters'):
            validate_result(self.criteria, invalid, self.resume, require_evidence=True)

    def test_validation_failure_reports_safe_reason_and_does_not_retry(self):
        invalid = cited_output(self.criteria, quote=1)
        invalid["criteria"]["c"]["detail"]["claims"][0]["quote"] = 999
        response = {**self.response, "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(invalid)}]}]}
        with patch("screening.providers.openai.urlopen", return_value=self.transport(response)) as send:
            with self.assertRaises(ProviderError) as raised:
                screen(self.criteria, self.resume, self.config, "test-key")
        self.assertEqual(send.call_count, 1)
        self.assertEqual(raised.exception.code, "invalid_output")
        self.assertIn("A citation must reference a supplied CV passage number", str(raised.exception))
        self.assertEqual(raised.exception.metadata["response_id"], "resp_test")

    def test_bad_schema_error_preserves_rejected_keyword_without_provider_prose(self):
        error = HTTPError('https://api.openai.com/v1/responses', 400, 'Bad request', {}, io.BytesIO(json.dumps({
            'error': {'code': 'invalid_json_schema', 'param': 'text.format.schema',
                      'message': "In context=('properties', 'overview'), 'minLength' is not permitted. sk-secret-value"}
        }).encode()))
        with patch('screening.providers.openai.urlopen', side_effect=error):
            with self.assertRaises(ProviderError) as raised:
                screen(self.criteria, self.resume, self.config, 'test-key')
        self.assertIn('invalid_json_schema', str(raised.exception))
        self.assertIn('unsupported schema keyword: minLength', str(raised.exception))
        self.assertNotIn('sk-secret-value', str(raised.exception))
        self.assertIn("In context=('properties', 'overview')", str(raised.exception))

    def test_citations_must_match_frozen_resume_and_queued_legacy_prompt_still_runs(self):
        invalid = cited_output(self.criteria)
        invalid["criteria"]["c"]["detail"]["claims"][0]["quote"] = "Invented passage"
        with self.assertRaises(ValueError):
            validate_result(self.criteria, invalid, self.resume, require_evidence=True)
        legacy = {**self.config, "prompt": "resume-screening-v1"}
        response = {**self.response, "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(output(self.criteria))}]}]}
        with patch("screening.providers.openai.urlopen", return_value=self.transport(response)):
            self.assertEqual(screen(self.criteria, self.resume, legacy, "test-key").result["criteria"]["c"]["rationale"], "Measured outcomes.")

    def test_explanation_refresh_locks_each_saved_answer_independently(self):
        criteria = [self.criteria[0], {"id": "other", "revisions": [{"name": "Other", "instruction": "Other", "strict": True}]}]
        original = {"criteria": {"c": {"answer": "Yes"}, "other": {"answer": "Maybe"}}, "score": 4}
        schema = fixed_schema(criteria, original)
        rows = schema["properties"]["criteria"]["properties"]
        self.assertEqual(rows["c"]["properties"]["answer"]["enum"], ["Yes"])
        self.assertEqual(rows["other"]["properties"]["answer"]["enum"], ["Maybe"])
        self.assertEqual(schema["properties"]["score"]["enum"], [4])

    def test_refusal_incomplete_and_invalid_output_are_failures_with_usage(self):
        for response, code in [
            ({**self.response, "status": "incomplete"}, "incomplete_response"),
            ({**self.response, "output": [{"type": "message", "content": [{"type": "refusal", "refusal": "No"}]}]}, "refusal"),
            ({**self.response, "output": [{"type": "message", "content": [{"type": "output_text", "text": "{}"}]}]}, "invalid_output"),
            ({**self.response, "output": []}, "invalid_output"),
        ]:
            with self.subTest(code=code), patch("screening.providers.openai.urlopen", return_value=self.transport(response)):
                with self.assertRaises(ProviderError) as raised:
                    screen(self.criteria, self.resume, self.config, "secret")
                self.assertEqual(raised.exception.code, code)
                self.assertEqual(raised.exception.metadata["usage"]["total_tokens"], 120)

    def test_http_errors_and_timeouts_never_retry_or_echo_provider_messages(self):
        for status, code, expected in [(429, "project_spend_limit_exceeded", "project_spend_limit_exceeded"), (429, "rate_limit_exceeded", "rate_limit"), (401, "bad_key", "authentication"), (503, "server_is_overloaded", "http_503")]:
            error = HTTPError("https://api.openai.com/v1/responses", status, "secret", {"x-request-id": "req_error"}, io.BytesIO(json.dumps({"error": {"code": code, "message": "secret"}}).encode()))
            with self.subTest(status=status), patch("screening.providers.openai.urlopen", side_effect=error) as send:
                with self.assertRaises(ProviderError) as raised:
                    screen(self.criteria, self.resume, self.config, "secret")
                self.assertEqual(raised.exception.code, expected)
                self.assertNotIn("secret", str(raised.exception))
                self.assertEqual(send.call_count, 1)
        for error in [TimeoutError("secret"), URLError("secret")]:
            with patch("screening.providers.openai.urlopen", side_effect=error):
                with self.assertRaises(ProviderError) as raised:
                    screen(self.criteria, self.resume, self.config, "secret")
                self.assertTrue(raised.exception.uncertain)
                self.assertNotIn("secret", str(raised.exception))

    def test_connection_setup_errors_are_specific_and_never_retry_or_expose_details(self):
        for reason, code in [
            (ssl.SSLCertVerificationError(1, 'secret'), 'tls_verification'),
            (socket.gaierror(-2, 'secret'), 'dns_failure'),
            (ConnectionRefusedError(61, 'secret'), 'connection_refused'),
        ]:
            with self.subTest(code=code), patch('screening.providers.openai.urlopen', side_effect=URLError(reason)) as send:
                with self.assertRaises(ProviderError) as raised:
                    screen(self.criteria, self.resume, self.config, 'secret')
                self.assertEqual(raised.exception.code, code)
                self.assertFalse(raised.exception.uncertain)
                self.assertNotIn('secret', str(raised.exception))
                self.assertIn('No request was sent', str(raised.exception))
                self.assertEqual(send.call_count, 1)

    def test_timeout_retains_elapsed_wait_and_received_request_id_without_retry(self):
        for wrapped in (False, True):
            transport = self.transport(self.response)
            transport.read.side_effect = URLError(TimeoutError('secret')) if wrapped else TimeoutError('secret')
            with self.subTest(wrapped=wrapped), patch('screening.providers.openai.urlopen', return_value=transport) as send, patch('screening.providers.openai.time.monotonic', side_effect=[10, 130]):
                with self.assertRaises(ProviderError) as raised:
                    screen(self.criteria, self.resume, self.config, 'secret')
                self.assertEqual(raised.exception.code, 'connection_timeout')
                self.assertTrue(raised.exception.uncertain)
                self.assertIn('120.0 seconds', str(raised.exception))
                self.assertIn('configured wait: 120 seconds', str(raised.exception))
                self.assertNotIn('secret', str(raised.exception))
                self.assertEqual(raised.exception.metadata['request_id'], 'req_test')
                self.assertEqual(send.call_count, 1)

    def test_key_setup_and_environment_precedence(self):
        with TemporaryDirectory() as directory, override_settings(LOCAL_DIR=Path(directory)), patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            with self.assertRaises(ProviderError):
                api_key()
            console = io.StringIO()
            with patch("sys.stdin.isatty", return_value=True), patch("getpass.getpass", return_value="sk-test-local-only"):
                call_command("setup_openai_key", stdout=console)
            self.assertNotIn("sk-test", console.getvalue())
            self.assertEqual((Path(directory) / "openai-api-key").stat().st_mode & 0o777, 0o600)
            self.assertEqual(api_key(), "sk-test-local-only")
            with patch.dict(os.environ, {"OPENAI_API_KEY": "sk-env-only"}):
                self.assertEqual(api_key(), "sk-env-only")

    def test_worker_lock_is_exclusive_and_released_after_failure(self):
        with TemporaryDirectory() as directory, patch.dict(settings.DATABASES["default"], {"NAME": str(Path(directory) / "test.sqlite3")}):
            with worker_lock():
                with self.assertRaises(ValueError), worker_lock():
                    pass
            with worker_lock():
                pass

    def test_noninteractive_key_setup_never_reads_or_echoes_a_key(self):
        with patch("sys.stdin.isatty", return_value=False), patch("getpass.getpass") as prompt:
            with self.assertRaises(CommandError):
                call_command("setup_openai_key")
            prompt.assert_not_called()


@override_settings(DEBUG=False, DEV_AUTO_LOGIN=False, FAKE_PROVIDER_ENABLED=False, SCREENING_PROVIDER="openai", SCREENING_MODEL="gpt-6-sol", SCREENING_REASONING_EFFORT="low", SCREENING_MAX_OUTPUT_TOKENS=4096, SCREENING_TIMEOUT_SECONDS=120)
class WorkerTests(TransactionTestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="owner")
        self.workspace = Workspace.objects.create(owner=user)
        self.client.force_login(user)
        self.criterion = save_criterion(self.workspace, {"name": "Outcomes", "instruction": "Original", "strict": True})
        for i in range(2):
            Resume.objects.create(workspace=self.workspace, source_key=str(i), name=f"Resume {i}", resume_text="Original resume_text")
        self.run, _ = create_run(self.workspace, {"count": 2, "request_id": str(uuid.uuid4())})
        # These worker tests start after the separate formatting prerequisite.
        ResumeFormatJob.objects.filter(pk__in=self.run.items.values('format_job_id')).update(status='completed')

    def response(self, criteria, resume, config, key):
        self.assertFalse(connection.in_atomic_block, "Provider calls must be outside transactions")
        self.assertEqual(config["model"], "gpt-6-sol")
        self.assertEqual(criteria[0]["revisions"][0]["instruction"], "Original")
        self.assertEqual(resume["resume_text"], "Original resume_text")
        return ProviderResponse(validate_result(criteria, output(criteria)), request_id="req_test", response_id="resp_test", model="gpt-6-sol", usage={"total_tokens": 120})

    def test_frozen_queued_run_worker_result_and_reveal_boundary(self):
        self.assertEqual(ModelAttempt.objects.filter(status="pending").count(), 2)
        self.assertEqual(serialize_run(self.run, True)["results"], [None, None])
        self.assertEqual(self.client.get("/api/runs/").status_code, 200)
        save_criterion(self.workspace, {"name": "Changed", "instruction": "Changed", "strict": True, "expected_version": 1}, self.criterion.pk)
        Resume.objects.all().update(resume_text="Changed")
        with override_settings(SCREENING_MODEL="new-model"), patch("screening.worker.openai.screen", side_effect=self.response):
            first = process_next("test-key")
        first.refresh_from_db()
        self.assertEqual(first.status, "completed")
        self.assertEqual(first.usage, {"total_tokens": 120})
        self.assertEqual(first.request_id, "req_test")
        self.assertTrue(first.dispatched_at)
        self.assertEqual(serialize_run(self.run, True)["results"], [None, None])
        item = self.run.items.first()
        submit_judgment(item, {"decision": "Exclude", "score": 1, "notes": "Private blind note"})
        revealed = serialize_run(self.run, True)
        self.assertEqual(revealed["results"][0]["result"]["decision"], "Include")
        self.assertNotIn("Private blind note", json.dumps(self.run.rubric_snapshot))
        with patch("screening.worker.openai.screen", side_effect=self.response) as send:
            process_next("test-key")
            self.assertIsNone(process_next("test-key"))
            self.assertEqual(send.call_count, 1)

    def test_crash_recovery_and_explicit_retry_preserve_attempt_history(self):
        with patch("screening.worker.openai.screen", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                process_next("test-key")
        failed = ModelAttempt.objects.get(status="interrupted")
        # Simulate a hard process kill leaving the other row running.
        ModelAttempt.objects.filter(status="pending").update(status="running")
        self.assertEqual(recover_interrupted(), 1)
        self.assertEqual(ModelAttempt.objects.filter(status="interrupted").count(), 2)
        self.assertIsNone(process_next("test-key"))
        retried = retry_item(failed.run_resume_id)
        self.assertEqual(retried.number, 2)
        with patch("screening.worker.openai.screen", side_effect=self.response):
            self.assertEqual(process_next("test-key").status, "completed")
        failed.refresh_from_db()
        self.assertEqual(failed.status, "interrupted")
        with self.assertRaises(ValueError):
            retry_item(failed.run_resume_id)

    def test_retry_endpoint_queues_only_failed_item_once(self):
        item = self.run.items.first()
        path = f"/api/runs/{self.run.pk}/items/{item.pk}/retry/"
        self.assertEqual(self.client.post(path, {}, content_type="application/json").status_code, 400)
        original = item.attempts.get()
        original.status = "interrupted"
        original.error = "The request may have been processed."
        original.save(update_fields=["status", "error"])
        with patch("screening.worker.openai.screen") as send:
            response = self.client.post(path, {}, content_type="application/json")
            self.assertEqual(response.status_code, 200)
            self.assertIsNone(response.json()["results"][0])  # Blind result stays hidden before human judgment.
            send.assert_not_called()
        self.assertEqual(list(item.attempts.order_by("number").values_list("number", "status")),
                         [(1, "interrupted"), (2, "pending")])
        self.assertEqual(self.client.post(path, {}, content_type="application/json").status_code, 400)
        self.assertEqual(item.attempts.count(), 2)

    def test_spend_limit_stops_command_leaving_remaining_work_pending(self):
        error = ProviderError("project_spend_limit_exceeded", "Spending cap reached")
        with patch("screening.management.commands.run_worker.worker_lock", return_value=nullcontext()), patch("screening.management.commands.run_worker.api_key", return_value="test-key"), patch("screening.worker.openai.screen", side_effect=error) as send:
            with self.assertRaises(CommandError):
                call_command("run_worker", once=True, stdout=io.StringIO())
            self.assertEqual(send.call_count, 1)
        self.assertEqual(ModelAttempt.objects.filter(status="pending").count(), 1)
        self.assertEqual(ModelAttempt.objects.filter(error_code="project_spend_limit_exceeded").count(), 1)

    def test_continuous_worker_survives_failure_and_processes_other_queued_work(self):
        console = io.StringIO()
        error = ProviderError('invalid_output', 'A cited passage did not match.')
        with patch('screening.management.commands.run_worker.api_key', return_value='test-key'), \
                patch('screening.worker.openai.screen', side_effect=[error, self.response(
                    self.run.rubric_snapshot, self.run.items.first().input_snapshot, self.run.settings_snapshot, 'test-key')]) as send, \
                patch('screening.management.commands.run_worker.time.sleep', side_effect=[None, KeyboardInterrupt]):
            call_command('run_worker', run=self.run.pk, stdout=console, stderr=io.StringIO())
        self.assertEqual(send.call_count, 2)
        self.assertEqual(list(ModelAttempt.objects.order_by('run_resume__position').values_list('status', flat=True)),
                         ['failed', 'completed'])
        self.assertEqual(ModelAttempt.objects.count(), 2)  # No automatic retry of the failed request.
        self.assertIn('Worker remains online', console.getvalue())

    def test_ready_screening_precedes_bulk_formatting_but_respects_own_prerequisite(self):
        blocked, ready = list(self.run.items.order_by('position'))
        ResumeFormatJob.objects.filter(pk=blocked.format_job_id).update(status='pending')
        with patch('screening.management.commands.run_worker.api_key', return_value='test-key'), \
                patch('screening.management.commands.run_worker.formatting.process_next') as format_next, \
                patch('screening.worker.openai.screen', side_effect=self.response):
            call_command('run_worker', max_items=1, stdout=io.StringIO())
        format_next.assert_not_called()
        self.assertEqual(blocked.attempts.get().status, 'pending')
        self.assertEqual(ready.attempts.get().status, 'completed')

    def test_retry_command_processes_only_requested_item(self):
        target = self.run.items.last()
        target.attempts.update(status="failed")
        with patch("screening.management.commands.run_worker.worker_lock", return_value=nullcontext()), patch("screening.management.commands.run_worker.api_key", return_value="test-key"), patch("screening.worker.openai.screen", side_effect=self.response) as send:
            call_command("run_worker", retry_item=target.pk, stdout=io.StringIO())
            self.assertEqual(send.call_count, 1)
        self.assertEqual(self.run.items.first().attempts.get().status, "pending")
        self.assertEqual(target.attempts.last().status, "completed")

    def test_missing_key_makes_no_attempt_and_pending_human_submission_works(self):
        with patch("screening.management.commands.run_worker.worker_lock", return_value=nullcontext()), patch("screening.management.commands.run_worker.api_key", side_effect=ProviderError("missing_api_key", "Missing key")), patch("screening.worker.openai.screen") as send:
            with self.assertRaises(CommandError):
                call_command("run_worker", once=True, stdout=io.StringIO())
            send.assert_not_called()
        item = self.run.items.first()
        path = f"/api/runs/{self.run.pk}/items/{item.pk}/judgment/"
        response = self.client.post(path, {"decision": "Include", "score": 3, "notes": "Independent"}, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["results"][0]["status"], "pending")
        self.assertIsNone(HumanJudgment.objects.get().revealed_at)
        self.assertEqual(ModelAttempt.objects.filter(status="pending").count(), 2)
