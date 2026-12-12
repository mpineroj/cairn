import json
import uuid
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from screening.models import HumanJudgment, ModelAttempt, Resume, ResumeFormatJob, Workspace, RunResume
from screening.prompts import build_discussion_input, conversation_schema
from screening.providers.openai import defend
from screening.providers import run_settings
from screening.providers.types import ProviderError, ProviderResponse
from screening.services import save_criterion
from screening.understand import validate_reply, reply_points, reply_text


def segment(text='', citations=None):
    return {'text': text, 'citations': citations or []}


def explanation():
    return {'kind': 'explanation', 'response': segment('The project is documented.', ['Evidence']),
            'alternative': segment('The scope remains uncertain.', ['Evidence']),
            'questions': [segment('What level of responsibility would you expect?')], 'next_step': segment()}


def acknowledgment():
    return {'kind': 'acknowledgment', 'response': segment('You mean independent responsibility, rather than participation. Is that right?'),
            'alternative': segment(), 'questions': [],
            'next_step': segment('Would you like to highlight a passage or explore what is missing?')}


def confirmation():
    return {'kind': 'acknowledgment', 'response': segment('Understood.'),
            'alternative': segment(), 'questions': [], 'next_step': segment()}


class UnderstandValidationTests(SimpleTestCase):
    def test_both_forms_preserve_citation_pairings(self):
        self.assertEqual(validate_reply(explanation(), {'resume_text': 'Evidence'}), explanation())
        self.assertEqual(validate_reply(acknowledgment(), {'resume_text': 'Evidence'}), acknowledgment())
        reply = acknowledgment()
        reply['questions'] = [segment('Which responsibilities would count as independent?')]
        reply['next_step'] = segment()
        self.assertEqual(validate_reply(reply, {'resume_text': 'Evidence'}), reply)
        reply['response']['citations'] = ['Invented quote']
        with self.assertRaises(ValueError):
            validate_reply(reply, {'resume_text': 'Evidence'})

    def test_simple_confirmation_can_end_without_repeating_or_asking_again(self):
        reply = validate_reply(confirmation(), {'resume_text': 'Evidence'})
        self.assertEqual(reply_text(reply), 'Understood.')
        self.assertEqual(reply_points(reply), [{'claim': 'Understood.', 'quote': ''}])

    def test_rejects_invalid_shapes_and_forced_citations(self):
        for mutate in (
            lambda r: r['response'].update(citations=[]),
            lambda r: r['alternative'].update(citations=['Invented']),
            lambda r: r.update(questions=[]),
            lambda r: r['next_step'].update(text='Also do this'),
        ):
            reply = explanation()
            mutate(reply)
            with self.assertRaises(ValueError):
                validate_reply(reply, {'resume_text': 'Evidence'})
        reply = acknowledgment()
        reply['questions'] = [segment('Clarify the scope?')]
        with self.assertRaises(ValueError):
            validate_reply(reply, {'resume_text': 'Evidence'})

    def test_schema_uses_one_required_object_without_conditional_unions(self):
        schema = conversation_schema()
        self.assertEqual(schema['type'], 'object')
        self.assertEqual(set(schema['required']), set(schema['properties']))
        self.assertFalse(schema['additionalProperties'])
        self.assertNotIn('anyOf', schema)

    @override_settings(SCREENING_PROVIDER='openai', SCREENING_MODEL='gpt-6-sol', SCREENING_REASONING_EFFORT='low', SCREENING_MAX_OUTPUT_TOKENS=4096, SCREENING_TIMEOUT_SECONDS=120)
    def test_provider_validates_both_modes_and_uses_the_adaptive_schema(self):
        criteria = [{'id': 'c', 'revisions': [{'name': 'Research', 'instruction': 'Full frozen instruction', 'strict': True}]}]
        result = {'decision': 'Include', 'score': 4, 'rationale': 'Overall', 'criteria': {'c': {'answer': 'Yes', 'rationale': 'Evidence supports it.', 'detail': {'claims': [{'text': 'A project exists.', 'quote': 'Evidence'}]}}}}
        payloads = []
        for criterion_ids in ([], ['c']):
            for reply in (explanation(), acknowledgment(), confirmation()):
                with self.subTest(criterion_ids=criterion_ids, kind=reply['kind']):
                    with patch('screening.providers.openai.post', return_value=({'status': 'completed', 'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': json.dumps(reply)}]}]}, {})) as post:
                        actual = defend(criteria, {'resume_text': 'Evidence'}, result, [{'role': 'reviewer', 'content': 'Why?', 'criterion_ids': criterion_ids}], run_settings(), 'test-key', 'conversation', review_context={'human_judgment': {'initial': {'score': 2}}})
                    self.assertEqual(actual.result['understand_reply'], reply)
                    payload = post.call_args.args[0]
                    payloads.append(payload)
                    self.assertEqual(payload['text']['format']['name'], 'research_partner')
                    context = json.loads(payload['input'][0]['content'])
                    self.assertEqual(context['discussion_view'], 'rubric' if criterion_ids else 'understand')
                    self.assertEqual(context['rubric'], [{'id': 'c', 'name': 'Research', 'instruction': 'Full frozen instruction'}])
                    self.assertEqual(context['your_judgment']['criteria'][0]['detail'], result['criteria']['c']['detail'])
                    self.assertEqual(context['review_context']['human_judgment']['initial']['score'], 2)
                    if criterion_ids:
                        self.assertIn('Selected rubric context:', payload['input'][-1]['content'])
                        self.assertIn('Full frozen instruction', payload['input'][-1]['content'])
        self.assertTrue(all(p['instructions'] == payloads[0]['instructions'] for p in payloads))
        self.assertTrue(all(p['text'] == payloads[0]['text'] for p in payloads))



