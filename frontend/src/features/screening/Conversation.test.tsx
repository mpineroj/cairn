// @vitest-environment jsdom
import { useState } from 'react';
import type { Answer } from '../../types';
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Conversation } from './Conversation';

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function highlight(element: HTMLElement) {
  const range = document.createRange();
  range.selectNodeContents(element);
  window.getSelection()!.removeAllRanges();
  window.getSelection()!.addRange(range);
  fireEvent.mouseUp(element.querySelector('button') ?? element);
}

it('attaches model explanation text without citation buttons and retains it when sending fails', async () => {
  const user = userEvent.setup();
  const onSend = vi.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true);
  const highlights = new Map<string, { ranges: Range[] }>();
  vi.stubGlobal('CSS', { highlights });
  vi.stubGlobal('Highlight', class { ranges: Range[]; constructor(...ranges: Range[]) { this.ranges = ranges; } });
  const onClearQuote = vi.fn();
  const dock = document.createElement('div');
  document.body.append(dock);
  const view = render(<Conversation variant="conversation"
    criteria={[{ id: 'c', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] }]}
    output={() => ({ answer: 'Yes', detail: { introduction: { text: 'The research aligns with this position.', citations: ['CV evidence'] }, claims: [], synthesis: { text: 'This supports alignment.', citations: [] } } })}
    onCitation={vi.fn()} humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()} discussion={null}
    busy={false} quotes={['CV evidence']} pending={null} onClearQuote={onClearQuote} onSend={onSend}
    onFinish={vi.fn(async () => true)} criterionDock={dock} />);
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Research' }));
  expect(screen.queryByText('Highlight part of a model response to attach it to your message.')).toBeNull();
  const passage = screen.getByLabelText('Model explanation with CV citations').querySelector('p')!;
  highlight(passage);
  highlight(passage);
  const attachments = within(dock).getByRole('group', { name: 'Selected model responses' });
  expect(within(attachments).getAllByRole('button')).toHaveLength(1);
  expect(attachments.textContent).toContain('The research aligns with this position.');
  expect(attachments.textContent).not.toContain('[1]');
  const textbox = within(dock).getByRole('textbox', { name: 'Response to Research' });
  expect(document.activeElement).toBe(textbox);
  expect(highlights.get('model-attachment')?.ranges.map(range => range.toString()).join('')).toBe('The research aligns with this position.');
  await user.click(within(attachments).getByRole('button', { name: /Remove model snippet/ }));
  expect(screen.queryByRole('group', { name: 'Selected model responses' })).toBeNull();
  expect(highlights.has('model-attachment')).toBe(false);
  highlight(passage);
  await user.type(textbox, 'Why does this establish alignment?');
  await user.click(within(dock).getByRole('button', { name: 'Send response' }));
  expect(onSend).toHaveBeenCalledWith('Selected model response (context for my question):\n“The research aligns with this position.”\n\nMy message:\nWhy does this establish alignment?', ['c']);
  expect(screen.getByRole('group', { name: 'Selected model responses' })).toBeTruthy();
  expect(onClearQuote).not.toHaveBeenCalled();
  expect(highlights.get('model-attachment')?.ranges.map(range => range.toString()).join('')).toBe('The research aligns with this position.');
  await user.click(within(dock).getByRole('button', { name: 'Send response' }));
  expect(screen.queryByRole('group', { name: 'Selected model responses' })).toBeNull();
  expect((textbox as HTMLTextAreaElement).value).toBe('');
  expect(highlights.has('model-attachment')).toBe(false);
  view.unmount(); dock.remove();
});

it('only attaches model replies in Assistant and enforces the total message length', async () => {
  const user = userEvent.setup();
  render(<Conversation variant="chat" criteria={[]} output={() => ({})} onCitation={vi.fn()}
    humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()}
    discussion={{ finished_at: null, outcome: null, messages: [
      { id: 1, role: 'reviewer', content: 'My own question' },
      { id: 2, role: 'model', content: 'A project does not establish independent leadership.' },
    ] }} busy={false} quotes={[]} pending={null} onClearQuote={vi.fn()}
    onSend={vi.fn(async () => true)} onFinish={vi.fn(async () => true)} />);
  highlight(screen.getByText('My own question'));
  expect(screen.queryByRole('group', { name: 'Selected model responses' })).toBeNull();
  const textbox = screen.getByRole('textbox', { name: 'Message to the model' });
  fireEvent.change(textbox, { target: { value: 'x'.repeat(3990) } });
  highlight(screen.getByText('A project does not establish independent leadership.'));
  expect(screen.getByRole('status').textContent).toContain('Select a shorter passage');
  expect(screen.queryByRole('group', { name: 'Selected model responses' })).toBeNull();
  await user.clear(textbox);
  highlight(screen.getByText('A project does not establish independent leadership.'));
  expect(screen.getByRole('group', { name: 'Selected model responses' })).toBeTruthy();
});

