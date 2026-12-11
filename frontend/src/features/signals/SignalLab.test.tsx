// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { api } from '../../api';
import type { ClassifierConfig, ClassifierInput, ClassificationResult } from './classifier';
import SignalLab from './SignalLab';
import { sampleRun } from './fixtures';

const config: ClassifierConfig = { ready: true, unavailable_reason: '', signature: 'test-config-v1', provider: 'openai', model: 'test-model',
  prompt_version: 'feedback-eligibility-v2', input_version: 'signal-input-v1', instructions: 'Classify the reviewer contribution in a resume-screening workflow.', output_schema: {},
  threshold: 0.5, probability_kind: 'model_estimated_p_yes', reasoning_effort: 'low', max_output_tokens: 4096, timeout_seconds: 120 };
function result(input: ClassifierInput): ClassificationResult {
  return { status: 'completed', probability_yes: { rubric_clarification: 0.8, resume_specific_reasoning: 0.6, unresolved_uncertainty: 0.49 },
    labels: { rubric_clarification: true, resume_specific_reasoning: true, unresolved_uncertainty: false }, eligible: true,
    threshold: 0.5, probability_kind: 'model_estimated_p_yes', prompt_version: config.prompt_version, classifier_signature: config.signature,
    prompt_snapshot: { instructions: config.instructions, input_text: input.target.text, prompt_version: config.prompt_version, classifier_signature: config.signature, input_sha256: 'test-hash' },
    input_sha256: 'test-hash', input_snapshot: input, provider: 'openai', requested_model: 'test-model', model: 'test-model-version',
    request_id: 'req_test', response_id: 'resp_test', usage: {}, processed_at: '2026-10-24T02:00:00Z', error: null };
}
beforeEach(() => {
  window.history.replaceState({}, '', '/');
  vi.spyOn(api, 'session').mockResolvedValue({ csrfToken: 'test', user: 'owner', workspace: null, environment: 'development', autoLogin: true });
  vi.spyOn(api, 'signalConfig').mockResolvedValue(config);
  vi.spyOn(api, 'previewSignal').mockImplementation(async input => ({ instructions: config.instructions, input_text: `## Reviewer contribution to classify\n${input.target.text.trim() ? input.target.text : '[EMPTY]'}`, prompt_version: config.prompt_version, classifier_signature: config.signature, input_sha256: 'test-hash' }));
  vi.spyOn(api, 'classifySignal').mockImplementation(async input => result(input));
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); window.history.replaceState({}, '', '/'); });

