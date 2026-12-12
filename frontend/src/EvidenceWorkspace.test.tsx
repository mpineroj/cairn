// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { api } from './api';
import { emptyJudgment } from './types';
import type { SavedRun, Session } from './types';
import { WorkspaceApp } from './WorkspaceApp';
import { SavedScreening } from './features/screening/SavedScreening';
import { Dashboard } from './features/dashboard/Dashboard';
import { FULLTEXT_TERMS, TERMS, TermsContext } from './vocabulary';

vi.mock('./api', () => ({ api: { session: vi.fn(), criteria: vi.fn(), resumes: vi.fn(), runs: vi.fn(), selectWorkspace: vi.fn(), submitJudgment: vi.fn(), saveOverrides: vi.fn(), run: vi.fn() } }));
afterEach(cleanup);
beforeEach(() => {
  vi.resetAllMocks();
  HTMLElement.prototype.scrollTo = vi.fn();
  vi.mocked(api.criteria).mockResolvedValue({ criteria: [] });
  vi.mocked(api.runs).mockResolvedValue({ runs: [] });
});

const workspaces = [{ id: 'r', name: 'Resume screening', kind: 'resume' as const }, { id: null, name: 'Evidence screening', kind: 'evidence' as const }];
const session = (kind: 'resume' | 'evidence'): Session => ({ user: 'dev', csrfToken: 'token', environment: 'development', autoLogin: true,
  workspace: kind === 'resume' ? { id: 'r', name: 'Resume screening', kind, review_question: 'Find candidates' } : { id: 'e', name: 'Evidence screening', kind, review_question: 'Find studies' },
  workspaces: kind === 'resume' ? workspaces : [workspaces[0], { ...workspaces[1], id: 'e' }] });

it('starts the guided paper demo with one source while keeping two available', async () => {
  const launch = vi.fn();
  const user = userEvent.setup();
  const criterion = { id: 'c', revisions: [{ version: 1, name: 'Outcomes', instruction: 'Reports measured outcomes', strict: true }] };
  render(<TermsContext.Provider value={TERMS.evidence}><Dashboard criteria={[criterion]} onCriteria={vi.fn()} runs={[]}
    onLaunch={launch} onOpen={vi.fn()} onBrowse={vi.fn()} tab="rubric" onTab={vi.fn()} addRequest={0} onAddHandled={vi.fn()}
    sourceCount={889} preview={false} demoMode /></TermsContext.Provider>);
  expect(screen.getByRole('button', { name: 'Browse 889 sources' })).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Launch demo pilot' }));
  expect(launch).toHaveBeenLastCalledWith(1);
  await user.click(screen.getByRole('button', { name: 'Number of papers' }));
  await user.click(screen.getByRole('button', { name: 'More papers' }));
  await user.click(screen.getByRole('button', { name: 'Launch demo pilot' }));
  expect(launch).toHaveBeenLastCalledWith(2);
});

