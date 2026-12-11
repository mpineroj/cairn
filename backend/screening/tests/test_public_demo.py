import uuid
from unittest.mock import patch
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from screening.models import PublicCounter, Resume, Workspace
from screening.public_demo import LimitReached, consume, reserve_model_call
from screening.providers import openai
from screening.providers.types import ProviderError
from screening.study_log import llm_context

@override_settings(PUBLIC_SANDBOX=True, PUBLIC_GUEST_ACCESS=True, PUBLIC_ACCOUNT_LIMIT=10,
    PUBLIC_USER_CALL_LIMIT=2, PUBLIC_DAILY_CALL_LIMIT=4, PUBLIC_TOTAL_CALL_LIMIT=5,
    PUBLIC_INPUT_BYTES=120000, PUBLIC_OUTPUT_TOKENS=4096, DEV_AUTO_LOGIN=False,
    SCREENING_PROVIDER='openai', STUDY_LOGGING=False, DEBUG=False)
class PublicDemoTests(TestCase):
    def guest(self):
        client = Client()
        response = client.post('/api/public/start/', {}, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        return client, response.json()

    def upload(self, client, text='Title,Abstract\nMy paper,An empirical evaluation.\n'):
        return client.post('/api/papers/upload/', {'file': SimpleUploadedFile('papers.csv', text.encode())})

    def test_guests_are_isolated_and_start_is_idempotent(self):
        first, a = self.guest(); second, b = self.guest()
        self.assertNotEqual(a['workspace']['id'], b['workspace']['id'])
        self.assertFalse(a['demoEnabled']); self.assertTrue(a['publicSandbox'])
        self.assertFalse(a['canManageSettings'])
        self.assertEqual([w['kind'] for w in a['workspaces']], ['evidence'])
        self.assertEqual(first.post('/api/public/start/', {}, content_type='application/json').status_code, 200)
        self.assertEqual(PublicCounter.objects.get(key='accounts:total').count, 2)
        paper = first.get('/api/resumes/').json()['resumes'][0]
        self.assertEqual(second.get('/api/resumes/' + paper['id'] + '/').status_code, 404)
        self.assertEqual(a['workspace']['review_question'], '')
        self.assertEqual(a['workspace']['question_version'], 0)
        self.assertEqual(first.get('/api/criteria/').json()['criteria'], [])
        criterion = first.post('/api/criteria/', {'name': 'My criterion', 'instruction': 'Require measured outcomes.', 'strict': True}, content_type='application/json').json()
        first.post('/api/public/start/', {}, content_type='application/json')
        self.assertEqual(len(first.get('/api/criteria/').json()['criteria']), 1)
        self.assertEqual(second.get('/api/criteria/' + criterion['id'] + '/').status_code, 404)

    def test_guest_creation_requires_csrf(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.post('/api/public/start/', {}, content_type='application/json').status_code, 403)
        token = client.get('/api/session/').json()['csrfToken']
        self.assertEqual(client.post('/api/public/start/', {}, content_type='application/json', HTTP_X_CSRFTOKEN=token).status_code, 201)

    @override_settings(PUBLIC_ACCOUNT_LIMIT=1)
    def test_account_cap_and_disabled_entry(self):
        self.guest()
        self.assertEqual(Client().post('/api/public/start/', {}, content_type='application/json').status_code, 429)
        with override_settings(PUBLIC_GUEST_ACCESS=False):
            self.assertEqual(Client().post('/api/public/start/', {}, content_type='application/json').status_code, 403)

    def test_identical_uploads_are_private_and_idempotent(self):
        a, _ = self.guest(); b, _ = self.guest()
        self.assertEqual(self.upload(a).json(), {'created': 1, 'reused': 0})
        self.assertEqual(self.upload(a).json(), {'created': 0, 'reused': 1})
        self.assertEqual(self.upload(b).json(), {'created': 1, 'reused': 0})
        self.assertEqual(Resume.objects.filter(name='My paper').count(), 2)

    def test_upload_validation_is_atomic_and_requires_login(self):
        client, _ = self.guest()
        self.assertEqual(self.upload(Client()).status_code, 401)
        for text in ['Title,Abstract\nGood,Valid\nBad,\n', 'Title,Abstract\nLong,' + 'a' * 12001, 'Title,Abstract\n' + 'Title,Text\n' * 51]:
            self.assertEqual(self.upload(client, text).status_code, 400)
        self.assertEqual(client.get('/api/resumes/').json()['total'], 2)

    def test_pilot_uses_real_provider_and_scripted_mode_is_rejected(self):
        client, _ = self.guest()
        client.post('/api/criteria/', {'name': 'My criterion', 'instruction': 'Require measured outcomes.', 'strict': True}, content_type='application/json')
        response = client.post('/api/runs/', {'count': 1, 'request_id': str(uuid.uuid4())}, content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()['settings']['provider'], 'openai')
        other, _ = self.guest()
        self.assertEqual(other.get('/api/runs/' + response.json()['id'] + '/').status_code, 404)
        response = client.post('/api/runs/', {'count': 1, 'request_id': str(uuid.uuid4()), 'presentation': True}, content_type='application/json')
        self.assertEqual(response.status_code, 400)

    def test_hosted_refinement_without_local_tools(self):
        client, _ = self.guest()
        with patch('screening.providers.openai.api_key', return_value='test'):
            self.assertEqual(client.get('/api/rubric/refinement/').status_code, 200)
        self.assertEqual(client.get('/api/dev/signals/').status_code, 403)
        self.assertEqual(client.get('/api/settings/').status_code, 403)

    def test_failed_model_calls_count_and_limit_prevents_network(self):
        _, data = self.guest()
        with llm_context('test', workspace=Workspace.objects.get(pk=data['workspace']['id'])), patch.object(openai, '_send', side_effect=ProviderError('test', 'Failed')) as send:
            for _ in range(2):
                with self.assertRaises(ProviderError): openai.post({'input': 'text'}, {}, 'test-key')
            with self.assertRaisesMessage(ProviderError, 'allowance'): openai.post({'input': 'text'}, {}, 'test-key')
            self.assertEqual(send.call_count, 2)
        self.assertEqual(PublicCounter.objects.get(key='ai:total').count, 2)

    def test_daily_and_total_limits_cover_all_visitors(self):
        for _ in range(2):
            _, data = self.guest()
            with llm_context('test', workspace=Workspace.objects.get(pk=data['workspace']['id'])):
                reserve_model_call({}); reserve_model_call({})
        _, data = self.guest()
        with llm_context('test', workspace=Workspace.objects.get(pk=data['workspace']['id'])):
            with self.assertRaises(ProviderError): reserve_model_call({})
            with override_settings(PUBLIC_DAILY_CALL_LIMIT=100):
                reserve_model_call({})
                with self.assertRaises(ProviderError): reserve_model_call({})
        self.assertEqual(PublicCounter.objects.get(key='ai:total').count, 5)

    def test_payload_and_unattributed_calls_fail_closed(self):
        with self.assertRaises(ProviderError): reserve_model_call({})
        _, data = self.guest()
        with llm_context('test', workspace=Workspace.objects.get(pk=data['workspace']['id'])):
            with self.assertRaises(ProviderError): reserve_model_call({'input': 'a' * 120001})
            bounded = reserve_model_call({'input': 'ok', 'max_output_tokens': 128000, 'store': True})
            self.assertEqual(bounded['max_output_tokens'], 4096); self.assertFalse(bounded['store'])
        self.assertEqual(PublicCounter.objects.get(key='ai:total').count, 1)

    def test_budget_batch_has_no_partial_reservation(self):
        consume([('first', 3), ('second', 1)])
        with self.assertRaises(LimitReached): consume([('first', 3), ('second', 1)])
        self.assertEqual(PublicCounter.objects.get(key='first').count, 1)

    def test_request_size_and_write_budget(self):
        with override_settings(MIDDLEWARE=[*settings.MIDDLEWARE, 'screening.public_demo.PublicRequestLimits']):
            client, _ = self.guest()
            self.assertEqual(client.post('/api/question/', data='x' * (1024 * 1024 + 1), content_type='application/json').status_code, 413)
            user_id = client.session['_auth_user_id']
            PublicCounter.objects.update_or_create(key=f'writes:user:{user_id}', defaults={'count': 2000})
            self.assertEqual(client.post('/api/question/', {}, content_type='application/json').status_code, 429)
            self.assertEqual(client.get('/api/session/').status_code, 200)