it('previews only saved edits, skips empty text, and never automatically classifies', async () => {
  const user = userEvent.setup(); render(<SignalLab />);
  await waitFor(() => expect((screen.getByRole('button', { name: 'Run classification' }) as HTMLButtonElement).disabled).toBe(false));
  const selected = screen.getByLabelText('Text selected for classification');
  const original = selected.textContent;
  await user.clear(screen.getByLabelText('Final-review edit'));
  await user.type(screen.getByLabelText('Final-review edit'), 'Revised sample note.');
  expect(selected.textContent).toBe(original);
  expect((screen.getByRole('button', { name: 'Run classification' }) as HTMLButtonElement).disabled).toBe(true);
  await user.click(screen.getByRole('button', { name: 'Save sample copy' }));
  expect(selected.textContent).toBe('Revised sample note.');
  expect((screen.getByLabelText('Original sample text') as HTMLTextAreaElement).value).toBe(original);
  await user.clear(screen.getByLabelText('Final-review edit'));
  await user.click(screen.getByRole('button', { name: 'Save sample copy' }));
  expect(selected.textContent).toContain('[EMPTY]');
  await waitFor(() => expect(screen.getByLabelText('Classifier evidence').textContent).toContain('## Reviewer contribution to classify\n[EMPTY]'));
  expect(screen.getAllByText('Skipped · empty').length).toBeGreaterThan(0);
  expect((screen.getByRole('button', { name: 'Run classification' }) as HTMLButtonElement).disabled).toBe(true);
  await user.selectOptions(screen.getByLabelText('Final overall judgment'), '');
  expect(within(screen.getByRole('region', { name: 'Prepared input preview' })).getAllByText('Initial judgment · fallback')).toHaveLength(2);
  await user.click(screen.getByRole('button', { name: 'Reset sample' }));
  expect(selected.textContent).toBe(original);
  expect(api.classifySignal).not.toHaveBeenCalled();
});
it('opens an endorsement with reviewer and model context', async () => {
  const user = userEvent.setup(); render(<SignalLab />);
  await user.selectOptions(screen.getByLabelText('Sample scenario'), 'endorsement');
  await user.click(screen.getByRole('button', { name: /Conversation message · 3/ }));
  expect(screen.getByLabelText('Text selected for classification').textContent).toBe('Yes, use that definition.');
  expect(screen.getByText('Model · context only · message 2')).toBeTruthy();
  await waitFor(() => expect((screen.getByRole('button', { name: 'Run classification' }) as HTMLButtonElement).disabled).toBe(false));
  await user.click(screen.getByRole('button', { name: 'Run classification' }));
  const input = vi.mocked(api.classifySignal).mock.calls[0][0];
  expect(input.target.message_id).toBe(3);
  expect(input.context.original_conversation.map(m => m.role)).toEqual(['reviewer', 'model', 'reviewer']);
});
it('renders results only after an explicit request and marks changed context stale', async () => {
  const user = userEvent.setup(); render(<SignalLab />);
  await waitFor(() => expect(api.signalConfig).toHaveBeenCalled());
  await waitFor(() => expect((screen.getByRole('button', { name: 'Run classification' }) as HTMLButtonElement).disabled).toBe(false));
  await user.click(screen.getByRole('button', { name: 'Run classification' }));
  await screen.findByText('Eligible');
  expect(screen.getByText('0.8')).toBeTruthy();
  expect(api.classifySignal).toHaveBeenCalledTimes(1);
  await user.selectOptions(screen.getByLabelText('Final overall judgment'), 'Include');
  expect(screen.getAllByText('Needs reclassification').length).toBeGreaterThan(0);
  expect(screen.queryByText('Eligible')).toBeNull();
  expect(screen.getByText(/Previous results are retained/)).toBeTruthy();
  await waitFor(() => expect((screen.getByRole('button', { name: 'Run classification' }) as HTMLButtonElement).disabled).toBe(false));
  await user.click(screen.getByRole('button', { name: 'Run classification' }));
  await screen.findByText('Eligible');
  expect(api.classifySignal).toHaveBeenCalledTimes(2);
  expect(screen.getByText('Saved attempts & exact inputs · 2')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: /Criterion feedback/ }));
  await user.click(screen.getByRole('button', { name: /Reviewer note/ }));
  expect(screen.getByText('Eligible')).toBeTruthy();
  expect(api.classifySignal).toHaveBeenCalledTimes(2);
});
it('keeps failures distinct from exclusions and never retries automatically', async () => {
  vi.mocked(api.classifySignal).mockRejectedValue(new Error('Connection uncertain.'));
  const user = userEvent.setup(); render(<SignalLab />);
  await waitFor(() => expect(api.signalConfig).toHaveBeenCalled());
  await waitFor(() => expect((screen.getByRole('button', { name: 'Run classification' }) as HTMLButtonElement).disabled).toBe(false));
  await user.click(screen.getByRole('button', { name: 'Run classification' }));
  expect(await screen.findByRole('alert')).toBeTruthy();
  expect(screen.getAllByText('Failed').length).toBeGreaterThan(0);
  expect(screen.queryByText('Excluded')).toBeNull();
  expect(screen.getByText('Not determined')).toBeTruthy();
  expect(api.classifySignal).toHaveBeenCalledTimes(1);
});
it('retains an in-flight response with its old input and marks it stale after editing', async () => {
  let finish!: (value: ClassificationResult) => void;
  vi.mocked(api.classifySignal).mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  const user = userEvent.setup(); render(<SignalLab />);
  await waitFor(() => expect(api.signalConfig).toHaveBeenCalled());
  await waitFor(() => expect((screen.getByRole('button', { name: 'Run classification' }) as HTMLButtonElement).disabled).toBe(false));
  await user.click(screen.getByRole('button', { name: 'Run classification' }));
  expect((screen.getByRole('button', { name: 'Classifying…' }) as HTMLButtonElement).disabled).toBe(true);
  const captured = vi.mocked(api.classifySignal).mock.calls[0][0];
  await user.type(screen.getByLabelText('Original sample text'), ' Additional feedback.');
  finish(result(captured));
  await waitFor(() => expect(screen.getAllByText('Needs reclassification').length).toBeGreaterThan(0));
  expect(screen.queryByText('Eligible')).toBeNull();
  expect(api.classifySignal).toHaveBeenCalledTimes(1);
});
it('blocks requests when the provider is not configured', async () => {
  vi.mocked(api.signalConfig).mockResolvedValue({ ...config, ready: false, unavailable_reason: 'Configure a key.' });
  render(<SignalLab />);
  await screen.findByText('Configure a key.');
  expect((screen.getByRole('button', { name: 'Run classification' }) as HTMLButtonElement).disabled).toBe(true);
  expect(api.classifySignal).not.toHaveBeenCalled();
});