it('shows the model overview in the row and cited detail when expanded', async () => {
  const user = userEvent.setup();
  const onCitation = vi.fn();
  const onClearQuote = vi.fn();
  render(<Conversation variant="conversation"
    criteria={[{ id: 'c', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] }]}
    output={() => ({ answer: 'Yes', overview: 'The CV documents relevant research through a specific, cited project and publication record.', rationale: 'Full detail.',
      detail: { introduction: { text: 'The applicant has relevant research experience.', citations: ['Plant pathology research'] },
        claims: [{ text: 'The applicant studied plant pathogens.', quote: 'Plant pathology research' }],
        synthesis: { text: 'The cited work supports this criterion.', citations: ['Plant pathology research'] } } })}
    onCitation={onCitation} humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()}
    discussion={null} busy={false} quotes={['Selected evidence']} pending={null} onClearQuote={onClearQuote}
    onSend={vi.fn(async () => true)} onFinish={vi.fn(async () => true)} />);
  expect(screen.getByText('The CV documents relevant research through a specific, cited project and publication record.')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Research' }));
  expect(screen.queryByRole('list', { name: 'Conversation for Research' })).toBeNull();
  expect(screen.getByLabelText('Model explanation with CV citations')).toBeTruthy();
  expect(screen.getByText('Assess research')).toBeTruthy();
  expect(screen.queryByText('The CV documents relevant research through a specific, cited project and publication record.')).toBeNull();
  expect(document.querySelector('.criterion-judgments-island')?.textContent).toContain('AI judgment');
  expect(screen.getByText('The applicant studied plant pathogens.')).toBeTruthy();
  expect(screen.queryByText('CV passages')).toBeNull();
  expect(screen.getAllByRole('button', { name: 'Show cited CV passage 1: Plant pathology research' })).toHaveLength(3);
  await user.click(screen.getAllByRole('button', { name: /Show cited CV passage/ })[0]);
  expect(onCitation).toHaveBeenCalledWith('Plant pathology research');
  await user.click(screen.getByRole('button', { name: 'Clear selected passage: Selected evidence' }));
  expect(onClearQuote).toHaveBeenCalledWith('Selected evidence');
});

it('shows only the selected criterion exchange as chat bubbles', async () => {
  const user = userEvent.setup();
  render(<Conversation variant="conversation"
    criteria={[
      { id: 'research', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] },
      { id: 'teaching', revisions: [{ version: 1, name: 'Teaching', instruction: 'Assess teaching', strict: true }] },
    ]}
    output={() => ({ answer: 'Maybe', rationale: 'The model explanation.' })}
    onCitation={vi.fn()} humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()}
    discussion={{ finished_at: null, outcome: null, messages: [
      { id: 1, role: 'reviewer', content: 'What supports research?', criterion_ids: ['research'] },
      { id: 2, role: 'model', content: 'Reading: The field trials support it.', criterion_ids: ['research'],
        points: [{ claim: 'The field trials support it.', quote: 'Field trials' },
          { claim: 'Which trials do you mean?', quote: 'Field trials' },
          { claim: 'They may show applied work without independent leadership.', quote: 'Research roles' }] },
      { id: 3, role: 'reviewer', content: 'What supports teaching?', criterion_ids: ['teaching'] },
    ] }} busy={false} quotes={[]} pending={null} onClearQuote={vi.fn()}
    onSend={vi.fn(async () => true)} onFinish={vi.fn(async () => true)} />);
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Research' }));
  const thread = screen.getByRole('list', { name: 'Conversation for Research' });
  expect(thread.querySelectorAll('.message')).toHaveLength(2);
  expect(screen.getByText('The model explanation.').closest('.message')).toBeNull();
  expect(thread.textContent).toContain('What supports research?');
  expect(thread.textContent).toContain('The field trials support it.');
  expect(thread.textContent).toContain('Worth asking');
  expect(thread.textContent).not.toContain('Alternative interpretation');
  expect(thread.querySelectorAll('.criterion-citation')).toHaveLength(3);
  expect(thread.textContent).not.toContain('What supports teaching?');
  expect(screen.getByRole('textbox', { name: 'Response to Research' })).toBeTruthy();
});

