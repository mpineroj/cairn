// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { api } from '../../api';
import { emptyJudgment } from '../../types';
import type { ModelResult, SavedRun } from '../../types';
import { SavedScreening } from './SavedScreening';
import { configureTracking, trackingForTests } from '../../tracking';
import { debateQuestions, demoCriteria, outcomeConcession } from '../../demoPresentation';

vi.mock('../../api', () => ({ api: { submitJudgment: vi.fn(), retryResume: vi.fn(), saveOverrides: vi.fn(), run: vi.fn(), sendDiscussionMessage: vi.fn(), saveDemoConcession: vi.fn(), respondToComment: vi.fn(), finishDiscussion: vi.fn(), candidates: vi.fn(), addResume: vi.fn(), addRandomResume: vi.fn(), saveAdjustment: vi.fn(), rubricTest: vi.fn() } }));
afterEach(() => { cleanup(); vi.unstubAllGlobals(); trackingForTests.reset(); });
const model: ModelResult = { decision: 'Maybe', score: 3, rationale: 'Simulated overall rationale', criteria: { c: { answer: 'Maybe', rationale: 'Simulated criterion rationale' } } };
let stored: SavedRun;
beforeEach(() => {
  vi.resetAllMocks();
  HTMLElement.prototype.scrollTo = vi.fn();
  stored = {
    id: 'run', created: '2026-09-30T12:00:00Z', total: 2,
    criteria: [{ id: 'c', revisions: [{ version: 1, name: 'Outcomes', instruction: 'Original frozen instruction', strict: true }] }],
    judgments: [emptyJudgment(), emptyJudgment()], settings: { provider: 'fake', model: 'deterministic-v1' },
    items: [0, 1].map(i => ({ id: `item-${i}`, resume: { id: `resume-${i}`, name: `Imported resume ${i}`, filename: "sample.pdf", resume_text: `Saved resumeText ${i}` } })),
    results: [null, null],
  };
  vi.mocked(api.submitJudgment).mockImplementation(async (_run, index, judgment) => {
    stored.judgments[index] = { ...judgment, submitted: true, override_version: 0 };
    stored.results[index] = { status: 'completed', provider: 'fake', result: model };
    return structuredClone(stored);
  });
  vi.mocked(api.saveOverrides).mockImplementation(async (_run, index, judgment) => {
    stored.judgments[index] = { ...judgment, override_version: (judgment.override_version ?? 0) + 1 };
    return structuredClone(stored);
  });
  vi.mocked(api.run).mockImplementation(async () => structuredClone(stored));
  vi.mocked(api.rubricTest).mockResolvedValue({ test: null });
});

type User = ReturnType<typeof userEvent.setup>;

// The blind flow keeps comments and rubric scoring together before reveal.
async function submit(user: User, comment = 'Independent assessment') {
  if (comment) {
    await user.type(screen.getByRole('textbox', { name: 'Comment' }), comment);
    await user.click(screen.getByRole('button', { name: 'Add comment' }));
  }

  await user.click(screen.getByRole('button', { name: 'Include' }));
  await user.click(screen.getByRole('button', { name: '4' }));
  await user.click(screen.getByRole('button', { name: 'Submit judgement' }));
}

async function confirmNext(user: User) {
  const opener = screen.queryByRole('button', { name: 'Submit Recommendation' });
  if (opener) await user.click(opener);
  await user.click(within(screen.getByRole('group', { name: 'Final overall judgement' })).getByRole('button', { name: 'Include' }));
  await user.click(screen.getByRole('button', { name: /Confirm judgement and/ }));
}

// Post-reveal criterion overrides are confirmed in Rubric mode, then the detail is closed.
async function overrideCriterion(user: User, name: string, label: 'Fails' | 'Maybe' | 'Meets') {
  const rubric = screen.getByRole('button', { name: 'Rubric' });
  if (rubric.getAttribute('aria-pressed') !== 'true') await user.click(rubric);
  await user.click(screen.getByRole('button', { name: `Confirm Judgement for ${name}` }));
  await user.click(within(screen.getByRole('group', { name: `Final judgement for ${name}` })).getByRole('button', { name: label }));
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement' }));
  const back = screen.queryByRole('button', { name: 'All Criteria' });
  if (back) await user.click(back);
}

it('starts demo pilots with preloaded comments hidden until the reviewer reveals them', async () => {
  stored.settings.demo = true;
  stored.judgments[0].initial_comments = [{ content: 'This outcome may not be public.', quotes: ['Saved resumeText 0'], criterion_ids: ['c'] }];
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);

  expect(screen.getByRole('button', { name: 'Show comments' }).getAttribute('aria-pressed')).toBe('false');
  expect(document.querySelector('.annotated')?.classList.contains('comments-hidden')).toBe(true);
  await userEvent.setup().click(screen.getByRole('button', { name: 'Show comments' }));
  expect(screen.getByRole('button', { name: 'Hide comments' }).getAttribute('aria-pressed')).toBe('true');
  expect(document.querySelector('.annotated')?.classList.contains('comments-hidden')).toBe(false);
});

