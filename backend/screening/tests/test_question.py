import json
import uuid
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from screening.models import CriteriaDraft, Workspace, Resume
from screening.providers.types import ProviderError
from screening.question_views import CORE, GUIDANCE
from screening.services import save_criterion


@override_settings(DEV_AUTO_LOGIN=False, SCREENING_PROVIDER='openai')
class QuestionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='reviewer')
        self.workspace = Workspace.objects.create(owner=self.user, kind='evidence')
        self.client.force_login(self.user)
        self.proposal = {'criteria': [{'name': 'Empirical evidence', 'instruction': 'The study analyzes observed data.'},
            {'name': 'Outcomes', 'instruction': 'The study reports findings about the implementation.'}],
            'scope_notes': ['This draft allows agency and service-user outcomes.']}

    def post(self, url, data):
        return self.client.post('/api/' + url, data, content_type='application/json')

    def save_question(self, text='What happened when governments introduced DPI?', version=0):
        return self.post('question/', {'text': text, 'expected_version': version})

    def generated(self):
        self.save_question()
        with patch('screening.question_views.openai.api_key', return_value='test-key'), patch('screening.question_views.openai.post',
            return_value=({'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': json.dumps(self.proposal)}]}]}, {'model': 'test-model'})) as send:
            result = self.post('question/draft/', {'expected_version': 1})
        self.assertEqual(result.status_code, 201, result.content)
        return result.json(), send.call_args.args[0]

    def test_question_persists_and_rejects_stale_edits_without_changing_rubric(self):
        criterion = save_criterion(self.workspace, {'name': 'Existing', 'instruction': 'Keep this.', 'strict': True})
        self.assertEqual(self.save_question().status_code, 200)
        self.assertEqual(self.save_question('Changed', 0).status_code, 409)
        self.assertEqual(self.save_question('Changed', 1).status_code, 200)
        self.workspace.refresh_from_db()
        self.assertEqual((self.workspace.review_question, self.workspace.question_version), ('Changed', 2))
        self.assertEqual(criterion.revisions.get().instruction, 'Keep this.')
        self.assertEqual(self.client.get('/api/session/').json()['workspace']['review_question'], 'Changed')

    def test_generation_is_explicit_and_preserves_original_proposal_on_accept(self):
        proposal, payload = self.generated()
        self.assertFalse(self.workspace.criteria.exists())
        self.assertIn(CORE, payload['instructions'])
        self.assertIn(GUIDANCE['evidence'], payload['instructions'])
        self.assertEqual(json.loads(payload['input'])['review_question'], 'What happened when governments introduced DPI?')
        chosen = [{'name': 'Edited', 'instruction': 'Reviewer wording.'}]
        response = self.post(f"question/drafts/{proposal['id']}/accept/", {'criteria': chosen})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()['criteria'][0]['revisions'][0]['instruction'], 'Reviewer wording.')
        saved = CriteriaDraft.objects.get()
        self.assertEqual(saved.proposal, self.proposal)
        self.assertEqual(saved.accepted_criteria, response.json()['criteria'])
        again = self.post(f"question/drafts/{proposal['id']}/accept/", {'criteria': chosen})
        self.assertEqual(again.status_code, 200)
        self.assertEqual(self.workspace.criteria.count(), 1)

    def test_changed_question_or_rubric_prevents_accepting_stale_proposal(self):
        proposal, _ = self.generated()
        self.save_question('A new question', 1)
        self.assertEqual(self.post(f"question/drafts/{proposal['id']}/accept/", {'criteria': self.proposal['criteria']}).status_code, 409)
        self.assertFalse(self.workspace.criteria.exists())

    def test_accept_is_atomic_and_rejects_empty_or_invalid_rows(self):
        proposal, _ = self.generated()
        for rows in [[], [self.proposal['criteria'][0], {'name': '', 'instruction': 'x'}], 'bad']:
            self.assertEqual(self.post(f"question/drafts/{proposal['id']}/accept/", {'criteria': rows}).status_code, 400)
            self.assertFalse(self.workspace.criteria.exists())

    def test_draft_is_scoped_to_owner_and_workspace(self):
        proposal, _ = self.generated()
        other = Workspace.objects.create(owner=self.user, kind='resume')
        self.post('workspace/', {'kind': 'resume'})
        self.assertEqual(self.post(f"question/drafts/{proposal['id']}/accept/", {'criteria': self.proposal['criteria']}).status_code, 404)
        self.assertFalse(other.criteria.exists())
        self.client.logout()
        self.assertEqual(self.post('question/', {'text': 'x', 'expected_version': 0}).status_code, 401)

    def test_generation_requires_saved_question_and_empty_rubric_and_handles_provider_failure(self):
        with patch('screening.question_views.openai.post') as send:
            self.assertEqual(self.post('question/draft/', {'expected_version': 0}).status_code, 400)
            send.assert_not_called()
        self.save_question()
        with patch('screening.question_views.openai.api_key', side_effect=ProviderError('missing_api_key', 'Save a key.')):
            self.assertEqual(self.post('question/draft/', {'expected_version': 1}).status_code, 502)
        self.assertFalse(CriteriaDraft.objects.exists())
        save_criterion(self.workspace, {'name': 'Existing', 'instruction': 'Keep this.', 'strict': True})
        with patch('screening.question_views.openai.api_key', return_value='test-key'), patch('screening.question_views.openai.post',
            return_value=({'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': json.dumps(self.proposal)}]}]}, {})):
            self.assertEqual(self.post('question/draft/', {'expected_version': 1}).status_code, 201)

    @override_settings(SCREENING_PROVIDER='fake', FAKE_PROVIDER_ENABLED=True, DEBUG=True)
    def test_pilot_freezes_question_across_later_edits(self):
        self.save_question()
        save_criterion(self.workspace, {'name': 'Evidence', 'instruction': 'Uses observations.', 'strict': True})
        Resume.objects.create(workspace=self.workspace, source_key='study', name='Study', resume_text='Observed outcomes.')
        run = self.post('runs/', {'count': 1, 'request_id': str(uuid.uuid4())})
        self.assertEqual(run.status_code, 201, run.content)
        self.save_question('Changed question', 1)
        frozen = self.client.get('/api/runs/' + run.json()['id'] + '/').json()
        self.assertEqual(frozen['settings']['review_question'], {'text': 'What happened when governments introduced DPI?', 'version': 1})

    @override_settings(SCREENING_PROVIDER='fake', FAKE_PROVIDER_ENABLED=True, DEBUG=True)
    def test_removal_affects_future_pilots_and_preserves_saved_history(self):
        criterion = save_criterion(self.workspace, {'name': 'Evidence', 'instruction': 'Uses observations.', 'strict': True})
        Resume.objects.create(workspace=self.workspace, source_key='study', name='Study', resume_text='Observed outcomes.')
        def launch():
            return self.post('runs/', {'count': 1, 'request_id': str(uuid.uuid4())})
        original = launch().json()
        url = f'criteria/{criterion.pk}/remove/'
        values = {'workspace_id': str(self.workspace.pk), 'expected_version': criterion.version}
        self.assertEqual(self.post(url, {**values, 'expected_version': 0}).status_code, 409)
        self.assertEqual(self.post(url, values).status_code, 200)
        self.assertEqual(self.client.get('/api/criteria/').json()['criteria'], [])
        self.assertEqual(launch().status_code, 400)
        save_criterion(self.workspace, {'name': 'New rule', 'instruction': 'Reports results.', 'strict': True})
        self.assertEqual(len(launch().json()['criteria']), 1)
        history = self.client.get('/api/runs/' + original['id'] + '/').json()
        self.assertEqual(history['criteria'], original['criteria'])

    @override_settings(SCREENING_PROVIDER='fake', FAKE_PROVIDER_ENABLED=True, DEBUG=True)
    def test_explicit_launch_question_and_retry(self):
        self.save_question()
        save_criterion(self.workspace, {'name': 'Evidence', 'instruction': 'Uses observations.', 'strict': True})
        Resume.objects.create(workspace=self.workspace, source_key='study', name='Study', resume_text='Observed outcomes.')
        payload = {'count': 1, 'request_id': str(uuid.uuid4()), 'review_question': {
            'workspace_id': str(self.workspace.pk), 'expected_version': 1, 'text': '   '}}
        self.assertEqual(self.post('runs/', payload).status_code, 400)
        payload['review_question']['text'] = 'Which studies report resident outcomes?'
        result = self.post('runs/', payload)
        self.assertEqual(result.status_code, 201)
        self.workspace.refresh_from_db()
        self.assertEqual(result.json()['settings']['review_question'], {'text': self.workspace.review_question, 'version': 2})
        self.assertEqual(self.workspace.review_question, payload['review_question']['text'])
        self.assertEqual(self.post('runs/', payload).json()['id'], result.json()['id'])


    def test_replacement_draft_preserves_existing_until_accept_and_checks_staleness(self):
        self.save_question()
        old = save_criterion(self.workspace, {'name': 'Old', 'instruction': 'Old rule.', 'strict': True})
        with patch('screening.question_views.openai.api_key', return_value='test-key'), patch('screening.question_views.openai.post',
            return_value=({'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': json.dumps(self.proposal)}]}]}, {})):
            proposal = self.post('question/draft/', {'expected_version': 1}).json()
        self.assertTrue(self.workspace.criteria.filter(pk=old.pk, active=True).exists())
        url = f"question/drafts/{proposal['id']}/accept/"
        save_criterion(self.workspace, {'name': 'Newer', 'instruction': 'New rule.', 'strict': True})
        self.assertEqual(self.post(url, {'criteria': self.proposal['criteria']}).status_code, 409)
        self.assertEqual(self.workspace.criteria.filter(active=True).count(), 2)
        with patch('screening.question_views.openai.api_key', return_value='test-key'), patch('screening.question_views.openai.post',
            return_value=({'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': json.dumps(self.proposal)}]}]}, {})):
            proposal = self.post('question/draft/', {'expected_version': 1}).json()
        response = self.post(f"question/drafts/{proposal['id']}/accept/", {'criteria': self.proposal['criteria']})
        self.assertEqual(response.status_code, 201)
        old.refresh_from_db()
        self.assertFalse(old.active)
        self.assertEqual(self.workspace.criteria.filter(active=True).count(), 2)