it('confirms immediately then briefly nudges the explanation textbox without blocking or focusing it', async () => {
  const user = userEvent.setup();
  const onFinalJudgment = vi.fn();
  const onSend = vi.fn(async () => true);
  function Review() {
    const [confirmed, setConfirmed] = useState<Record<string, Answer | ''>>({});
    return <Conversation variant="conversation"
      criteria={[{ id: 'research', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] }]}
      output={() => ({ answer: 'Maybe', rationale: 'Evidence is mixed.' })}
      onCitation={vi.fn()} humanAnswers={{ research: 'No' }} finalJudgments={confirmed}
      onFinalJudgment={(id, answer) => { onFinalJudgment(id, answer); setConfirmed({ [id]: answer }); }}
      discussion={null} busy={false} quotes={[]} pending={null} onClearQuote={vi.fn()}
      onSend={onSend} onFinish={vi.fn(async () => true)} />;
  }
  render(<Review />);
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Research' }));
  await user.click(screen.getByRole('button', { name: 'Meets' }));
  await user.click(screen.getByRole('button', { name: 'Confirm Judgement' }));
  expect(onFinalJudgment).toHaveBeenCalledWith('research', 'Yes');
  expect(screen.queryByRole('status')).toBeNull();
  const response = screen.getByRole('textbox', { name: 'Response to Research' }) as HTMLTextAreaElement;
  expect(response).not.toBe(document.activeElement);
  expect(response.required).toBe(false);
  expect(response.hasAttribute('aria-invalid')).toBe(false);
  expect(response.closest('.criterion-chatbox')?.className).toBe('criterion-chatbox');
  expect(response.getAttribute('placeholder')).toBe('Tell the system why you changed your mind...');
  expect(response.classList.contains('reason-nudge')).toBe(true);
  await vi.waitFor(() => expect(response.classList.contains('reason-nudge')).toBe(false), { timeout: 1500 });
  expect(response.getAttribute('placeholder')).toBe('Tell the system why you changed your mind...');
  expect((screen.getByRole('button', { name: 'Confirmed' }) as HTMLButtonElement).disabled).toBe(true);
  expect(onSend).not.toHaveBeenCalled();
  // Leaving with no explanation retains the confirmed answer and offers modification.
  await user.click(screen.getByRole('button', { name: 'All Criteria' }));
  await user.click(screen.getByRole('button', { name: 'Edit Meets judgement for Research' }));
  expect((screen.getByRole('button', { name: 'Confirmed' }) as HTMLButtonElement).disabled).toBe(true);
  const reopenedResponse = screen.getByRole('textbox', { name: 'Response to Research' });
  await user.type(reopenedResponse, 'The field trials show independent leadership.');
  await user.click(screen.getByRole('button', { name: 'Send response' }));
  expect(onSend).toHaveBeenCalledWith('The field trials show independent leadership.', ['research']);
  expect(screen.queryByText(/Tell the system why/)).toBeNull();
});

it('shows numbered, clickable evidence in the Assistant chat', async () => {
  const user = userEvent.setup();
  const onCitation = vi.fn();
  render(<Conversation variant="chat" criteria={[]} output={() => ({})} onCitation={onCitation}
    humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()}
    discussion={{ finished_at: null, outcome: null, messages: [{ id: 1, role: 'model', content: 'Reading: A project is documented.',
      points: [{ claim: 'A project is documented.', quote: 'Built a service' },
        { claim: 'What role did the applicant have?', quote: 'Built a service' },
        { claim: 'This may not establish independent leadership.', quote: 'Team project' }] }] }}
    busy={false} quotes={[]} pending={null} onClearQuote={vi.fn()}
    onSend={vi.fn(async () => true)} onFinish={vi.fn(async () => true)} />);
  const reply = screen.getByRole('group', { name: 'Model reply with CV citations' });
  expect(reply.querySelectorAll('p')).toHaveLength(2);
  expect(reply.querySelectorAll('.understand-questions li')).toHaveLength(1);
  expect(reply.querySelector('p')?.textContent).toBe('A project is documented. [1]');
  expect(reply.querySelector('p')?.querySelector('strong')).toBeNull();
  expect(reply.querySelectorAll('strong')).toHaveLength(1);
  expect(reply.querySelectorAll('p')[1].textContent).toBe('This may not establish independent leadership. [2]');
  expect(reply.querySelector('.understand-questions')?.textContent).toContain('What role did the applicant have?');
  expect(reply.textContent).not.toContain('Answer');
  expect(reply.textContent).toContain('Worth asking');
  expect(reply.textContent).not.toContain('Another angle');
  expect(reply.textContent).not.toContain('Alternative interpretation');
  await user.click(screen.getByRole('button', { name: 'Show cited CV passage 2: Team project' }));
  expect(onCitation).toHaveBeenCalledWith('Team project');
});