it('shows the server-rendered evidence and updates it only when feedback is saved', async () => {
  const user = userEvent.setup(); render(<SignalLab />);
  await waitFor(() => expect(screen.getByLabelText('Classifier evidence').textContent).toContain('## Reviewer contribution to classify'));
  const original = screen.getByLabelText('Classifier evidence').textContent;
  await user.clear(screen.getByLabelText('Final-review edit'));
  await user.type(screen.getByLabelText('Final-review edit'), 'New saved contribution.');
  expect(screen.getByLabelText('Classifier evidence').textContent).toBe(original);
  await user.click(screen.getByRole('button', { name: 'Save sample copy' }));
  await waitFor(() => expect(screen.getByLabelText('Classifier evidence').textContent).toBe('## Reviewer contribution to classify\nNew saved contribution.'));
  expect(api.classifySignal).not.toHaveBeenCalled();
});
it('does not show a delayed preview for a previously selected contribution', async () => {
  let finish!: (value: Awaited<ReturnType<typeof api.previewSignal>>) => void;
  vi.mocked(api.previewSignal).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  const user = userEvent.setup(); render(<SignalLab />);
  await waitFor(() => expect(api.previewSignal).toHaveBeenCalledTimes(1));
  await user.selectOptions(screen.getByLabelText('Sample scenario'), 'irrelevant');
  await waitFor(() => expect(screen.getByLabelText('Classifier evidence').textContent).toContain('Read this on Tuesday'));
  finish({ instructions: config.instructions, input_text: 'Outdated preview', prompt_version: config.prompt_version, classifier_signature: config.signature, input_sha256: 'old' });
  await waitFor(() => expect(screen.getByLabelText('Classifier evidence').textContent).toContain('Read this on Tuesday'));
  expect(api.classifySignal).not.toHaveBeenCalled();
});

it('loads the selected saved pilot and prepares signals for each resume', async () => {
  const run = sampleRun('overlap');
  run.id = 'saved-pilot';
  run.items.push({ ...structuredClone(run.items[0]), id: 'item-2', resume: { ...run.items[0].resume, id: 'resume-2', name: 'Second pilot resume', resume_text: 'Second complete resumeText.' } });
  run.judgments.push({ ...structuredClone(run.judgments[0]), notes: 'Second-resume reasoning.' });
  run.results.push(structuredClone(run.results[0]));
  run.total = 2;
  vi.spyOn(api, 'run').mockResolvedValue(run);
  window.history.replaceState({}, '', '/?dev=signals&run=saved-pilot');
  const user = userEvent.setup(); render(<SignalLab />);
  expect(await screen.findByText('Saved pilot · 2 resumes')).toBeTruthy();
  expect(api.run).toHaveBeenCalledWith('saved-pilot');
  expect(screen.getByText('Read-only view of saved pilot data. Edits still open in the review tab are not included.')).toBeTruthy();
  await user.selectOptions(screen.getByLabelText('Resume'), 'item-2');
  expect(screen.getByLabelText('Text selected for classification').textContent).toBe('Second-resume reasoning.');
  await waitFor(() => expect(vi.mocked(api.previewSignal).mock.calls.at(-1)?.[0].target.item_id).toBe('item-2'));
  expect(api.classifySignal).not.toHaveBeenCalled();
});