it('replays a criterion exchange and confirms its judgment without ending the shared discussion', async () => {
  vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener: vi.fn(), removeEventListener: vi.fn() }));
  stored.settings.provider = 'demo_preset';
  stored.total = 1;
  stored.items = stored.items.slice(0, 1);
  stored.results = stored.results.slice(0, 1);
  stored.judgments = stored.judgments.slice(0, 1);
  stored.criteria[0].revisions[0].name = demoCriteria[0][0];
  stored.judgments[0] = { ...emptyJudgment(), submitted: true, decision: 'Maybe', score: 3, criterion_judgments: { c: 'No' }, overrides: { c: 'No' } };
  stored.results[0] = { status: 'completed', provider: 'demo_preset', result: model };
  stored.discussions = [{ margin: null, conversation: { finished_at: null, outcome: null, messages: [
    { id: 1, role: 'reviewer', content: debateQuestions[0], criterion_ids: ['c'] },
    { id: 2, role: 'model', content: 'The paper does not report benefit receipt.', criterion_ids: ['c'] },
  ] } }];
  vi.mocked(api.saveDemoConcession).mockImplementation(async (_run, _index, content, criterionId) => {
    stored.discussions![0]!.conversation!.messages.push({ id: 3, role: 'reviewer', content, criterion_ids: [criterionId] });
    return structuredClone(stored);
  });
  const onSaved = vi.fn();
  const onExit = vi.fn();
  const view = render(<SavedScreening initialRun={stored} presentationStep={3} presentationFillRequest={0} onSaved={onSaved} onExit={onExit} />);
  await userEvent.setup().click(screen.getByRole('button', { name: `Edit Fails judgement for ${demoCriteria[0][0]}` }));
  expect((screen.getByRole('textbox', { name: `Response to ${demoCriteria[0][0]}` }) as HTMLTextAreaElement).value).toBe('');
  expect(within(screen.getByRole('group', { name: `Final judgement for ${demoCriteria[0][0]}` })).getByRole('button', { name: 'Fails' }).getAttribute('aria-pressed')).toBe('true');
  view.rerender(<SavedScreening initialRun={stored} presentationStep={3} presentationFillRequest={1} onSaved={onSaved} onExit={onExit} />);
  expect((screen.getByRole('textbox', { name: `Response to ${demoCriteria[0][0]}` }) as HTMLTextAreaElement).value).toBe(debateQuestions[0]);
  expect(await screen.findByText('The paper does not report benefit receipt.')).toBeTruthy();
  expect(await screen.findByText(outcomeConcession)).toBeTruthy();
  expect(await screen.findByRole('button', { name: 'Confirmed' })).toBeTruthy();
  expect(within(screen.getByRole('group', { name: `Final judgement for ${demoCriteria[0][0]}` })).getByRole('button', { name: 'Meets' }).getAttribute('aria-pressed')).toBe('true');
  expect(api.sendDiscussionMessage).not.toHaveBeenCalled();
  expect(api.finishDiscussion).not.toHaveBeenCalled();
});

it('submits before reveal, saves overrides separately, and resumes the first unfinished resume', async () => {
  const user = userEvent.setup();
  const onSaved = vi.fn();
  const first = render(<SavedScreening initialRun={structuredClone(stored)} onSaved={onSaved} onExit={vi.fn()} />);
  expect(screen.getByText('Imported resume 0')).toBeTruthy();
  expect(screen.queryByText('AI recommendation')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Submit Recommendation' })).toBeNull();
  expect(screen.getByText('0 of 1 scored')).toBeTruthy();

  const answers = within(screen.getByRole('group', { name: 'Judgment for Outcomes' }));
  await user.click(answers.getByRole('button', { name: 'Maybe' }));
  expect(answers.getByRole('button', { name: 'Maybe' }).getAttribute('aria-pressed')).toBe('true');
  await user.click(answers.getByRole('button', { name: 'Maybe' }));
  expect(answers.getByRole('button', { name: 'Maybe' }).getAttribute('aria-pressed')).toBe('false');
  await user.click(answers.getByRole('button', { name: 'Meets' }));
  expect(answers.getByRole('button', { name: 'Meets' }).getAttribute('aria-pressed')).toBe('true');
  expect(screen.getByText('1 of 1 scored')).toBeTruthy();
  await submit(user);
  expect(await screen.findByText('AI recommendation')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Submit Recommendation' })).toBeTruthy();
  expect(api.submitJudgment).toHaveBeenCalledTimes(1);
  expect(vi.mocked(api.submitJudgment).mock.calls[0][2]).toMatchObject({ criterion_judgments: { c: 'Yes' }, initial_comments: [{ content: 'Independent assessment' }] });
  expect((screen.getByRole('button', { name: 'Back' }) as HTMLButtonElement).disabled).toBe(true);
  await user.click(screen.getByRole('button', { name: 'Rubric' }));
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Outcomes' }));
  expect(screen.getByText('Original frozen instruction')).toBeTruthy();
  await user.click(within(screen.getByRole('group', { name: 'Final judgement for Outcomes' })).getByRole('button', { name: 'Fails' }));
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement' }));
  // A judgment that differs from both earlier answers asks for a reason before closing.
  expect(screen.getByPlaceholderText('Tell the system why you changed your mind...')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'All Criteria' }));
  expect(screen.getByRole('button', { name: 'Edit Fails judgement for Outcomes' })).toBeTruthy();
  await confirmNext(user);
  await user.click(await screen.findByRole('button', { name: /Continue with the next unscreened resume/ }));
  expect(await screen.findByText('Imported resume 1')).toBeTruthy();
  expect(screen.queryByText('AI recommendation')).toBeNull();
  expect(stored.judgments[0].decision).toBe('Include');
  expect(stored.judgments[0].criterion_judgments).toEqual({ c: 'Yes' });
  expect(stored.judgments[0].overrides).toEqual({ c: 'No' });
  expect(stored.judgments[0].overall_override).toBe('Include');
  first.unmount();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={onSaved} onExit={vi.fn()} />);
  expect(screen.getByText('Imported resume 1')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Previous resume' }));
  expect(await screen.findByRole('button', { name: 'Show comment 1: Independent assessment' })).toBeTruthy();
});

it('saves criterion edits before going back and preserves them if saving fails', async () => {
  stored.judgments = stored.judgments.map(j => ({ ...j, submitted: true, decision: 'Include', score: 4 }));
  stored.results = stored.results.map(() => ({ status: 'completed', provider: 'fake', result: model }));
  const user = userEvent.setup();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  await confirmNext(user);
  expect(screen.getByText('Imported resume 1')).toBeTruthy();
  await overrideCriterion(user, 'Outcomes', 'Fails');
  vi.mocked(api.saveOverrides).mockRejectedValueOnce(new Error('Could not save overrides'));
  await user.click(screen.getByRole('button', { name: 'Back' }));
  expect((await screen.findByRole('alert')).textContent).toContain('Could not save');
  expect(screen.getByText('Imported resume 1')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Edit Fails judgement for Outcomes' })).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Back' }));
  expect(await screen.findByText('Imported resume 0')).toBeTruthy();
  expect(stored.judgments[1].overrides).toEqual({ c: 'No' });
});