it('keeps rubric exchanges out of Assistant while retaining the shared selected passage', () => {
  render(<Conversation variant="chat" criteria={[]} output={() => ({})} onCitation={vi.fn()}
    humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()}
    discussion={{ finished_at: null, outcome: null, messages: [
      { id: 1, role: 'reviewer', content: 'Rubric-only question', criterion_ids: ['research'] },
      { id: 2, role: 'model', content: 'Rubric-only answer', criterion_ids: ['research'] },
      { id: 3, role: 'reviewer', content: 'Assistant question', criterion_ids: [] },
      { id: 4, role: 'model', content: 'Assistant answer', criterion_ids: [] },
    ] }} busy={false} quotes={['Shared CV passage']} pending={null} onClearQuote={vi.fn()}
    onSend={vi.fn(async () => true)} onFinish={vi.fn(async () => true)} />);
  expect(screen.getByText('Assistant question')).toBeTruthy();
  expect(screen.getByText('Assistant answer')).toBeTruthy();
  expect(screen.queryByText('Rubric-only question')).toBeNull();
  expect(screen.queryByText('Rubric-only answer')).toBeNull();
  expect(screen.getByText(/Shared CV passage/)).toBeTruthy();
});

it('sends an Assistant message from the docked footer controls', async () => {
  const user = userEvent.setup();
  const dock = document.createElement('div');
  document.body.appendChild(dock);
  const onSend = vi.fn(async () => true);
  render(<Conversation variant="chat" criteria={[]} output={() => ({})} onCitation={vi.fn()}
    humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()}
    discussion={null} busy={false} quotes={[]} pending={null} onClearQuote={vi.fn()}
    onSend={onSend} onFinish={vi.fn(async () => true)} chatActionsDock={dock} />);
  const textbox = within(dock).getByRole('textbox', { name: 'Message to the model' });
  const chatbox = textbox.closest('.criterion-chatbox')!;
  expect(within(chatbox as HTMLElement).getByRole('button', { name: 'Send message' })).toBeTruthy();
  expect(within(chatbox as HTMLElement).getByText('Enter to send · Shift+Enter for new line')).toBeTruthy();
  expect(within(dock).queryByRole('button', { name: 'Finish debate' })).toBeNull();
  expect(textbox.compareDocumentPosition(within(dock).getByRole('button', { name: /Send/ })) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(within(dock).getByRole('button', { name: /Send/ }).hasAttribute('disabled')).toBe(true);
  await user.type(screen.getByRole('textbox', { name: 'Message to the model' }), 'What supports this?');
  await user.click(within(dock).getByRole('button', { name: /Send/ }));
  expect(onSend).toHaveBeenCalledWith('What supports this?', []);
  dock.remove();
});

it('clears the Assistant composer on Enter before the reply arrives and restores a failed send', async () => {
  const user = userEvent.setup();
  let finishSend: (sent: boolean) => void = () => {};
  const onSend = vi.fn(() => new Promise<boolean>(resolve => { finishSend = resolve; }));
  render(<Conversation variant="chat" criteria={[]} output={() => ({})} onCitation={vi.fn()}
    humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()}
    discussion={null} busy={false} quotes={[]} pending={null} onClearQuote={vi.fn()}
    onSend={onSend} onFinish={vi.fn(async () => true)} />);
  const textbox = screen.getByRole('textbox', { name: 'Message to the model' }) as HTMLTextAreaElement;
  await user.type(textbox, 'Why?');
  await user.keyboard('{Shift>}{Enter}{/Shift}');
  expect(onSend).not.toHaveBeenCalled();
  await user.keyboard('{Enter}');
  expect(onSend).toHaveBeenCalledWith('Why?', []);
  expect(textbox.value).toBe('');
  finishSend(false);
  await vi.waitFor(() => expect(textbox.value).toBe('Why?\n'));
});

