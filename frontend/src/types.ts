export type Answer = 'Yes' | 'Maybe' | 'No';
export const answerLabel = (answer?: Answer | '' | null) => answer === 'Yes' ? 'Meets' : answer === 'No' ? 'Fails' : answer ?? '';
export type Decision = 'Include' | 'Maybe' | 'Exclude';
export type CriterionWeight = 'low' | 'medium' | 'high';
export interface Revision { version: number; name: string; instruction: string; strict: boolean; weight?: CriterionWeight; created_at?: string }
export type WorkspaceKind = 'resume' | 'evidence' | 'trajectory';
export interface WorkspaceSummary { id: string | null; name: string; kind: WorkspaceKind; review_question?: string; question_version?: number; text_scope?: 'abstract' | 'full_text' | null }
export interface TrajectoryStep { id: number; role: string; content: string; tool?: string }
export interface StudyMetadata { authors?: string; year?: string; venue?: string; doi?: string; citation_count?: string; text_scope?: 'full_text'; model?: string; task_family?: string; run_source?: string; steps?: TrajectoryStep[] }
export interface Resume { id: string; name: string; resume_text: string; resume_html?: string; filename: string; title?: string; authors?: string; date?: string; year?: string; kind?: WorkspaceKind; metadata?: StudyMetadata }
export interface FormatBatch { id: string; total: number; pending: number; running: number; completed: number; failed: number; interrupted: number; errors: { filename: string; message: string }[]; workerRunning: boolean | null }
export interface LocalSettingsStatus { apiKeyConfigured: boolean; provider: string; model: string; demoEnabled: boolean }
export interface Session { publicSandbox?: boolean; guestAccess?: boolean; aiCallLimit?: number; user: string | null; workspace: { id: string; name: string; kind?: WorkspaceKind; review_question?: string; question_version?: number; text_scope?: 'abstract' | 'full_text' | null } | null; workspaces?: WorkspaceSummary[]; csrfToken: string; environment: string; autoLogin: boolean; canManageSettings?: boolean; participant?: boolean; studyLogging?: boolean; demoEnabled?: boolean; screening?: { provider: string; model: string } }
export interface Criterion { id: string; revisions: Revision[] }
export interface Judgment {
  decision: Decision | ''; score: number | null; notes: string; submitted: boolean;
  initial_comments?: InitialComment[];
  criterion_judgments: Record<string, Answer>;
  overrides: Record<string, Answer | ''>; feedback: Record<string, string>;
  revealed_at?: string | null;
  overall_override?: Decision | ''; override_version?: number;
}
export interface PreviewRun {
  id: string; created: string; criteria: Criterion[]; total: number; judgments: Judgment[];
  settings?: { provider: string; model: string; demo?: boolean; review_question?: { text: string; version: number } };
  metrics?: RunMetrics;
  target?: number | null; // Routed pilots: how many resumes the reviewer will pick.
  resumes?: Resume[]; // Preview routed pilots: the resume at each position.
  adjustment?: RubricAdjustment | null;
  previewDiscussions?: Record<string, Discussion>;
}
export interface RubricAdjustment {
  version: number;
  criteria: (Revision & { id: string })[];
  resumes: { id: string; notes: string; feedback: Record<string, string>; messages: Record<string, string> }[];
  reflection?: string;
  saved_at?: string;
}
export interface AgreementCounts { matches: number; compared: number }
export interface RunMetrics {
  agreement: AgreementCounts;
  progress: { submitted: number; revealed: number; completed: number; pending: number; running: number; failed: number };
  criteria: Record<string, { version: number; reviewed: number; overrides: number }>;
}
export interface ModelResult {
  decision: Decision | null; score: number; rationale: string;
  criteria: Record<string, ModelCriterionResult>;
  explanation_revision?: { prompt_version: string; source_attempt_number: number };
}
export interface RubricTest {
  id: string; created: string; criteria: Criterion[]; settings: { provider: string; model: string };
  workerRunning?: boolean | null;
  items: { id: string; name: string; position: number; status: 'pending' | 'running' | 'completed' | 'failed' | 'interrupted';
    result: ModelResult | null; error: string | null; attempt: number }[];
}
export interface CitedParagraph { text: string; citations: string[] }
export interface UnderstandResponse {
  kind: 'explanation' | 'acknowledgment';
  response: CitedParagraph; alternative: CitedParagraph; questions: CitedParagraph[]; next_step: CitedParagraph;
}
export interface CriterionExplanation { introduction: CitedParagraph; claims: { text: string; quote: string }[]; synthesis: CitedParagraph }
export interface ModelCriterionResult { answer: Answer; rationale: string; overview?: string; detail?: CriterionExplanation }
export interface DiscussionMessage { id: number; role: 'reviewer' | 'model'; content: string; quotes?: string[]; criterion_ids?: string[]; points?: { claim: string; quote: string }[]; understand_reply?: UnderstandResponse | null; thread?: number; created_at?: string; phase?: 'initial' | 'discussion' }
export interface InitialComment { content: string; quotes: string[]; criterion_ids: string[] }
export type DebateMode = 'conversation' | 'margin';
export type DebateOutcome = 'reviewer_changed' | 'model_conceded' | 'reconciled' | 'dissent';
export interface Discussion { finished_at: string | null; outcome: DebateOutcome | null; messages: DiscussionMessage[] }
export interface SavedRun extends PreviewRun {
  workerRunning?: boolean | null;
  settings: { provider: string; model: string; demo?: boolean; review_question?: { text: string; version: number } };
  items: { id: string; resume: Resume; formatting?: { status: 'pending' | 'running' | 'completed' | 'failed' | 'interrupted'; error: string } | null }[];
  discussions?: (Record<DebateMode, Discussion | null> | null)[];
  results: ({ status: 'pending' | 'completed' | 'failed'; provider: string; result: ModelResult | null; error?: string | null } | null)[];
}
export const current = (criterion: Criterion) => criterion.revisions[criterion.revisions.length - 1];
export const emptyJudgment = (): Judgment => ({ decision: '', score: null, notes: '', initial_comments: [], submitted: false, criterion_judgments: {}, overrides: {}, feedback: {} });
