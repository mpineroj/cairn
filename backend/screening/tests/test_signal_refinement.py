import copy
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TestCase, override_settings
from screening.models import Workspace, ScreeningRun, HumanJudgment, ModelAttempt, DiscussionMessage, CriterionRevision
from screening.providers.types import ProviderError
from screening.signal_refinement import INPUT_VERSION, refinement_config, preview_input, refine, validate_input


def sample_input():
    return {"input_version": INPUT_VERSION, "objective": "Screen production experience.",
            "allowed_changes": "Clarify instructions.", "additional_instructions": "", "pilot": {
                "id": "pilot-1", "created": "2026-10-30", "total": 2, "settings": {"model": "screening-model"},
                "criteria": [{"id": "production", "revisions": [{"version": 1, "name": "Production", "instruction": "Require production experience.", "strict": True}]}],
                "items": [{"id": "item-1", "resume": {"resume_text": "Full first resume. Highlight this."}},
                          {"id": "item-2", "resume": {"resume_text": "Full second resume."}}],
                "judgments": [{"decision": "Maybe", "overall_override": "Exclude", "notes": "Read Tuesday.", "criterion_judgments": {"production": "Maybe"}, "overrides": {},
                               "initial_comments": [{"content": "Initial comment", "quotes": ["Highlight this."]}]},
                              {"decision": "Include", "notes": "Second reviewer note."}],
                "results": [{"result": {"decision": "Include", "rationale": "Original model rationale"}}, None],
                "discussions": [{"margin": {"outcome": "dissent", "finished_at": None, "messages": [
                    {"id": 1, "thread": 1, "role": "reviewer", "content": "Original question", "quotes": ["Highlight this."], "understand_reply": {"response": {"text": "Model explanation"}, "alternative": {"text": "Model alternative"}}},
                    {"id": 2, "thread": 2, "role": "model", "content": "Unendorsed suggestion"},
                ]}}, None],
                "adjustment": {"version": 2, "criteria": [{"id": "production", "instruction": "Latest manually edited rule."}], "resumes": [
                    {"id": "item-1", "notes": "Latest saved note", "feedback": {}, "messages": {"margin:1": ""}},
                ]},
            }}


