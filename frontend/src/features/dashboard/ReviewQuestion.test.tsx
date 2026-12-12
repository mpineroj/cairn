// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ReviewQuestion } from './ReviewQuestion';
import { Dashboard } from './Dashboard';
import { api } from '../../api';

vi.mock('../../api', () => ({ api: { saveQuestion: vi.fn(), draftCriteria: vi.fn(), acceptCriteria: vi.fn() } }));
beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
});
afterEach(cleanup);
beforeEach(() => vi.resetAllMocks());
const workspace = { id: 'w', name: 'Papers', review_question: 'What happened after implementation?', question_version: 1 };
const proposal = { id: 'draft', question_version: 1, criteria: [{ name: 'Evidence', instruction: 'Analyzes observed data.' }, { name: 'Outcomes', instruction: 'Reports findings.' }], scope_notes: ['Agency and resident outcomes are allowed.', 'The required scale is open.'] };

it('saves a changed question and waits for an explicit draft request', async () => {
  const user = userEvent.setup(); const saved = vi.fn();
  vi.mocked(api.saveQuestion).mockResolvedValue({ ...workspace, review_question: 'New question', question_version: 2 });
  vi.mocked(api.draftCriteria).mockResolvedValue({ ...proposal, question_version: 2 });
  const { rerender } = render(<ReviewQuestion workspace={workspace} hasCriteria onSaved={saved} onCriteria={vi.fn()} />);
  expect(screen.queryByRole('textbox')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Draft criteria from this question' })).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Edit question' }));
  await user.clear(screen.getByLabelText('What are you trying to find?'));
  await user.type(screen.getByLabelText('What are you trying to find?'), 'New question');
  await user.click(screen.getByRole('button', { name: 'Save question' }));
  expect(screen.getByText(/Saving replaces the current review question/)).toBeTruthy();
  expect(api.saveQuestion).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: 'Replace question' }));
  expect(api.saveQuestion).toHaveBeenCalledWith('New question', 1);
  expect(saved).toHaveBeenCalled();
  expect(api.draftCriteria).not.toHaveBeenCalled();
  expect(screen.queryByText('Draft criteria')).toBeNull();
  rerender(<ReviewQuestion workspace={{ ...workspace, review_question: 'New question', question_version: 2 }} hasCriteria onSaved={saved} onCriteria={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Draft criteria from this question' }));
  expect(api.draftCriteria).toHaveBeenCalledWith(2);
  expect(await screen.findByText('Draft criteria')).toBeTruthy();
  expect(api.acceptCriteria).not.toHaveBeenCalled();
  vi.mocked(api.acceptCriteria).mockResolvedValue({ criteria: [] });
  await user.click(screen.getByRole('button', { name: 'Use these criteria' }));
  expect(screen.queryByRole('button', { name: 'Draft criteria from this question' })).toBeNull();
});

it('lets reviewers edit and remove proposed rows and proceed with an unresolved scope choice', async () => {
  const user = userEvent.setup(); const accepted = vi.fn();
  vi.mocked(api.draftCriteria).mockResolvedValue(proposal);
  vi.mocked(api.acceptCriteria).mockResolvedValue({ criteria: [] });
  render(<ReviewQuestion workspace={workspace} hasCriteria={false} onSaved={vi.fn()} onCriteria={accepted} />);
  expect(api.draftCriteria).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: 'Draft criteria from this question' }));
  expect(await screen.findByText(proposal.scope_notes[0])).toBeTruthy();
  expect(accepted).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: 'Edit criterion 1' }));
  await user.clear(screen.getByLabelText('Draft instruction 1'));
  await user.type(screen.getByLabelText('Draft instruction 1'), 'My wording.');
  await user.click(screen.getByRole('button', { name: 'Remove criterion 2' }));
  await user.click(screen.getByRole('button', { name: 'Use these criteria' }));
  expect(api.acceptCriteria).toHaveBeenCalledWith('draft', [{ name: 'Evidence', instruction: 'My wording.' }]);
  expect(accepted).toHaveBeenCalledWith([]);
});

