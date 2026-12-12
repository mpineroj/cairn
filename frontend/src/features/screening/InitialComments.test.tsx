// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { api } from '../../api';
import { emptyJudgment } from '../../types';
import type { SavedRun } from '../../types';
import { SavedScreening } from './SavedScreening';

vi.mock('../../api', () => ({ api: { submitJudgment: vi.fn(), respondToComment: vi.fn(), saveOverrides: vi.fn(), sendDiscussionMessage: vi.fn(), run: vi.fn() } }));
beforeEach(() => { HTMLElement.prototype.scrollTo = vi.fn(); });
afterEach(cleanup);

it.each(['Rubric', 'Assistant'] as const)('attaches compact and complete CV text to the %s prompt', async mode => {
  const user = userEvent.setup();
  const compact = 'Leads field research and collaborates with growers.';
  const original = 'Designed and managed nationally coordinated field research programs.';
  const run: SavedRun = {
    id: 'run', created: '2026-10-28T12:00:00Z', total: 1,
    criteria: [{ id: 'c', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] }],
    judgments: [{ ...emptyJudgment(), submitted: true, decision: 'Include', score: 4 }],
    settings: { provider: 'fake', model: 'deterministic-v1' },
    items: [{ id: 'item', resume: { id: 'resume', name: 'Example', filename: 'example.pdf', resume_text: original, resume_html: `<p>${compact}</p>` } }],
    results: [{ status: 'completed', provider: 'fake', result: { decision: 'Include', score: 4, rationale: 'Example', criteria: { c: { answer: 'Maybe', rationale: 'A research program is documented.' } } } }],
    discussions: [{ margin: null, conversation: null }],
  };
  vi.mocked(api.sendDiscussionMessage).mockResolvedValue(run);
  render(<SavedScreening initialRun={run} onSaved={vi.fn()} onExit={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: mode }));
  if (mode === 'Rubric') await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Research' }));
  for (const text of [compact, original]) {
    if (text === original) await user.click(screen.getByText('View complete extracted text'));
    const paragraph = screen.getByText(text);
    const range = document.createRange(); range.selectNodeContents(paragraph);
    window.getSelection()!.removeAllRanges(); window.getSelection()!.addRange(range);
    fireEvent.mouseUp(paragraph);
    expect(screen.getByRole('group', { name: 'Selected resume passages' }).textContent).toContain(text);
    expect(window.getSelection()!.isCollapsed).toBe(true);
  }
  expect(document.querySelector('.resume-full-text mark.draft')?.textContent).toBe(original);
  await user.type(screen.getByRole('textbox', { name: mode === 'Rubric' ? 'Response to Research' : 'Message to the model' }), 'Explain this passage.');
  await user.click(screen.getByRole('button', { name: mode === 'Rubric' ? 'Send response' : 'Send message' }));
  expect(api.sendDiscussionMessage).toHaveBeenLastCalledWith(expect.objectContaining({ id: 'run' }), 0, 'conversation', 'Explain this passage.', [compact, original], undefined, mode === 'Rubric' ? ['c'] : []);
});