it('keeps the blind draft and hides results after a failed submission', async () => {
  vi.mocked(api.submitJudgment).mockRejectedValueOnce(new Error('Connection lost'));
  const user = userEvent.setup();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  await submit(user);
  expect((await screen.findByRole('alert')).textContent).toContain('Connection lost');
  expect(screen.queryByText('AI recommendation')).toBeNull();
  expect(screen.getByRole('button', { name: 'Include' }).getAttribute('aria-pressed')).toBe('true');
  expect(within(screen.getByRole('complementary', { name: 'Note 1' })).getByText('Independent assessment')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Submit judgement' }));
  expect(await screen.findByText('AI recommendation')).toBeTruthy();
  expect(vi.mocked(api.submitJudgment).mock.calls[1][2]).toMatchObject({ decision: 'Include', score: 4, initial_comments: [{ content: 'Independent assessment' }] });
});

it('shows pending and failed responses without inventing a decision, then reveals when ready', async () => {
  stored.judgments[0] = { ...emptyJudgment(), submitted: true, decision: 'Include', score: 4 };
  stored.results[0] = { status: 'pending', provider: 'fake', result: null };
  // Both submitted so resume starts at the pending first resume.
  stored.judgments[1] = { ...stored.judgments[0] };
  const user = userEvent.setup();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  expect(screen.getByRole('status').textContent).toContain('Waiting');
  expect(screen.queryByText('AI recommendation')).toBeNull();
  stored.results[0] = { status: 'failed', provider: 'fake', result: null };
  await user.click(screen.getByRole('button', { name: 'Check result' }));
  expect(screen.getByRole('status').textContent).toContain('failed');
  expect(screen.getByRole('button', { name: 'Retry resume' })).toBeTruthy();
  stored.results[0] = { status: 'completed', provider: 'fake', result: model };
  await user.click(screen.getByRole('button', { name: 'Check result' }));
  expect(await screen.findByText('AI recommendation')).toBeTruthy();
});

it('queues an explicit retry and hides the retry button while the response is pending', async () => {
  stored.settings = { provider: 'openai', model: 'gpt-6-sol' };
  stored.judgments[0] = { ...emptyJudgment(), submitted: true, decision: 'Include', score: 4 };
  stored.judgments[1] = { ...stored.judgments[0] };
  stored.results[0] = { status: 'failed', provider: 'openai', result: null, error: 'Connection timed out.' };
  vi.mocked(api.retryResume).mockImplementation(async () => {
    stored.results[0] = { status: 'pending', provider: 'openai', result: null };
    return structuredClone(stored);
  });
  const user = userEvent.setup();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  expect(screen.getByText(/may repeat a billed OpenAI request/)).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Retry resume' }));
  expect(api.retryResume).toHaveBeenCalledTimes(1);
  expect(screen.queryByRole('button', { name: 'Retry resume' })).toBeNull();
  expect(screen.getByRole('status').textContent).toContain('Waiting');
});

it('retains overrides and stays on the current resume if saving fails', async () => {
  const user = userEvent.setup();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  await submit(user);
  await overrideCriterion(user, 'Outcomes', 'Fails');
  vi.mocked(api.saveOverrides).mockRejectedValueOnce(new Error('Could not save overrides'));
  await confirmNext(user);
  expect((await screen.findByRole('alert')).textContent).toContain('Could not save');
  expect(screen.getByText('Imported resume 0')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Edit Fails judgement for Outcomes' })).toBeTruthy();
});

it('labels OpenAI results with their saved model without claiming they are simulated', async () => {
  stored.settings = { provider: 'openai', model: 'gpt-6-sol' };
  stored.judgments = stored.judgments.map(j => ({ ...j, submitted: true, decision: 'Include', score: 4 }));
  stored.results = stored.results.map(() => ({ status: 'completed', provider: 'openai', result: { ...model, rationale: 'ResumeText reports measured outcomes.' } }));
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  expect(screen.getByText('ResumeText reports measured outcomes.')).toBeTruthy();
  expect(screen.getAllByText(/gpt-6-sol/).length).toBeGreaterThan(0);
  expect(screen.queryByText('No model was called.')).toBeNull();
  expect(screen.queryByText(/responses are simulated/)).toBeNull();
});

it('explains an offline worker and resumes an outstanding model response after all judgments are submitted', () => {
  stored.settings = { provider: 'openai', model: 'gpt-6-sol' };
  stored.workerRunning = false;
  stored.judgments = stored.judgments.map(j => ({ ...j, submitted: true, decision: 'Include', score: 4, revealed_at: '2026-10-01T12:00:00Z' }));
  stored.results = [{ status: 'completed', provider: 'openai', result: model }, { status: 'pending', provider: 'openai', result: null }];
  stored.judgments[1].revealed_at = null;
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  expect(screen.getByText('Imported resume 1')).toBeTruthy();
  expect(screen.getByRole('status').textContent).toContain('worker is offline');
  expect(screen.getByRole('status').textContent).toContain('waiting for it to reconnect');
});

it('confirms criterion judgments in Rubric mode and continues the criterion thread', async () => {
  stored.criteria.push({ id: 'c2', revisions: [{ version: 1, name: 'Experience', instruction: 'Evaluate experience', strict: false }] });
  stored.judgments = stored.judgments.map(j => ({ ...j, submitted: true, decision: 'Include', score: 4 }));
  stored.judgments[0].criterion_judgments = { c: 'No' };
  const longRationale = 'Extensive molecular plant pathology and host microbe research includes maize disease resistance pathogen defense signaling and beneficial microbes across several projects';
  stored.results = stored.results.map(() => ({ status: 'completed', provider: 'fake', result: { ...model, criteria: { c: { answer: 'Maybe', rationale: longRationale } } } }));
  stored.discussions = [null, null];
  vi.mocked(api.sendDiscussionMessage).mockImplementation(async (_run, index, mode, content, quotes = [], _thread, criterionIds = []) => {
    const messages = stored.discussions![index]?.[mode]?.messages ?? [];
    stored.discussions![index] = { conversation: null, margin: null, ...stored.discussions![index], [mode]: { finished_at: null, outcome: null, messages: [...messages,
      { id: messages.length + 1, role: 'reviewer', content, quotes, criterion_ids: criterionIds }, { id: messages.length + 2, role: 'model', content: 'I maintain Maybe.', criterion_ids: criterionIds }] } };
    return structuredClone(stored);
  });
  const user = userEvent.setup();
  const onNavigate = vi.fn();
  const view = render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} onNavigate={onNavigate} />);
  await user.click(screen.getByRole('button', { name: 'Rubric' }));
  expect(screen.getByRole('button', { name: 'Rubric' }).getAttribute('aria-pressed')).toBe('true');
  const criteriaList = screen.getByRole('list', { name: 'Judgments by criterion' });
  expect(criteriaList.querySelectorAll(':scope > li')).toHaveLength(2);
  const criterion = criteriaList.querySelector<HTMLElement>(':scope > li')!;
  expect(criterion.textContent).toContain('Your judgmentFails');
  expect(criterion.textContent).toContain('AI judgmentMaybe');
  expect(within(criterion).getByRole('img', { name: 'AI justification' })).toBeTruthy();
  expect(criterion.textContent).toContain('Extensive molecular plant pathology and host microbe research includes maize disease resistance pathogen defense signaling...');
  expect(criterion.textContent).not.toContain('beneficial microbes');
  await user.click(within(criterion).getByRole('button', { name: 'Confirm Judgement for Outcomes' }));
  expect(criteriaList.querySelectorAll(':scope > li')).toHaveLength(1);
  expect(screen.getByText('Original frozen instruction')).toBeTruthy();
  expect(screen.getByText(longRationale)).toBeTruthy();
  await user.click(within(screen.getByRole('group', { name: 'Final judgement for Outcomes' })).getByRole('button', { name: 'Meets' }));
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement' }));
  expect(screen.getByRole('button', { name: 'Confirmed' })).toBeTruthy();
  await user.type(screen.getByRole('textbox', { name: 'Response to Outcomes' }), 'The resumeText has no baseline');
  await user.click(screen.getByRole('button', { name: 'Send response' }));
  expect((await screen.findByText('I maintain Maybe.')).closest('ol')?.getAttribute('aria-label')).toBe('Conversation for Outcomes');
  expect(api.sendDiscussionMessage).toHaveBeenCalledWith(expect.anything(), 0, 'conversation', 'The resumeText has no baseline', [], undefined, ['c']);
  // Pending criterion revisions are saved before the model sees the thread.
  expect(api.saveOverrides).toHaveBeenCalledWith(expect.anything(), 0, expect.objectContaining({ overrides: { c: 'Yes' } }));
  expect((screen.getByRole('textbox', { name: 'Response to Outcomes' }) as HTMLTextAreaElement).value).toBe('');
  await user.click(screen.getByRole('button', { name: 'All Criteria' }));
  expect(criteriaList.querySelectorAll(':scope > li')).toHaveLength(2);
  expect(screen.getByRole('button', { name: 'Edit Meets judgement for Outcomes' })).toBeTruthy();
  view.rerender(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} onNavigate={onNavigate} navigationRequest={{ id: 1, destination: 'rubric' }} />);
  await waitFor(() => expect(onNavigate).toHaveBeenCalledWith('rubric'));
  expect(api.saveOverrides).toHaveBeenLastCalledWith(expect.anything(), 0, expect.objectContaining({ overrides: { c: 'Yes' } }));
});

