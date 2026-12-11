// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { api } from '../../api';
import DirectRefinement from './DirectRefinement';
import SignalLab from './SignalLab';
import { sampleRun } from './fixtures';
import { buildRefinementInput, defaultAllowedChanges, defaultObjective } from './refinement';
import type { RefinementConfig, RefinementInput, RefinementResult } from './refinement';

const config: RefinementConfig = { ready: true, unavailable_reason: '', signature: 'refine-v1', provider: 'openai', model: 'test-model',
  instructions: 'Refine using all pilot evidence.', prompt_version: 'refine-v1', input_version: 'pilot-refinement-input-v1',
  reasoning_effort: 'low', max_output_tokens: 4096, timeout_seconds: 300 };
const preview = (input: RefinementInput) => ({ instructions: config.instructions, input_text: `Full pilot: ${input.pilot.id}\n${input.additional_instructions || '[EMPTY]'}`,
  prompt_version: config.prompt_version, refinement_signature: config.signature, input_sha256: JSON.stringify(input) });
function result(input: RefinementInput): RefinementResult {
  return { status: 'completed', output_text: '## Proposed rubric\nRequire a concrete production example.', input_snapshot: input,
    prompt_snapshot: preview(input), input_sha256: 'test-hash', prompt_version: config.prompt_version, refinement_signature: config.signature,
    provider: 'openai', requested_model: 'test-model', model: 'returned-model', request_id: 'req_test', response_id: 'resp_test', usage: {}, processed_at: '2026-10-30', error: null };
}
beforeEach(() => {
  window.history.replaceState({}, '', '/?dev=signals');
  vi.spyOn(api, 'session').mockResolvedValue({ csrfToken: 'test', user: 'owner', workspace: null, environment: 'development', autoLogin: true });
  vi.spyOn(api, 'refinementConfig').mockResolvedValue(config);
  vi.spyOn(api, 'previewRefinement').mockImplementation(async input => preview(input));
  vi.spyOn(api, 'refineRubric').mockImplementation(async input => result(input));
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });
async function ready() { await waitFor(() => expect((screen.getByRole('button', { name: 'Run direct refinement' }) as HTMLButtonElement).disabled).toBe(false)); }

it('supplies every item and original record, including unfiltered notes and newer structured replies', () => {
  const run = sampleRun('margin');
  run.items.push({ ...structuredClone(run.items[0]), id: 'second-item' });
  run.judgments.push({ ...structuredClone(run.judgments[0]), notes: 'Administrative note' });
  run.judgments[0].initial_comments = [{ content: 'Initial comment', quotes: ['Highlight'], criterion_ids: [] }];
  const before = structuredClone(run);
  const input = buildRefinementInput(run, defaultObjective, defaultAllowedChanges, '');
  expect(input.pilot.items).toHaveLength(2);
  expect(input.pilot.judgments).toEqual(run.judgments);
  expect(input.pilot.discussions).toEqual(run.discussions);
  expect(input.pilot.criteria).toEqual(run.criteria);
  expect(input.pilot.judgments[1].notes).toBe('Administrative note');
  expect(run).toEqual(before);
});

it('only runs on click and retains a stale proposal after instruction edits', async () => {
  const user = userEvent.setup();
  render(<DirectRefinement run={sampleRun('overlap')} dirtyFeedback={false} />);
  await ready();
  expect(screen.getByLabelText('Full pilot evidence').textContent).toContain('[EMPTY]');
  expect(api.refineRubric).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: 'Run direct refinement' }));
  expect(await screen.findByLabelText('Proposed rubric')).toBeTruthy();
  await user.type(screen.getByLabelText('Additional refinement instructions'), 'Keep it concise.');
  expect(screen.getByText('Needs rerun')).toBeTruthy();
  expect(screen.getByLabelText('Proposed rubric').textContent).toContain('Require a concrete');
  await ready();
  expect(api.refineRubric).toHaveBeenCalledTimes(1);
});

it('retains a failed attempt and does not retry it when inputs change', async () => {
  vi.mocked(api.refineRubric).mockRejectedValue(new Error('Connection uncertain.'));
  const user = userEvent.setup();
  render(<DirectRefinement run={sampleRun('overlap')} dirtyFeedback={false} />);
  await ready();
  await user.click(screen.getByRole('button', { name: 'Run direct refinement' }));
  expect((await screen.findByRole('alert')).textContent).toContain('Connection uncertain.');
  expect(screen.queryByLabelText('Proposed rubric')).toBeNull();
  await user.type(screen.getByLabelText('Additional refinement instructions'), 'Updated');
  await ready();
  expect(api.refineRubric).toHaveBeenCalledTimes(1);
  expect(screen.getByText('Refinement attempts & exact inputs · 1')).toBeTruthy();
});

it('captures the original input during a request and marks the result stale after edits', async () => {
  let finish!: (value: RefinementResult) => void;
  vi.mocked(api.refineRubric).mockImplementation(() => new Promise(resolve => { finish = resolve; }));
  const user = userEvent.setup();
  render(<DirectRefinement run={sampleRun('overlap')} dirtyFeedback={false} />);
  await ready();
  await user.click(screen.getByRole('button', { name: 'Run direct refinement' }));
  const captured = vi.mocked(api.refineRubric).mock.calls[0][0];
  await user.type(screen.getByLabelText('Additional refinement instructions'), 'New instruction');
  finish(result(captured));
  await screen.findByText('Needs rerun');
  expect(captured.additional_instructions).toBe('');
  expect(api.refineRubric).toHaveBeenCalledTimes(1);
});

it('blocks dirty feedback and stale previews, including late preview responses', async () => {
  let finish!: (value: ReturnType<typeof preview>) => void;
  vi.mocked(api.previewRefinement).mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
  const user = userEvent.setup();
  const run = sampleRun('overlap');
  const { rerender } = render(<DirectRefinement run={run} dirtyFeedback />);
  await waitFor(() => expect(api.previewRefinement).toHaveBeenCalledTimes(1));
  await user.type(screen.getByLabelText('Additional refinement instructions'), 'New context');
  await waitFor(() => expect(screen.getByLabelText('Full pilot evidence').textContent).toContain('New context'));
  expect((screen.getByRole('button', { name: 'Run direct refinement' }) as HTMLButtonElement).disabled).toBe(true);
  finish({ ...preview(buildRefinementInput(run, '', '', '')), input_text: 'Old evidence' });
  rerender(<DirectRefinement run={run} dirtyFeedback={false} />);
  await ready();
  expect(screen.getByLabelText('Full pilot evidence').textContent).toContain('New context');
  expect(api.refineRubric).not.toHaveBeenCalled();
});

it('toggles modes without running either model or losing a refinement proposal', async () => {
  vi.spyOn(api, 'signalConfig').mockRejectedValue(new Error('Classifier not configured for this test.'));
  vi.spyOn(api, 'classifySignal');
  const user = userEvent.setup();
  render(<SignalLab />);
  await user.click(screen.getByRole('button', { name: 'Direct rubric refinement' }));
  await ready();
  expect(api.refineRubric).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: 'Run direct refinement' }));
  await screen.findByLabelText('Proposed rubric');
  await user.click(screen.getByRole('button', { name: 'Feedback classification' }));
  expect(screen.queryByRole('region', { name: 'Direct refinement experiment' })).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Direct rubric refinement' }));
  expect(screen.getByLabelText('Proposed rubric').textContent).toContain('Require a concrete');
  expect(api.refineRubric).toHaveBeenCalledTimes(1);
  expect(api.classifySignal).not.toHaveBeenCalled();
});