it('reveals a newly received model reply word by word, then restores its citations', async () => {
  const props = { variant: 'chat' as const, criteria: [], output: () => ({}), onCitation: vi.fn(),
    humanAnswers: {}, finalJudgments: {}, onFinalJudgment: vi.fn(), busy: false, quotes: [], pending: null,
    onClearQuote: vi.fn(), onSend: vi.fn(async () => true), onFinish: vi.fn(async () => true) };
  const view = render(<Conversation {...props} discussion={{ finished_at: null, outcome: null,
    messages: [{ id: 1, role: 'reviewer', content: 'What happened?' }] }} />);
  view.rerender(<Conversation {...props} discussion={{ finished_at: null, outcome: null,
    messages: [{ id: 1, role: 'reviewer', content: 'What happened?' }, { id: 2, role: 'model', content: 'Explained in the structured reply.',
      understand_reply: { kind: 'explanation', response: { text: 'The study reports measured outcomes.', citations: ['Measured outcomes'] },
        alternative: { text: '', citations: [] }, questions: [], next_step: { text: '', citations: [] } } }] }} />);
  const model = document.querySelector('[data-model-message-id="2"]')!;
  expect(model.querySelector('.model-reply-typing')).toBeTruthy();
  expect(model.querySelector('.criterion-citation')).toBeNull();
  await vi.waitFor(() => expect(model.textContent).toContain('The study'), { timeout: 1000 });
  await vi.waitFor(() => expect(model.querySelector('.criterion-citation')).toBeTruthy(), { timeout: 1000 });
  expect(model.textContent).toContain('The study reports measured outcomes.');
});

it('keeps compact starters above existing Assistant history and edits the draft without sending', async () => {
  const user = userEvent.setup();
  const onSend = vi.fn(async () => true);
  render(<Conversation variant="chat" criteria={[]} output={() => ({})} onCitation={vi.fn()}
    humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()}
    discussion={{ finished_at: null, outcome: null, messages: [{ id: 1, role: 'reviewer', content: 'Existing question' }] }}
    busy={false} quotes={[]} pending={null} onClearQuote={vi.fn()} onSend={onSend} onFinish={vi.fn(async () => true)} />);
  const starters = screen.getByLabelText('Ways to explore this resume');
  expect(starters.classList.contains('compact')).toBe(true);
  expect(within(starters).getAllByRole('button')).toHaveLength(4);
  expect(starters.compareDocumentPosition(screen.getByText('Existing question')) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  await user.click(within(starters).getByRole('button', { name: /Ask for an explanation/ }));
  expect((screen.getByRole('textbox', { name: 'Message to the model' }) as HTMLTextAreaElement).value).toContain('Explain the main evidence');
  expect(onSend).not.toHaveBeenCalled();
});

it('offers editable Assistant starters without sending a message', async () => {
  const user = userEvent.setup();
  const onSend = vi.fn(async () => true);
  const onSelectResumeText = vi.fn();
  render(<Conversation variant="chat" criteria={[]} output={() => ({})} onCitation={vi.fn()}
    humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()}
    discussion={null} busy={false} quotes={[]} pending={null} onClearQuote={vi.fn()}
    onSelectResumeText={onSelectResumeText} onSend={onSend} onFinish={vi.fn(async () => true)} />);
  expect(screen.getByRole('button', { name: /Select and highlight text/ })).toBeTruthy();
  expect(screen.getByRole('button', { name: /Ask for an explanation/ })).toBeTruthy();
  expect(screen.getByRole('button', { name: /Hear another perspective/ })).toBeTruthy();
  expect(screen.getByRole('button', { name: /Find what is missing/ })).toBeTruthy();
  await user.click(screen.getByRole('button', { name: /Select and highlight text/ }));
  expect(onSelectResumeText).toHaveBeenCalledOnce();
  expect(screen.getByRole('status').textContent).toContain('Highlight text in the CV');
  await user.click(screen.getByRole('button', { name: /Hear another perspective/ }));
  expect((screen.getByRole('textbox', { name: 'Message to the model' }) as HTMLTextAreaElement).value).toContain('different interpretation');
  expect(onSend).not.toHaveBeenCalled();
});