it('keeps the draft when the model reply fails', async () => {
  stored.judgments = stored.judgments.map(j => ({ ...j, submitted: true, decision: 'Include', score: 4 }));
  stored.results = stored.results.map(() => ({ status: 'completed', provider: 'fake', result: model }));
  vi.mocked(api.sendDiscussionMessage).mockRejectedValue(new Error('OpenAI rate limit reached.'));
  const user = userEvent.setup();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Assistant' }));
  await user.type(screen.getByLabelText('Message to the model'), 'Why Maybe?');
  await user.click(screen.getByRole('button', { name: 'Send message' }));
  expect((await screen.findByRole('alert')).textContent).toBe('OpenAI rate limit reached.');
  expect((screen.getByLabelText('Message to the model') as HTMLTextAreaElement).value).toBe('Why Maybe?');
});

// Select a phrase inside one resumeText paragraph, even after highlights split its text.
function select(paragraph: number, phrase: string) {
  const element = document.querySelector<HTMLElement>(`[data-paragraph="${paragraph}"]`)!;
  const walker = document.createTreeWalker(element, NodeFilter.SHOW_TEXT);
  let node: Node | null;
  while ((node = walker.nextNode()) && !node.textContent!.includes(phrase));
  const start = node!.textContent!.indexOf(phrase);
  const range = document.createRange();
  range.setStart(node!, start);
  range.setEnd(node!, start + phrase.length);
  window.getSelection()!.removeAllRanges();
  window.getSelection()!.addRange(range);
  fireEvent.mouseUp(element);
}