it('keeps a trajectory demo at two curated examples after extra rows are imported', async () => {
  const launch = vi.fn();
  const user = userEvent.setup();
  const criterion = { id: 'c', revisions: [{ version: 1, name: 'Task outcome', instruction: 'Check the outcome', strict: true }] };
  render(<TermsContext.Provider value={TERMS.trajectory}><Dashboard criteria={[criterion]} onCriteria={vi.fn()} runs={[]}
    onLaunch={launch} onOpen={vi.fn()} tab="rubric" onTab={vi.fn()} addRequest={0} onAddHandled={vi.fn()}
    sourceCount={22} preview={false} demoMode /></TermsContext.Provider>);
  expect(screen.getByText('Demo pilots use the two fictional starter trajectories; imported runs remain in the library.')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Number of trajectories' }));
  expect(screen.getByRole('spinbutton', { name: 'Number of trajectories' }).getAttribute('max')).toBe('2');
  expect((screen.getByRole('button', { name: 'More trajectories' }) as HTMLButtonElement).disabled).toBe(true);
  await user.click(screen.getByRole('button', { name: 'Launch demo pilot' }));
  expect(launch).toHaveBeenCalledWith(2);
});

it('switches between the resume and evidence workspaces and reloads each library', async () => {
  vi.mocked(api.session).mockResolvedValueOnce(session('resume')).mockResolvedValue(session('evidence'));
  vi.mocked(api.resumes).mockResolvedValueOnce({ resumes: [], total: 7 }).mockResolvedValue({ resumes: [], total: 887 });
  vi.mocked(api.selectWorkspace).mockResolvedValue(session('evidence'));
  const user = userEvent.setup();
  render(<WorkspaceApp />);
  const picker = await screen.findByRole('group', { name: 'Workspace' });
  expect(within(picker).getByRole('button', { name: 'Resumes' }).getAttribute('aria-pressed')).toBe('true');
  await user.click(within(picker).getByRole('button', { name: 'Papers' }));
  expect(api.selectWorkspace).toHaveBeenCalledWith('evidence');
  expect(await screen.findByRole('button', { name: 'Browse papers' })).toBeTruthy();
  expect(screen.queryByText(/rubric saved locally/)).toBeNull();
  expect(within(screen.getByRole('group', { name: 'Workspace' })).getByRole('button', { name: 'Papers' }).getAttribute('aria-pressed')).toBe('true');
  const rail = screen.getByRole('navigation', { name: 'Workspace navigation' });
  expect(within(rail).queryByRole('button', { name: /search/i })).toBeNull();
  await user.click(within(rail).getByRole('button', { name: 'Browse papers' }));
  expect(await screen.findByText('Paper library')).toBeTruthy();
});

it('screens a study record with paper wording and its authors, venue, and year', async () => {
  const run: SavedRun = {
    id: 'run', created: '2026-11-03T12:00:00Z', total: 1,
    criteria: [{ id: 'c', revisions: [{ version: 1, name: 'Outcomes', instruction: 'Reports measured outcomes', strict: true }] }],
    judgments: [emptyJudgment()], settings: { provider: 'fake', model: 'deterministic-v1' },
    items: [{ id: 'item', resume: { id: 'study', kind: 'evidence', name: 'Digital ID and benefit exclusion', filename: '',
      resume_text: 'We measured exclusion from cash transfers over two years.', metadata: { authors: 'A. Author', venue: 'Journal', year: '2024' } } }],
    results: [null],
  };
  vi.mocked(api.submitJudgment).mockImplementation(async (_run, _index, judgment) => ({ ...run, judgments: [{ ...judgment, submitted: true }],
    results: [{ status: 'completed', provider: 'fake', result: { decision: 'Include', score: 4, rationale: 'Measured outcomes.', criteria: { c: { answer: 'Yes', rationale: 'Reported.' } } } }] }));
  const user = userEvent.setup();
  render(<TermsContext.Provider value={TERMS.evidence}><SavedScreening initialRun={run} onSaved={vi.fn()} onExit={vi.fn()} /></TermsContext.Provider>);
  expect(screen.queryByText('Evidence screening pilot')).toBeNull();
  expect(screen.getByText('1 / 1')).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Digital ID and benefit exclusion' })).toBeTruthy();
  expect(screen.getByText('A. Author · Journal · 2024')).toBeTruthy();
  expect(screen.getByText(/Imported abstract saved with this run/)).toBeTruthy();

  await user.click(within(screen.getByRole('group', { name: 'Overall Judgement' })).getByRole('button', { name: 'Include' }));
  await user.click(screen.getByRole('button', { name: '4' }));
  await user.click(screen.getByRole('button', { name: 'Submit judgement' }));
  await user.click(await screen.findByRole('button', { name: 'Assistant' }));
  expect(screen.getByText('Start with the abstract')).toBeTruthy();
  expect(screen.getByText('Mark an abstract passage to attach it to your question.')).toBeTruthy();
  await user.click(screen.getByRole('button', { name: /Ask for an explanation/ }));
  expect((screen.getByLabelText('Message to the model') as HTMLTextAreaElement).value).toBe('Explain the main evidence behind the model’s recommendation. Cite specific abstract passages.');
});

it('shows a long full-text paper and labels its source accurately', () => {
  const paragraphs = Array.from({ length: 120 }, (_, i) => `Section ${i + 1} reports methods and findings for this study.`);
  const run: SavedRun = {
    id: 'fulltext-run', created: '2026-11-19T12:00:00Z', total: 1,
    criteria: [{ id: 'c', revisions: [{ version: 1, name: 'Methods', instruction: 'Reports methods', strict: true }] }],
    judgments: [emptyJudgment()], settings: { provider: 'fake', model: 'deterministic-v1' },
    items: [{ id: 'item', resume: { id: 'paper', kind: 'evidence', name: 'A full paper', filename: '',
      resume_text: paragraphs.join('\n\n'), metadata: { text_scope: 'full_text', year: '2024' } } }], results: [null],
  };
  render(<TermsContext.Provider value={FULLTEXT_TERMS}><SavedScreening initialRun={run} onSaved={vi.fn()} onExit={vi.fn()} /></TermsContext.Provider>);
  expect(screen.getByText(paragraphs[119])).toBeTruthy();
  expect(screen.getByText(/Imported full text saved with this run/)).toBeTruthy();
});


it('shows the updated fictional bibliography for an existing demo pilot', () => {
  const run: SavedRun = {
    id: 'demo', created: '2026-11-03T12:00:00Z', total: 1,
    criteria: [{ id: 'c', revisions: [{ version: 1, name: 'Outcomes', instruction: 'Reports outcomes', strict: true }] }],
    judgments: [emptyJudgment()], settings: { provider: 'demo_preset', model: 'Scripted', demo: true },
    items: [{ id: 'item', resume: { id: 'study', kind: 'evidence', name: 'Demo — Benefits portal follow-up',
      filename: 'fictional-study-portal.txt', resume_text: 'A municipal benefits office introduced an online application portal.',
      metadata: { authors: 'Fictional demo authors', venue: 'Demo study record', year: '2026' } } }],
    results: [null],
  };
  render(<TermsContext.Provider value={TERMS.evidence}><SavedScreening initialRun={run} onSaved={vi.fn()} onExit={vi.fn()} /></TermsContext.Provider>);
  expect(screen.getByRole('heading', { name: 'Digital Benefits Applications and Processing Times: Evidence from a Municipal Portal' })).toBeTruthy();
  expect(screen.getByText('Jane Doe, Maya Patel, and Daniel Reed · Fairhaven Institute for Public Policy · 2026')).toBeTruthy();
  expect(screen.queryByText(/Imported abstract saved/)).toBeNull();
  expect(screen.queryByText(/Fictional demo authors/)).toBeNull();
});