it.each(['chat', 'conversation'] as const)('renders adaptive explanations with mapped citations in %s', async variant => {
  const user = userEvent.setup();
  render(<Conversation variant={variant} criteria={[{ id: 'c', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] }]} output={() => ({})} onCitation={vi.fn()}
    humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()} busy={false} quotes={[]} pending={null}
    onClearQuote={vi.fn()} onSend={vi.fn(async () => true)} onFinish={vi.fn(async () => true)}
    discussion={{ finished_at: null, outcome: null, messages: [{ id: 1, role: 'model', content: 'Saved reply', criterion_ids: variant === 'conversation' ? ['c'] : [], understand_reply: {
      kind: 'explanation', response: { text: 'The project is documented.', citations: ['Built a service'] },
      alternative: { text: 'It might show participation rather than leadership.', citations: ['Team project'] },
      questions: [{ text: 'What responsibility would count as leadership?', citations: [] },
        { text: 'Which contribution matters most?', citations: ['Built a service'] }], next_step: { text: '', citations: [] },
    } }] }} />);
  if (variant === 'conversation') await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Research' }));
  const reply = screen.getByRole('group', { name: 'Model reply with CV citations' });
  const paragraphs = reply.querySelectorAll('p');
  expect(paragraphs[0].textContent).toBe('The project is documented. [1]');
  expect(paragraphs[1].textContent).toBe('It might show participation rather than leadership. [2]');
  const questions = within(reply).getByRole('list');
  expect(within(questions).getAllByRole('listitem')).toHaveLength(2);
  expect(paragraphs[1].compareDocumentPosition(questions) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(within(reply).getAllByRole('button', { name: 'Show cited CV passage 1: Built a service' })).toHaveLength(2);
});

it.each([['chat', false], ['chat', true], ['conversation', false], ['conversation', true]] as const)('renders acknowledgments in %s (clarifications: %s)', async (variant, clarifications) => {
  const user = userEvent.setup();
  render(<Conversation variant={variant} criteria={[{ id: 'c', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] }]} output={() => ({})} onCitation={vi.fn()}
    humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()} busy={false} quotes={[]} pending={null}
    onClearQuote={vi.fn()} onSend={vi.fn(async () => true)} onFinish={vi.fn(async () => true)}
    discussion={{ finished_at: null, outcome: null, messages: [{ id: 1, role: 'model', content: 'Saved acknowledgment', criterion_ids: variant === 'conversation' ? ['c'] : [], understand_reply: {
      kind: 'acknowledgment', response: { text: 'You mean leading the work, rather than participating. Is that right?', citations: [] },
      alternative: { text: '', citations: [] }, questions: clarifications ? [{ text: 'Which responsibilities would count?', citations: [] }] : [],
      next_step: { text: clarifications ? '' : 'Would you like an explanation or another perspective?', citations: [] },
    } }] }} />);
  if (variant === 'conversation') await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Research' }));
  const reply = screen.getByRole('group', { name: 'Model reply with CV citations' });
  expect(reply.querySelector('p')?.textContent).toContain('You mean leading the work');
  expect(within(reply).queryAllByRole('button')).toHaveLength(0);
  expect(within(reply).queryAllByRole('list')).toHaveLength(clarifications ? 1 : 0);
  expect(reply.textContent).not.toContain('Alternative');
  expect(reply.textContent?.includes('Would you like')).toBe(!clarifications);
});

it.each(['chat', 'conversation'] as const)('shows an empty attachment chip by the %s textbox and replaces it with selected text', async variant => {
  const user = userEvent.setup();
  const props = { variant, criteria: [{ id: 'c', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] }],
    output: () => ({}), onCitation: vi.fn(), humanAnswers: {}, finalJudgments: {}, onFinalJudgment: vi.fn(), discussion: null,
    busy: false, quotes: [], pending: null, onClearQuote: vi.fn(), onSend: vi.fn(async () => true), onFinish: vi.fn(async () => true) };
  const view = render(<Conversation {...props} />);
  if (variant === 'conversation') await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Research' }));
  const chip = screen.getByRole('note', { name: 'Attach highlighted text' });
  expect(chip.textContent).toBe('Highlight CV text or a model response to include it in your reply.');
  const field = screen.getByRole('textbox');
  expect(chip.closest('form')).toBe(field.closest('form'));
  expect(chip.compareDocumentPosition(field) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  view.rerender(<Conversation {...props} quotes={['CV passage']} />);
  expect(screen.queryByRole('note', { name: 'Attach highlighted text' })).toBeNull();
  view.rerender(<Conversation {...props} modelQuotes={['Selected AI wording']} />);
  expect(screen.queryByRole('note', { name: 'Attach highlighted text' })).toBeNull();
  expect(screen.getByRole('group', { name: 'Selected model responses' })).toBeTruthy();
  view.rerender(<Conversation {...props} />);
  expect(screen.getByRole('note', { name: 'Attach highlighted text' })).toBeTruthy();
});