it('anchors a comment to several passages and flags second-opinion citations missing from the resume', async () => {
  stored.items[0].resume.resume_text = 'Outcomes were measured over two years.\n\nNo baseline was reported.';
  vi.mocked(api.submitJudgment).mockImplementation(async (_run, index, judgment) => {
    stored.judgments[index] = { ...judgment, submitted: true, override_version: 0 };
    stored.results[index] = { status: 'completed', provider: 'fake', result: model };
    stored.discussions = [{ conversation: null, margin: { finished_at: null, outcome: null,
      messages: (judgment.initial_comments ?? []).map((comment, i) => ({ id: i + 1, role: 'reviewer', thread: i + 1, ...comment })) } }, null];
    return structuredClone(stored);
  });
  vi.mocked(api.respondToComment).mockImplementation(async (_run, index, thread) => {
    stored.discussions![index]!.margin!.messages.push({ id: 2, role: 'model', thread, content: '', quotes: ['measured over two years', 'a randomised trial'],
      points: [{ claim: 'The machine thinks outcomes were measured.', quote: 'measured over two years' },
        { claim: 'The machine thinks a trial ran.', quote: 'a randomised trial' }, { claim: 'Score holds.', quote: '' }] });
    return structuredClone(stored);
  });
  const user = userEvent.setup();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  expect(screen.getByText(/No passage selected/)).toBeTruthy();
  select(1, 'baseline');
  select(0, 'Outcomes');
  select(0, 'Outcomes');
  expect(await screen.findByText('“baseline”')).toBeTruthy();
  expect(screen.getByText('“Outcomes”')).toBeTruthy();
  expect(document.querySelectorAll('mark.draft')).toHaveLength(2);
  fireEvent.mouseEnter(document.querySelector('mark.draft')!);
  await user.click(await screen.findByRole('button', { name: 'Clear selection' }));
  expect(screen.queryByText('“Outcomes”')).toBeNull();
  select(0, 'Outcomes');
  await user.click(within(screen.getByText('“Outcomes”')).getByRole('button', { name: 'Clear' }));
  select(0, 'Outcomes');
  await submit(user, 'Without a baseline this is not an outcome');
  expect(vi.mocked(api.submitJudgment).mock.calls[0][2].initial_comments).toEqual([
    { content: 'Without a baseline this is not an outcome', quotes: ['baseline', 'Outcomes'], criterion_ids: [] }]);
  expect([...document.querySelectorAll('mark.objection')].map(m => m.textContent)).toEqual(['Outcomes', 'baseline']);
  const note = await screen.findByRole('complementary', { name: 'Note 1' });
  await user.click(within(note).getByRole('button', { name: 'Get Second Opinion?' }));
  expect(api.respondToComment).toHaveBeenCalledWith(expect.anything(), 0, 1);
  expect(await within(note).findByText('The machine thinks outcomes were measured.')).toBeTruthy();
  expect(within(note).getAllByRole('listitem').map(li => li.textContent)).toEqual([
    'The machine thinks outcomes were measured.', 'The machine thinks a trial ran. · passage not in the resume', 'Score holds.']);
  expect(note.textContent).not.toContain('measured over two years');
  expect(document.querySelector('mark.citation')?.textContent).toBe('measured over two years');
  expect(document.querySelectorAll('mark.lit')).toHaveLength(0);
  await user.click(within(note).getByText('The machine thinks outcomes were measured.'));
  expect([...document.querySelectorAll('mark.lit')].map(m => m.textContent)).toEqual(['measured over two years']);
  expect(note.className).toContain('active');
});

