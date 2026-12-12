// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { api } from '../../api';
import { sampleRun } from '../signals/fixtures';
import type { RefinementResult } from '../signals/refinement';
import type { PreviewRun, RubricAdjustment as Adjustment } from '../../types';
import { adjustmentDraft, RubricAdjustment } from './RubricAdjustment';

afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

it('edits rubric and reflection, preserves comments, then opens Testing after save', async () => {
  const user = userEvent.setup();
  const run: PreviewRun = {
    id: 'pilot', created: '', total: 1,
    criteria: [{ id: 'criterion', revisions: [{ version: 1, name: 'Research', instruction: 'Original rule', strict: true, weight: 'medium' }] }],
    judgments: [{ decision: 'Include', score: 4, notes: 'Saved note', submitted: true, criterion_judgments: {}, overrides: {}, feedback: { criterion: 'Saved feedback' } }],
  };
  const initial: Adjustment = {
    version: 0, criteria: [{ id: 'criterion', version: 1, name: 'Research', instruction: 'Original rule', strict: true, weight: 'medium' }],
    reflection: '', resumes: [{ id: 'item', notes: 'Saved note', feedback: { criterion: 'Saved feedback' }, messages: { 'margin:1': 'Saved comment' } }],
  };
  const onSave = vi.fn(async (draft: Adjustment) => ({ ...draft, version: 1 }));
  function Harness() {
    const [draft, setDraft] = useState(initial);
    return <RubricAdjustment run={run} draft={draft} onChange={setDraft} onBack={vi.fn()} onFinish={vi.fn()}
      onSave={async next => { const saved = await onSave(next); setDraft(saved); return saved; }} />;
  }
  render(<Harness />);
  expect(screen.getByRole('button', { name: /Prompt refinement/ })).toBeTruthy();
  expect((screen.getByRole('button', { name: /Testing/ }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByRole('complementary', { name: 'Final reflection' })).toBeTruthy();
  expect(screen.queryByRole('checkbox', { name: 'Strict decision rule' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Next steps' })).toBeNull();
  const original = screen.getByRole('region', { name: 'Latest saved criterion: Research' });
  expect(original.textContent).toContain('Original rule');
  expect(original.textContent).toContain('Weight: medium');
  await user.click(screen.getByRole('button', { name: 'View original' }));
  expect(screen.getByRole('region', { name: 'Pilot original criterion: Research' })).toBeTruthy();
  expect(screen.queryByRole('region', { name: 'AI optimization' })).toBeNull();
  expect(screen.queryByRole('region', { name: 'Review refinement' })).toBeNull();
  expect(screen.queryByText('Saved comment')).toBeNull();
  expect((screen.getByRole('button', { name: 'Continue to testing' }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getAllByRole('heading', { name: 'Research', level: 3 })).toHaveLength(2);
  expect(screen.queryByLabelText('Criterion name')).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Edit criterion name: Research' }));
  await user.clear(screen.getByLabelText('Criterion name'));
  await user.type(screen.getByLabelText('Criterion name'), 'Research fit{Enter}');
  expect(screen.queryByLabelText('Criterion name')).toBeNull();
  expect(screen.getByRole('heading', { name: 'Research fit', level: 3 })).toBeTruthy();
  await user.clear(screen.getByLabelText('Instruction'));
  await user.type(screen.getByLabelText('Instruction'), 'Revised rule');
  expect((screen.getByLabelText('Instruction') as HTMLTextAreaElement).style.height).toBe('190px');
  expect(screen.getByRole('button', { name: 'Medium weight' }).getAttribute('aria-pressed')).toBe('true');
  await user.hover(screen.getByRole('button', { name: 'High weight' }));
  expect(screen.getByRole('button', { name: 'High weight' }).getAttribute('data-filled')).toBe('true');
  expect(screen.getByRole('button', { name: 'High weight' }).getAttribute('aria-pressed')).toBe('false');
  await user.unhover(screen.getByRole('button', { name: 'High weight' }));
  expect(screen.getByRole('button', { name: 'High weight' }).getAttribute('data-filled')).toBe('false');
  expect(screen.getByRole('button', { name: 'Medium weight' }).getAttribute('data-filled')).toBe('true');
  await user.click(screen.getByRole('button', { name: 'High weight' }));
  expect(screen.getByRole('button', { name: 'High weight' }).getAttribute('aria-pressed')).toBe('true');
  await user.type(screen.getByLabelText('Your reflection'), 'Use direct evidence.');
  expect(original.textContent).toContain('Original rule');
  expect(original.textContent).not.toContain('Revised rule');
  await user.click(screen.getByRole('button', { name: 'Save prompt refinement' }));
  expect(onSave).toHaveBeenCalledWith(expect.objectContaining({
    reflection: 'Use direct evidence.',
    resumes: initial.resumes,
    criteria: [expect.objectContaining({ name: 'Research fit', instruction: 'Revised rule', weight: 'high', strict: true })],
  }));
  expect((screen.getByRole('button', { name: /Testing/ }) as HTMLButtonElement).disabled).toBe(false);
  await user.click(screen.getByRole('button', { name: 'Continue to testing' }));
  expect(screen.getByRole('heading', { name: 'Model outputs under the revised rubric' })).toBeTruthy();
  expect(screen.getByText(/Model testing is available for a saved pilot/)).toBeTruthy();
});

it('previews sample optimization and applies either the full wording or selected sentences locally', async () => {
  const user = userEvent.setup();
  const run: PreviewRun = {
    id: 'pilot', created: '', total: 1,
    criteria: [{ id: 'criterion', revisions: [{ version: 1, name: 'Research', instruction: 'Original rule', strict: true, weight: 'medium' }] }],
    judgments: [],
  };
  const initial: Adjustment = {
    version: 0, criteria: [{ id: 'criterion', version: 1, name: 'Research', instruction: 'Original rule', strict: true, weight: 'medium' }],
    reflection: '', resumes: [],
  };
  const onSave = vi.fn(async (draft: Adjustment) => draft);
  function Harness() {
    const [draft, setDraft] = useState(initial);
    return <RubricAdjustment run={run} draft={draft} onChange={setDraft} onBack={vi.fn()} onFinish={vi.fn()} onSave={onSave} />;
  }
  render(<Harness />);
  await user.click(screen.getByRole('button', { name: 'View AI preview' }));
  await user.click(screen.getByRole('button', { name: 'Hide suggestion' }));
  expect(screen.queryByRole('region', { name: 'AI optimization preview for Research' })).toBeNull();
  await user.click(screen.getByRole('button', { name: 'View AI preview' }));
  expect(screen.getByRole('region', { name: 'AI optimization preview for Research' }).textContent).toContain('AI Optimization');
  expect(screen.getByText('Suggested criterion')).toBeTruthy();
  expect(screen.queryByText(/UI preview · No AI request/)).toBeNull();
  expect(screen.queryByText(/Sample wording for/)).toBeNull();
  expect(screen.getByRole('complementary', { name: 'Final reflection' })).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Apply' }));
  expect((screen.getByLabelText('Instruction') as HTMLTextAreaElement).value).toContain('The criterion is met when the resume provides specific supporting evidence');
  expect(screen.getByRole('complementary', { name: 'Final reflection' })).toBeTruthy();
  expect(screen.queryByRole('region', { name: 'AI optimization preview for Research' })).toBeNull();
  expect(onSave).not.toHaveBeenCalled();

  await user.clear(screen.getByLabelText('Instruction'));
  await user.type(screen.getByLabelText('Instruction'), 'Original rule');
  await user.click(screen.getByRole('button', { name: 'View AI preview' }));
  await user.click(screen.getByRole('button', { name: 'Select text' }));
  let sentence = screen.getByRole('button', { name: /The criterion is met when/ });
  await user.click(sentence);
  expect(sentence.getAttribute('aria-pressed')).toBe('true');
  await user.click(screen.getByRole('button', { name: 'Exit text selection' }));
  expect(screen.getByRole('button', { name: 'Apply' })).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Select text' }));
  sentence = screen.getByRole('button', { name: /The criterion is met when/ });
  expect(sentence.getAttribute('aria-pressed')).toBe('false');
  await user.click(sentence);
  await user.click(screen.getByRole('button', { name: 'Apply selection' }));
  expect((screen.getByLabelText('Instruction') as HTMLTextAreaElement).value).toBe('Original rule\n\nThe criterion is met when the resume provides specific supporting evidence; missing or ambiguous evidence does not establish it.');
  expect(screen.getByRole('complementary', { name: 'Final reflection' })).toBeTruthy();
  expect(onSave).not.toHaveBeenCalled();
});

it('saves one criterion as a version while leaving reflection edits unsaved', async () => {
  const user = userEvent.setup();
  const run: PreviewRun = {
    id: 'pilot', created: '', total: 1,
    criteria: [{ id: 'criterion', revisions: [{ version: 1, name: 'Research', instruction: 'Pilot rule', strict: true, weight: 'medium' }] }],
    judgments: [],
  };
  const initial: Adjustment = {
    version: 0, criteria: [{ id: 'criterion', version: 1, name: 'Research', instruction: 'Pilot rule', strict: true, weight: 'medium' }],
    reflection: '', resumes: [],
  };
  const onSave = vi.fn(async (next: Adjustment) => ({ ...next, version: 1, criteria: next.criteria.map(criterion => ({ ...criterion, version: 2 })) }));
  function Harness() {
    const [draft, setDraft] = useState(initial);
    return <RubricAdjustment run={run} draft={draft} onChange={setDraft} onBack={vi.fn()} onFinish={vi.fn()} onSave={onSave} />;
  }
  render(<Harness />);
  await user.clear(screen.getByLabelText('Instruction'));
  await user.type(screen.getByLabelText('Instruction'), 'Saved rule');
  await user.type(screen.getByLabelText('Your reflection'), 'Unsaved thought');
  await user.click(screen.getByRole('button', { name: 'Save version' }));
  expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ reflection: '', criteria: [expect.objectContaining({ instruction: 'Saved rule' })] }));
  const latest = await screen.findByRole('region', { name: 'Latest saved criterion: Research' });
  expect(latest.textContent).toContain('Latest version · v2');
  expect(latest.textContent).toContain('Saved rule');
  expect((screen.getByLabelText('Your reflection') as HTMLTextAreaElement).value).toBe('Unsaved thought');
  expect((screen.getByRole('button', { name: 'Save version' }) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByRole('button', { name: 'Save prompt refinement' }) as HTMLButtonElement).disabled).toBe(false);
  await user.click(screen.getByRole('button', { name: 'View original' }));
  expect(screen.getByRole('region', { name: 'Pilot original criterion: Research' }).textContent).toContain('Pilot rule');
});

it('keeps AI wording tinted after Apply and clears it after Save version', async () => {
  const user = userEvent.setup();
  const run: PreviewRun = {
    id: 'pilot', created: '', total: 1,
    criteria: [{ id: 'criterion', revisions: [{ version: 1, name: 'Research', instruction: 'Original rule', strict: true, weight: 'medium' }] }],
    judgments: [],
  };
  const initial: Adjustment = {
    version: 0, criteria: [{ id: 'criterion', version: 1, name: 'Research', instruction: 'Original rule', strict: true, weight: 'medium' }],
    reflection: '', resumes: [],
  };
  function Harness() {
    const [draft, setDraft] = useState(initial);
    return <RubricAdjustment run={run} draft={draft} onChange={setDraft} onBack={vi.fn()} onFinish={vi.fn()}
      onSave={async next => ({ ...next, version: 1, criteria: next.criteria.map(criterion => ({ ...criterion, version: 2 })) })} />;
  }
  const { container } = render(<Harness />);
  await user.click(screen.getByRole('button', { name: 'View AI preview' }));
  await user.click(screen.getByRole('button', { name: 'Select text' }));
  expect(container.querySelector('.adjustment-optimization-suggestion .adjustment-ai-text')?.textContent).toContain('The criterion is met');
  await user.click(screen.getByRole('button', { name: 'Exit text selection' }));
  await user.click(screen.getByRole('button', { name: 'Apply' }));
  expect(container.querySelector('.adjustment-instruction-highlight .adjustment-ai-text')?.textContent).toContain('The criterion is met');
  expect((screen.getByLabelText('Instruction') as HTMLTextAreaElement).value).toContain('The criterion is met');
  await user.click(screen.getByRole('button', { name: 'Save version' }));
  expect(container.querySelector('.adjustment-instruction-highlight')).toBeNull();
});

it('runs direct refinement from the saved pilot only when Generate is clicked', async () => {
  // Reduced motion shows the suggestion at once instead of typing it out on a timer.
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: query.includes('reduce'), media: query, addEventListener() {}, removeEventListener() {} }));
  const user = userEvent.setup();
  const run = sampleRun('overlap');
  run.criteria.push({ id: 'research', revisions: [{ version: 1, name: 'Research', instruction: 'Original research rule.', strict: false, weight: 'medium' }] });
  const initial = adjustmentDraft(run, run);
  initial.criteria[0].instruction = 'Working draft rule.';
  initial.reflection = 'Require clear evidence.';
  const session = vi.spyOn(api, 'session').mockResolvedValue({ csrfToken: 'test', user: 'owner', workspace: null, environment: 'development', autoLogin: true });
  const config = vi.spyOn(api, 'refinementConfig').mockResolvedValue({ ready: true, unavailable_reason: '', signature: 'test', provider: 'openai', model: 'test',
    instructions: '', prompt_version: 'test', input_version: 'pilot-refinement-input-v1', reasoning_effort: 'low', max_output_tokens: 4096, timeout_seconds: 300 });
  const refine = vi.spyOn(api, 'refineRubric').mockImplementation(async input => ({
    status: 'completed', output_text: '| deployment — Production Python experience | Yes when the resume documents use of Python in a production project. | Require a concrete production deployment example. | Clarified | sample-item-1 | Yes → Yes |\n| research — Research | Original research rule. | Require a peer-reviewed publication. | Clarified | sample-item-1 | No → No |',
    input_snapshot: input, prompt_snapshot: { instructions: '', input_text: '', prompt_version: 'test', refinement_signature: 'test', input_sha256: 'hash' },
    input_sha256: 'hash', prompt_version: 'test', refinement_signature: 'test', provider: 'openai', requested_model: 'test', model: 'test',
    request_id: 'request', response_id: 'response', usage: {}, processed_at: '', error: null,
  } satisfies RefinementResult));
  function Harness() {
    const [draft, setDraft] = useState(initial);
    return <RubricAdjustment run={run} saved={run} draft={draft} onChange={setDraft} onBack={vi.fn()} onFinish={vi.fn()}
      onSave={async next => next} />;
  }
  const { container } = render(<Harness />);
  expect(refine).not.toHaveBeenCalled();
  await user.click(screen.getAllByRole('button', { name: 'Generate suggestion' })[0]);
  // The highlight splits changed text into spans, so compare the whole suggestion.
  const suggestion = (name: string) => screen.getByRole('region', { name: `AI optimization preview for ${name}` }).textContent;
  await waitFor(() => expect(suggestion('Production Python experience')).toContain('Require a concrete production deployment example.'));
  expect(session).toHaveBeenCalledTimes(1);
  expect(config).toHaveBeenCalledTimes(1);
  expect(refine).toHaveBeenCalledTimes(1);
  expect(refine.mock.calls[0][0].pilot.items).toHaveLength(1);
  expect(refine.mock.calls[0][0].pilot.adjustment?.criteria[0].instruction).toBe('Working draft rule.');
  expect(refine.mock.calls[0][0].pilot.adjustment?.reflection).toBe('Require clear evidence.');
  await user.click(screen.getByRole('button', { name: 'Generate suggestion' }));
  await waitFor(() => expect(suggestion('Research')).toContain('Require a peer-reviewed publication.'));
  expect(refine).toHaveBeenCalledTimes(1);
  await user.click(screen.getByRole('button', { name: 'Generate suggestion' }));
  await user.click(screen.getByRole('button', { name: 'Apply' }));
  expect((screen.getAllByLabelText('Instruction')[0] as HTMLTextAreaElement).value).toBe('Require a concrete production deployment example.');
  expect(container.querySelector('.adjustment-instruction-highlight .adjustment-ai-text')?.textContent).toContain('Require a concrete');
  await user.click(screen.getAllByRole('button', { name: 'Generate suggestion' })[0]);
  await waitFor(() => expect(refine).toHaveBeenCalledTimes(2));
});

it('shows unavailable direct refinement without sending or retrying a provider request', async () => {
  const user = userEvent.setup();
  const run = sampleRun('overlap');
  vi.spyOn(api, 'session').mockResolvedValue({ csrfToken: 'test', user: 'owner', workspace: null, environment: 'development', autoLogin: true });
  vi.spyOn(api, 'refinementConfig').mockResolvedValue({ ready: false, unavailable_reason: 'Configure the OpenAI provider.', signature: 'test', provider: 'fake', model: 'test',
    instructions: '', prompt_version: 'test', input_version: 'pilot-refinement-input-v1', reasoning_effort: 'low', max_output_tokens: 4096, timeout_seconds: 300 });
  const refine = vi.spyOn(api, 'refineRubric');
  render(<RubricAdjustment run={run} saved={run} draft={adjustmentDraft(run, run)} onChange={vi.fn()} onBack={vi.fn()} onFinish={vi.fn()} onSave={async next => next} />);
  await user.click(screen.getByRole('button', { name: 'Generate suggestion' }));
  expect((await screen.findByRole('alert')).textContent).toContain('Configure the OpenAI provider.');
  expect(refine).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: 'Hide suggestion' }));
  await user.click(screen.getByRole('button', { name: 'Generate suggestion' }));
  expect(refine).not.toHaveBeenCalled();
});