it('saves separate pre-reveal comments and asks for an AI response on the selected thread', async () => {
  const user = userEvent.setup();
  const run: SavedRun = {
    id: 'run', created: '2026-10-26T12:00:00Z', total: 1,
    criteria: [{ id: 'c', revisions: [{ version: 1, name: 'Outcomes', instruction: 'Assess outcomes', strict: true }] },
      { id: 'd', revisions: [{ version: 1, name: 'Methods', instruction: 'Assess methods', strict: false }] }],
    judgments: [emptyJudgment()], settings: { provider: 'fake', model: 'deterministic-v1' },
    items: [{ id: 'item', resume: { id: 'resume', name: 'Example', filename: 'example.pdf', resume_text: 'Outcomes were measured.' } }],
    results: [null], discussions: [null],
  };
  vi.mocked(api.submitJudgment).mockImplementation(async (_run, _index, judgment) => {
    run.judgments[0] = { ...judgment, submitted: true };
    run.discussions = [{ conversation: null, margin: { finished_at: null, outcome: null,
      messages: (judgment.initial_comments ?? []).map((comment, i) => ({ id: i + 1, role: 'reviewer', thread: i + 1, ...comment })) } }];
    run.results = [{ status: 'completed', provider: 'fake', result: { decision: 'Include', score: 4, rationale: 'Example',
      criteria: { c: { answer: 'Yes', rationale: 'Example' } } } }];
    return structuredClone(run);
  });
  vi.mocked(api.respondToComment).mockImplementation(async (_run, _index, thread) => {
    run.discussions![0]!.margin!.messages.push({ id: 3, role: 'model', thread, content: '- Example reply', points: [{ claim: 'Example reply', quote: '' }] });
    return structuredClone(run);
  });
  vi.mocked(api.sendDiscussionMessage).mockImplementation(async (_run, _index, mode, content, quotes, thread, criterionIds) => {
    if (mode === 'margin') {
      const margin = run.discussions![0]!.margin!;
      margin.messages.push({ id: 10, role: 'reviewer', thread, content, quotes, criterion_ids: criterionIds });
      margin.messages.push({ id: 11, role: 'model', thread, content: 'A follow-up opinion' });
      return structuredClone(run);
    }
    const conversation = run.discussions![0]!.conversation ?? { finished_at: null, outcome: null, messages: [] };
    conversation.messages.push({ id: conversation.messages.length + 1, role: 'reviewer', content, quotes, criterion_ids: criterionIds ?? [] });
    run.discussions![0]!.conversation = conversation;
    return structuredClone(run);
  });
  const view = render(<SavedScreening initialRun={structuredClone(run)} onSaved={vi.fn()} onExit={vi.fn()} />);
  expect(screen.queryByLabelText(/Notes/)).toBeNull();
  expect(screen.getByPlaceholderText('Make notes and record your reasoning...')).toBeTruthy();
  const paragraph = document.querySelector<HTMLElement>('[data-paragraph="0"]')!;
  const range = document.createRange();
  range.setStart(paragraph.firstChild!, 0);
  range.setEnd(paragraph.firstChild!, 8);
  window.getSelection()!.removeAllRanges();
  window.getSelection()!.addRange(range);
  fireEvent.mouseUp(paragraph);
  expect(screen.getByText('“Outcomes”')).toBeTruthy();
  const textbox = screen.getByPlaceholderText('Make notes and record your reasoning...');
  const rubricContext = screen.getByRole('group', { name: 'Rubric context for comment' });
  expect(screen.getByText('Rubric judgments')).toBeTruthy();
  expect(within(rubricContext).getByRole('heading', { name: 'Rubric Criteria' })).toBeTruthy();
  expect(screen.queryByRole('heading', { name: 'Rubric' })).toBeNull();
  expect(screen.queryByText(/Select one or more as comment context/)).toBeNull();
  expect(screen.queryByText('Comments')).toBeNull();
  expect(rubricContext.compareDocumentPosition(textbox) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(textbox.compareDocumentPosition(screen.getByRole('button', { name: 'Submit judgement' })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByText(/Rubric Judgements:/)).toBeTruthy();
  expect(screen.getByText('0 of 2 scored')).toBeTruthy();
  expect(screen.getByRole('group', { name: 'Overall Judgement' })).toBeTruthy();
  const rubricButton = within(rubricContext).getByRole('button', { name: /Outcomes/ });
  expect(within(rubricButton).getByText('Criterion 1')).toBeTruthy();
  expect(within(rubricContext).getByText('Assess outcomes')).toBeTruthy();
  await user.click(rubricButton);
  expect(rubricButton.getAttribute('aria-pressed')).toBe('true');
  const selected = screen.getByRole('group', { name: 'Selected rubric context' });
  expect(selected.compareDocumentPosition(textbox) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(within(selected).getByText('Outcomes')).toBeTruthy();
  await user.click(within(rubricContext).getByRole('button', { name: /Methods/ }));
  expect(within(selected).getAllByRole('button')).toHaveLength(2);
  await user.click(within(selected).getByRole('button', { name: 'Remove Methods' }));
  expect(within(selected).queryByText('Methods')).toBeNull();
  await user.type(screen.getByRole('textbox', { name: 'Comment' }), 'First independent observation');
  await user.click(screen.getByRole('button', { name: 'Add comment' }));
  expect(screen.getByRole('button', { name: 'Hide comments' }).closest('article')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Hide comments' }));
  expect(document.querySelector('.annotated')?.classList.contains('comments-hidden')).toBe(true);
  await user.click(screen.getByRole('button', { name: 'Show comments' }));
  expect(document.querySelector('.annotated')?.classList.contains('comments-hidden')).toBe(false);
  await user.type(screen.getByRole('textbox', { name: 'Comment' }), 'Second independent observation');
  fireEvent.keyDown(textbox, { key: 'Enter', metaKey: true });
  expect(within(screen.getByRole('complementary', { name: 'Note 1' })).getByText('First independent observation')).toBeTruthy();
  const firstNote = within(screen.getByRole('complementary', { name: 'Note 1' }));
  expect(firstNote.getByTitle('Outcomes').textContent).toBe('Criterion 1');
  await user.click(firstNote.getByRole('button', { name: 'Edit comment 1' }));
  await user.clear(firstNote.getByRole('textbox', { name: 'Edit comment 1' }));
  await user.type(firstNote.getByRole('textbox', { name: 'Edit comment 1' }), 'Revised observation');
  await user.click(firstNote.getByRole('button', { name: 'Save' }));
  expect(firstNote.getByText('Revised observation')).toBeTruthy();
  await user.type(screen.getByRole('textbox', { name: 'Comment' }), 'Draft to keep');

  expect((screen.getByRole('textbox', { name: 'Comment' }) as HTMLTextAreaElement).value).toBe('Draft to keep');
  expect(screen.getByRole('group', { name: 'Overall Judgement' })).toBeTruthy();
  expect(screen.getByRole('group', { name: 'Overall Judgement' }).compareDocumentPosition(screen.getByRole('group', { name: 'Score out of 5' })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByRole('group', { name: 'Score out of 5' }).compareDocumentPosition(screen.getByRole('heading', { name: 'Rubric Criteria' })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Rubric Criteria' }).compareDocumentPosition(screen.getByRole('group', { name: 'Judgment for Outcomes' })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  const outcomeJudgment = within(screen.getByRole('group', { name: 'Judgment for Outcomes' }));
  await user.click(outcomeJudgment.getByRole('button', { name: 'Meets' }));
  expect(outcomeJudgment.getByRole('button', { name: 'Meets' }).getAttribute('aria-pressed')).toBe('true');
  await user.click(outcomeJudgment.getByRole('button', { name: 'Fails' }));
  expect(outcomeJudgment.getByRole('button', { name: 'Fails' }).getAttribute('aria-pressed')).toBe('true');
  expect(screen.getByRole('button', { name: 'Submit judgement' }).closest('.rubric-final-footer')).toBeTruthy();
  expect(screen.queryByText('Resume evidence support')).toBeNull();
  await user.clear(screen.getByRole('textbox', { name: 'Comment' }));

  await user.click(screen.getByRole('button', { name: 'Include' }));
  await user.click(screen.getByRole('button', { name: '4' }));
  await user.click(screen.getByRole('button', { name: 'Submit judgement' }));
  expect(api.submitJudgment).toHaveBeenCalledWith(expect.anything(), 0, expect.objectContaining({ criterion_judgments: { c: 'No' }, initial_comments: [
    { content: 'Revised observation', quotes: ['Outcomes'], criterion_ids: ['c'] },
    { content: 'Second independent observation', quotes: [], criterion_ids: [] },
  ] }));
  expect(within(screen.getByRole('complementary', { name: 'Note 2' })).getByText('Second independent observation')).toBeTruthy();
  expect(screen.getAllByRole('button', { name: 'Get Second Opinion?' })).toHaveLength(2);
  const submitRecommendation = screen.getByRole('button', { name: 'Submit Recommendation' });
  expect(submitRecommendation.classList.contains('primary')).toBe(false);
  expect(submitRecommendation.closest('.judgment-confirmation')?.classList.contains('rubric-complete')).toBe(false);
  expect(submitRecommendation.closest('.judgment-confirmation')?.classList.contains('collapsed')).toBe(true);
  const picker = screen.getByRole('group', { name: 'Breakdown mode' });
  expect(within(picker).getByRole('button', { name: 'Assistant' })).toBeTruthy();
  expect(within(picker).getByRole('button', { name: 'Rubric' })).toBeTruthy();
  expect(within(picker).getAllByRole('button').map(button => button.textContent)).toEqual(['Rubric1', 'Assistant2']);
  expect(within(picker).queryByRole('button', { name: 'Dispute' })).toBeNull();
  fireEvent.keyDown(window, { key: '3' });
  expect(screen.getByRole('group', { name: 'Breakdown mode' }).className).toContain('mode-picker');
  await user.click(within(picker).getByRole('button', { name: 'Assistant' }));
  const selectPassage = () => {
    const paragraph = document.querySelector<HTMLElement>('[data-paragraph="0"]')!;
    const walker = document.createTreeWalker(paragraph, NodeFilter.SHOW_TEXT);
    let node: Node | null = null;
    while (walker.nextNode()) if (walker.currentNode.textContent?.includes('were measured')) { node = walker.currentNode; break; }
    if (!node) throw new Error('Expected resume passage is missing');
    const start = node.textContent!.indexOf('were measured');
    const range = document.createRange();
    range.setStart(node, start); range.setEnd(node, start + 'were measured'.length);
    window.getSelection()!.removeAllRanges(); window.getSelection()!.addRange(range);
    fireEvent.mouseUp(paragraph);
  };
  selectPassage();
  const chatPassages = screen.getByRole('group', { name: 'Selected resume passages' });
  expect(within(chatPassages).getByText(/were measured/)).toBeTruthy();
  expect(chatPassages.closest('.composer')).toBeTruthy();
  expect(document.querySelector('mark.draft')).toBeTruthy();
  await user.type(screen.getByRole('textbox', { name: 'Message to the model' }), 'Explain the evidence');
  await user.click(screen.getByRole('button', { name: /Send/ }));
  expect(api.sendDiscussionMessage).toHaveBeenLastCalledWith(expect.anything(), 0, 'conversation', 'Explain the evidence', ['were measured'], undefined, []);
  expect(screen.queryByRole('group', { name: 'Selected resume passages' })).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Rubric' }));
  expect(screen.getByRole('button', { name: 'Rubric' }).getAttribute('aria-pressed')).toBe('true');
  expect(screen.queryByRole('button', { name: 'Dispute' })).toBeNull();
  expect(screen.getAllByRole('button', { name: 'Get Second Opinion?' })).toHaveLength(2);
  selectPassage();
  expect(screen.queryByRole('group', { name: 'Selected resume passages' })).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Outcomes' }));
  const dock = document.querySelector('.criterion-dock');
  expect(dock).toBeTruthy();
  expect(dock!.contains(screen.getByRole('textbox', { name: 'Response to Outcomes' }))).toBe(true);
  expect(dock!.contains(screen.getByRole('group', { name: 'Final judgement for Outcomes' }))).toBe(true);
  expect(document.querySelector('.judgment-panel.revealed > .screening-footer')).toBeNull();
  const criterionPassages = screen.getByRole('group', { name: 'Selected resume passages' });
  expect(within(criterionPassages).getByText(/were measured/)).toBeTruthy();
  expect(criterionPassages.parentElement?.classList.contains('criterion-chatbox')).toBe(true);
  expect(screen.getByText('Enter to send · Shift+Enter for new line')).toBeTruthy();
  const criterionResponse = screen.getByRole('textbox', { name: 'Response to Outcomes' });
  await user.type(criterionResponse, 'This criterion needs context');
  fireEvent.keyDown(criterionResponse, { key: 'Enter', metaKey: true });
  expect(api.sendDiscussionMessage).toHaveBeenLastCalledWith(expect.anything(), 0, 'conversation', 'This criterion needs context', ['were measured'], undefined, ['c']);
  await user.click(within(screen.getByRole('group', { name: 'Final judgement for Outcomes' })).getByRole('button', { name: 'Meets' }));
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement' }));
  expect(screen.getByRole('textbox', { name: 'Response to Outcomes' }).getAttribute('placeholder')).toBe('Tell the system why you changed your mind...');
  await user.click(screen.getByRole('button', { name: 'All Criteria' }));
  expect(document.querySelector('.criterion-dock')).toBeNull();
  expect(document.querySelector('.judgment-panel.revealed > .screening-footer')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Submit Recommendation' }).classList.contains('primary')).toBe(false);
  const confirmedCriterion = screen.getByRole('button', { name: 'Edit Meets judgement for Outcomes' });
  expect(confirmedCriterion.parentElement?.querySelector('.criterion-submitted-value')?.textContent).toBe('Meets');
  expect(confirmedCriterion.classList.contains('criterion-edit-icon')).toBe(true);
  expect(confirmedCriterion.querySelector('.lucide-pencil')).toBeTruthy();
  expect(screen.queryByText('Confirmed · Meets')).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Methods' }));
  await user.click(within(screen.getByRole('group', { name: 'Final judgement for Methods' })).getByRole('button', { name: 'Maybe' }));
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement' }));
  expect(screen.getByRole('button', { name: 'Submit Recommendation' }).classList.contains('primary')).toBe(true);
  expect(screen.getByRole('button', { name: 'Submit Recommendation' }).closest('.judgment-confirmation')?.classList.contains('rubric-complete')).toBe(true);
  view.unmount();
  render(<SavedScreening initialRun={structuredClone(run)} onSaved={vi.fn()} onExit={vi.fn()} />);
  await user.click(within(screen.getByRole('complementary', { name: 'Note 2' })).getByRole('button', { name: 'Get Second Opinion?' }));
  expect(api.respondToComment).toHaveBeenCalledWith(expect.anything(), 0, 2);
  expect(await within(screen.getByRole('complementary', { name: 'Note 2' })).findByText('Example reply')).toBeTruthy();
  const note1 = within(screen.getByRole('complementary', { name: 'Note 1' }));
  const note2 = within(screen.getByRole('complementary', { name: 'Note 2' }));
  expect(note1.getByRole('button', { name: 'Get Second Opinion?' }).querySelector('.lucide-sparkles')).toBeTruthy();
  expect(note1.queryByRole('button', { name: 'Reply' })).toBeNull();
  expect(note2.queryByRole('button', { name: 'Get Second Opinion?' })).toBeNull();
  await user.click(note2.getByRole('button', { name: 'Reply' }));
  const reply = note2.getByRole('textbox', { name: 'Reply to note 2' });
  expect(document.activeElement).toBe(reply);
  await user.type(reply, 'How does this affect the criterion?');
  fireEvent.keyDown(reply, { key: 'Enter', metaKey: true });
  expect(api.sendDiscussionMessage).toHaveBeenLastCalledWith(expect.anything(), 0, 'margin', 'How does this affect the criterion?', [], 2, []);
  expect(await note2.findByText('A follow-up opinion')).toBeTruthy();
  expect(note2.queryByRole('textbox')).toBeNull();
  expect(note1.queryByText('A follow-up opinion')).toBeNull();
});

it('previews ten comment words and reveals, focuses, and scrolls to the matching resume note', async () => {
  const user = userEvent.setup();
  const content = 'One two three four five six seven eight nine ten eleven twelve';
  const comments = [{ content, quotes: ['Outcomes'], criterion_ids: [] },
    { content: 'A second observation', quotes: [], criterion_ids: [] }];
  const run: SavedRun = {
    id: 'run', created: '2026-10-26T12:00:00Z', total: 1, criteria: [],
    judgments: [{ ...emptyJudgment(), submitted: true, decision: 'Include', score: 4, initial_comments: [] }],
    settings: { provider: 'fake', model: 'deterministic-v1' },
    items: [{ id: 'item', resume: { id: 'resume', name: 'Example', filename: 'example.pdf', resume_text: 'Outcomes were measured.' } }],
    results: [{ status: 'completed', provider: 'fake', result: { decision: 'Include', score: 4, rationale: 'Example', criteria: {} } }],
    discussions: [{ conversation: null, margin: { finished_at: null, outcome: null,
      messages: comments.map((comment, i) => ({ id: i + 1, role: 'reviewer', thread: i + 4, ...comment })) } }],
  };
  const scroll = vi.fn();
  const originalScroll = HTMLElement.prototype.scrollIntoView;
  HTMLElement.prototype.scrollIntoView = scroll;
  try {
    render(<SavedScreening initialRun={run} onSaved={vi.fn()} onExit={vi.fn()} />);
    const chips = screen.getByLabelText('Resume comments');
    expect(within(chips).getAllByRole('button')).toHaveLength(2);
    const chip = within(chips).getByRole('button', { name: `Show comment 4: ${content}` });
    expect(chip.textContent).toBe('One two three four five six seven eight nine ten…');
    await user.click(screen.getByRole('button', { name: 'Hide comments' }));
    await user.click(chip);
    expect(screen.getByRole('button', { name: 'Hide comments' })).toBeTruthy();
    const note = screen.getByRole('complementary', { name: 'Note 4' });
    await vi.waitFor(() => expect(document.activeElement).toBe(note));
    expect(note.classList.contains('active')).toBe(true);
    expect(scroll).toHaveBeenCalledWith({ behavior: 'smooth', block: 'center' });
    await user.click(within(chips).getByRole('button', { name: 'Show comment 5: A second observation' }));
    await vi.waitFor(() => expect(document.activeElement).toBe(screen.getByRole('complementary', { name: 'Note 5' })));
    scroll.mockClear();
    await user.click(within(chips).getByRole('button', { name: 'Show comment 5: A second observation' }));
    await vi.waitFor(() => expect(scroll).toHaveBeenCalled());
  } finally {
    HTMLElement.prototype.scrollIntoView = originalScroll;
  }
});

it('shares a selected model snippet across feedback modes and saves it with the sent question', async () => {
  const user = userEvent.setup();
  const run: SavedRun = {
    id: 'run', created: '2026-10-26T12:00:00Z', total: 1,
    criteria: [{ id: 'c', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] }],
    judgments: [{ ...emptyJudgment(), submitted: true, decision: 'Include', score: 4 }],
    settings: { provider: 'fake', model: 'deterministic-v1' },
    items: [{ id: 'item', resume: { id: 'resume', name: 'Example', filename: 'example.pdf', resume_text: 'The CV describes a project.' } }],
    results: [{ status: 'completed', provider: 'fake', result: { decision: 'Include', score: 4, rationale: 'Example', criteria: { c: { answer: 'Yes', rationale: 'A project is documented.' } } } }],
    discussions: [{ margin: null, conversation: { finished_at: null, outcome: null, messages: [
      { id: 1, role: 'model', content: 'This may not establish independent leadership.', criterion_ids: [] },
    ] } }],
  };
  vi.mocked(api.sendDiscussionMessage).mockImplementationOnce(async (_run, _index, _mode, content, quotes, _thread, criterionIds) => {
    run.discussions![0]!.conversation!.messages.push({ id: 2, role: 'reviewer', content, quotes, criterion_ids: criterionIds });
    return structuredClone(run);
  });
  const view = render(<SavedScreening initialRun={structuredClone(run)} onSaved={vi.fn()} onExit={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Assistant' }));
  const passage = screen.getByText('This may not establish independent leadership.');
  const range = document.createRange();
  range.selectNodeContents(passage);
  window.getSelection()!.removeAllRanges();
  window.getSelection()!.addRange(range);
  fireEvent.mouseUp(passage);
  expect(screen.getByRole('group', { name: 'Selected model responses' })).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Rubric' }));
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Research' }));
  const dock = screen.getByLabelText('Criterion judgement and reply');
  expect(within(dock).getByRole('group', { name: 'Selected model responses' })).toBeTruthy();
  await user.type(screen.getByRole('textbox', { name: 'Response to Research' }), 'What would establish it?');
  await user.click(screen.getByRole('button', { name: 'Send response' }));
  const savedContent = 'Selected model response (context for my question):\n“This may not establish independent leadership.”\n\nMy message:\nWhat would establish it?';
  expect(api.sendDiscussionMessage).toHaveBeenLastCalledWith(expect.anything(), 0, 'conversation', savedContent, [], undefined, ['c']);
  expect(screen.queryByRole('group', { name: 'Selected model responses' })).toBeNull();
  view.unmount();
  render(<SavedScreening initialRun={structuredClone(run)} onSaved={vi.fn()} onExit={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Rubric' }));
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Research' }));
  const savedThread = screen.getByRole('list', { name: 'Conversation for Research' });
  expect(within(savedThread).getByRole('button', { name: 'Show attached model response: This may not establish independent leadership.' }).textContent).toContain('This may not establish independent leadership.');
  expect(within(savedThread).getByText('What would establish it?').closest('.reviewer-message-bubble')).toBeTruthy();
  expect(savedThread.textContent).not.toContain('Selected model response (context for my question):');
});

it.each(['Assistant', 'Rubric'])('saves current judgment revisions before requesting %s context and stops if saving fails', async mode => {
  const user = userEvent.setup();
  const run: SavedRun = {
    id: 'run', created: '2026-10-26T12:00:00Z', total: 1,
    criteria: [{ id: 'c', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] }],
    judgments: [{ ...emptyJudgment(), submitted: true, decision: 'Include', score: 4, criterion_judgments: { c: 'Yes' } }],
    settings: { provider: 'fake', model: 'deterministic-v1' },
    items: [{ id: 'item', resume: { id: 'resume', name: 'Example', filename: 'example.pdf', resume_text: 'A project is documented.' } }],
    results: [{ status: 'completed', provider: 'fake', result: { decision: 'Include', score: 4, rationale: 'Example', criteria: { c: { answer: 'Yes', rationale: 'A project is documented.' } } } }],
    discussions: [{ margin: null, conversation: null }],
  };
  const order: string[] = [];
  vi.mocked(api.saveOverrides).mockRejectedValueOnce(new Error('Could not save current judgment')).mockImplementation(async (_run, _index, judgment) => {
    order.push('save');
    run.judgments[0] = { ...judgment, override_version: 1 };
    return structuredClone(run);
  });
  vi.mocked(api.sendDiscussionMessage).mockClear().mockImplementation(async () => {
    order.push('send');
    expect(run.judgments[0].overrides).toEqual({ c: 'No' });
    return structuredClone(run);
  });
  render(<SavedScreening initialRun={structuredClone(run)} onSaved={vi.fn()} onExit={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Rubric' }));
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Research' }));
  await user.click(screen.getByRole('button', { name: 'Fails' }));
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement' }));
  if (mode === 'Assistant') await user.click(screen.getByRole('button', { name: 'Assistant' }));
  const sendName = mode === 'Assistant' ? 'Send message' : 'Send response';
  await user.type(screen.getByRole('textbox', { name: mode === 'Assistant' ? 'Message to the model' : 'Response to Research' }), 'How does my current judgment affect your reading?');
  await user.click(screen.getByRole('button', { name: sendName }));
  expect(await screen.findByRole('alert')).toHaveProperty('textContent', 'Could not save current judgment');
  expect(api.sendDiscussionMessage).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: sendName }));
  expect(order).toEqual(['save', 'send']);
});

it('opens the source conversation and criterion when a saved model chip points across feedback modes', async () => {
  const user = userEvent.setup();
  const rubricQuote = 'Rubric evidence about research leadership.';
  const understandQuote = 'Assistant interpretation of the evidence.';
  const attach = (quote: string) => `Selected model response (context for my question):\n“${quote}”\n\nMy message:\nExplain this passage.`;
  const run: SavedRun = {
    id: 'run', created: '2026-10-26T12:00:00Z', total: 1,
    criteria: [{ id: 'c', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] }],
    judgments: [{ ...emptyJudgment(), submitted: true, decision: 'Include', score: 4 }],
    settings: { provider: 'fake', model: 'deterministic-v1' },
    items: [{ id: 'item', resume: { id: 'resume', name: 'Example', filename: 'example.pdf', resume_text: 'A project is documented.' } }],
    results: [{ status: 'completed', provider: 'fake', result: { decision: 'Include', score: 4, rationale: 'Example', criteria: { c: { answer: 'Maybe', rationale: 'Initial research explanation.' } } } }],
    discussions: [{ margin: null, conversation: { finished_at: null, outcome: null, messages: [
      { id: 1, role: 'reviewer', content: 'Rubric question', criterion_ids: ['c'] },
      { id: 2, role: 'model', content: rubricQuote, criterion_ids: ['c'] },
      { id: 3, role: 'reviewer', content: attach(rubricQuote), criterion_ids: [] },
      { id: 4, role: 'model', content: understandQuote, criterion_ids: [] },
      { id: 5, role: 'reviewer', content: attach(understandQuote), criterion_ids: ['c'] },
    ] } }],
  };
  const highlights = new Map<string, { ranges: Range[] }>();
  vi.stubGlobal('CSS', { highlights });
  vi.stubGlobal('Highlight', class { ranges: Range[]; constructor(...ranges: Range[]) { this.ranges = ranges; } });
  const originalScroll = HTMLElement.prototype.scrollIntoView;
  HTMLElement.prototype.scrollIntoView = vi.fn();
  try {
    render(<SavedScreening initialRun={run} onSaved={vi.fn()} onExit={vi.fn()} />);
    await user.click(screen.getByRole('button', { name: 'Rubric' }));
    await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Research' }));
    await user.click(screen.getByRole('button', { name: `Show attached model response: ${understandQuote}` }));
    expect(screen.getByRole('button', { name: 'Assistant' }).getAttribute('aria-pressed')).toBe('true');
    expect(highlights.get('model-source')!.ranges[0].startContainer.parentElement?.closest('[data-model-message-id]')?.getAttribute('data-model-message-id')).toBe('4');
    await user.click(screen.getByRole('button', { name: `Show attached model response: ${rubricQuote}` }));
    expect(screen.getByRole('button', { name: 'Rubric' }).getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByRole('textbox', { name: 'Response to Research' })).toBeTruthy();
    expect(highlights.get('model-source')!.ranges[0].startContainer.parentElement?.closest('[data-model-message-id]')?.getAttribute('data-model-message-id')).toBe('2');
  } finally { cleanup(); vi.unstubAllGlobals(); HTMLElement.prototype.scrollIntoView = originalScroll; }
});