it('shows second opinions as cited prose with one question and highlights the cited passage', async () => {
  stored.items[0].resume.resume_text = 'Outcomes were measured over two years.\n\nNo baseline was reported.';
  stored.judgments = stored.judgments.map(j => ({ ...j, submitted: true, decision: 'Include', score: 4 }));
  stored.results = stored.results.map(() => ({ status: 'completed', provider: 'fake', result: model }));
  const quote = 'measured over two years';
  const reply = { kind: 'explanation' as const, response: { text: "You're right, but outcomes are reported.", citations: [quote] }, alternative: { text: '', citations: [] },
    questions: [{ text: 'Does a two-year window count for you?', citations: [] }], next_step: { text: '', citations: [] } };
  stored.discussions = [{ conversation: null, margin: { finished_at: null, outcome: null, messages: [
    { id: 1, role: 'reviewer', content: 'No baseline here.', thread: 1 },
    { id: 2, role: 'model', content: reply.response.text, quotes: [quote], points: [{ claim: reply.response.text, quote }], understand_reply: reply, thread: 1 },
  ] } }, null];
  const user = userEvent.setup();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  const note = within(screen.getByRole('complementary', { name: 'Note 1' }));
  expect(note.getByText(/You're right, but outcomes are reported\./)).toBeTruthy();
  expect(note.getByText('Worth asking')).toBeTruthy();
  expect(note.getByText('Does a two-year window count for you?')).toBeTruthy();
  expect(document.querySelector('.note-points')).toBeNull();
  const citation = document.querySelector<HTMLElement>('mark.citation')!;
  expect(citation.textContent).toBe(quote);
  citation.scrollIntoView = vi.fn();
  expect(document.querySelectorAll('mark.lit')).toHaveLength(0);
  await user.hover(note.getByRole('button', { name: `Show cited CV passage 1: ${quote}` }));
  expect([...document.querySelectorAll('mark.lit')].map(m => m.textContent)).toEqual([quote]);
  await user.click(note.getByRole('button', { name: `Show cited CV passage 1: ${quote}` }));
  await user.unhover(note.getByRole('button', { name: `Show cited CV passage 1: ${quote}` }));
  expect([...document.querySelectorAll('mark.lit')].map(m => m.textContent)).toEqual([quote]);
  expect(screen.getByRole('complementary', { name: 'Note 1' }).className).toContain('active');
  expect(citation.scrollIntoView).toHaveBeenCalledWith({ behavior: 'smooth', block: 'center' });
});

it('highlights a comment selection spanning resume paragraphs', async () => {
  stored.items[0].resume.resume_text = 'Experience includes Python projects.\n\nEducation includes a computer science degree.';
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  const first = document.querySelector<HTMLElement>('[data-paragraph="0"]')!;
  const second = document.querySelector<HTMLElement>('[data-paragraph="1"]')!;
  const range = document.createRange();
  range.setStart(first.firstChild!, 20);
  range.setEnd(second.firstChild!, 9);
  const selection = window.getSelection()!;
  selection.removeAllRanges();
  selection.addRange(range);
  const quote = 'Python projects. Education';
  const selectedText = vi.spyOn(selection, 'toString').mockReturnValue(quote);
  fireEvent.mouseUp(second);
  selectedText.mockRestore();
  expect(screen.getByText(`“${quote}”`)).toBeTruthy();
  expect([...document.querySelectorAll('mark.draft')].map(mark => mark.textContent)).toEqual(['Python projects.', 'Education']);
});

it('highlights the formatted resume and jumps from a model point to its citation', async () => {
  stored.judgments = stored.judgments.map(j => ({ ...j, submitted: true, decision: 'Include', score: 4 }));
  stored.results = stored.results.map(() => ({ status: 'completed', provider: 'fake', result: model }));
  stored.items[0].resume.resume_text = 'The original extraction has different wording.';
  stored.items[0].resume.resume_html = '<h1>Candidate</h1><h2>Experience</h2><p>Built <strong>Python systems</strong> for a team.</p>';
  stored.discussions = [{ conversation: null, margin: { finished_at: null, outcome: null, messages: [
    { id: 1, role: 'reviewer', content: 'What work?', quotes: ['Built Python systems'], thread: 1 },
    { id: 2, role: 'model', content: 'Model point', quotes: ['Python systems'], points: [{ claim: 'Model point', quote: 'Python systems' }], thread: 1 },
  ] } }, null];
  const user = userEvent.setup();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  expect(document.querySelector('.annotated-text h2')?.textContent).toBe('Experience');
  expect(document.querySelector('.annotated-text strong mark.citation')?.textContent).toBe('Python systems');
  expect(document.querySelector('.annotated-text')?.textContent).not.toContain('original extraction');
  const citation = document.querySelector<HTMLElement>('.annotated-text mark.citation')!;
  citation.scrollIntoView = vi.fn();
  await user.click(screen.getByText('Model point'));
  expect(citation.scrollIntoView).toHaveBeenCalledWith({ behavior: 'smooth', block: 'center' });
});

it('routes to a described resume: shows five matches and loads the chosen one', async () => {
  const user = userEvent.setup();
  const found = [1, 2, 3, 4, 5].map(i => ({ id: `match-${i}`, name: `Match ${i}`, filename: `match-${i}.pdf`,
    resume_text: 'Digital identity rollouts measured exclusion from social programs over eighteen months.' }));
  vi.mocked(api.candidates).mockResolvedValue({ resumes: found, method: 'keyword' });
  vi.mocked(api.addResume).mockImplementation(async (_run, resumeId) => {
    const resume = found.find(p => p.id === resumeId)!;
    stored = { ...stored, total: 3, items: [...stored.items, { id: 'item-2', resume }], judgments: [...stored.judgments, emptyJudgment()], results: [...stored.results, null] };
    return { ...structuredClone(stored), index: 2 };
  });
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  await submit(user);
  await confirmNext(user);
  expect(screen.getByRole('heading', { name: 'Describe the next resume you want to see' })).toBeTruthy();
  expect(screen.queryByText('Imported resume 0')).toBeNull();
  await user.type(screen.getByLabelText('Description of the next resume'), 'digital identity exclusion');
  await user.click(screen.getByRole('button', { name: /Find resumes/ }));
  expect(api.candidates).toHaveBeenCalledWith(expect.anything(), 'digital identity exclusion');
  const matches = within(await screen.findByRole('region', { name: 'Matching resumes' })).getAllByRole('listitem');
  expect(matches).toHaveLength(5);
  expect(matches[0].textContent).toContain('match-1.pdf');
  expect(matches[0].textContent).toContain('Digital identity rollouts measured exclusion from social pro…');
  await user.click(screen.getByRole('button', { name: 'Screen Match 3' }));
  expect(api.addResume).toHaveBeenCalledWith(expect.anything(), 'match-3');
  expect(await screen.findByRole('heading', { name: 'Match 3' })).toBeTruthy();
  expect(screen.getByText('3 / 3')).toBeTruthy();
  expect(screen.getByRole('group', { name: 'Overall Judgement' })).toBeTruthy();
});

it('returns from the router to the judged resume', async () => {
  const user = userEvent.setup();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  await submit(user);
  await confirmNext(user);
  await user.click(screen.getByRole('button', { name: /Back to the resume you just judged/ }));
  expect(screen.getByText('Imported resume 0')).toBeTruthy();
  expect(screen.getByText('AI recommendation')).toBeTruthy();
});

it('routes a pilot with Choose for me and finishes once the target is reached', async () => {
  const user = userEvent.setup();
  const routed = { ...structuredClone(stored), total: 1, target: 2, items: [stored.items[0]], judgments: [emptyJudgment()], results: [null] };
  stored = structuredClone(routed);
  vi.mocked(api.addRandomResume).mockImplementation(async () => {
    stored = { ...stored, total: 2, items: [stored.items[0], { id: 'item-1', resume: { ...stored.items[0].resume, id: 'resume-1', name: 'Random pick' } }],
      judgments: [stored.judgments[0], emptyJudgment()], results: [stored.results[0], null] };
    return { ...structuredClone(stored), index: 1 };
  });
  const onExit = vi.fn();
  render(<SavedScreening initialRun={routed} onSaved={vi.fn()} onExit={onExit} />);
  expect(screen.getByRole('heading', { name: 'Imported resume 0' })).toBeTruthy();
  await submit(user);
  await confirmNext(user);
  expect(screen.getByText('Resume 2 of 2')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: /Choose for me/ }));
  expect(api.addRandomResume).toHaveBeenCalledTimes(1);
  expect(await screen.findByRole('heading', { name: 'Random pick' })).toBeTruthy();
  await submit(user);
  await confirmNext(user);
  expect(await screen.findByRole('heading', { name: 'Prompt refinement' })).toBeTruthy();
  expect(onExit).not.toHaveBeenCalled();
  vi.mocked(api.saveAdjustment).mockImplementation(async (_run, draft) => ({ ...stored, adjustment: { ...draft, version: 1 }, workspaceCriteria: stored.criteria }));
  await user.click(screen.getByRole('button', { name: 'Save prompt refinement' }));
  await user.click(screen.getByRole('button', { name: 'Continue to testing' }));
  expect(screen.getByRole('heading', { name: 'Testing' })).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Go to workspace' }));
  expect(onExit).toHaveBeenCalled();
});

