import copy
import json
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase, override_settings
from screening.models import Workspace, ScreeningRun, HumanJudgment, ModelAttempt, DiscussionMessage
from screening.providers.types import ProviderError
from screening.signal_classifier import CATEGORIES, INSTRUCTIONS, classifier_config, classify, validate_input, validate_probabilities, render_input, preview_input


def sample_input():
    return {"input_version": "resume-signal-input-v1", "target": {
        "id": "sample:note", "run_id": "sample", "item_id": "item", "resume_id": "resume", "source_record": "judgment:notes",
        "source_type": "note", "author": "reviewer", "text": "Clarify actual use.", "original_text": "Clarify actual use.",
        "source_version": {"kind": "original", "review_version": None, "saved_at": None}, "criterion_id": None, "message_id": None,
    }, "context": {"full_resume_passage": {"name": "Resume", "resume_text": "The entire passage."},
                   "rubric_snapshot": [{"id": "deployment", "revisions": [{"instruction": "Require actual use."}]}],
                   "reviewer_judgments": {"overall": {"initial": "Maybe", "final": "Exclude"}},
                   "original_model_assessment": {"decision": "Include"}, "original_conversation": [],
                   "reviewer_highlighted_text": [], "thread": None, "debate_outcome": None}}


def provider_response(value):
    return ({"output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(value)}]}]},
            {"model": "actual-model-version", "request_id": "req_1", "response_id": "resp_1", "usage": {"input_tokens": 100}})


@override_settings(SCREENING_PROVIDER="openai", SCREENING_MODEL="gpt-6-sol", SCREENING_REASONING_EFFORT="low", SCREENING_SIGNAL_TIMEOUT_SECONDS=300)
class SignalClassifierTests(SimpleTestCase):
    def test_signal_timeout_is_independent_validated_and_part_of_signature(self):
        config = classifier_config()
        self.assertEqual(config['timeout_seconds'], 300)
        with override_settings(SCREENING_TIMEOUT_SECONDS=30):
            self.assertEqual(classifier_config()['timeout_seconds'], 300)
        with override_settings(SCREENING_SIGNAL_TIMEOUT_SECONDS='450'):
            changed = classifier_config()
            self.assertEqual(changed['timeout_seconds'], 450)
            self.assertNotEqual(changed['signature'], config['signature'])
        for timeout in ('bad', None, 0, 601):
            with self.subTest(timeout=timeout), override_settings(SCREENING_SIGNAL_TIMEOUT_SECONDS=timeout):
                with self.assertRaises(ValueError):
                    classifier_config()

    def test_thresholds_or_and_metadata_with_one_request(self):
        value = sample_input()
        original = copy.deepcopy(value)
        config = classifier_config()
        with patch("screening.signal_classifier.openai.api_key", return_value="test-key"), patch(
                "screening.signal_classifier.openai.post", return_value=provider_response(dict(zip(CATEGORIES, [0.5, 0.499, 0.9])))) as post:
            result = classify(value, config)
        self.assertEqual(post.call_count, 1)
        self.assertEqual(post.call_args.args[1]['timeout_seconds'], 300)
        payload = post.call_args.args[0]
        self.assertEqual(payload["input"], render_input(original))
        self.assertEqual(result["prompt_snapshot"], preview_input(original, config))
        self.assertEqual(payload["input"], result["prompt_snapshot"]["input_text"])
        self.assertEqual(payload["instructions"], INSTRUCTIONS)
        self.assertFalse(payload["store"])
        self.assertTrue(payload["text"]["format"]["strict"])
        self.assertEqual(result["labels"], dict(zip(CATEGORIES, [True, False, True])))
        self.assertTrue(result["eligible"])
        self.assertEqual(result["model"], "actual-model-version")
        self.assertEqual(result["input_snapshot"], original)
        self.assertEqual(value, original)
        self.assertEqual(len(result["input_sha256"]), 64)
        self.assertTrue(result["processed_at"])

    def test_readable_evidence_preserves_passage_highlights_roles_and_edited_contribution(self):
        value = sample_input()
        value["target"].update(source_type="margin", message_id=3, text="Yes, use that definition.\nKeep ‘actual use’.",
                               original_text="I am unsure.", source_version={"kind": "final_review"})
        value["context"].update(thread=1, debate_outcome="reconciled", original_conversation=[
            {"id": 2, "role": "model", "content": "Require actual use.", "thread": 1,
             "points": [{"claim": "A claim", "quote": "Some evidence"}]},
            {"id": 3, "role": "reviewer", "content": "I am unsure.", "thread": 1}],
            reviewer_highlighted_text=[{"message_id": 3, "text": "entire passage", "source": "resume name / resume_text"}])
        original = copy.deepcopy(value)
        text = preview_input(value, classifier_config())["input_text"]
        self.assertIn("## Reviewer contribution to classify\nYes, use that definition.\nKeep ‘actual use’.", text)
        self.assertIn("## Full resume text\nThe entire passage.", text)
        self.assertIn("Reviewer highlight from message 3 (resume name / resume_text):\nentire passage", text)
        self.assertIn("Message 2 — Screening model\nRequire actual use.", text)
        self.assertIn("Message 3 — Reviewer — original of the contribution being classified\nI am unsure.", text)
        self.assertIn("Original contribution before editing (historical context only)\nI am unsure.", text)
        self.assertIn("Quoted evidence: Some evidence", text)
        self.assertIn("Explicit criterion link: None supplied", text)
        self.assertNotIn('"target":', text)
        self.assertEqual(value, original)

    def test_readable_judgments_keep_missing_separate_from_maybe(self):
        value = sample_input()
        value["context"]["reviewer_judgments"] = {"overall": {
            "initial": "Maybe", "final": None, "target": "Maybe", "provenance": "initial_fallback"}}
        text = render_input(value)
        self.assertIn("Initial reviewer judgment: Maybe", text)
        self.assertIn("Final reviewer judgment or override: Unrecorded", text)
        self.assertIn("Selected reviewer judgment: Maybe", text)
        self.assertIn("Initial judgment used because no later judgment was supplied", text)

    def test_successful_all_no_is_distinct_from_failure_and_empty(self):
        with patch("screening.signal_classifier.openai.api_key", return_value="test-key"), patch(
                "screening.signal_classifier.openai.post", return_value=provider_response(dict.fromkeys(CATEGORIES, 0.1))):
            result = classify(sample_input(), classifier_config())
        self.assertEqual(result["status"], "completed")
        self.assertFalse(result["eligible"])
        self.assertEqual(result["labels"], dict.fromkeys(CATEGORIES, False))
        value = sample_input()
        value["target"]["text"] = " \n "
        with patch("screening.signal_classifier.openai.api_key") as key, patch("screening.signal_classifier.openai.post") as post:
            skipped = classify(value, classifier_config())
        key.assert_not_called()
        post.assert_not_called()
        self.assertIn("## Reviewer contribution to classify\n[EMPTY]", skipped["prompt_snapshot"]["input_text"])
        self.assertEqual(skipped["input_snapshot"]["target"]["text"], " \n ")
        self.assertEqual(skipped["status"], "skipped_empty")
        self.assertIsNone(skipped["labels"])
        self.assertIsNone(skipped["eligible"])

    def test_invalid_probabilities_are_failures_never_coerced(self):
        invalid = [None, [], {}, {**dict.fromkeys(CATEGORIES, 0), "extra": 0}]
        invalid += [dict.fromkeys(CATEGORIES, v) for v in (True, "0.8", -0.1, 1.1, float("nan"), float("inf"))]
        for values in invalid:
            with self.subTest(values=values), patch("screening.signal_classifier.openai.api_key", return_value="test-key"), patch(
                    "screening.signal_classifier.openai.post", return_value=provider_response(values)):
                result = classify(sample_input(), classifier_config())
                self.assertEqual(result["status"], "failed")
                self.assertEqual(result["error"]["code"], "invalid_output")
                self.assertIsNone(result["eligible"])
                self.assertIsNone(result["labels"])
        self.assertEqual(validate_probabilities(dict.fromkeys(CATEGORIES, 1)), dict.fromkeys(CATEGORIES, 1))

    def test_provider_failure_refusal_and_incomplete_are_not_exclusions(self):
        for code in ("incomplete_response", "connection_uncertain", "rate_limit", "authentication"):
            with self.subTest(code=code), patch("screening.signal_classifier.openai.api_key", return_value="test-key"), patch(
                    "screening.signal_classifier.openai.post", side_effect=ProviderError(code, "Safe failure", uncertain=True, metadata={"request_id": "req_failed"})) as post:
                result = classify(sample_input(), classifier_config())
                self.assertEqual(result["status"], "failed")
                self.assertIsNone(result["eligible"])
                self.assertTrue(result["error"]["uncertain"])
                self.assertEqual(post.call_count, 1)
                self.assertEqual(result["request_id"], "req_failed")
        refusal = {"output": [{"type": "message", "content": [{"type": "refusal", "refusal": "No"}]}]}
        with patch("screening.signal_classifier.openai.api_key", return_value="test-key"), patch(
                "screening.signal_classifier.openai.post", return_value=(refusal, {})):
            result = classify(sample_input(), classifier_config())
        self.assertEqual(result["error"]["code"], "refusal")
        self.assertIsNone(result["probability_yes"])

    def test_fingerprint_tracks_context_and_version_and_config(self):
        value = sample_input()
        value["target"]["text"] = ""
        config = classifier_config()
        first = classify(value, config)["input_sha256"]
        value["context"]["full_resume_passage"]["resume_text"] += " More text."
        second = classify(value, config)["input_sha256"]
        self.assertNotEqual(first, second)
        value["target"]["source_version"]["kind"] = "final_review"
        self.assertNotEqual(second, classify(value, config)["input_sha256"])
        with override_settings(SCREENING_MODEL="another-model"):
            self.assertNotEqual(config["signature"], classifier_config()["signature"])

    def test_input_requires_full_passage_and_reviewer_target_with_thread_boundaries(self):
        for patch_value in ({"author": "model"}, {"source_type": []}, {"source_version": {"kind": []}}, {"text": 123}):
            value = sample_input()
            value["target"].update(patch_value)
            with self.subTest(patch_value=patch_value), self.assertRaises(ValueError):
                validate_input(value)
        value = sample_input()
        del value["context"]["full_resume_passage"]["resume_text"]
        with self.assertRaises(ValueError):
            validate_input(value)
        value = sample_input()
        value["target"].update(source_type="margin", message_id=1)
        value["context"].update(thread=1, original_conversation=[{"id": 1, "role": "reviewer", "content": "Yes", "thread": 2}])
        with self.assertRaises(ValueError):
            validate_input(value)
        value["context"]["original_conversation"][0]["thread"] = 1
        self.assertEqual(validate_input(value), value)


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=False, SCREENING_PROVIDER="openai")
class SignalEndpointTests(TestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user(username="signal-owner")
        Workspace.objects.create(owner=owner)
        self.client = Client(enforce_csrf_checks=True, HTTP_HOST="127.0.0.1:8001")
        self.client.force_login(owner)
        self.token = self.client.get("/api/session/").json()["csrfToken"]
        self.url = "/api/dev/signals/"
        self.config = classifier_config()

    def send(self, **headers):
        return self.client.post(self.url, {"input": sample_input(), "classifier_signature": self.config["signature"]},
                                content_type="application/json", HTTP_X_CSRFTOKEN=self.token, **headers)

    def test_get_exposes_prompt_and_config_without_inference_or_key(self):
        with patch("screening.signal_views.openai.api_key", return_value="secret"), patch("screening.signal_classifier.openai.post") as post:
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["ready"])
        self.assertEqual(response.json()["instructions"], INSTRUCTIONS)
        self.assertNotIn("secret", response.content.decode())
        post.assert_not_called()

    def test_preview_needs_no_credentials_or_inference_and_matches_actual_request(self):
        data = {"input": sample_input(), "classifier_signature": self.config["signature"], "action": "preview"}
        with patch("screening.signal_classifier.openai.api_key") as key, patch("screening.signal_classifier.openai.post") as post:
            response = self.client.post(self.url, data, content_type="application/json", HTTP_X_CSRFTOKEN=self.token)
        self.assertEqual(response.status_code, 200)
        key.assert_not_called()
        post.assert_not_called()
        preview = response.json()
        with patch("screening.signal_classifier.openai.api_key", return_value="test-key"), patch(
                "screening.signal_classifier.openai.post", return_value=provider_response(dict.fromkeys(CATEGORIES, 0.8))) as post:
            result = self.send().json()
        self.assertEqual(preview["input_text"], post.call_args.args[0]["input"])
        self.assertEqual(preview["instructions"], post.call_args.args[0]["instructions"])
        self.assertEqual(preview, result["prompt_snapshot"])

    def test_explicit_post_returns_results_without_writing_pilot_records(self):
        models = (ScreeningRun, HumanJudgment, ModelAttempt, DiscussionMessage)
        before = [m.objects.count() for m in models]
        with patch("screening.signal_classifier.openai.api_key", return_value="test-key"), patch(
                "screening.signal_classifier.openai.post", return_value=provider_response(dict.fromkeys(CATEGORIES, 0.8))):
            response = self.send()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "completed")
        self.assertEqual(before, [m.objects.count() for m in models])
        self.assertIn("no-store", response["Cache-Control"])

    def test_csrf_local_development_and_authentication_boundaries(self):
        with patch("screening.signal_classifier.openai.post") as post:
            self.assertEqual(self.client.post(self.url, {}, content_type="application/json").status_code, 403)
            for headers in ({"REMOTE_ADDR": "192.0.2.1"}, {"HTTP_X_FORWARDED_FOR": "127.0.0.1"}):
                self.assertEqual(self.send(**headers).status_code, 403)
            with override_settings(DEBUG=False):
                self.assertEqual(self.send().status_code, 403)
            self.client.logout()
            self.assertEqual(self.client.get(self.url).status_code, 401)
            post.assert_not_called()

    def test_configuration_change_requires_explicit_refresh(self):
        with override_settings(SCREENING_MODEL="changed-model"), patch("screening.signal_classifier.openai.post") as post:
            self.assertEqual(self.send().status_code, 409)
            post.assert_not_called()

    def test_missing_key_is_reported_without_request(self):
        with patch("screening.signal_views.openai.api_key", side_effect=ProviderError("missing_api_key", "Configure a key.")), patch("screening.signal_classifier.openai.post") as post:
            self.assertFalse(self.client.get(self.url).json()["ready"])
            result = self.send().json()
            self.assertEqual(result["status"], "failed")
            self.assertIsNone(result["eligible"])
            post.assert_not_called()