@override_settings(DEBUG=True, DEV_AUTO_LOGIN=False, FAKE_PROVIDER_ENABLED=True, SCREENING_PROVIDER='fake')
class UnderstandContextTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username='dev')
        self.workspace = Workspace.objects.create(owner=user)
        self.client.force_login(user)
        self.criterion = save_criterion(self.workspace, {'name': 'Outcomes', 'instruction': 'Require independent research leadership', 'strict': True})
        Resume.objects.create(workspace=self.workspace, source_key='one', name='CV', resume_text='Evidence from a project.')
        self.run = self.post('/api/runs/', {'count': 1, 'request_id': str(uuid.uuid4())}).json()
        self.item = RunResume.objects.get(pk=self.run['items'][0]['id'])
        self.path = f'/api/runs/{self.run["id"]}/items/{self.item.pk}/'
        self.post(self.path + 'judgment/', {'decision': 'Include', 'score': 4, 'notes': 'Initial note', 'criterion_judgments': {str(self.criterion.pk): 'Yes'}})

    def post(self, path, data):
        return self.client.post(path, data, content_type='application/json')

    def test_understand_sees_all_case_context_and_saved_adaptive_reply(self):
        cid = str(self.criterion.pk)
        self.post(self.path + 'discussion/conversation/messages/', {'content': 'Rubric reasoning', 'criterion_ids': [cid]})
        self.post(self.path + 'discussion/margin/messages/', {'content': 'Second opinion on the passage', 'quotes': ['Evidence']})
        # Another pilot involving the same imported CV must remain outside this context.
        other = self.post('/api/runs/', {'count': 1, 'request_id': str(uuid.uuid4())}).json()
        other_path = f'/api/runs/{other["id"]}/items/{other["items"][0]["id"]}/'
        self.post(other_path + 'judgment/', {'decision': 'Exclude', 'score': 1, 'notes': 'Other pilot secret'})
        self.post(other_path + 'discussion/margin/messages/', {'content': 'Do not leak this other pilot'})
        human = self.item.judgment
        human.overrides = {cid: 'No'}
        human.overall_override = 'Exclude'
        human.feedback = {cid: 'Leadership is missing'}
        human.save()
        config = self.item.run.settings_snapshot
        config['provider'] = 'openai'
        self.item.run.settings_snapshot = config
        self.item.run.save()
        reply = acknowledgment()
        provider_reply = ProviderResponse(result={'points': reply_points(reply), 'understand_reply': reply})
        with patch('screening.discussions.openai.api_key', return_value='test-key'), patch('screening.discussions.openai.defend', return_value=provider_reply) as send:
            response = self.post(self.path + 'discussion/conversation/messages/', {'content': 'I mean independent responsibility.'})
        self.assertEqual(response.status_code, 200, response.content)
        review = send.call_args.kwargs['review_context']
        self.assertEqual(review['human_judgment']['initial']['recommendation'], 'Include')
        self.assertEqual(review['human_judgment']['initial']['criterion_judgments'], {cid: 'Yes'})
        self.assertEqual(review['human_judgment']['current']['recommendation'], 'Exclude')
        self.assertEqual(review['human_judgment']['current']['criterion_judgments'], {cid: 'No'})
        self.assertEqual(review['rubric_conversations'][0]['content'], 'Rubric reasoning')
        self.assertTrue(review['rubric_conversations'][1]['points'][0]['quote'])
        self.assertEqual(review['second_opinion_threads'][0]['content'], 'Second opinion on the passage')
        self.assertNotIn('Do not leak', json.dumps(review))
        self.assertNotIn('override_version', json.dumps(review))
        self.assertEqual(response.json()['discussions'][0]['conversation']['messages'][-1]['understand_reply'], reply)
        # The next turn gets the acknowledgment, its structure, and all earlier Understand turns.
        with patch('screening.discussions.openai.api_key', return_value='test-key'), patch('screening.discussions.openai.defend', return_value=provider_reply) as again:
            self.post(self.path + 'discussion/conversation/messages/', {'content': 'Yes, that is right.'})
        messages = again.call_args.args[3]
        self.assertEqual([m['role'] for m in messages], ['reviewer', 'model', 'reviewer'])
        self.assertEqual(messages[1]['understand_reply'], reply)
        self.assertFalse(any(m['criterion_ids'] for m in messages))

        # Rubric sees Understand as labeled context, while its own earlier exchange
        # remains the primary conversation without duplicate context turns.
        with patch('screening.discussions.openai.api_key', return_value='test-key'), patch('screening.discussions.openai.defend', return_value=provider_reply) as rubric:
            response = self.post(self.path + 'discussion/conversation/messages/', {'content': 'I mean independent responsibility here too.', 'criterion_ids': [cid]})
        self.assertEqual(response.status_code, 200, response.content)
        primary = rubric.call_args.args[3]
        self.assertEqual([m['content'] for m in primary if m['role'] == 'reviewer'], ['Rubric reasoning', 'I mean independent responsibility here too.'])
        self.assertTrue(all(m['criterion_ids'] == [cid] for m in primary))
        review = rubric.call_args.kwargs['review_context']
        self.assertEqual(review['rubric_conversations'], [])
        self.assertEqual([m['content'] for m in review['understand_conversation'] if m['role'] == 'reviewer'], ['I mean independent responsibility.', 'Yes, that is right.'])
        self.assertEqual(review['understand_conversation'][1]['understand_reply'], reply)
        self.assertEqual(review['second_opinion_threads'][0]['content'], 'Second opinion on the passage')
        self.assertEqual(review['human_judgment']['current']['criterion_judgments'], {cid: 'No'})
        self.assertNotIn('Do not leak', json.dumps(review))
        self.assertEqual(response.json()['discussions'][0]['conversation']['messages'][-1]['understand_reply'], reply)