it('adjusts only the rubric and keeps edits on failure', async () => {
  const user = userEvent.setup();
  stored.judgments = stored.judgments.map((j, i) => ({ ...j, submitted: true, decision: 'Include', score: 4, notes: `Original ${i}`, feedback: { c: `Feedback ${i}` } }));
  stored.results = stored.results.map(() => ({ status: 'completed', provider: 'fake', result: model }));
  stored.discussions = [{ conversation: { finished_at: null, outcome: null, messages: [{ id: 1, role: 'reviewer', content: 'My objection' }] }, margin: null }, null];
  const onExit = vi.fn();
  const onRubric = vi.fn();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onRubric={onRubric} onExit={onExit} />);
  await confirmNext(user);
  await confirmNext(user);
  expect(screen.getByRole('heading', { name: 'Prompt refinement' })).toBeTruthy();
  expect(screen.getByRole('complementary', { name: 'Final reflection' })).toBeTruthy();
  expect(screen.queryByLabelText('Notes · resume 1')).toBeNull();
  fireEvent.change(screen.getByLabelText('Instruction'), { target: { value: 'Final instruction' } });
  expect(screen.queryByRole('link', { name: 'Test AI optimization' })).toBeNull();
  vi.mocked(api.saveAdjustment).mockRejectedValueOnce(new Error('Save unavailable'));
  await user.click(screen.getByRole('button', { name: 'Save prompt refinement' }));
  expect((await screen.findByRole('alert')).textContent).toContain('Your edits are still here');
  expect(onExit).not.toHaveBeenCalled();
  vi.mocked(api.saveAdjustment).mockImplementationOnce(async (_run, draft) => ({ ...stored, adjustment: { ...draft, version: 1 }, workspaceCriteria: stored.criteria }));
  await user.click(screen.getByRole('button', { name: 'Save prompt refinement' }));
  await user.click(screen.getByRole('button', { name: 'Continue to testing' }));
  expect(screen.getByRole('heading', { name: 'Testing' })).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Go to workspace' }));
  expect(onExit).toHaveBeenCalledTimes(1);
  expect(onRubric).toHaveBeenCalledWith(stored.criteria);
  const draft = vi.mocked(api.saveAdjustment).mock.calls[1][1];
  expect(draft.resumes[0]).toEqual({ id: 'item-0', notes: 'Original 0', feedback: { c: 'Feedback 0' }, messages: { 'conversation:1': 'My objection' } });
  expect(draft.criteria[0].instruction).toBe('Final instruction');
});

it('reopens the saved final review', async () => {
  stored.adjustment = { version: 1, criteria: [{ id: 'c', version: 2, name: 'Outcomes', instruction: 'Revised', strict: false }],
    resumes: stored.items.map(item => ({ id: item.id, notes: 'Reviewed notes', feedback: {}, messages: {} })) };
  render(<SavedScreening initialRun={stored} onSaved={vi.fn()} onExit={vi.fn()} />);
  expect(screen.getByRole('heading', { name: 'Prompt refinement' })).toBeTruthy();
  expect((screen.getByLabelText('Instruction') as HTMLTextAreaElement).value).toBe('Revised');
  expect(screen.getByRole('complementary', { name: 'Final reflection' })).toBeTruthy();
});

it('requires a final decision, persists it separately, and retains the selection on save failure', async () => {
  const user = userEvent.setup();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  await submit(user);
  await user.click(screen.getByRole('button', { name: 'Submit Recommendation' }));
  expect(screen.queryByRole('button', { name: /Confirm judgement and/ })).toBeNull();
  const choices = within(screen.getByRole('group', { name: 'Final overall judgement' }));
  await user.click(choices.getByRole('button', { name: 'Maybe' }));
  await user.click(choices.getByRole('button', { name: 'Exclude' }));
  vi.mocked(api.saveOverrides).mockRejectedValueOnce(new Error('Save failed'));
  await user.click(screen.getByRole('button', { name: 'Confirm judgement and next resume' }));
  expect(await screen.findByRole('alert')).toHaveProperty('textContent', 'Save failed');
  expect(choices.getByRole('button', { name: 'Exclude' }).getAttribute('aria-pressed')).toBe('true');
  await user.click(screen.getByRole('button', { name: 'Confirm judgement and next resume' }));
  expect(stored.judgments[0].overall_override).toBe('Exclude');
  expect(stored.judgments[0].decision).toBe('Include');
  expect(stored.results[0]?.result?.decision).toBe('Maybe');
});

it('offers the centered mode picker and shortcuts without intercepting typing', async () => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} });
  const user = userEvent.setup();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  fireEvent.keyDown(window, { key: '2' });
  expect(screen.queryByRole('group', { name: 'Breakdown mode' })).toBeNull();
  await submit(user);
  const picker = screen.getByRole('group', { name: 'Breakdown mode' });
  expect(picker.className).toContain('mode-picker');
  expect(within(picker).getByRole('button', { name: 'Rubric' }).getAttribute('aria-keyshortcuts')).toBe('1');
  expect(within(picker).getAllByRole('button').map(button => button.textContent)).toEqual(['Rubric1', 'Assistant2']);
  expect(within(picker).getByRole('button', { name: 'Assistant' }).getAttribute('aria-keyshortcuts')).toBe('2');
  expect(within(picker).queryByRole('button', { name: 'Dispute' })).toBeNull();
  fireEvent.keyDown(window, { key: '1' });
  expect(screen.getByRole('button', { name: 'Rubric' }).getAttribute('aria-pressed')).toBe('true');
  fireEvent.keyDown(window, { key: '2', ctrlKey: true });
  expect(screen.getByRole('button', { name: 'Rubric' }).getAttribute('aria-pressed')).toBe('true');
  fireEvent.keyDown(window, { key: '2' });
  expect(screen.getByRole('button', { name: 'Assistant' }).getAttribute('aria-pressed')).toBe('true');
  const message = screen.getByRole('textbox', { name: 'Message to the model' });
  await user.click(message);
  await user.keyboard('23');
  expect((message as HTMLTextAreaElement).value).toBe('23');
  expect(screen.getByRole('button', { name: 'Assistant' }).getAttribute('aria-pressed')).toBe('true');
  fireEvent.keyDown(window, { key: '3' });
  expect(screen.getByRole('button', { name: 'Assistant' }).getAttribute('aria-pressed')).toBe('true');
  expect(screen.queryByRole('button', { name: 'Dispute' })).toBeNull();
});

it('collapses confirmation on outside clicks and keeps the selected decision', async () => {
  const user = userEvent.setup();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  await submit(user);
  await user.click(screen.getByRole('button', { name: 'Submit Recommendation' }));
  await user.click(within(screen.getByRole('group', { name: 'Final overall judgement' })).getByRole('button', { name: 'Exclude' }));
  expect(screen.getByRole('button', { name: 'Confirm judgement and next resume' })).toBeTruthy();
  await user.click(screen.getByText('AI recommendation'));
  expect(screen.getByRole('button', { name: 'Submit Recommendation' })).toBeTruthy();
  expect(screen.queryByRole('group', { name: 'Final overall judgement' })).toBeNull();
  expect(api.saveOverrides).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: 'Submit Recommendation' }));
  expect(within(screen.getByRole('group', { name: 'Final overall judgement' })).getByRole('button', { name: 'Exclude' }).getAttribute('aria-pressed')).toBe('true');
  await user.click(screen.getByRole('button', { name: 'Confirm judgement and next resume' }));
  expect(stored.judgments[0].overall_override).toBe('Exclude');
});