it.each([['Yes', 'Meets'], ['Maybe', 'Maybe'], ['No', 'Fails']] as const)('labels the submitted %s judgement and only opens editing from its pencil', async (answer, pill) => {
  const user = userEvent.setup();
  render(<Conversation variant="conversation"
    criteria={[{ id: 'c', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] }]}
    output={() => ({ answer: 'Maybe', rationale: 'A project is documented.' })} onCitation={vi.fn()}
    humanAnswers={{ c: 'No' }} finalJudgments={{ c: answer }} onFinalJudgment={vi.fn()}
    discussion={null} busy={false} quotes={[]} pending={null} onClearQuote={vi.fn()}
    onSend={vi.fn(async () => true)} onFinish={vi.fn(async () => true)} />);
  const edit = screen.getByRole('button', { name: `Edit ${pill} judgement for Research` });
  expect(edit.textContent).toBe('');
  expect(edit.querySelector('.lucide-pencil')).toBeTruthy();
  expect(screen.getByText('Confirmed Judgement')).toBeTruthy();
  const value = edit.parentElement!.querySelector('.criterion-submitted-value')!;
  expect(value.textContent).toBe(pill);
  expect(value.closest('button')).toBeNull();
  await user.click(value);
  expect(screen.queryByRole('group', { name: 'Final judgement for Research' })).toBeNull();
  expect(edit.closest('li')?.classList.contains('criterion-submitted')).toBe(true);
  expect(screen.queryByText('Modify Judgement')).toBeNull();
  await user.click(edit);
  const group = screen.getByRole('group', { name: 'Final judgement for Research' });
  expect(within(group).getByRole('button', { name: pill }).getAttribute('aria-pressed')).toBe('true');
  expect(screen.getByLabelText('Criterion judgments').classList.contains('submitted')).toBe(true);
});

it.each([['chat', false], ['conversation', false], ['chat', true], ['conversation', true]] as const)('stacks cited CV and model chips above the reviewer bubble in %s (pending: %s)', async (variant, pending) => {
  const user = userEvent.setup();
  const content = 'Selected model responses (context for my question):\n“A model claim with “quoted” words.”\n“Another interpretation.”\n\nMy message:\nWhy does this follow?\nMy message: keep this literal.';
  const text = 'Why does this follow?\nMy message: keep this literal.';
  render(<Conversation variant={variant}
    criteria={[{ id: 'c', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] }]}
    output={() => ({})} onCitation={vi.fn()} humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()}
    discussion={pending ? null : { finished_at: null, outcome: null, messages: [{ id: 1, role: 'reviewer', content,
      criterion_ids: variant === 'conversation' ? ['c'] : [], quotes: ['First CV passage', 'Second CV passage'] }] }}
    busy={pending} quotes={pending ? ['First CV passage', 'Second CV passage'] : []} pending={pending ? content : null}
    onClearQuote={vi.fn()} onSend={vi.fn(async () => true)} onFinish={vi.fn(async () => true)} />);
  if (variant === 'conversation') await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Research' }));
  const attachments = screen.getByRole('group', { name: 'Attached passages' });
  const envelope = attachments.closest('.message.reviewer')!;
  const bubble = envelope.querySelector('.reviewer-message-bubble')!;
  const chips = attachments.querySelectorAll('button');
  expect(chips).toHaveLength(4);
  expect(chips[0].classList.contains('cv')).toBe(true);
  expect(chips[1].classList.contains('cv')).toBe(true);
  expect(chips[2].classList.contains('model')).toBe(true);
  expect(chips[3].classList.contains('model')).toBe(true);
  expect(chips[2].textContent).toBe('“A model claim with “quoted” words.”');
  expect(chips[2].getAttribute('aria-label')).toBe('Show attached model response: A model claim with “quoted” words.');
  expect(attachments.parentElement).toBe(bubble.parentElement);
  expect(attachments.compareDocumentPosition(bubble) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(bubble.querySelector('p')?.textContent).toBe(text);
  expect(envelope.textContent).not.toContain('(context for my question)');
});

