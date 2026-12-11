// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { api } from './api';
import { WorkspaceApp } from './WorkspaceApp';

vi.mock('./api', () => ({ api: { session: vi.fn(), startGuest: vi.fn(), criteria: vi.fn(), resumes: vi.fn(), runs: vi.fn(), createRun: vi.fn(), saveQuestion: vi.fn(), draftCriteria: vi.fn() } }));
beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
});
afterEach(cleanup);
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.criteria).mockResolvedValue({ criteria: [] });
  vi.mocked(api.resumes).mockResolvedValue({ resumes: [], total: 887 });
  vi.mocked(api.runs).mockResolvedValue({ runs: [] });
});

it('opens the saved workspace without login or logout controls in local automatic mode', async () => {
  vi.mocked(api.session).mockResolvedValue({ user: 'dev', workspace: { id: 'existing', name: 'My review' }, csrfToken: 'token', environment: 'development', autoLogin: true });
  render(<WorkspaceApp />);
  expect(await screen.findByText('My review')).toBeTruthy();
  expect(screen.queryByText(/rubric saved locally/)).toBeNull();
  expect(screen.queryByLabelText('Password')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Sign out' })).toBeNull();
});

it('opens Demo on a blank paper rubric without the workspace switcher', async () => {
  vi.mocked(api.session).mockResolvedValue({ user: 'dev', workspace: { id: 'paper', name: 'Demo papers', kind: 'evidence' },
    workspaces: [{ id: 'resume', name: 'Demo resumes', kind: 'resume' }, { id: 'paper', name: 'Demo papers', kind: 'evidence' },
      { id: 'trajectory', name: 'Demo trajectories', kind: 'trajectory' }],
    demoEnabled: true, csrfToken: 'token', environment: 'development', autoLogin: true });
  vi.mocked(api.resumes).mockResolvedValue({ resumes: [], total: 2 });
  render(<WorkspaceApp />);
  expect(await screen.findByText('Demo dashboard')).toBeTruthy();
  const question = screen.getByPlaceholderText('Which empirical studies tell us what happened when governments introduced digital public infrastructure?') as HTMLTextAreaElement;
  expect(question.value).toBe('');
  expect((screen.getByRole('button', { name: 'Save question' }) as HTMLButtonElement).disabled).toBe(true);
  await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(screen.getByRole('region', { name: 'Review question' })).toBeTruthy();
  expect(screen.queryByText(/rubric saved locally/)).toBeNull();
  expect(screen.queryByRole('group', { name: 'Workspace' })).toBeNull();
  expect((screen.getByRole('button', { name: 'Launch demo pilot' }) as HTMLButtonElement).disabled).toBe(true);
});

it('shows sign-in when automatic login is disabled', async () => {
  vi.mocked(api.session).mockResolvedValue({ user: null, workspace: null, csrfToken: 'token', environment: 'development', autoLogin: false });
  render(<WorkspaceApp />);
  expect(await screen.findByLabelText('Password')).toBeTruthy();
  expect(api.criteria).not.toHaveBeenCalled();
});

it('shows setup errors with a retry instead of a misleading sign-in form', async () => {
  vi.mocked(api.session).mockRejectedValue(new Error('No local workspace exists yet. Run make migrate and make owner, then retry.'));
  render(<WorkspaceApp />);
  expect((await screen.findByRole('alert')).textContent).toContain('make owner');
  expect(screen.getByRole('button', { name: 'Retry connection' })).toBeTruthy();
  expect(screen.queryByLabelText('Password')).toBeNull();
});

it('reuses the creation request ID after a failed launch', async () => {
  vi.mocked(api.session).mockResolvedValue({ user: 'dev', workspace: { id: 'existing', name: 'My review', kind: 'evidence', review_question: 'A new question', question_version: 1 }, csrfToken: 'token', environment: 'development', autoLogin: true });
  vi.mocked(api.criteria).mockResolvedValue({ criteria: [{ id: 'c', revisions: [{ version: 1, name: 'Outcomes', instruction: 'Yes if measured', strict: true }] }] });
  vi.mocked(api.createRun).mockRejectedValue(new Error('Response lost; retry launch'));
  const user = userEvent.setup();
  render(<WorkspaceApp />);
  await user.click(await screen.findByRole('button', { name: 'Launch new pilot' }));
  expect(screen.queryByLabelText('What are you trying to find?')).toBeNull();
  await screen.findByRole('alert');
  await user.click(screen.getByRole('button', { name: 'Launch new pilot' }));
  expect(api.createRun).toHaveBeenCalledTimes(2);
  expect(vi.mocked(api.createRun).mock.calls[0]).toEqual(vi.mocked(api.createRun).mock.calls[1]);
});

it('shows participants a study session without owner links or other workspaces', async () => {
  vi.mocked(api.session).mockResolvedValue({ user: 'P01', participant: true, canManageSettings: false, csrfToken: 'token', environment: 'development', autoLogin: false,
    workspace: { id: 'seeded', name: 'Resume screening', kind: 'resume' }, workspaces: [{ id: 'seeded', name: 'Resume screening', kind: 'resume' }] });
  render(<WorkspaceApp />);
  expect(await screen.findByText('Dashboard')).toBeTruthy();
  expect(screen.queryByText(/rubric saved locally/)).toBeNull();
  expect(document.querySelector('.preview-banner')).toBeNull();
  expect(screen.getByText('Resume screening')).toBeTruthy();
  expect(screen.queryByRole('group', { name: 'Workspace' })).toBeNull();
  expect(screen.queryByRole('link', { name: 'Signal testing' })).toBeNull();
  expect(screen.queryByRole('link', { name: 'UI preview' })).toBeNull();
  expect(screen.queryByRole('button', { name: /settings/i })).toBeNull();
  expect(screen.getByRole('button', { name: 'Sign out' })).toBeTruthy();
});


it('launches with the saved question without editing or drafting', async () => {
  const workspace = { id: 'existing', name: 'My review', kind: 'evidence' as const, review_question: 'Saved question', question_version: 3 };
  vi.mocked(api.session).mockResolvedValue({ user: 'dev', workspace, csrfToken: 'token', environment: 'development', autoLogin: true });
  vi.mocked(api.criteria).mockResolvedValue({ criteria: [{ id: 'c', revisions: [{ version: 1, name: 'Evidence', instruction: 'Observed data', strict: true }] }] });
  vi.mocked(api.createRun).mockRejectedValue(new Error('Test launch response'));
  render(<WorkspaceApp />);
  await userEvent.click(await screen.findByRole('button', { name: 'Launch new pilot' }));
  await screen.findByRole('alert');
  expect(screen.queryByLabelText('What are you trying to find?')).toBeNull();
  expect(api.createRun).toHaveBeenCalledWith(5, expect.any(String), false, { text: 'Saved question', workspace_id: 'existing', expected_version: 3 });
  expect(api.saveQuestion).not.toHaveBeenCalled();
  expect(api.draftCriteria).not.toHaveBeenCalled();
});

it('closes the step overlay while keeping the walkthrough controls available', async () => {
  vi.mocked(api.session).mockResolvedValue({ user: 'dev', workspace: { id: 'paper', name: 'Demo papers', kind: 'evidence', review_question: 'Question' },
    demoEnabled: true, csrfToken: 'token', environment: 'development', autoLogin: true });
  const user = userEvent.setup();
  render(<WorkspaceApp />);
  expect(await screen.findByRole('complementary', { name: 'Demo step 0' })).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Close step overlay' }));
  expect(screen.queryByRole('complementary', { name: 'Demo step 0' })).toBeNull();
  expect(screen.getByRole('button', { name: 'Fill rubric' })).toBeTruthy();
});


it('opens a real guest workspace from the public entry and hides the static preview', async () => {
  const session = { user: null, workspace: null, csrfToken: 'token', environment: 'public', autoLogin: false, publicSandbox: true, guestAccess: true, aiCallLimit: 25 };
  vi.mocked(api.session).mockResolvedValueOnce(session).mockResolvedValue({ ...session, user: 'guest', participant: true, workspace: { id: 'paper', name: 'Paper screening', kind: 'evidence' }, demoEnabled: false });
  vi.mocked(api.startGuest).mockResolvedValue({ ...session, user: 'guest' });
  render(<WorkspaceApp />);
  await userEvent.click(await screen.findByRole('button', { name: 'Try Cairn' }));
  expect(api.startGuest).toHaveBeenCalledTimes(1);
  expect(await screen.findByText('Paper screening')).toBeTruthy();
  expect(screen.queryByText('Open UI preview')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Fill this step' })).toBeNull();
  expect(screen.getByText(/two fictional paper abstracts/)).toBeTruthy();
});

it('shows a guest-capacity error without leaving the user stuck', async () => {
  vi.mocked(api.session).mockResolvedValue({ user: null, workspace: null, csrfToken: 'token', environment: 'public', autoLogin: false, publicSandbox: true, guestAccess: true });
  vi.mocked(api.startGuest).mockRejectedValue(new Error('The demo is at capacity.'));
  render(<WorkspaceApp />);
  await userEvent.click(await screen.findByRole('button', { name: 'Try Cairn' }));
  expect(await screen.findByRole('alert')).toHaveProperty('textContent', 'The demo is at capacity.');
  expect(screen.getByRole('button', { name: 'Try Cairn' })).toHaveProperty('disabled', false);
});
