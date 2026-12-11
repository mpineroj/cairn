import copy
import json
import uuid
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from screening.models import CriterionRevision, Discussion, DiscussionMessage, HumanJudgment, ScreeningRun, Resume, Workspace
from screening.services import save_criterion
from screening.prompts import PROMPT_VERSION, V2_PROMPT_VERSION, build_input


@override_settings(DEBUG=True, DEV_AUTO_LOGIN=False, FAKE_PROVIDER_ENABLED=True, SCREENING_PROVIDER="fake")
class AdjustmentTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="reviewer")
        self.workspace = Workspace.objects.create(owner=self.user)
        self.client.force_login(self.user)
        for name in ["Location", "Outcomes"]:
            save_criterion(self.workspace, {"name": name, "instruction": f"Assess {name}", "strict": True})
        Resume.objects.create(workspace=self.workspace, source_key="one", name="Test resume", resume_text="Evidence")
        self.run = self.post('/api/runs/', {"count": 1, "request_id": str(uuid.uuid4())}).json()
        self.path = f'/api/runs/{self.run["id"]}/'
        self.item = self.run['items'][0]['id']
        self.post(f'{self.path}items/{self.item}/judgment/', {"decision": "Include", "score": 4, "notes": "Blind notes"})
        self.draft = {"version": 0, "criteria": [{"id": c['id'], **c['revisions'][-1]} for c in self.run['criteria']],
                      "resumes": [{"id": self.item, "notes": "Blind notes", "feedback": {}, "messages": {}}]}

    def post(self, path, data):
        return self.client.post(path, data, content_type='application/json')

    def save(self, draft=None):
        return self.post(self.path + 'adjustment/', self.draft if draft is None else draft)

    def test_review_persists_and_publishes_manual_revision_without_changing_originals(self):
        self.draft['criteria'][0].update(instruction='Revised instruction', weight='high')
        self.draft['reflection'] = 'Give direct experience more emphasis.'
        response = self.save()
        self.assertEqual(response.status_code, 200, response.content)
        saved = response.json()
        self.assertEqual(saved['adjustment']['resumes'][0]['notes'], 'Blind notes')
        self.assertEqual(saved['adjustment']['criteria'][0]['version'], 2)
        self.assertEqual(saved['adjustment']['criteria'][0]['weight'], 'high')
        self.assertEqual(saved['adjustment']['reflection'], 'Give direct experience more emphasis.')
        self.assertEqual(saved['workspaceCriteria'][0]['revisions'][-1]['instruction'], 'Revised instruction')
        self.assertEqual(saved['workspaceCriteria'][0]['revisions'][-1]['weight'], 'high')
        self.assertEqual(saved['criteria'], self.run['criteria'])
        self.assertEqual(HumanJudgment.objects.get().notes, 'Blind notes')
        self.assertEqual(HumanJudgment.objects.get().feedback, {})
        self.assertEqual(self.client.get(self.path).json()['adjustment'], saved['adjustment'])
        next_run = self.post('/api/runs/', {"count": 1, "request_id": str(uuid.uuid4())}).json()
        self.assertEqual(next_run['criteria'][0]['revisions'][-1]['instruction'], 'Revised instruction')
        self.assertEqual(next_run['criteria'][0]['revisions'][-1]['weight'], 'high')

    def test_unchanged_rubric_and_reopening_do_not_create_redundant_revisions(self):
        saved = self.save().json()['adjustment']
        self.assertEqual(self.save(saved).status_code, 200)
        self.assertEqual(CriterionRevision.objects.count(), 2)
        self.assertEqual(ScreeningRun.objects.get().adjustment['version'], 2)
        self.assertEqual(self.save().status_code, 409)

    def test_conflict_rolls_back_all_rubric_and_note_changes(self):
        second = self.draft['criteria'][1]
        save_criterion(self.workspace, {**second, 'instruction': 'Other window', 'expected_version': 1}, second['id'])
        for c in self.draft['criteria']:
            c['instruction'] = 'New review instruction'
        self.assertEqual(self.save().status_code, 409)
        self.assertEqual(CriterionRevision.objects.count(), 3)
        self.assertIsNone(ScreeningRun.objects.get().adjustment)

    def test_incomplete_pilot_rejected(self):
        HumanJudgment.objects.all().delete()
        self.assertEqual(self.save().status_code, 400)
        self.assertIsNone(ScreeningRun.objects.get().adjustment)

    def test_invalid_payloads_do_not_save(self):
        variants = []
        for key, value in [('notes', 5), ('feedback', {'foreign': 'bad'}), ('messages', {'margin:1': 'bad'}), ('id', 'foreign')]:
            draft = copy.deepcopy(self.draft)
            draft['resumes'][0][key] = value
            variants.append(draft)
        draft = copy.deepcopy(self.draft)
        draft['criteria'][0]['instruction'] = ' '
        variants.append(draft)
        draft = copy.deepcopy(self.draft)
        draft['criteria'][0]['weight'] = 'urgent'
        variants.append(draft)
        draft = copy.deepcopy(self.draft)
        draft['criteria'][0]['strict'] = False
        variants.append(draft)
        for draft in variants:
            with self.subTest(draft=draft):
                self.assertEqual(self.save(draft).status_code, 400)
        self.assertIsNone(ScreeningRun.objects.get().adjustment)

    def test_final_debate_feedback_cannot_be_edited(self):
        discussion = Discussion.objects.create(run_resume_id=self.item, mode='margin', prompt_version='test')
        message = DiscussionMessage.objects.create(discussion=discussion, position=0, role='reviewer', content='Original objection')
        self.draft['resumes'][0]['messages'] = {f'margin:{message.pk}': 'Clarified objection'}
        self.assertEqual(self.save().status_code, 400)
        self.draft['resumes'][0]['messages'] = {f'margin:{message.pk}': 'Original objection'}
        self.assertEqual(self.save().status_code, 200)
        message.refresh_from_db()
        self.assertEqual(message.content, 'Original objection')

    def test_final_review_rejects_changed_notes_and_criterion_feedback(self):
        for key, value in [('notes', 'Changed'), ('feedback', {self.run['criteria'][0]['id']: 'Changed'})]:
            draft = copy.deepcopy(self.draft)
            draft['resumes'][0][key] = value
            with self.subTest(key=key):
                self.assertEqual(self.save(draft).status_code, 400)
        self.assertIsNone(ScreeningRun.objects.get().adjustment)

    def test_weight_is_in_new_prompt_input_but_not_older_prompt_input(self):
        self.draft['criteria'][0]['weight'] = 'high'
        self.assertEqual(self.save().status_code, 200)
        next_run = self.post('/api/runs/', {"count": 1, "request_id": str(uuid.uuid4())}).json()
        resume = {"resume_text": "Evidence"}
        current_input = json.loads(build_input(next_run['criteria'], resume, version=PROMPT_VERSION))
        old_input = json.loads(build_input(next_run['criteria'], resume, version=V2_PROMPT_VERSION))
        self.assertEqual(current_input['rubric'][0]['weight'], 'high')
        self.assertNotIn('weight', old_input['rubric'][0])

    def test_other_workspace_cannot_save(self):
        other = get_user_model().objects.create_user(username='other')
        Workspace.objects.create(owner=other)
        self.client.force_login(other)
        self.assertEqual(self.save().status_code, 404)