it('shows the saved final judgement when revisiting a resume and reopening a run', async () => {
  const user = userEvent.setup();
  const view = render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  await submit(user);
  await confirmNext(user);
  await user.click(screen.getByRole('button', { name: /Back to the resume you just judged/ }));
  expect(screen.queryByRole('button', { name: 'Submit Recommendation' })).toBeNull();
  expect(screen.getByRole('button', { name: 'Confirm judgement and next resume' })).toBeTruthy();
  expect(within(screen.getByRole('group', { name: 'Final overall judgement' })).getByRole('button', { name: 'Include' }).getAttribute('aria-pressed')).toBe('true');
  view.unmount();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Previous resume' }));
  expect(screen.queryByRole('button', { name: 'Submit Recommendation' })).toBeNull();
  expect(screen.getByRole('button', { name: 'Confirm judgement and next resume' })).toBeTruthy();
});

it('uses confirmed decisions received from the server after the screen has mounted', async () => {
  const user = userEvent.setup();
  stored.judgments[0] = { ...emptyJudgment(), submitted: true, decision: 'Maybe', score: 4 };
  stored.judgments[1] = { ...stored.judgments[0] };
  stored.results[0] = { status: 'pending', provider: 'fake', result: null };
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  stored.judgments[0] = { ...stored.judgments[0], overall_override: 'Include', override_version: 1 };
  stored.results[0] = { status: 'completed', provider: 'fake', result: model };
  await user.click(screen.getByRole('button', { name: 'Check result' }));
  expect(screen.queryByRole('button', { name: 'Submit Recommendation' })).toBeNull();
  expect(screen.getByRole('button', { name: 'Confirm judgement and next resume' })).toBeTruthy();
  expect(within(screen.getByRole('group', { name: 'Final overall judgement' })).getByRole('button', { name: 'Include' }).getAttribute('aria-pressed')).toBe('true');
});

it('locks confirmed answers until explicitly unlocked, and locks them again after saving', async () => {
  const user = userEvent.setup();
  stored.judgments = stored.judgments.map(j => ({ ...j, submitted: true, decision: 'Maybe', score: 4, overall_override: 'Include', override_version: 1 }));
  stored.results = stored.results.map(() => ({ status: 'completed', provider: 'fake', result: model }));
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);
  const choice = (name: string) => within(screen.getByRole('group', { name: 'Final overall judgement' })).getByRole('button', { name }) as HTMLButtonElement;
  expect(choice('Exclude').getAttribute('aria-disabled')).toBe('true');
  await user.click(choice('Exclude'));
  expect(choice('Include').getAttribute('aria-pressed')).toBe('true');
  expect(screen.getByRole('group', { name: 'Final overall judgement' }).className).toContain('lock-shake-a');
  expect(screen.getByRole('button', { name: 'Unlock confirmed judgement' }).className).toContain('lock-shake-a');
  await user.click(choice('Exclude'));
  expect(screen.getByRole('group', { name: 'Final overall judgement' }).className).toContain('lock-shake-b');

  expect((screen.getByRole('button', { name: 'Confirm judgement and next resume' }) as HTMLButtonElement).disabled).toBe(false);
  await user.click(screen.getByRole('button', { name: 'Unlock confirmed judgement' }));
  expect(screen.getByRole('dialog', { name: 'Change confirmed judgement' })).toBeTruthy();
  expect(choice('Exclude').getAttribute('aria-disabled')).toBe('true');
  await user.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(choice('Exclude').getAttribute('aria-disabled')).toBe('true');
  await user.click(screen.getByRole('button', { name: 'Unlock confirmed judgement' }));
  await user.click(screen.getByRole('button', { name: 'Unlock editing' }));
  expect(choice('Exclude').getAttribute('aria-disabled')).toBe('false');
  await user.click(choice('Exclude'));
  vi.mocked(api.saveOverrides).mockRejectedValueOnce(new Error('Could not save final decision'));
  await user.click(screen.getByRole('button', { name: 'Confirm judgement and next resume' }));
  expect(await screen.findByRole('alert')).toHaveProperty('textContent', 'Could not save final decision');
  expect(choice('Exclude').getAttribute('aria-disabled')).toBe('false');
  await user.click(screen.getByRole('button', { name: 'Confirm judgement and next resume' }));
  expect(stored.judgments[0].overall_override).toBe('Exclude');
  await user.click(screen.getByRole('button', { name: 'Back' }));
  expect(choice('Exclude').getAttribute('aria-pressed')).toBe('true');
  expect(choice('Include').getAttribute('aria-disabled')).toBe('true');
});

it('records viewing, the blind draft, and the reveal in the study log', async () => {
  trackingForTests.setSend(async () => 'retry');
  configureTracking(true, 'token');
  const user = userEvent.setup();
  render(<SavedScreening initialRun={structuredClone(stored)} onSaved={vi.fn()} onExit={vi.fn()} />);

  await user.click(screen.getByRole('button', { name: 'Exclude' }));
  await user.click(screen.getByRole('button', { name: 'Include' }));
  await user.click(screen.getByRole('button', { name: '4' }));
  await user.click(screen.getByRole('button', { name: 'Submit judgement' }));
  await screen.findByText('Simulated overall rationale');
  const events = trackingForTests.queued();
  const typed = (type: string) => events.filter(e => e.type === type);
  expect(typed('item.viewed')[0]).toMatchObject({ run: 'run', item: 'item-0', data: { position: 0, submitted: false } });
  expect(typed('panel.rubric_scoring')[0].data).toEqual({ open: true });
  const decisions = typed('judgment.edited').filter(e => 'decision' in (e.data.changes as object)).map(e => (e.data.changes as { decision: string }).decision);
  expect(decisions).toEqual(['Exclude', 'Include']);
  expect(typed('item.revealed')[0].data).toEqual({ position: 0, submitted: true });
  trackingForTests.setSend();
});
