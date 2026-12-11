import json
import uuid
from unittest.mock import MagicMock, patch
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from screening import fake_provider
from screening.models import Discussion, DiscussionMessage, ModelAttempt, Resume, ResumeFormatJob, Workspace
from screening.providers import run_settings
from screening.prompts import CONVERSATION_PROMPT_VERSION, build_discussion_input, in_resume
from screening.providers.openai import defend
from screening.providers.types import ProviderError, ProviderResponse
from screening.services import save_criterion
from screening.understand import reply_points


@override_settings(SCREENING_PROVIDER="openai", SCREENING_MODEL="gpt-6-sol", SCREENING_REASONING_EFFORT="low", SCREENING_MAX_OUTPUT_TOKENS=4096, SCREENING_TIMEOUT_SECONDS=120)
class DefenseAdapterTests(SimpleTestCase):
    def test_formatted_passages_are_selectable_and_used_for_margin_citations(self):
        resume = {"resume_text": "Original extraction with other wording.",
                  "resume_html": "<h2>Experience</h2><p>Built <strong>Python systems</strong> for a team.</p>"}
        self.assertTrue(in_resume("Built Python systems", resume))
        self.assertFalse(in_resume("Invented experience", resume))
        criteria = [{"id": "c", "revisions": [{"name": "Experience"}]}]
        result = {"decision": "Include", "score": 4, "rationale": "Yes", "criteria": {"c": {"answer": "Yes", "rationale": "Yes"}}}
        context = json.loads(build_discussion_input(criteria, resume, result, [], "margin")[0]["content"])
        self.assertIn("Built Python systems", context["resume"]["resume_text"])
        self.assertNotIn("Original extraction", context["resume"]["resume_text"])

    def test_request_contains_only_judgment_resume_and_conversation(self):
        criteria = [{"id": "c", "revisions": [{"name": "Outcomes", "instruction": "SECRET INSTRUCTION", "strict": True}]}]
        resume = {"name": "Resume", "resume_text": "Evidence", "authors": "DO NOT SEND"}
        result = {"decision": "Include", "score": 4, "rationale": "Overall.", "criteria": {"c": {"answer": "Yes", "rationale": "Measured."}}}
        messages = [{"role": "reviewer", "content": "There is no baseline.", "quotes": ["Evidence", "Resume"]}]
        from .test_understand import explanation
        second_opinion = explanation()
        transport = MagicMock()
        transport.__enter__.return_value = transport
        transport.headers = {"x-request-id": "req_test"}
        transport.read.return_value = json.dumps({"id": "resp_1", "model": "gpt-6-sol", "status": "completed", "usage": {},
            "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(second_opinion)}]}]}).encode()
        with patch("screening.providers.openai.urlopen", return_value=transport) as send:
            response = defend(criteria, resume, result, messages, run_settings(), "test-key", "margin")
        self.assertEqual(response.result, {"points": reply_points(second_opinion), "understand_reply": second_opinion})
        transport.read.return_value = json.dumps({"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps({"points": []})}]}]}).encode()
        with patch("screening.providers.openai.urlopen", return_value=transport), self.assertRaises(ProviderError):
            defend(criteria, resume, result, messages, run_settings(), "test-key", "margin")
        payload = json.loads(send.call_args.args[0].data)
        sent = json.dumps(payload["input"])
        self.assertNotIn("SECRET INSTRUCTION", sent)
        self.assertNotIn("DO NOT SEND", sent)
        self.assertEqual(payload["text"]["format"]["name"], "second_opinion")
        self.assertEqual(payload["text"]["format"]["schema"]["properties"]["questions"]["maxItems"], 1)
        self.assertIn("second opinion", payload["instructions"])
        self.assertIn("Do not refer to yourself as the machine", payload["instructions"])
        collaborative = explanation()
        transport.read.return_value = json.dumps({"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(collaborative)}]}]}).encode()
        with patch("screening.providers.openai.urlopen", return_value=transport) as chat:
            self.assertEqual(defend(criteria, resume, result, [{**messages[0], "criterion_ids": ["c"]}], run_settings(), "test-key", "conversation").result,
                             {"points": reply_points(collaborative), "understand_reply": collaborative})
        chat_payload = json.loads(chat.call_args.args[0].data)
        self.assertEqual(chat_payload["text"]["format"]["name"], "research_partner")
        self.assertIn("collaborative research partner", chat_payload["instructions"])
        self.assertEqual(json.loads(chat_payload["input"][0]["content"])["discussion_view"], "rubric")
        collaborative["alternative"]["citations"] = ["Invented passage"]
        transport.read.return_value = json.dumps({"status": "completed", "output": [{"type": "message", "content": [{"type": "output_text", "text": json.dumps(collaborative)}]}]}).encode()
        with patch("screening.providers.openai.urlopen", return_value=transport), self.assertRaises(ProviderError):
            defend(criteria, resume, result, [{**messages[0], "criterion_ids": ["c"]}], run_settings(), "test-key", "conversation")
        context = json.loads(payload["input"][0]["content"])
        self.assertEqual(context["your_judgment"]["criteria"], [{"name": "Outcomes", "answer": "Yes", "rationale": "Measured."}])
        self.assertEqual(payload["input"][1], {"role": "user", "content": 'Passage: "Evidence"\nPassage: "Resume"\nObjection: There is no baseline.'})
        rubric_turn = [{"role": "reviewer", "content": "Does this meet the criterion?", "criterion_ids": ["c"]}]
        self.assertEqual(json.loads(build_discussion_input(criteria, resume, result, rubric_turn)[0]["content"])["discussion_view"], "rubric")
        threaded = [{"role": "reviewer", "content": "A.", "quotes": ["Evidence"], "thread": 1}, {"role": "model", "content": "B.", "quotes": [], "thread": 1},
                    {"role": "reviewer", "content": "C.", "quotes": [], "thread": 1}]
        turns = build_discussion_input(criteria, resume, result, threaded)
        self.assertEqual([t["content"] for t in turns[1:]], ['Passage: "Evidence"\nObjection 1: A.', "B.", "Continuing objection 1: C."])


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=False, FAKE_PROVIDER_ENABLED=True, SCREENING_PROVIDER="fake")
class DiscussionWorkflowTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username="dev")
        workspace = Workspace.objects.create(owner=user)
        self.client.force_login(user)
        self.criterion = save_criterion(workspace, {"name": "Outcomes", "instruction": "Instruction", "strict": True})
        Resume.objects.create(workspace=workspace, source_key="1", name="Resume", resume_text="Outcomes were measured\nover two   years.")
        run = self.post("/api/runs/", {"count": 1, "request_id": str(uuid.uuid4())}).json()
        self.item = f'/api/runs/{run["id"]}/items/{run["items"][0]["id"]}/'

    def post(self, path, data):
        return self.client.post(path, data, content_type="application/json")

    def reveal(self):
        self.post(self.item + "judgment/", {"decision": "Include", "score": 4, "notes": ""})

    def test_initial_comments_persist_before_reveal_and_receive_selected_ai_response(self):
        comments = [{"content": "The outcome claim needs a baseline.", "quotes": ["Outcomes were measured"], "criterion_ids": []},
                    {"content": "Check the two year period.", "quotes": ["two   years"], "criterion_ids": []}]
        payload = {"decision": "Include", "score": 4, "notes": "", "initial_comments": comments}
        saved = self.post(self.item + "judgment/", payload).json()
        self.assertEqual(saved["judgments"][0]["initial_comments"], comments)
        self.assertEqual([(m["role"], m["thread"]) for m in saved["discussions"][0]["margin"]["messages"]],
                         [("reviewer", 1), ("reviewer", 2)])
        self.assertEqual(DiscussionMessage.objects.count(), 2)
        self.assertEqual(self.post(self.item + "judgment/", payload).status_code, 200)
        self.assertEqual(DiscussionMessage.objects.count(), 2)
        with patch("screening.discussions.fake_provider.defend", wraps=fake_provider.defend) as defend:
            response = self.post(self.item + "discussion/margin/messages/", {"respond_to_thread": 2})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([m["content"] for m in defend.call_args.args[1]], ["Check the two year period."])
        self.assertTrue(defend.call_args.args[1][0]["initial"])
        messages = response.json()["discussions"][0]["margin"]["messages"]
        self.assertEqual([(m["role"], m["thread"]) for m in messages],
                         [("reviewer", 1), ("reviewer", 2), ("model", 2)])
        self.assertEqual([m["phase"] for m in messages], ["initial", "initial", "discussion"])
        self.assertEqual(self.post(self.item + "discussion/margin/messages/", {"respond_to_thread": 2}).status_code, 400)
        self.assertEqual(self.post(self.item + "discussion/margin/messages/", {"respond_to_thread": 3}).status_code, 400)
        ModelAttempt.objects.update(status="pending", result={})
        pending = self.client.get(self.item.split("items/")[0]).json()
        self.assertEqual(pending["results"][0]["status"], "pending")
        self.assertEqual([m["role"] for m in pending["discussions"][0]["margin"]["messages"]], ["reviewer", "reviewer"])

    def test_initial_comments_validate_passages_and_stay_blind(self):
        payload = {"decision": "Include", "score": 4, "initial_comments": [
            {"content": "Look closely.", "quotes": ["Invented passage"], "criterion_ids": []}]}
        self.assertEqual(self.post(self.item + "judgment/", payload).status_code, 400)
        self.assertFalse(Discussion.objects.exists())
        payload["initial_comments"][0]["quotes"] = ["Outcomes"]
        ModelAttempt.objects.update(status="pending", result={})
        saved = self.post(self.item + "judgment/", payload).json()
        self.assertEqual(saved["results"][0]["status"], "pending")
        self.assertEqual(saved["discussions"][0]["margin"]["messages"][0]["content"], "Look closely.")
        self.assertEqual(self.post(self.item + "discussion/margin/messages/", {"respond_to_thread": 1}).status_code, 409)

    def test_debate_requires_reveal_then_finishes_with_one_recorded_outcome(self):
        self.assertEqual(self.post(self.item + "discussion/margin/messages/", {"content": "Why?"}).status_code, 409)
        self.reveal()
        self.assertEqual(self.post(self.item + "discussion/margin/finish/", {"outcome": "dissent"}).status_code, 400)
        self.assertEqual(self.post(self.item + "discussion/margin/messages/", {"content": "  "}).status_code, 400)
        run = self.post(self.item + "discussion/margin/messages/", {"content": "There is no baseline."}).json()
        messages = run["discussions"][0]["margin"]["messages"]
        self.assertEqual([m["role"] for m in messages], ["reviewer", "model"])
        self.assertIn("Simulated explanation", messages[1]["content"])
        self.assertEqual(messages[1]["quotes"], ["Outcomes were measured over two years."])
        self.assertEqual(messages[1]["understand_reply"]["kind"], "explanation")
        self.assertEqual(messages[1]["understand_reply"]["alternative"]["text"], "")
        self.assertEqual(len(messages[1]["understand_reply"]["questions"]), 1)
        self.assertEqual(messages[1]["points"][0]["claim"], messages[1]["understand_reply"]["response"]["text"])
        self.assertIsNone(run["discussions"][0]["margin"]["outcome"])
        for outcome in [None, "", "agreed", ["dissent"]]:
            self.assertEqual(self.post(self.item + "discussion/margin/finish/", {"outcome": outcome}).status_code, 400)
        debate = self.post(self.item + "discussion/margin/finish/", {"outcome": "reconciled"}).json()["discussions"][0]["margin"]
        self.assertEqual(debate["outcome"], "reconciled")
        self.assertIsNotNone(debate["finished_at"])
        self.assertEqual(len(debate["messages"]), 2)
        self.assertEqual(self.post(self.item + "discussion/margin/finish/", {"outcome": "reconciled"}).status_code, 200)
        self.assertEqual(self.post(self.item + "discussion/margin/finish/", {"outcome": "model_conceded"}).status_code, 409)
        self.assertEqual(self.post(self.item + "discussion/margin/messages/", {"content": "More"}).status_code, 409)

    def test_objection_passage_must_come_from_the_resume(self):
        self.reveal()
        for quotes in [["invented passage"], ["Outcomes", "invented passage"], "Outcomes", [""], ["Outcomes"] * 11]:
            self.assertEqual(self.post(self.item + "discussion/margin/messages/", {"content": "No.", "quotes": quotes}).status_code, 400)
        run = self.post(self.item + "discussion/margin/messages/", {"content": "Too short.", "quotes": ["measured over two years", "Outcomes"]}).json()
        self.assertEqual(run["discussions"][0]["margin"]["messages"][0]["quotes"], ["measured over two years", "Outcomes"])

    def test_replies_continue_an_existing_note(self):
        self.reveal()
        self.post(self.item + "discussion/margin/messages/", {"content": "First.", "quotes": ["Outcomes"]})
        self.post(self.item + "discussion/margin/messages/", {"content": "Second."})
        for data in [{"content": "Reply.", "thread": 3}, {"content": "Reply.", "thread": "1"}, {"content": "Reply.", "thread": 1, "quotes": ["Outcomes"]}]:
            self.assertEqual(self.post(self.item + "discussion/margin/messages/", data).status_code, 400)
        with patch("screening.discussions.fake_provider.defend", return_value=[{"claim": "Still holds.", "quote": ""}]) as send:
            run = self.post(self.item + "discussion/margin/messages/", {"content": "Reply.", "thread": 1}).json()
        self.assertEqual([(m["role"], m["thread"]) for m in run["discussions"][0]["margin"]["messages"]],
                         [("reviewer", 1), ("model", 1), ("reviewer", 2), ("model", 2), ("reviewer", 1), ("model", 1)])
        self.assertEqual(send.call_args.args[1][-1], {"role": "reviewer", "content": "Reply.", "quotes": [], "criterion_ids": [], "thread": 1})

    def test_conversation_and_margin_debates_are_separate(self):
        self.reveal()
        self.assertEqual(self.post(self.item + "discussion/chat/messages/", {"content": "Why?"}).status_code, 404)
        for data in [{"content": "Why?", "thread": 1}]:
            self.assertEqual(self.post(self.item + "discussion/conversation/messages/", data).status_code, 400)
        self.post(self.item + "discussion/margin/messages/", {"content": "Margin.", "quotes": ["Outcomes"]})
        with patch("screening.discussions.fake_provider.defend", wraps=fake_provider.defend) as send:
            run = self.post(self.item + "discussion/conversation/messages/", {"content": "Chat."}).json()
            self.post(self.item + "discussion/conversation/messages/", {"content": "Again."})
        self.assertEqual([{key: value for key, value in message.items() if key in ("role", "content", "quotes", "criterion_ids", "thread")} for message in send.call_args.args[1]], [{"role": "reviewer", "content": "Chat.", "quotes": [], "criterion_ids": [], "thread": None},
            {"role": "model", "content": send.call_args.args[1][1]["content"], "quotes": ["Outcomes were measured over two years."], "criterion_ids": [], "thread": None},
            {"role": "reviewer", "content": "Again.", "quotes": [], "criterion_ids": [], "thread": None}])
        self.assertEqual(send.call_args.args[3], "conversation")
        chat, margin = run["discussions"][0]["conversation"], run["discussions"][0]["margin"]
        self.assertEqual([m["content"] for m in margin["messages"]][0], "Margin.")
        self.assertEqual(chat["messages"][0]["content"], "Chat.")
        self.assertTrue(chat["messages"][1]["content"].startswith("Simulated explanation"))
        self.assertEqual(chat["messages"][1]["understand_reply"]["kind"], "explanation")
        self.assertEqual(len(chat["messages"][1]["points"]), 3)
        self.assertEqual(chat["messages"][1]["quotes"], ["Outcomes were measured over two years."])
        self.assertEqual(Discussion.objects.get(mode="conversation").prompt_version, CONVERSATION_PROMPT_VERSION)
        self.assertEqual(Discussion.objects.get(mode="margin").prompt_version, "resume-second-opinion-v5")
        run = self.post(self.item + "discussion/conversation/finish/", {"outcome": "dissent"}).json()
        self.assertEqual(run["discussions"][0]["conversation"]["outcome"], "dissent")
        self.assertIsNone(run["discussions"][0]["margin"]["finished_at"])
        self.assertEqual(self.post(self.item + "discussion/margin/messages/", {"content": "Still open."}).status_code, 200)

    def test_rubric_and_understand_use_separate_model_histories(self):
        self.reveal()
        criterion_id = str(self.criterion.pk)
        contexts = []
        with patch("screening.discussions.fake_provider.defend", wraps=fake_provider.defend) as send:
            self.post(self.item + "discussion/conversation/messages/", {"content": "Rubric question", "criterion_ids": [criterion_id]})
            contexts.append(send.call_args.args[1])
            self.post(self.item + "discussion/conversation/messages/", {"content": "Understand question"})
            contexts.append(send.call_args.args[1])
            self.post(self.item + "discussion/conversation/messages/", {"content": "Rubric followup", "criterion_ids": [criterion_id]})
            contexts.append(send.call_args.args[1])
        self.assertEqual([message["content"] for message in contexts[0]], ["Rubric question"])
        self.assertEqual([message["content"] for message in contexts[1]], ["Understand question"])
        self.assertEqual([message["content"] for message in contexts[2] if message["role"] == "reviewer"],
                         ["Rubric question", "Rubric followup"])
        self.assertFalse(any("Understand question" in message["content"] for message in contexts[2]))

    def test_provider_failure_saves_nothing(self):
        self.reveal()
        with patch("screening.discussions.fake_provider.defend", side_effect=ProviderError("rate_limit", "OpenAI rate limit reached.")):
            response = self.post(self.item + "discussion/margin/messages/", {"content": "Why?"})
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["error"], "OpenAI rate limit reached.")
        self.assertFalse(DiscussionMessage.objects.exists())


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=False, SCREENING_PROVIDER="openai", SCREENING_MODEL="gpt-6-sol", SCREENING_REASONING_EFFORT="low", SCREENING_MAX_OUTPUT_TOKENS=4096, SCREENING_TIMEOUT_SECONDS=120)
class OpenAIDiscussionTests(TestCase):
    def test_reply_uses_saved_result_and_records_metadata(self):
        user = get_user_model().objects.create_user(username="dev")
        workspace = Workspace.objects.create(owner=user)
        self.client.force_login(user)
        criterion = save_criterion(workspace, {"name": "Outcomes", "instruction": "Instruction", "strict": True})
        Resume.objects.create(workspace=workspace, source_key="1", name="Resume", resume_text="Resume text")
        run = self.client.post("/api/runs/", {"count": 1, "request_id": str(uuid.uuid4())}, content_type="application/json").json()
        item = f'/api/runs/{run["id"]}/items/{run["items"][0]["id"]}/'
        ResumeFormatJob.objects.update(status="completed")
        result = {"decision": "Include", "score": 4, "rationale": "Overall.", "criteria": {str(criterion.pk): {"answer": "Yes", "rationale": "Measured."}}}
        ModelAttempt.objects.update(status="completed", result=result)
        self.client.post(item + "judgment/", {"decision": "Exclude", "score": 2, "notes": ""}, content_type="application/json")
        segment = lambda text, citations=(): {"text": text, "citations": list(citations)}
        understand = {"kind": "explanation", "response": segment("I'd still include it.", ["Resume text"]), "alternative": segment(""),
                      "questions": [segment("What would change your mind?", ["Resume text"])], "next_step": segment("")}
        reply = ProviderResponse(result={"points": reply_points(understand), "understand_reply": understand}, response_id="resp_1", model="gpt-6-sol", usage={"total_tokens": 9})
        with patch("screening.discussions.openai.api_key", return_value="test-key"), patch("screening.discussions.openai.defend", return_value=reply) as send:
            data = self.client.post(item + "discussion/margin/messages/", {"content": "Exclude it."}, content_type="application/json").json()
        self.assertEqual(send.call_args.args[2], result)
        self.assertEqual(send.call_args.args[3], [{"role": "reviewer", "content": "Exclude it.", "quotes": [], "criterion_ids": [], "thread": 1}])
        self.assertEqual(data["discussions"][0]["margin"]["messages"][1]["content"], "I'd still include it.\n\nWorth asking:\n- What would change your mind?")
        self.assertEqual(data["discussions"][0]["margin"]["messages"][1]["understand_reply"], understand)
        saved = DiscussionMessage.objects.get(role="model")
        self.assertEqual((saved.response_id, saved.usage, saved.quotes, len(saved.points)), ("resp_1", {"total_tokens": 9}, ["Resume text"], 2))