it('retains the proposal and reviewer edits when acceptance fails', async () => {
  const user = userEvent.setup();
  vi.mocked(api.draftCriteria).mockResolvedValue(proposal);
  vi.mocked(api.acceptCriteria).mockRejectedValue(new Error('Connection lost.'));
  render(<ReviewQuestion workspace={workspace} hasCriteria={false} onSaved={vi.fn()} onCriteria={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Draft criteria from this question' }));
  await user.click(await screen.findByRole('button', { name: 'Edit criterion 1' }));
  await user.click(screen.getByRole('button', { name: 'Use these criteria' }));
  expect((await screen.findByRole('alert')).textContent).toBe('Connection lost.');
  expect((screen.getByLabelText('Criterion 1') as HTMLInputElement).value).toBe('Evidence');
});


it('replaces the empty criteria view with the proposal and restores it on discard', async () => {
  const user = userEvent.setup();
  vi.mocked(api.draftCriteria).mockResolvedValue(proposal);
  render(<ReviewQuestion workspace={workspace} hasCriteria={false} onSaved={vi.fn()} onCriteria={vi.fn()}>
    <button>Add your first criterion</button>
  </ReviewQuestion>);
  const card = screen.getByRole('region', { name: 'Active criteria' });
  await user.click(screen.getByRole('button', { name: 'Draft criteria from this question' }));
  expect(card.contains(await screen.findByRole('button', { name: 'Use these criteria' }))).toBe(true);
  expect(screen.queryByText('Add your first criterion')).toBeNull();
  await user.click(screen.getByRole('button', { name: 'I’ll use my own' }));
  expect(card.contains(screen.getByText('Add your first criterion'))).toBe(true);
  expect(screen.queryByRole('button', { name: 'Draft criteria from this question' })).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Edit question' }));
  await user.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(screen.queryByRole('button', { name: 'Draft criteria from this question' })).toBeNull();
  vi.mocked(api.saveQuestion).mockResolvedValue({ ...workspace, review_question: 'Changed question', question_version: 2 });
  await user.click(screen.getByRole('button', { name: 'Edit question' }));
  await user.clear(screen.getByLabelText('What are you trying to find?'));
  await user.type(screen.getByLabelText('What are you trying to find?'), 'Changed question');
  await user.click(screen.getByRole('button', { name: 'Save question' }));
  await user.click(screen.getByRole('button', { name: 'Replace question' }));
  expect(screen.getByRole('button', { name: 'Draft criteria from this question' })).toBeTruthy();
  expect(api.acceptCriteria).not.toHaveBeenCalled();
});

it('opens the dashboard sidebar on generation and edits a draft row there', async () => {
  const user = userEvent.setup();
  vi.mocked(api.draftCriteria).mockResolvedValue(proposal);
  render(<Dashboard questionWorkspace={workspace} onQuestionSaved={vi.fn()} criteria={[]} onCriteria={vi.fn()}
    tab="rubric" onTab={vi.fn()} runs={[]} onLaunch={vi.fn()} onOpen={vi.fn()} addRequest={0} onAddHandled={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Draft criteria from this question' }));
  const sidebar = await screen.findByRole('complementary', { name: 'Draft criterion details' });
  expect(sidebar.contains(screen.getByText(proposal.scope_notes[0]))).toBe(true);
  expect(screen.getByRole('main').contains(sidebar)).toBe(false);
  await user.click(screen.getByRole('button', { name: 'Edit criterion 2' }));
  const instruction = screen.getByLabelText('Draft instruction 2');
  expect(sidebar.contains(instruction)).toBe(true);
  await user.clear(instruction);
  await user.type(instruction, 'Reviewer wording.');
  await user.click(screen.getByRole('button', { name: 'Done' }));
  expect(screen.getByRole('main').textContent).toContain('Reviewer wording.');
  expect(screen.queryByRole('button', { name: 'Close draft sidebar' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Scope notes' })).toBeNull();
  await user.click(screen.getByRole('tab', { name: 'Active rubric' }));
  expect(screen.getByRole('complementary').textContent).toContain(proposal.scope_notes[0]);
  await user.click(screen.getByRole('button', { name: 'I’ll use my own' }));
  expect(screen.queryByRole('complementary')).toBeNull();
  expect(api.acceptCriteria).not.toHaveBeenCalled();
});

it('dismisses scope issues independently and restores them on a new draft', async () => {
  const user = userEvent.setup();
  vi.mocked(api.draftCriteria).mockResolvedValue(proposal);
  render(<ReviewQuestion workspace={workspace} hasCriteria={false} onSaved={vi.fn()} onCriteria={vi.fn()} />);
  await user.click(screen.getByRole('button', { name: 'Draft criteria from this question' }));
  await user.click(await screen.findByRole('button', { name: 'Dismiss scope note 1' }));
  expect(screen.queryByText(proposal.scope_notes[0])).toBeNull();
  expect(screen.getByText(proposal.scope_notes[1])).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Generate another draft' }));
  expect(await screen.findByText(proposal.scope_notes[0])).toBeTruthy();
});

 it('hides drafting when the initial rubric is added and keeps it hidden after cancelling an edit', async () => {
  const props = { workspace, onSaved: vi.fn(), onCriteria: vi.fn() };
  const { rerender } = render(<ReviewQuestion {...props} hasCriteria={false} />);
  expect(screen.getByRole('button', { name: 'Draft criteria from this question' })).toBeTruthy();
  rerender(<ReviewQuestion {...props} hasCriteria />);
  expect(screen.queryByRole('button', { name: 'Draft criteria from this question' })).toBeNull();
  await userEvent.click(screen.getByRole('button', { name: 'Edit question' }));
  await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(screen.queryByRole('button', { name: 'Draft criteria from this question' })).toBeNull();
});
