import uuid
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from screening import formatting
from screening.runs import queue_resume, serialize_run, submit_judgment
from screening.worker import claim_next as claim_screening
from screening.models import Resume, ResumeFormatJob, RunResume, ScreeningRun, Workspace
from screening.providers.types import ProviderError


@override_settings(DEV_AUTO_LOGIN=False, SCREENING_PROVIDER='openai', SCREENING_MODEL='test-model')
class FormattingTests(TestCase):
    def setUp(self):
        owner = get_user_model().objects.create_user(username='owner')
        self.workspace = Workspace.objects.create(owner=owner)
        self.client.force_login(owner)
        self.resumes = [
            Resume.objects.create(workspace=self.workspace, source_key='one', name='One', filename='one.pdf',
                                  resume_text='Education Cornell Experience Python',
                                  extracted_text='Education Cornell Experience Python'),
            Resume.objects.create(workspace=self.workspace, source_key='two', name='Two', filename='two.docx',
                                  resume_text='Skills Research Teaching', extracted_text='Skills Research Teaching'),
        ]

    def queue(self):
        with patch('screening.formatting.openai.api_key', return_value='test-key'), patch('screening.formatting.worker_running', return_value=True):
            return self.client.post('/api/resumes/format/', {}, content_type='application/json')

    def test_click_queues_every_resume_once_and_reports_progress(self):
        with patch('screening.formatting.worker_running', return_value=True):
            self.assertIsNone(self.client.get('/api/resumes/format/').json()['batch'])
        response = self.queue()
        self.assertEqual(response.status_code, 201)
        batch = response.json()['batch']
        self.assertEqual((batch['total'], batch['pending'], batch['completed']), (2, 2, 0))
        self.assertEqual(ResumeFormatJob.objects.count(), 2)
        self.assertEqual({job.source_text for job in ResumeFormatJob.objects.all()},
                         {'Education Cornell Experience Python', 'Skills Research Teaching'})
        self.assertEqual(self.queue().status_code, 200)
        self.assertEqual(ResumeFormatJob.objects.count(), 2)

    def test_completed_job_replaces_library_text_but_keeps_original_and_pilot_snapshot(self):
        run = ScreeningRun.objects.create(workspace=self.workspace, request_id=uuid.uuid4(), total=1,
                                          rubric_snapshot=[], settings_snapshot={})
        frozen = {'resume_text': self.resumes[0].resume_text}
        item = RunResume.objects.create(run=run, resume=self.resumes[0], position=0, input_snapshot=frozen)
        self.queue()
        with patch('screening.formatting.format_chunk', side_effect=lambda source, model, key: (f'<p>{source}</p>', {'usage': {'total_tokens': 10}})):
            for _ in self.resumes:
                self.assertEqual(formatting.process_next('test-key').status, 'completed')
        self.resumes[0].refresh_from_db()
        item.refresh_from_db()
        self.assertEqual(self.resumes[0].resume_text, frozen['resume_text'])
        self.assertEqual(self.resumes[0].resume_html, '<p>Education Cornell Experience Python</p>')
        self.assertEqual(self.resumes[0].extracted_text, frozen['resume_text'])
        self.assertEqual(item.input_snapshot, frozen)
        self.assertEqual(ResumeFormatJob.objects.filter(status='completed').count(), 2)
        self.assertEqual(ResumeFormatJob.objects.first().provider_calls[0]['usage']['total_tokens'], 10)

    def test_changed_model_content_is_rejected_and_saved_text_is_kept(self):
        self.queue()
        with patch('screening.formatting.format_chunk', side_effect=ProviderError('changed_content', 'Model changed the text.')):
            job = formatting.process_next('test-key')
        self.assertEqual(job.status, 'failed')
        self.resumes[0].refresh_from_db()
        self.assertEqual(self.resumes[0].resume_text, self.resumes[0].extracted_text)
        with patch('screening.formatting.worker_running', return_value=True):
            status = self.client.get('/api/resumes/format/').json()['batch']
        self.assertEqual(status['failed'], 1)
        self.assertEqual(len(status['errors']), 1)

    def test_provider_prompt_sends_only_text_and_rejects_content_changes(self):
        response = {'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': '<h2>Education</h2><p><strong>Cornell</strong></p>'}]}]}
        with patch('screening.formatting.openai.post', return_value=(response, {})) as send:
            formatted, _ = formatting.format_chunk('Education Cornell', 'test-model', 'test-key')
        self.assertEqual(formatted, '<h2>Education</h2><p><strong>Cornell</strong></p>')
        payload = send.call_args.args[0]
        self.assertFalse(payload['store'])
        self.assertEqual(payload['input'], 'Education Cornell')
        self.assertNotIn('one.pdf', str(payload))
        response['output'][0]['content'][0]['text'] = '<script>Education Cornell</script>'
        with patch('screening.formatting.openai.post', return_value=(response, {})), self.assertRaisesRegex(ProviderError, 'invalid or too short'):
            formatting.format_chunk('Education Cornell', 'test-model', 'test-key')
        self.assertTrue(formatting.same_content('Publications A B C', '<h2>Publications</h2><p>A C</p>'))
        self.assertFalse(formatting.same_content('Education Cornell', '<p onclick="x()">Education Cornell</p>'))
        self.assertFalse(formatting.same_content('Education Cornell', '<script>Education Cornell</script>'))

    def test_long_text_is_split_without_dropping_characters(self):
        source = ('Experience Python research. ' * 1500).strip()
        parts = list(formatting.chunks(source))
        self.assertGreater(len(parts), 1)
        self.assertEqual(''.join(parts), source)
        self.assertTrue(all(len(part) <= formatting.CHUNK_CHARS for part in parts))

    def test_pilot_waits_for_formatting_before_review_or_screening(self):
        run = ScreeningRun.objects.create(workspace=self.workspace, request_id=uuid.uuid4(), total=1,
            rubric_snapshot=[], settings_snapshot={'provider': 'openai', 'model': 'test-model'})
        item = queue_resume(run, self.resumes[0], 0)
        self.assertEqual(item.format_job.status, 'pending')
        self.assertEqual(ResumeFormatJob.objects.count(), 1)
        self.assertIsNone(claim_screening())
        payload = serialize_run(run, detail=True)
        self.assertEqual(payload['items'][0]['resume']['resume_text'], '')
        self.assertEqual(payload['items'][0]['formatting']['status'], 'pending')
        with self.assertRaisesRegex(ValueError, 'Wait for resume formatting'):
            submit_judgment(item, {'decision': 'Include', 'score': 4})
        with patch('screening.formatting.format_chunk', return_value=('<h2>Education</h2><p><strong>Cornell</strong></p><h2>Experience</h2><p><em>Python</em></p>', {})):
            self.assertEqual(formatting.process_next('test-key').status, 'completed')
        item.refresh_from_db()
        self.assertEqual(item.input_snapshot['resume_text'].split(), ['Education', 'Cornell', 'Experience', 'Python'])
        self.assertIn('<strong>Cornell</strong>', item.input_snapshot['resume_html'])
        self.assertEqual(serialize_run(run, detail=True)['items'][0]['resume']['resume_text'], item.input_snapshot['resume_text'])
        self.assertEqual(claim_screening().run_resume_id, item.pk)

    def test_pilot_reuses_job_and_failed_format_requires_explicit_retry(self):
        run = ScreeningRun.objects.create(workspace=self.workspace, request_id=uuid.uuid4(), total=2,
            rubric_snapshot=[], settings_snapshot={'provider': 'openai', 'model': 'test-model'})
        first = queue_resume(run, self.resumes[0], 0)
        second_run = ScreeningRun.objects.create(workspace=self.workspace, request_id=uuid.uuid4(), total=1,
            rubric_snapshot=[], settings_snapshot={'provider': 'openai', 'model': 'test-model'})
        second = queue_resume(second_run, self.resumes[0], 0)
        self.assertEqual(first.format_job_id, second.format_job_id)
        with patch('screening.formatting.format_chunk', side_effect=ProviderError('changed_content', 'Model changed the text.')):
            self.assertEqual(formatting.process_next('test-key').status, 'failed')
        self.assertIsNone(claim_screening())
        self.assertEqual(serialize_run(run, detail=True)['items'][0]['formatting']['status'], 'failed')
        response = self.client.post(f'/api/runs/{run.pk}/items/{first.pk}/format/', {}, content_type='application/json')
        self.assertEqual(response.status_code, 200)
        first.refresh_from_db()
        self.assertNotEqual(first.format_job_id, second.format_job_id)
        self.assertEqual(first.format_job.status, 'pending')
        with patch('screening.formatting.format_chunk', return_value=('<h2>Education</h2><p>Cornell Experience Python</p>', {})):
            self.assertEqual(formatting.process_next('test-key').status, 'completed')
        second.refresh_from_db()
        self.assertEqual(second.input_snapshot['resume_text'], self.resumes[0].resume_text)
        self.assertEqual(second.format_job.status, 'failed')
        self.assertEqual(claim_screening().run_resume_id, first.pk)

    def test_missing_key_and_unauthenticated_requests_do_not_queue_jobs(self):
        with patch('screening.formatting.openai.api_key', side_effect=ProviderError('missing_api_key', 'Configure a key.')):
            self.assertEqual(self.client.post('/api/resumes/format/', {}, content_type='application/json').status_code, 503)
        self.client.logout()
        self.assertEqual(self.client.post('/api/resumes/format/', {}, content_type='application/json').status_code, 401)
        self.assertEqual(ResumeFormatJob.objects.count(), 0)
