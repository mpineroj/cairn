import type { ClassifierConfig, ClassifierInput, ClassificationResult, ClassifierPreview } from './features/signals/classifier';
import type { RefinementConfig, RefinementInput, RefinementPreview, RefinementResult } from './features/signals/refinement';
import type { Criterion, DebateMode, DebateOutcome, FormatBatch, Judgment, LocalSettingsStatus, Resume, PreviewRun, Revision, RubricAdjustment, RubricTest, SavedRun, Session, WorkspaceKind } from './types';

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); }
}
// Refresh the token from session responses: guest creation and sign-in rotate it.
let csrfToken = '';

async function request<T>(path: string, data?: unknown): Promise<T> {
  let response: Response;
  try {
    const multipart = data instanceof FormData;
    response = await fetch(`/api/${path}`, {
      method: data === undefined ? 'GET' : 'POST', credentials: 'same-origin',
      headers: data === undefined ? {} : multipart ? { 'X-CSRFToken': csrfToken } : { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
      body: data === undefined ? undefined : multipart ? data : JSON.stringify(data),
    });
  } catch { throw new ApiError('Cannot reach the server. Check your connection and try again.', 0); }
  const result = await response.json().catch(() => null);
  if (!response.ok || !result) throw new ApiError(result?.error ?? 'The server could not complete the request. Please try again.', response.status);
  if (result.csrfToken) csrfToken = result.csrfToken;
  return result;
}

export interface CriteriaProposal { id: string; question_version: number; criteria: { name: string; instruction: string }[]; scope_notes: string[] }
export const api = {
  startGuest: () => request<Session>('public/start/', {}),
  uploadPapers: (file: File) => { const data = new FormData(); data.append('file', file); return request<{ created: number; reused: number }>('papers/upload/', data); },
  saveQuestion: (text: string, expected_version: number) => request<NonNullable<Session['workspace']>>('question/', { text, expected_version }),
  draftCriteria: (expected_version: number) => request<CriteriaProposal>('question/draft/', { expected_version }),
  acceptCriteria: (id: string, criteria: CriteriaProposal['criteria']) => request<{ criteria: Criterion[] }>(`question/drafts/${id}/accept/`, { criteria }),
  refinementConfig: () => request<RefinementConfig>('rubric/refinement/'),
  previewRefinement: (input: RefinementInput, signature: string) => request<RefinementPreview>('rubric/refinement/', { mode: 'refinement', action: 'preview', input, refinement_signature: signature }),
  refineRubric: (input: RefinementInput, signature: string) => request<RefinementResult>('rubric/refinement/', { mode: 'refinement', action: 'refine', input, refinement_signature: signature }),
  signalConfig: () => request<ClassifierConfig>('dev/signals/'),
  previewSignal: (input: ClassifierInput, classifierSignature: string) => request<ClassifierPreview>('dev/signals/', { action: 'preview', input, classifier_signature: classifierSignature }),
  classifySignal: (input: ClassifierInput, classifierSignature: string) => request<ClassificationResult>('dev/signals/', { input, classifier_signature: classifierSignature }),
  resetWorkspace: (workspaceId: string) => request<{ workspace: NonNullable<Session['workspace']> }>('settings/reset-workspace/', { workspace_id: workspaceId }),
  settings: () => request<LocalSettingsStatus>('settings/'),
  saveKey: (key: string) => request<LocalSettingsStatus>('settings/', { api_key: key }),
  setDemoMode: (demo: boolean) => request<LocalSettingsStatus>('settings/', { demo }),
  runs: () => request<{ runs: PreviewRun[] }>('runs/'),
  run: (id: string) => request<SavedRun>(`runs/${id}/`),
  saveAdjustment: (run: SavedRun, adjustment: RubricAdjustment) => request<SavedRun & { workspaceCriteria: Criterion[] }>(`runs/${run.id}/adjustment/`, adjustment),
  rubricTest: (run: SavedRun) => request<{ test: RubricTest | null }>(`runs/${run.id}/test/`),
  startRubricTest: (run: SavedRun) => request<{ test: RubricTest }>(`runs/${run.id}/test/`, {}),
  retryRubricTestItem: (run: SavedRun, itemId: string) => request<{ test: RubricTest }>(`runs/${run.id}/test/items/${itemId}/retry/`, {}),
  createRun: (count: number, requestId: string, presentation = false, question?: { text: string; workspace_id: string; expected_version: number }) => request<SavedRun>('runs/', { count, request_id: requestId, routing: true, ...(question ? { review_question: question } : {}), ...(presentation ? { presentation: true } : {}) }),
  submitJudgment: (run: SavedRun, index: number, judgment: Judgment) => request<SavedRun>(
    `runs/${run.id}/items/${run.items[index].id}/judgment/`,
    { decision: judgment.decision, score: judgment.score, notes: judgment.notes, initial_comments: judgment.initial_comments ?? [], criterion_judgments: judgment.criterion_judgments },
  ),
  retryResumeFormatting: (run: SavedRun, index: number) => request<SavedRun>(`runs/${run.id}/items/${run.items[index].id}/format/`, {}),
  retryResume: (run: SavedRun, index: number) => request<SavedRun>(`runs/${run.id}/items/${run.items[index].id}/retry/`, {}),
  saveOverrides: (run: SavedRun, index: number, judgment: Judgment) => request<SavedRun>(
    `runs/${run.id}/items/${run.items[index].id}/overrides/`,
    { overall_override: judgment.overall_override ?? '', overrides: judgment.overrides, feedback: judgment.feedback, expected_version: judgment.override_version ?? 0 },
  ),
  sendDiscussionMessage: (run: SavedRun, index: number, mode: DebateMode, content: string, quotes: string[] = [], thread?: number, criterionIds: string[] = []) => request<SavedRun>(
    `runs/${run.id}/items/${run.items[index].id}/discussion/${mode}/messages/`, { content, quotes, criterion_ids: criterionIds, ...(thread ? { thread } : {}) },
  ),
  saveDemoConcession: (run: SavedRun, index: number, content: string, criterionId: string) => request<SavedRun>(
    `runs/${run.id}/items/${run.items[index].id}/discussion/conversation/messages/`, { demo_concession: true, content, criterion_ids: [criterionId] },
  ),
  respondToComment: (run: SavedRun, index: number, thread: number) => request<SavedRun>(
    `runs/${run.id}/items/${run.items[index].id}/discussion/margin/messages/`, { respond_to_thread: thread },
  ),
  finishDiscussion: (run: SavedRun, index: number, mode: DebateMode, outcome: DebateOutcome) => request<SavedRun>(
    `runs/${run.id}/items/${run.items[index].id}/discussion/${mode}/finish/`, { outcome },
  ),
  candidates: (run: SavedRun, description: string) => request<{ resumes: Resume[]; method: string }>(`runs/${run.id}/candidates/?${new URLSearchParams({ q: description })}`),
  addResume: (run: SavedRun, resumeId: string) => request<SavedRun & { index: number }>(`runs/${run.id}/items/`, { resume_id: resumeId }),
  addRandomResume: (run: SavedRun) => request<SavedRun & { index: number }>(`runs/${run.id}/items/`, { random: true }),
  session: () => request<Session>('session/'),
  login: (username: string, password: string) => request<Session>('login/', { username, password }),
  logout: () => request<Session>('logout/', {}),
  selectWorkspace: (kind: WorkspaceKind) => request<Session>('workspace/', { kind }),
  criteria: () => request<{ criteria: Criterion[] }>('criteria/'),
  removeCriterion: (workspaceId: string, criterion: Criterion) => request<{ removed: string }>(
    `criteria/${criterion.id}/remove/`, { workspace_id: workspaceId, expected_version: criterion.revisions.at(-1)!.version }),
  saveCriterion: (revision: Omit<Revision, 'version'>, previous?: Criterion) => request<Criterion>(
    previous ? `criteria/${previous.id}/` : 'criteria/',
    { ...revision, ...(previous ? { expected_version: previous.revisions.at(-1)!.version } : {}) },
  ),
  resumes: (offset = 0, q = '', limit = 20) => request<{ resumes: Resume[]; total: number }>(`resumes/?${new URLSearchParams({ offset: String(offset), q, limit: String(limit) })}`),
  uploadResumes: (files: File[]) => {
    const data = new FormData();
    files.forEach(file => data.append('files', file));
    return request<{ files: number; created: number; reused: number }>('resumes/upload/', data);
  },
  importMalt: (params: { token: string; config: string; split: string; offset: number; count: number }) =>
    request<{ rows: number; created: number; reused: number; skipped: { row: number; error: string }[]; already_imported: boolean }>('trajectories/malt/import/', params),
  formatStatus: () => request<{ batch: FormatBatch | null }>('resumes/format/'),
  formatAllResumes: () => request<{ batch: FormatBatch }>('resumes/format/', {}),
};