it('preserves ordinary reviewer text when it resembles an incomplete attachment prefix', () => {
  const content = 'Selected model response (context for my question):\nThis is my own text, not a quoted attachment.\n\nMy message:\nPlease keep the whole message.';
  render(<Conversation variant="chat" criteria={[]} output={() => ({})} onCitation={vi.fn()}
    humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()} discussion={{ finished_at: null, outcome: null,
      messages: [{ id: 1, role: 'reviewer', content }] }} busy={false} quotes={[]} pending={null}
    onClearQuote={vi.fn()} onSend={vi.fn(async () => true)} onFinish={vi.fn(async () => true)} />);
  expect(document.querySelector('.reviewer-message-bubble p')?.textContent).toBe(content);
  expect(screen.queryByRole('group', { name: 'Attached passages' })).toBeNull();
});

it.each(['chat', 'conversation'] as const)('renders a brief completed acknowledgment without follow-up scaffolding in %s', async variant => {
  const user = userEvent.setup();
  render(<Conversation variant={variant}
    criteria={[{ id: 'c', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] }]}
    output={() => ({})} onCitation={vi.fn()} humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()}
    discussion={{ finished_at: null, outcome: null, messages: [{ id: 1, role: 'model', content: 'Understood.',
      criterion_ids: variant === 'conversation' ? ['c'] : [], understand_reply: { kind: 'acknowledgment',
        response: { text: 'Understood.', citations: [] }, alternative: { text: '', citations: [] }, questions: [], next_step: { text: '', citations: [] } } }] }}
    busy={false} quotes={[]} pending={null} onClearQuote={vi.fn()} onSend={vi.fn(async () => true)} onFinish={vi.fn(async () => true)} />);
  if (variant === 'conversation') await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Research' }));
  const reply = screen.getByRole('group', { name: 'Model reply with CV citations' });
  expect(reply.textContent?.trim()).toBe('Understood.');
  expect(reply.querySelectorAll('p')).toHaveLength(1);
  expect(within(reply).queryByRole('list')).toBeNull();
});

it.each(['chat', 'conversation'] as const)('jumps from sent chips to the CV callback or exact model source in %s', async variant => {
  const user = userEvent.setup();
  const quote = 'Independent funding is not documented.';
  const onCitation = vi.fn();
  const onSend = vi.fn(async () => true);
  const highlights = new Map<string, { ranges: Range[] }>();
  vi.stubGlobal('CSS', { highlights });
  vi.stubGlobal('Highlight', class { ranges: Range[]; constructor(...ranges: Range[]) { this.ranges = ranges; } });
  const scroll = vi.fn();
  const previous = HTMLElement.prototype.scrollIntoView;
  HTMLElement.prototype.scrollIntoView = scroll;
  try {
    render(<Conversation variant={variant}
      criteria={[{ id: 'c', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] }]}
      output={() => ({})} onCitation={onCitation} humanAnswers={{}} finalJudgments={{}} onFinalJudgment={vi.fn()}
      discussion={{ finished_at: null, outcome: null, messages: [
        { id: 1, role: 'model', content: quote, criterion_ids: variant === 'conversation' ? ['c'] : [] },
        { id: 2, role: 'reviewer', content: `Selected model response (context for my question):\n“${quote}”\n\nMy message:\nWhy does it matter?`, quotes: ['Led field research.'], criterion_ids: variant === 'conversation' ? ['c'] : [] },
      ] }} busy={false} quotes={[]} pending={null} onClearQuote={vi.fn()} onSend={onSend} onFinish={vi.fn(async () => true)} />);
    if (variant === 'conversation') await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Research' }));
    await user.click(screen.getByRole('button', { name: 'Show attached CV passage: Led field research.' }));
    expect(onCitation).toHaveBeenCalledWith('Led field research.', 'reviewer');
    const chip = screen.getByRole('button', { name: `Show attached model response: ${quote}` });
    expect(chip.getAttribute('title')).toBe(quote);
    await user.click(chip);
    const ranges = highlights.get('model-source')!.ranges;
    expect(ranges.map(range => range.toString()).join('')).toBe(quote);
    expect(ranges[0].startContainer.parentElement?.closest('[data-model-message-id]')?.getAttribute('data-model-message-id')).toBe('1');
    expect(scroll).toHaveBeenCalledWith({ block: 'center', behavior: 'smooth' });
    scroll.mockClear();
    await user.click(chip);
    expect(scroll).toHaveBeenCalled();
    expect(onSend).not.toHaveBeenCalled();
  } finally { HTMLElement.prototype.scrollIntoView = previous; }
});