def response(text="## Proposed rubric\nKeep the production criterion."):
    return ({"output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]},
            {"request_id": "req_test", "model": "returned-model", "usage": {"input_tokens": 400}})


@override_settings(SCREENING_PROVIDER="openai", SCREENING_MODEL="test-model")
class RefinementTests(SimpleTestCase):
    def test_final_reflection_is_in_direct_refinement_preview(self):
        value = sample_input()
        value["pilot"]["adjustment"]["reflection"] = "Separate direct from adjacent experience."
        prompt = preview_input(value, refinement_config())
        self.assertIn("Separate direct from adjacent experience.", prompt["input_text"])

    def test_prompt_requests_declarative_criterion_not_model_commands(self):
        prompt = preview_input(sample_input(), refinement_config())
        instructions = prompt["instructions"]
        self.assertEqual(prompt["prompt_version"], "pilot-direct-refinement-v5")
        self.assertIn("self-contained rubric standard", instructions)
        self.assertIn("Use declarative criterion language", instructions)
        self.assertIn("Do not address the screening model or reviewer with commands", instructions)
        self.assertIn("After: full criterion", instructions)
        self.assertIn("Preserve the original wording in Before", instructions)

    def test_pilot_context_explains_relevant_evidence_without_operational_settings(self):
        value = sample_input()
        value["pilot"]["settings"].update(provider="openai", reasoning_effort="low", max_output_tokens=4096, timeout_seconds=120, prompt="resume-screening-v2")
        prompt = preview_input(value, refinement_config())
        text = prompt["input_text"]
        self.assertIn("## About this pilot\nThis pilot contains 2 resumes.", text)
        self.assertIn("original screening model was screening-model", text)
        self.assertIn("AI-authored context, not human judgments", text)
        for removed in ("## Pilot metadata", "Max output tokens", "Reasoning effort", "Timeout seconds", "2026-10-30", "resume-screening-v2"):
            self.assertNotIn(removed, text)
        self.assertEqual(value["pilot"]["settings"]["max_output_tokens"], 4096)
        value["pilot"]["settings"]["provider"] = "fake"
        self.assertIn("AI assessments in this sample are simulated", preview_input(value, refinement_config())["input_text"])

    def test_full_archive_is_readable_unfiltered_and_preserves_versions_and_roles(self):
        value = sample_input()
        original = copy.deepcopy(value)
        with patch("screening.signal_refinement.openai.post") as post:
            prompt = preview_input(value, refinement_config())
        post.assert_not_called()
        text = prompt["input_text"]
        for fragment in ("Full first resume.", "Full second resume.", "Read Tuesday.", "Initial comment", "Original question", "Latest saved note", "Original model rationale", "Model explanation", "Model alternative", "Unendorsed suggestion", "Second reviewer note."):
            self.assertIn(fragment, text)
        self.assertIn("Highlighted text (repeated from source):", text)
        self.assertIn("item-1:margin:1 — HUMAN REVIEWER — thread 1", text)
        self.assertIn("item-1:margin:2 — AI MODEL — thread 2", text)
        self.assertIn("AI MODEL structured reply", text)
        self.assertIn("Current message version:\nSupplied final-review copy", text)
        self.assertIn("Current message:\n[EMPTY]", text)
        self.assertIn("Latest manually edited rule.", text)
        self.assertIn("Require production experience.", text)
        self.assertIn("Initial overall human judgment:\nMaybe", text)
        self.assertIn("Latest human criterion overrides:\n[EMPTY]", text)
        self.assertIn("Model overall decision:\nInclude", text)
        self.assertNotIn('"pilot":', text)
        self.assertEqual(value, original)

    def test_request_uses_exact_preview_and_keeps_snapshot_without_mutation(self):
        value = sample_input()
        original = copy.deepcopy(value)
        config = refinement_config()
        preview = preview_input(value, config)
        with patch("screening.signal_refinement.openai.api_key", return_value="secret"), patch("screening.signal_refinement.openai.post", return_value=response()) as post:
            result = refine(value, config)
        post.assert_called_once()
        payload = post.call_args.args[0]
        self.assertEqual(payload["input"], preview["input_text"])
        self.assertEqual(payload["instructions"], preview["instructions"])
        self.assertFalse(payload["store"])
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["prompt_snapshot"], preview)
        self.assertEqual(result["input_snapshot"], original)
        self.assertEqual(result["model"], "returned-model")
        self.assertEqual(value, original)

    def test_empty_feedback_still_refines_structured_judgments(self):
        value = sample_input()
        value["pilot"]["judgments"] = [{"decision": "Include", "notes": ""}, {"decision": "Maybe", "notes": ""}]
        value["pilot"]["discussions"] = []
        value["pilot"]["adjustment"] = None
        with patch("screening.signal_refinement.openai.api_key", return_value="secret"), patch("screening.signal_refinement.openai.post", return_value=response()) as post:
            result = refine(value, refinement_config())
        post.assert_called_once()
        self.assertEqual(result["status"], "completed")

    def test_failures_refusals_and_malformed_output_never_become_proposals_or_retry(self):
        for code in ("connection_uncertain", "incomplete_response", "rate_limit"):
            with self.subTest(code=code), patch("screening.signal_refinement.openai.api_key", return_value="secret"), patch("screening.signal_refinement.openai.post", side_effect=ProviderError(code, "Safe failure", uncertain=True)) as post:
                result = refine(sample_input(), refinement_config())
                self.assertEqual(result["status"], "failed")
                self.assertIsNone(result["output_text"])
                self.assertTrue(result["error"]["uncertain"])
                post.assert_called_once()
        for model_response, code in (({}, "invalid_output"), (response("")[0], "invalid_output"),
                                     ({"output": [{"type": "message", "content": [{"type": "refusal"}]}]}, "refusal")):
            with self.subTest(code=code), patch("screening.signal_refinement.openai.api_key", return_value="secret"), patch("screening.signal_refinement.openai.post", return_value=(model_response, {})):
                result = refine(sample_input(), refinement_config())
                self.assertEqual(result["error"]["code"], code)
                self.assertIsNone(result["output_text"])

    def test_invalid_or_oversized_archives_fail_before_inference(self):
        variants = []
        missing_text = sample_input(); del missing_text["pilot"]["items"][0]["resume"]["resume_text"]; variants.append(missing_text)
        misaligned = sample_input(); misaligned["pilot"]["judgments"].pop(); variants.append(misaligned)
        too_large = sample_input(); too_large["pilot"]["items"][0]["resume"]["resume_text"] = "x" * 2000001; variants.append(too_large)
        wrong_role = sample_input(); wrong_role["pilot"]["discussions"][0]["margin"]["messages"][0]["role"] = "unknown"; variants.append(wrong_role)
        for value in variants:
            with self.assertRaises(ValueError), patch("screening.signal_refinement.openai.post") as post:
                validate_input(value)
            post.assert_not_called()

    def test_signature_and_hash_track_model_prompt_and_full_pilot(self):
        config = refinement_config()
        value = sample_input()
        before = preview_input(value, config)["input_sha256"]
        value["pilot"]["items"][1]["resume"]["resume_text"] += " More context."
        self.assertNotEqual(before, preview_input(value, config)["input_sha256"])
        with override_settings(SCREENING_MODEL="other-model"):
            self.assertNotEqual(config["signature"], refinement_config()["signature"])


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=False, SCREENING_PROVIDER="openai")
class RefinementEndpointTests(TestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user(username="refinement-owner")
        Workspace.objects.create(owner=owner)
        self.client = Client(enforce_csrf_checks=True, HTTP_HOST="127.0.0.1:8001")
        self.client.force_login(owner)
        self.token = self.client.get("/api/session/").json()["csrfToken"]
        self.data = {"mode": "refinement", "action": "refine", "input": sample_input(), "refinement_signature": refinement_config()["signature"]}

    def send(self, **headers):
        return self.client.post("/api/dev/signals/", self.data, content_type="application/json", HTTP_X_CSRFTOKEN=self.token, **headers)

    def test_config_and_preview_are_free_and_run_never_writes_pilot_or_rubric(self):
        with patch("screening.signal_refinement.openai.api_key", return_value="secret"), patch("screening.signal_refinement.openai.post") as post:
            config = self.client.get("/api/dev/signals/?mode=refinement")
            self.assertTrue(config.json()["ready"])
            self.assertNotIn("secret", config.content.decode())
            self.data["action"] = "preview"
            preview = self.send()
            self.assertEqual(preview.status_code, 200)
            post.assert_not_called()
        models = (ScreeningRun, HumanJudgment, ModelAttempt, DiscussionMessage, CriterionRevision)
        counts = [m.objects.count() for m in models]
        self.data["action"] = "refine"
        with patch("screening.signal_refinement.openai.api_key", return_value="secret"), patch("screening.signal_refinement.openai.post", return_value=response()):
            result = self.send()
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["prompt_snapshot"], preview.json())
        self.assertEqual(result.json()["status"], "completed")
        self.assertEqual([m.objects.count() for m in models], counts)
        self.assertIn("no-store", result["Cache-Control"])

    def test_local_authentication_csrf_signature_and_explicit_action_boundaries(self):
        with patch("screening.signal_refinement.openai.post") as post:
            self.assertEqual(self.client.post("/api/dev/signals/", self.data, content_type="application/json").status_code, 403)
            self.assertEqual(self.send(REMOTE_ADDR="192.0.2.1").status_code, 403)
            with override_settings(DEBUG=False):
                self.assertEqual(self.send().status_code, 403)
            with override_settings(SCREENING_MODEL="changed"):
                self.assertEqual(self.send().status_code, 409)
            del self.data["action"]
            self.assertEqual(self.send().status_code, 400)
            self.client.logout()
            self.assertEqual(self.client.get("/api/dev/signals/?mode=refinement").status_code, 401)
            post.assert_not_called()
