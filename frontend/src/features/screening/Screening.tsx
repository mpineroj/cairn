import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { KeyboardEvent as ReactKeyboardEvent, MouseEvent, PointerEvent as ReactPointerEvent } from 'react';
import { ArrowLeft, ArrowRight, Info, LoaderCircle, LockKeyhole, LockKeyholeOpen, Maximize2, Minimize2, MessageSquareOff, MessageSquareText, Send, X } from 'lucide-react';
import { Badge, Button } from '../../components/ui';
import { exampleAnswer, exampleDecision, exampleRationale, resume, randomExampleCandidate, rankExampleCandidates } from '../../fixtures/preview';
import { answerLabel, current } from '../../types';
import { emptyJudgment } from '../../types';
import type { Answer, Criterion, DebateMode, DebateOutcome, Discussion, Judgment, Resume, PreviewRun, RubricAdjustment as Adjustment, SavedRun } from '../../types';
import { adjustmentDraft, RubricAdjustment } from './RubricAdjustment';
import { EvidenceRouter } from './EvidenceRouter';
import { Conversation } from './Conversation';
import type { ModelSourceJump, ModelSourceTarget } from './modelSelection';
import { textQuoteRanges } from './modelSelection';
import { clearSourceHighlight, showSourceHighlight } from './sourceHighlight';
import { AnnotatedResume } from './MarginNotes';
import { TrajectoryReader, splitStepQuote } from './TrajectoryReader';
import { locateCitation, threads } from './annotations';
import { ResumeDocument } from '../../components/ResumeDocument';
import { sourceLine, useTerms } from '../../vocabulary';
import { filledDemoJudgment } from '../../demoPresentation';
import { setTrackingContext, track, useTrackChange } from '../../tracking';

interface Persistence {
  run: SavedRun;
  confirmedJudgments: Judgment[];
  adjust: (draft: Adjustment) => Promise<Adjustment>;
  submit: (index: number, judgment: Judgment) => Promise<void>;
  retryFormatting: (index: number) => Promise<void>;
  retryResume: (index: number) => Promise<void>;
  save: (index: number, judgment: Judgment) => Promise<void>;
  refresh: () => Promise<void>;
  candidates: (description: string) => Promise<Resume[]>;
  choose: (resume: Resume) => Promise<number>;
  chooseRandom: () => Promise<number>;
  discuss: (index: number, mode: DebateMode, content: string, quotes: string[], thread?: number, criterionIds?: string[]) => Promise<void>;
  demoConcede: (index: number, content: string, criterionId: string) => Promise<void>;
  respondToComment: (index: number, thread: number) => Promise<void>;
  finish: (index: number, mode: DebateMode, outcome: DebateOutcome) => Promise<void>;
}
type BreakdownMode = 'manual' | 'conversation';
const MODES = [['conversation', 'Rubric', '1'], ['manual', 'Assistant', '2']] as const;
const CITATION_HIGHLIGHT = 'model-citation';

// The UI preview's second opinion: same reply form as a saved one, without a model call.
function exampleOpinion(quote?: string) {
  const text = 'Example reply. No model was called.';
  const citations = quote ? [quote] : [];
  return { content: text, quotes: citations, points: [{ claim: text, quote: quote ?? '' }], understand_reply: { kind: 'explanation' as const,
    response: { text, citations }, alternative: { text: '', citations: [] }, questions: [{ text: 'What would change your reading of this passage?', citations: [] }], next_step: { text: '', citations: [] } } };
}

function clearCitationHighlight() {
  clearSourceHighlight(CITATION_HIGHLIGHT);
  clearSourceHighlight('reviewer-citation');
}

function selectCitation(root: Element, quote: string, source: 'reviewer' | 'model' = 'model'): boolean {
  let ranges: Range[] = [];
  for (const block of root.querySelectorAll('p, li, h1, h2, h3, pre')) {
    ranges = textQuoteRanges(block, [quote], locateCitation);
    if (ranges.length) break;
  }
  // A user may select text spanning more than one paragraph.
  if (!ranges.length) ranges = textQuoteRanges(root, [quote], locateCitation);
  if (!ranges.length) return false;
  showSourceHighlight(source === 'reviewer' ? 'reviewer-citation' : CITATION_HIGHLIGHT, ranges);
  const block = ranges[0].startContainer.parentElement!;
  const scroll = block.closest<HTMLElement>('.resume-scroll');
  const rect = ranges[0].getBoundingClientRect?.();
  if (scroll && rect?.height) {
    const viewport = scroll.getBoundingClientRect();
    scroll.scrollTo({ top: scroll.scrollTop + rect.top - viewport.top - (viewport.height - rect.height) / 2,
      behavior: 'smooth' });
  } else block.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
  return true;
}

export type RailDestination = 'rubric' | 'runs' | 'add' | 'browse';
export interface RailNavigationRequest { id: number; destination: RailDestination }

export function Screening({ run, presentationStep, presentationFillRequest, onDemoCriterionOpen, onDemoPlayingChange, onPresentationFeature, onChange, onExit, persistence, onAdjust, navigationRequest, onNavigate }: { run: PreviewRun; presentationStep?: number; presentationFillRequest?: number; onDemoCriterionOpen?: (open: boolean) => void; onDemoPlayingChange?: (playing: boolean) => void; onPresentationFeature?: (feature: 'assistant' | 'refinement' | 'testing') => void; onChange: (run: PreviewRun) => void; onExit: () => void; persistence?: Persistence; onAdjust?: (draft: Adjustment) => Promise<Adjustment>; navigationRequest?: RailNavigationRequest | null; onNavigate?: (destination: RailDestination) => void }) {
  const t = useTerms();
  const [adjusting, setAdjusting] = useState(!!run.adjustment || (presentationStep !== undefined && presentationStep >= 4));
  const [draft, setDraft] = useState<Adjustment | null>(() => run.adjustment ? structuredClone(run.adjustment) : presentationStep !== undefined && presentationStep >= 4 ? adjustmentDraft(run, persistence?.run) : null);
  const adjustmentDirty = draft !== null && JSON.stringify(draft) !== JSON.stringify(run.adjustment);
  useEffect(() => {
    if (!adjustmentDirty) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [adjustmentDirty]);
  const [index, setIndex] = useState(() => {
    if (!persistence) return 0;
    const unfinished = run.judgments.findIndex(j => !j.submitted);
    if (unfinished >= 0) return unfinished;
    const unreviewed = run.judgments.findIndex(j => !j.revealed_at);
    if (unreviewed >= 0) return unreviewed;
    return Math.max(0, persistence.run.results.findIndex(r => r?.status !== 'completed'));
  });
  useEffect(() => () => clearCitationHighlight(), [index]);
  const [commentsVisible, setCommentsVisible] = useState(() => !run.settings?.demo);
  const [focusedComment, setFocusedComment] = useState<{ number: number; nonce: number } | null>(null);
  const [trajectoryCitation, setTrajectoryCitation] = useState<{ quote: string; source: 'reviewer' | 'model'; nonce: number } | null>(null);
  const [confirmedJudgments, setConfirmedJudgments] = useState<Record<number, string>>(() => Object.fromEntries(run.judgments.flatMap((j, i) => j.overall_override ? [[i, j.overall_override]] : [])));
  const [confirmationOpen, setConfirmationOpen] = useState(false);
  const [unlockedIndex, setUnlockedIndex] = useState<number | null>(null);
  const [lockShake, setLockShake] = useState(0);
  const [unlockPrompt, setUnlockPrompt] = useState(false);
  const unlockDialogRef = useRef<HTMLDivElement>(null);
  const lockRef = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (unlockPrompt) unlockDialogRef.current?.querySelector('button')?.focus(); }, [unlockPrompt]);
  const confirmationRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!confirmationOpen && !unlockPrompt) return;
    const dismiss = (event: PointerEvent) => {
      if (event.target instanceof Node && !confirmationRef.current?.contains(event.target)) { setConfirmationOpen(false); setUnlockPrompt(false); }
    };
    document.addEventListener('pointerdown', dismiss);
    return () => document.removeEventListener('pointerdown', dismiss);
  }, [confirmationOpen, unlockPrompt]);
  const [breakdown, setBreakdown] = useState(presentationStep === 3);
  const [revisionExpanded, setRevisionExpanded] = useState(false);
  const comparisonScrollRef = useRef<HTMLDivElement>(null);
  const comparisonSummaryRef = useRef<HTMLDivElement>(null);
  const revisionBarRef = useRef<HTMLDivElement>(null);
  const [mode, setMode] = useState<BreakdownMode>(presentationStep === 2 || presentationStep === 3 ? 'conversation' : 'manual');
  const [criterionDetailOpen, setCriterionDetailOpen] = useState(false);
  const [criterionDock, setCriterionDock] = useState<HTMLDivElement | null>(null);
  const [chatActionsDock, setChatActionsDock] = useState<HTMLDivElement | null>(null);
  const [previewDiscussions, setPreviewDiscussions] = useState<Record<string, Discussion>>(run.previewDiscussions ?? {});
  const reviewSource = useRef(adjustmentDraft({ ...run, adjustment: null }, persistence?.run, previewDiscussions));
  const [quotes, setQuotes] = useState<string[]>([]);
  const [modelQuotes, setModelQuotes] = useState<string[]>([]);
  const [modelSourceJump, setModelSourceJump] = useState<(ModelSourceJump & { index: number }) | null>(null);
  const [commentDraft, setCommentDraft] = useState('');
  const [commentCriterionIds, setCommentCriterionIds] = useState<string[]>([]);
  const commentChipsRef = useRef<HTMLDivElement>(null);
  const chipFlightRef = useRef<{ id: string; source: DOMRect } | null>(null);
  useLayoutEffect(() => {
    const flight = chipFlightRef.current;
    chipFlightRef.current = null;
    if (!flight || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
    const chip = Array.from(commentChipsRef.current?.querySelectorAll<HTMLElement>('[data-criterion-id]') ?? [])
      .find(element => element.dataset.criterionId === flight.id);
    if (!chip?.animate) return;
    const target = chip.getBoundingClientRect();
    const x = flight.source.left + flight.source.width / 2 - target.left - target.width / 2;
    const y = flight.source.top + flight.source.height / 2 - target.top - target.height / 2;
    const animation = chip.animate([
      { transform: `translate(${x}px, ${y}px) scale(1.08)`, opacity: 0.65 },
      { transform: 'translate(0, 0) scale(1)', opacity: 1 },
    ], { duration: 440, easing: 'cubic-bezier(.22, 1, .36, 1)' });
    animation.onfinish = () => animation.cancel();
  }, [commentCriterionIds]);
  const [pending, setPending] = useState<{ content: string; quotes: string[]; criterion_ids: string[]; thread?: number; responseOnly?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [panelWidth, setPanelWidth] = useState<number | null>(null);
  const [resizingPanel, setResizingPanel] = useState(false);
  const resizePointer = useRef<number | null>(null);
  const screeningBodyRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLElement>(null);
  function panelWidthLimit() {
    const measured = screeningBodyRef.current?.getBoundingClientRect().width;
    return Math.max(320, (measured && measured > 0 ? measured : window.innerWidth) - 380);
  }
  function clampPanelWidth(width: number) {
    return Math.round(Math.max(320, Math.min(width, panelWidthLimit())));
  }
  function resizePanelFromPointer(clientX: number) {
    const right = screeningBodyRef.current?.getBoundingClientRect().right;
    if (right != null) setPanelWidth(clampPanelWidth(right - clientX));
  }
  function startPanelResize(event: ReactPointerEvent<HTMLDivElement>) {
    if (event.pointerType === 'mouse' && event.button !== 0) return;
    event.preventDefault();
    resizePointer.current = event.pointerId;
    event.currentTarget.setPointerCapture(event.pointerId);
    setResizingPanel(true);
    resizePanelFromPointer(event.clientX);
  }
  function movePanelResize(event: ReactPointerEvent<HTMLDivElement>) {
    if (resizePointer.current === event.pointerId) resizePanelFromPointer(event.clientX);
  }
  function finishPanelResize(event: ReactPointerEvent<HTMLDivElement>) {
    if (resizePointer.current !== event.pointerId) return;
    resizePointer.current = null;
    setResizingPanel(false);
    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  }
  function resizePanelWithKeyboard(event: ReactKeyboardEvent<HTMLDivElement>) {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    const currentWidth = panelWidth ?? panelRef.current?.getBoundingClientRect().width ?? 440;
    setPanelWidth(clampPanelWidth(currentWidth + (event.key === 'ArrowLeft' ? 1 : -1) * (event.shiftKey ? 50 : 20)));
  }
  const resumeScrollRef = useRef<HTMLDivElement>(null);
  // Evidence routing: after a judgment, the reviewer describes the next resume instead of taking the next in order.
  const [routing, setRouting] = useState(run.total === 0);
  const [error, setError] = useState('');
  const judgment = run.judgments[index] ?? emptyJudgment();
  // Study log: interface moments that are never saved, recorded only when the session enables study logging.
  const itemId = persistence?.run.items[index]?.id ?? null;
  useEffect(() => { setTrackingContext(run.id, itemId); }, [run.id, itemId]);
  useTrackChange('item.viewed', [itemId, index], () => ({ position: index, submitted: judgment.submitted, revealed: !!judgment.revealed_at }), { initial: true });
  useTrackChange('item.revealed', judgment.submitted, () => ({ position: index, submitted: judgment.submitted }));
  useTrackChange('panel.rubric_scoring', !judgment.submitted && !routing, () => ({ open: !judgment.submitted && !routing }), { initial: true });
  useTrackChange('panel.comparison', [breakdown, mode], () => ({ open: breakdown, view: mode === 'conversation' ? 'rubric' : 'assistant' }));
  useTrackChange('panel.criterion_detail', criterionDetailOpen, () => ({ open: criterionDetailOpen }));
  useTrackChange('panel.revision_expanded', revisionExpanded, () => ({ open: revisionExpanded }));
  useTrackChange('comments.visibility', commentsVisible, () => ({ visible: commentsVisible }));
  useTrackChange('comment.focused', focusedComment?.nonce ?? null, () => ({ number: focusedComment?.number ?? null }));
  useTrackChange('attachments.changed', [quotes, modelQuotes], () => ({ cv: quotes, model: modelQuotes }));
  useTrackChange('comment.draft', [commentDraft, commentCriterionIds], () => ({ text: commentDraft, criterion_ids: commentCriterionIds }), { debounceMs: 1500 });
  useTrackChange('decision.confirmation', [confirmationOpen, unlockPrompt, unlockedIndex === index], () => ({ choices_open: confirmationOpen, unlock_prompt: unlockPrompt, unlocked: unlockedIndex === index }));
  useTrackChange('routing.open', routing, () => ({ open: routing }));
  useTrackChange('rubric_review.open', adjusting, () => ({ open: adjusting }));
  useTrackChange('rubric_review.draft', [draft?.criteria, draft?.reflection], () => ({
    criteria: draft?.criteria.map(c => ({ id: c.id, name: c.name, instruction: c.instruction, weight: c.weight })) ?? [], reflection: draft?.reflection ?? '' }), { debounceMs: 2000 });
  useLayoutEffect(() => {
    const scroll = comparisonScrollRef.current;
    const summary = comparisonSummaryRef.current;
    if (!scroll || !summary) return;
    const measure = () => scroll.style.setProperty('--comparison-summary-height', `${summary.getBoundingClientRect().height}px`);
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(measure);
    observer.observe(summary);
    return () => observer.disconnect();
  }, [routing, judgment.submitted, revisionExpanded]);
  const confirmedDecision = persistence ? persistence.confirmedJudgments[index]?.overall_override : confirmedJudgments[index];
  const shakeClass = lockShake ? `lock-shake-${lockShake % 2 ? 'a' : 'b'}` : '';
  const decisionLocked = !!confirmedDecision && unlockedIndex !== index;
  const showConfirmationChoices = confirmationOpen || !!confirmedDecision;
  const rubricAnswerCount = run.criteria.filter(c => judgment.criterion_judgments[c.id]).length;
  const allRubricJudgmentsReceived = run.criteria.every(c => !!judgment.overrides[c.id]);
  const result = persistence?.run.results[index]?.result;
  const simulated = !persistence || ['fake', 'demo_preset'].includes(persistence.run.settings.provider);
  const modelLabel = simulated ? 'simulated model' : persistence?.run.settings.model;
  const savedResume = persistence?.run.items[index]?.resume ?? run.resumes?.[index];
  const formatting = persistence?.run.items[index]?.formatting;
  const decision = persistence ? result?.decision : exampleDecision(run.criteria);
  function selectMode(next: BreakdownMode) {
    setModelSourceJump(null);
    setCriterionDetailOpen(false); setMode(next); setBreakdown(true);
    if (next === 'manual' && presentationStep === 2) onPresentationFeature?.('assistant');
    if (next === 'conversation') requestAnimationFrame(() => {
      const scroll = comparisonScrollRef.current;
      const bar = revisionBarRef.current;
      if (!scroll || !bar) return;
      const pinnedHeight = revisionExpanded ? comparisonSummaryRef.current?.getBoundingClientRect().height ?? 0 : 0;
      const top = scroll.scrollTop + bar.getBoundingClientRect().top - scroll.getBoundingClientRect().top - pinnedHeight;
      scroll.scrollTo({ top, behavior: window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
    });
  }
  useEffect(() => {
    if (adjusting || routing || busy || !judgment.submitted || (persistence && !result)) return;
    const shortcut = (event: KeyboardEvent) => {
      const target = event.target;
      if (event.defaultPrevented || event.repeat || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey ||
          (target instanceof HTMLElement && target.closest('input, textarea, select, [contenteditable]:not([contenteditable="false"]), [role="textbox"]'))) return;
      const next = MODES.find(([, , shortcut]) => shortcut === event.key);
      if (!next) return;
      event.preventDefault();
      selectMode(next[0]);
    };
    window.addEventListener('keydown', shortcut);
    return () => window.removeEventListener('keydown', shortcut);
  }, [adjusting, routing, busy, judgment.submitted, persistence, result, revisionExpanded]);
  const discussion = (persistence ? persistence.run.discussions?.[index]?.conversation : previewDiscussions[`${index}:conversation`]) || null;
  const marginDiscussion = (persistence ? persistence.run.discussions?.[index]?.margin : previewDiscussions[`${index}:margin`]) || null;
  const initialComments = judgment.initial_comments ?? [];
  const visibleComments: Discussion = marginDiscussion ?? { finished_at: null, outcome: null,
    messages: initialComments.map((comment, i) => ({ id: -(i + 1), role: 'reviewer', thread: i + 1, ...comment })) };
  const commentPreviews = threads(visibleComments.messages).flatMap(({ number, messages }) => {
    const comment = messages.find(message => message.role === 'reviewer');
    return comment ? [{ number, content: comment.content }] : [];
  });
  // Older demo pilots retain their original snapshots; display updated fictional
  // bibliographic details without changing the frozen source or its citations.
  const legacyDemoPapers: Record<string, { name: string; authors: string; venue: string; year: string }> = {
    'fictional-study-portal.txt': { name: 'Digital Benefits Applications and Processing Times: Evidence from a Municipal Portal',
      authors: 'Jane Doe, Maya Patel, and Daniel Reed', venue: 'Fairhaven Institute for Public Policy', year: '2026' },
    'fictional-study-review.txt': { name: 'Digital Identity and Access to Public Services: A Review of Empirical Evidence',
      authors: 'Anna Chen, Michael Rivera, and Priya Shah', venue: 'Northbridge Center for Digital Governance', year: '2026' },
  };
  const legacyDemoPaper = run.settings?.demo && savedResume?.metadata?.authors === 'Fictional demo authors'
    ? legacyDemoPapers[savedResume.filename] : undefined;
  const title = legacyDemoPaper?.name ?? savedResume?.name ?? resume.name;
  const displaySource = legacyDemoPaper && savedResume
    ? { ...savedResume, metadata: { ...savedResume.metadata, ...legacyDemoPaper } } : savedResume;
  const paragraphs = savedResume ? savedResume.resume_text.split(/\n\s*\n/) : resume.resume_text;
  const selectingForFeedback = judgment.submitted && breakdown && (!persistence || !!result) && !discussion?.finished_at;
  const annotating = !judgment.submitted || selectingForFeedback || visibleComments.messages.length > 0;
  const defaultPanelWidth = judgment.submitted ? (annotating ? 700 : 860) : 440;
  const output = (c: Criterion) => persistence ? result?.criteria[c.id] ?? {} : { answer: exampleAnswer(c), rationale: exampleRationale(c) };
  function jumpToModelSource(target: ModelSourceTarget) {
    track('citation.followed', { to: 'model_text', quote: target.quote, criterion: target.criterionId, message: target.messageId ?? null });
    clearCitationHighlight();
    setMode(target.criterionId ? 'conversation' : 'manual');
    setBreakdown(true);
    setModelSourceJump(previous => ({ ...target, index, nonce: (previous?.nonce ?? 0) + 1 }));
  }
  function showCitation(quote: string, source: 'reviewer' | 'model' = 'model') {
    track('citation.followed', { to: 'source_text', quote, cited_by: source });
    setModelSourceJump(null);
    if (savedResume?.metadata?.steps && splitStepQuote(quote)) {
      clearCitationHighlight();
      setTrajectoryCitation(previous => ({ quote, source, nonce: (previous?.nonce ?? 0) + 1 }));
      return;
    }
    const scroll = resumeScrollRef.current;
    if (!scroll) return;
    clearCitationHighlight();
    const formatted = scroll.querySelector('.resume-document');
    if (formatted && selectCitation(formatted, quote, source)) return;
    const fullText = scroll.querySelector<HTMLDetailsElement>('.resume-full-text');
    if (fullText) { fullText.open = true; if (selectCitation(fullText, quote, source)) return; }
    if (!formatted) selectCitation(scroll, quote, source);
  }
  function update(patch: Partial<Judgment>) {
    onChange({ ...run, judgments: run.judgments.map((j, i) => i === index ? { ...j, ...patch } : j) });
  }
  const handledPresentationFill = useRef(0);
  useEffect(() => {
    if (!presentationFillRequest) { handledPresentationFill.current = 0; return; }
    if (handledPresentationFill.current === presentationFillRequest || !persistence) return;
    handledPresentationFill.current = presentationFillRequest;
    if (presentationStep === 1 && !run.judgments[0]?.submitted) {
      const filled = filledDemoJudgment(persistence.run);
      update({ decision: filled.decision, score: filled.score, criterion_judgments: filled.criterion_judgments,
        initial_comments: filled.initial_comments });
      setCommentsVisible(true);
    } else if (presentationStep === 2) selectMode('conversation');
  }, [presentationFillRequest]);
  function setCriterionJudgment(id: string, answer: Answer | '') {
    const next = { ...judgment.criterion_judgments };
    if (answer) next[id] = answer;
    else delete next[id];
    update({ criterion_judgments: next });
  }
  function addComment() {
    const content = commentDraft.trim();
    if (busy || !content || initialComments.length >= 20) return;
    update({ initial_comments: [...initialComments, { content, quotes, criterion_ids: commentCriterionIds }] });
    setCommentDraft(''); setQuotes([]); setCommentCriterionIds([]);
  }
  function toggleCommentCriterion(id: string, event: MouseEvent<HTMLButtonElement>) {
    if (commentCriterionIds.includes(id)) {
      setCommentCriterionIds(previous => previous.filter(selected => selected !== id));
    } else {
      chipFlightRef.current = { id, source: event.currentTarget.getBoundingClientRect() };
      setCommentCriterionIds(previous => [...previous, id]);
    }
  }
  function commentsForSubmission() {
    const content = commentDraft.trim();
    return content ? [...initialComments, { content, quotes, criterion_ids: commentCriterionIds }] : initialComments;
  }
  function removeComment(thread: number) {
    update({ initial_comments: initialComments.filter((_, i) => i !== thread - 1) });
  }
  function editComment(thread: number, content: string) {
    update({ initial_comments: initialComments.map((comment, i) => i === thread - 1 ? { ...comment, content } : comment) });
  }
  async function perform(action: () => Promise<void>) {
    if (busy) return false;
    setBusy(true); setError('');
    try { await action(); return true; } catch (e) { setError((e as Error).message); return false; }
    finally { setBusy(false); }
  }
  // Preview-only discussion: illustrative replies, never a model call.
  function previewDiscussion(change: (d: Discussion) => Discussion) {
    const key = `${index}:conversation`;
    setPreviewDiscussions(previous => ({ ...previous, [key]: change(previous[key] ?? { finished_at: null, outcome: null, messages: [] }) }));
  }
  async function discuss(content: string, criterionIds: string[] = []) {
    const passages = [...quotes];
    setPending({ content, quotes: passages, criterion_ids: criterionIds });
    const sent = await perform(async () => {
      if (persistence) {
        // Both chats should see the judgment currently shown, including unsaved revisions.
        const saved = persistence.confirmedJudgments[index];
        const changed = (['overrides', 'feedback', 'overall_override'] as const).some(key => JSON.stringify(judgment[key]) !== JSON.stringify(saved?.[key]));
        if (changed) await persistence.save(index, judgment);
        return persistence.discuss(index, 'conversation', content, passages, undefined, criterionIds);
      }
      const number = Math.max(0, ...(discussion?.messages ?? []).map(m => m.thread ?? 0)) + 1;
      previewDiscussion(d => ({ ...d, messages: [...d.messages,
        { id: d.messages.length + 1, role: 'reviewer', content, quotes: passages, criterion_ids: criterionIds, thread: number },
        { id: d.messages.length + 2, role: 'model', content: 'Example reply. The machine thinks its judgment stands. In the saved workspace, the model defends it using only its own answers and this resume text.', thread: number }] }));
    });
    setPending(null);
    if (sent) setQuotes([]);
    return sent;
  }
  async function demoConcede(content: string, criterionId: string) {
    return perform(async () => { if (persistence) await persistence.demoConcede(index, content, criterionId); });
  }
  async function respondToComment(thread: number) {
    const comment = visibleComments.messages.find(message => message.thread === thread && message.role === 'reviewer');
    if (!comment) return false;
    setPending({ content: comment.content, quotes: comment.quotes ?? [], criterion_ids: comment.criterion_ids ?? [], thread, responseOnly: true });
    const sent = await perform(async () => {
      if (persistence) return persistence.respondToComment(index, thread);
      const key = `${index}:margin`;
      setPreviewDiscussions(previous => {
        const existing = previous[key] ?? visibleComments;
        return { ...previous, [key]: { ...existing, messages: [...existing.messages,
          { id: existing.messages.length + 1, role: 'model', thread, ...exampleOpinion(comment.quotes?.[0]) }] } };
      });
    });
    setPending(null);
    return sent;
  }
  async function replyToComment(thread: number, content: string) {
    if (busy || pending || marginDiscussion?.finished_at) return false;
    const comment = threads(visibleComments.messages).find(note => note.number === thread)?.messages.find(message => message.role === 'reviewer');
    if (!comment) return false;
    const criterionIds = comment.criterion_ids ?? [];
    setPending({ content, quotes: [], criterion_ids: criterionIds, thread });
    const sent = await perform(async () => {
      if (persistence) return persistence.discuss(index, 'margin', content, [], thread, criterionIds);
      const key = `${index}:margin`;
      setPreviewDiscussions(previous => {
        const existing = previous[key] ?? visibleComments;
        return { ...previous, [key]: { ...existing, messages: [...existing.messages,
          { id: existing.messages.length + 1, role: 'reviewer', thread, content, quotes: [], criterion_ids: criterionIds },
          { id: existing.messages.length + 2, role: 'model', thread, ...exampleOpinion(comment.quotes?.[0]) }] } };
      });
    });
    setPending(null);
    return sent;
  }
  const finishDebate = (outcome: DebateOutcome) => perform(async () => {
    if (persistence) return persistence.finish(index, 'conversation', outcome);
    previewDiscussion(d => ({ ...d, finished_at: new Date().toISOString(), outcome }));
  });
  async function saveOverrides() {
    if (persistence && judgment.submitted && result) await persistence.save(index, judgment);
    setUnlockedIndex(null); setUnlockPrompt(false);
    if (!persistence && judgment.overall_override && judgment.submitted) setConfirmedJudgments(previous => ({ ...previous, [index]: judgment.overall_override! }));
  }
  function move(next: number) {
    if (next > index && !judgment.submitted) return;
    void perform(async () => { await saveOverrides(); setIndex(next); setFocusedComment(null); setUnlockedIndex(null); setUnlockPrompt(false); setConfirmationOpen(false); setBreakdown(false); setQuotes([]); setModelQuotes([]); });
  }
  const handledNavigation = useRef(0);
  useEffect(() => {
    if (!navigationRequest || navigationRequest.id === handledNavigation.current || !onNavigate) return;
    handledNavigation.current = navigationRequest.id;
    const unsavedJudgment = !!persistence && run.judgments.some((item, i) => (i !== index || !item.submitted) && JSON.stringify(item) !== JSON.stringify(persistence.confirmedJudgments[i]));
    if ((adjustmentDirty || unsavedJudgment) && !window.confirm('Discard unsaved pilot changes and leave this screen?')) return;
    void perform(async () => { await saveOverrides(); onNavigate(navigationRequest.destination); });
  }, [navigationRequest]);
  function open(next: number) { setIndex(next); setFocusedComment(null); setUnlockedIndex(null); setUnlockPrompt(false); setConfirmationOpen(false); setRouting(false); setBreakdown(false); setQuotes([]); setModelQuotes([]); }
  // A routed pilot stops offering the router once it has its target number of resumes.
  const full = run.target != null && run.total >= run.target;
  const canFinish = (run.target == null || full) && run.total > 0 && run.judgments.every(j => j.submitted);
  const last = index === run.total - 1;
  function reviewRubric() {
    const source = adjustmentDraft({ ...run, adjustment: null }, persistence?.run, previewDiscussions);
    const oldSource = reviewSource.current ?? source;
    setDraft(previous => {
      const initial = previous ?? adjustmentDraft(run, persistence?.run, previewDiscussions);
      // Preserve final edits when returning to screening, while picking up new feedback and objections.
      const merge = (next: Record<string, string>, old: Record<string, string>, edited: Record<string, string>) =>
        Object.fromEntries([...new Set([...Object.keys(next), ...Object.keys(edited)])].map(key =>
          [key, (edited[key] ?? '') === (old[key] ?? '') ? next[key] ?? '' : edited[key]]));
      return { ...initial, resumes: source.resumes.map((p, i) => {
        const edited = initial.resumes[i]; const old = oldSource.resumes[i];
        if (!edited || !old) return p;
        return { ...p, notes: edited.notes === old.notes ? p.notes : edited.notes,
          feedback: merge(p.feedback, old.feedback, edited.feedback), messages: merge(p.messages, old.messages, edited.messages) };
      }) };
    });
    reviewSource.current = source;
    setAdjusting(true);
    if (presentationStep === 3) onPresentationFeature?.('refinement');
  }
  const advance = () => void perform(async () => {
    await saveOverrides();
    if (canFinish) { if (last) reviewRubric(); else open(index + 1); }
    else if (!full) { setConfirmationOpen(false); setRouting(true); } else open(index + 1);
  });
  const unscreened = run.judgments.findIndex(j => !j.submitted);
  async function findCandidates(description: string) {
    let found: Resume[] | null = null;
    await perform(async () => {
      found = persistence ? await persistence.candidates(description)
        : rankExampleCandidates(description, new Set((run.resumes ?? []).map(p => p.id)));
    });
    return found;
  }
  function addPreviewResume(chosen: Resume) {
    const existing = (run.resumes ?? []).findIndex(p => p.id === chosen.id);
    if (existing >= 0) return open(existing);
    onChange({ ...run, total: run.total + 1, judgments: [...run.judgments, emptyJudgment()], resumes: [...(run.resumes ?? []), chosen] });
    open(run.total);
  }
  const chooseResume = (chosen: Resume) => void perform(async () => {
    if (persistence) return open(await persistence.choose(chosen));
    addPreviewResume(chosen);
  });
  const chooseForMe = () => void perform(async () => {
    if (persistence) return open(await persistence.chooseRandom());
    const chosen = randomExampleCandidate(new Set((run.resumes ?? []).map(p => p.id)));
    if (!chosen) throw new Error('Every example resume is already in this pilot.');
    addPreviewResume(chosen);
  });
  function submitInitialJudgment() {
    if (!judgment.decision || !judgment.score) return;
    void perform(async () => {
      const initial_comments = commentsForSubmission();
      if (persistence) await persistence.submit(index, { ...judgment, initial_comments });
      else update({ submitted: true, initial_comments });
      setCommentDraft(''); setCommentCriterionIds([]); setQuotes([]);
    });
  }
  if (adjusting && draft) return <RubricAdjustment run={run} saved={persistence?.run} presentationStep={presentationStep} onPresentationFeature={onPresentationFeature} draft={draft} onChange={setDraft} onBack={() => setAdjusting(false)} onFinish={onExit} onSave={async next => {
    if (persistence) {
      const adjusted = await persistence.adjust(next);
      setDraft(adjusted);
      return adjusted;
    }
    else {
      const adjusted = onAdjust ? await onAdjust(next) : { ...next, version: next.version + 1, saved_at: new Date().toISOString() };
      onChange({ ...run, adjustment: adjusted, previewDiscussions });
      setDraft(adjusted);
      return adjusted;
    }
  }} />;
  return <>
    {error && <div className="error-banner" role="alert">{error}</div>}
    <div className={`screening-body${resizingPanel ? ' resizing-panel' : ''}`} ref={screeningBodyRef}>{routing
      ? <EvidenceRouter busy={busy} remaining={run.judgments.filter(j => !j.submitted).length} onSearch={findCandidates} onChoose={chooseResume} onChooseForMe={chooseForMe}
          first={run.total === 0} step={run.target != null ? `${t.Item} ${run.total + 1} of ${run.target}` : `Next ${t.item}`}
          onBack={run.total > 0 ? () => setRouting(false) : undefined} onContinue={() => unscreened >= 0 && open(unscreened)} />
      : formatting && formatting.status !== 'completed'
      ? <div className="pilot-formatting" role="status">
          {(formatting.status === 'pending' || formatting.status === 'running') && <LoaderCircle className="pilot-formatting-spinner" size={28} aria-label="Loading" />}
          <h2>{formatting.status === 'pending' || formatting.status === 'running' ? 'Formatting resume…' : 'Resume formatting stopped'}</h2>
          <p>{formatting.status === 'pending' || formatting.status === 'running'
            ? 'The resume will appear here when its text is ready.'
            : formatting.error || 'The saved resume text was kept.'}</p>
          {(formatting.status === 'failed' || formatting.status === 'interrupted') && <Button disabled={busy} onClick={() => void perform(() => persistence!.retryFormatting(index))}>Retry formatting</Button>}
          {persistence?.run.workerRunning === false && <p>Waiting for the local worker to reconnect.</p>}
        </div>
      : <>
      <main className="resume-main">
        <div className="resume-toolbar"><div className="arrows"><button className="icon-button" aria-label={`Previous ${t.item}`} disabled={busy || index === 0} onClick={() => move(index - 1)}><ArrowLeft size={17} /></button>{judgment.submitted && <button className="icon-button" aria-label={`Next ${t.item}`} disabled={busy || (last && (full || run.target == null))} onClick={() => result || !persistence ? setConfirmationOpen(true) : last ? advance() : move(index + 1)}><ArrowRight size={17} /></button>}</div>
          <div className="resume-progress" title="Filled dots indicate submitted judgments; empty dots have not been submitted."><span>Progress</span><Info size={13} /><div className="dots">{run.judgments.map((j, i) => <i key={i} className={`${j.submitted ? 'done' : ''} ${i === index ? 'current' : ''}`} />)}{Array.from({ length: Math.max(0, (run.target ?? 0) - run.total) }, (_, i) => <i key={`open-${i}`} className="unchosen" />)}</div><span>{run.judgments.filter(j => j.submitted).length} screened</span></div><div className="resume-toolbar-end"><span>{index + 1} / {run.target ?? run.total}</span></div>
        </div>
        <div className="resume-scroll" ref={resumeScrollRef} tabIndex={-1}><article className={annotating ? 'annotated-article' : ''}>{annotating && visibleComments.messages.length > 0 && <div className="resume-comments-toggle-anchor"><button type="button" className="resume-comments-toggle" aria-label={commentsVisible ? 'Hide comments' : 'Show comments'} title={commentsVisible ? 'Hide comments' : 'Show comments'} aria-pressed={commentsVisible} onClick={() => { setFocusedComment(null); setCommentsVisible(visible => !visible); }}><MessageSquareText className="comments-icon-on" size={18} aria-hidden="true" /><MessageSquareOff className="comments-icon-off" size={18} aria-hidden="true" /><span>{commentsVisible ? 'Hide comments' : 'Show comments'}</span></button></div>}{!savedResume?.metadata?.steps && !savedResume?.resume_html && <h1>{title}</h1>}{!savedResume?.metadata?.steps && <><div className="resume-file">{displaySource ? sourceLine(displaySource) : resume.filename}</div><hr /></>}{savedResume?.metadata?.steps
          ? <TrajectoryReader key={savedResume.id} title={title} steps={savedResume.metadata.steps} selectable={!busy && (!judgment.submitted || selectingForFeedback)} citationTarget={trajectoryCitation} drafts={quotes} criteria={run.criteria} discussion={visibleComments} pending={pending?.thread ? pending : null} commentsVisible={commentsVisible} focusNote={focusedComment} onCitation={showCitation}
            onSelect={q => setQuotes(previous => previous.includes(q) || previous.length >= 10 ? previous : [...previous, q])}
            onDelete={!judgment.submitted ? removeComment : undefined} onEdit={!judgment.submitted ? editComment : undefined}
            canReply={judgment.submitted && (!persistence || !!result) && !busy && !pending && !marginDiscussion?.finished_at}
            onReply={replyToComment} onAIResponse={judgment.submitted && (!persistence || !!result) && !busy && !pending && !marginDiscussion?.finished_at ? respondToComment : undefined} />
          : annotating
          ? <AnnotatedResume paragraphs={paragraphs} html={savedResume?.resume_html} title={title} criteria={run.criteria} discussion={visibleComments} pending={pending?.thread ? pending : null} drafts={quotes} commentsVisible={commentsVisible} focusNote={focusedComment} selectable={!busy && (!judgment.submitted || selectingForFeedback)}
            onSelect={q => setQuotes(previous => previous.includes(q) || previous.length >= 10 ? previous : [...previous, q])} onClearDraft={q => setQuotes(previous => previous.filter(p => p !== q))}
            onDelete={!judgment.submitted ? removeComment : undefined}
            onEdit={!judgment.submitted ? editComment : undefined}
            canReply={judgment.submitted && (!persistence || !!result) && !busy && !pending && !marginDiscussion?.finished_at}
            onReply={replyToComment}
            onAIResponse={judgment.submitted && (!persistence || !!result) && !busy && !pending && !marginDiscussion?.finished_at ? respondToComment : undefined} />
          : <ResumeDocument html={savedResume?.resume_html} text={savedResume?.resume_text ?? resume.resume_text.join('\n\n')} />}{t.kind !== 'trajectory' && !(t.kind === 'evidence' && run.settings?.demo) && <p className="example-note">{persistence ? `Imported ${t.text} saved with this run.${simulated ? ' Model responses are simulated for development; no model was called.' : ` Screening uses only the saved ${t.text} and rubric.`}` : run.resumes?.[index] ? 'Invented example candidate for the router preview; not imported evidence.' : `Fictional ${t.item}. Repeated across preview items; not imported evidence.`}</p>}</article></div>
      </main>
      <aside id="screening-judgment-panel" ref={panelRef} className={`judgment-panel ${judgment.submitted ? 'revealed' : ''} ${judgment.submitted && annotating ? 'comments-visible' : ''} ${criterionDetailOpen && breakdown && mode === 'conversation' ? 'criterion-detail-open' : ''} ${panelWidth !== null ? 'user-sized' : ''} ${resizingPanel ? 'resizing' : ''}`} style={panelWidth !== null ? { '--judgment-width': `${panelWidth}px` } as React.CSSProperties : undefined} aria-label="Screening judgments">
        <div className="panel-resize-handle" role="separator" tabIndex={0} aria-label="Resize review column" aria-orientation="vertical" aria-controls="screening-judgment-panel" aria-valuemin={320} aria-valuemax={Math.max(panelWidthLimit(), panelWidth ?? defaultPanelWidth)} aria-valuenow={panelWidth ?? defaultPanelWidth} onPointerDown={startPanelResize} onPointerMove={movePanelResize} onPointerUp={finishPanelResize} onPointerCancel={finishPanelResize} onKeyDown={resizePanelWithKeyboard} />
        {!judgment.submitted ? <>
          <div className="panel-heading">Rubric judgments</div>
          <form className="rubric-scoring-form" onSubmit={event => { event.preventDefault(); submitInitialJudgment(); }}>
            <div className="rubric-drawer-content" role="region" aria-label="Rubric judgments">
              <div className="rubric-overall">
                <fieldset className="decision-field" disabled={busy}><legend>Overall Judgement</legend><div className="decision-buttons">{(['Include', 'Maybe', 'Exclude'] as const).map(d => <button type="button" key={d} className={d.toLowerCase()} aria-pressed={judgment.decision === d} onClick={() => update({ decision: d })}>{d}</button>)}</div></fieldset>
                <div className="rubric-overall-score"><span>Score <span className="muted">/ 5</span></span><div className="score-buttons" role="group" aria-label="Score out of 5">{[1, 2, 3, 4, 5].map(score => <button type="button" disabled={busy} key={score} aria-pressed={judgment.score === score} onClick={() => update({ score })}>{score}</button>)}</div></div>
              </div>
              <div className="rubric-context-choices" role="group" aria-label="Rubric context for comment">
                <h2 className="rubric-criteria-title">Rubric Criteria</h2>
                <p className="rubric-context-hint">Select a criterion to attach it to your comment.</p>
                {run.criteria.map((c, i) => { const r = current(c); const selected = judgment.criterion_judgments[c.id]; return <section className="rubric-judgment-row" key={c.id} aria-label={r.name}>
                  <button type="button" className="rubric-context-choice" aria-label={`Attach ${r.name} to comment`} aria-pressed={commentCriterionIds.includes(c.id)} disabled={busy} onClick={event => toggleCommentCriterion(c.id, event)}>
                    <span className="rubric-option-heading"><strong>{r.name}</strong><span className="rubric-index">Criterion {i + 1}</span></span>
                    <span className="rubric-definition">{r.instruction}</span>
                  </button>
                  <div className="rubric-answer-buttons" role="group" aria-label={`Judgment for ${r.name}`}>
                    {([{ value: 'Yes', label: 'Meets' }, { value: 'Maybe', label: 'Maybe' }, { value: 'No', label: 'Fails' }] as const).map(({ value, label }) => <button type="button" key={value} className={value.toLowerCase()} disabled={busy} aria-pressed={selected === value} onClick={() => setCriterionJudgment(c.id, selected === value ? '' : value)}>{label}</button>)}
                  </div>
                </section>; })}
              </div>
            </div>
            <div className="initial-comment-composer">
              {quotes.length ? <div className="objected-passage"><span className="message-author">Selected passage</span><ul>{quotes.map(q => <li key={q}>“{q}” <button type="button" className="link-button" onClick={() => setQuotes(previous => previous.filter(p => p !== q))}>Clear</button></li>)}</ul></div>
                : <p className="objected-passage none">No passage selected. Select text or criterion to anchor a comment.</p>}
              {commentCriterionIds.length > 0 && <div className="selected-comment-rubrics" ref={commentChipsRef} role="group" aria-label="Selected rubric context">{commentCriterionIds.map(id => {
                const criterion = run.criteria.find(c => c.id === id);
                return criterion && <span className="selected-comment-rubric" data-criterion-id={id} key={id}><span>{current(criterion).name}</span><button type="button" aria-label={`Remove ${current(criterion).name}`} disabled={busy} onClick={() => setCommentCriterionIds(previous => previous.filter(selected => selected !== id))}><X size={13} /></button></span>;
              })}</div>}
              <div className="initial-comment-chatbox"><textarea id="initial-comment" aria-label="Comment" disabled={busy} maxLength={4000} value={commentDraft} onChange={e => setCommentDraft(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); addComment(); } }} placeholder="Make notes and record your reasoning..." />
                <small className="muted">⌘/Ctrl + Enter</small><button type="button" aria-label="Add comment" title="Add comment (⌘/Ctrl + Enter)" disabled={busy || !commentDraft.trim() || initialComments.length >= 20} onClick={addComment}><Send size={16} /></button></div>
            </div>
            <div className="rubric-final-footer"><div className="rubric-final-actions"><span className="rubric-scored-count">Rubric Judgements: <span className="muted">{rubricAnswerCount} of {run.criteria.length} scored</span></span><Button primary type="submit" disabled={busy || !judgment.decision || !judgment.score || initialComments.length >= 20 && !!commentDraft.trim()}>{busy ? 'Saving…' : 'Submit judgement'}</Button></div></div>
          </form>
        </> : persistence && !result ? <><div className="panel-heading">Judgment saved</div><div className="panel-content"><Badge>{judgment.decision}</Badge><p>Score: {judgment.score} / 5</p><p>{initialComments.length ? `${initialComments.length} comments saved on the ${t.item}.` : judgment.notes || 'No comments added.'}</p><p>Rubric judgments: {run.criteria.filter(c => judgment.criterion_judgments[c.id]).map(c => `${current(c).name}: ${answerLabel(judgment.criterion_judgments[c.id])}`).join('; ') || 'None recorded.'}</p><p role="status">{persistence.run.results[index]?.status === 'failed' ? 'The response failed or was interrupted. Your judgment is saved; no model decision is available.' : persistence.run.workerRunning === false ? 'The model worker is offline. Your judgment is saved; waiting for it to reconnect.' : 'Waiting for the model response. Your judgment is saved.'}</p>{persistence.run.results[index]?.error && <p className="muted">{persistence.run.results[index]?.error}</p>}{persistence.run.results[index]?.status === 'failed' && <><p className="muted">Retrying may repeat a billed OpenAI request.</p><Button primary disabled={busy} onClick={() => void perform(() => persistence.retryResume(index))}>Retry {t.item}</Button></>}<Button disabled={busy} onClick={() => void perform(persistence.refresh)}>Check result</Button></div><div className="screening-footer"><Button disabled={busy || index === 0} onClick={() => move(index - 1)}><ArrowLeft size={14} />Back</Button><Button disabled={busy} onClick={advance}>{canFinish && last ? 'Finish pilot' : `Next ${t.item}`}</Button></div></> : <>
          <div ref={comparisonScrollRef} className={`comparison-scroll comparison-with-picker${revisionExpanded ? ' revision-expanded' : ''}${breakdown && mode === 'conversation' ? ' rubric-mode' : ''}`}>
            <div ref={comparisonSummaryRef} className="comparison-summary">
            <div className="comparison-head"><strong>Your judgement</strong><strong>Model's judgement {persistence?.run.settings.provider !== 'demo_preset' && <span className="muted">· {simulated ? persistence ? 'simulated' : 'example' : modelLabel}</span>}</strong></div>
            <div className="comparison-row overall"><div><div className="recommendation-summary"><div><div className="field-label">Your recommendation</div><Badge>{judgment.decision}</Badge></div><div><div className="field-label">Score</div><span className="large-score">{judgment.score} <small>/ 5</small></span></div></div><div className="comparison-details" aria-hidden={revisionExpanded} inert={revisionExpanded}><div><div className="field-label spaced">Comments</div>{commentPreviews.length ? <div className="comment-preview-chips" aria-label={`${t.Item} comments`}>{commentPreviews.map(comment => {
              const words = comment.content.trim().split(/\s+/);
              const preview = words.slice(0, 10).join(' ') + (words.length > 10 ? '…' : '');
              return <button type="button" key={comment.number} title={comment.content} aria-label={`Show comment ${comment.number}: ${comment.content}`} onClick={() => {
                setCommentsVisible(true);
                setFocusedComment(previous => ({ number: comment.number, nonce: (previous?.nonce ?? 0) + 1 }));
              }}><MessageSquareText size={12} aria-hidden="true" /><span>{preview}</span></button>;
            })}</div> : <p>{judgment.notes || 'No comments added.'}</p>}</div></div></div><div><div className="recommendation-summary"><div><div className="field-label">AI recommendation</div><Badge>{decision ?? 'Not set'}</Badge></div><div><div className="field-label">Score</div><span className="large-score">{result?.score ?? 3} <small>/ 5</small></span></div></div><div className="comparison-details" aria-hidden={revisionExpanded} inert={revisionExpanded}><div><div className="field-label spaced">Rationale</div><p>{result?.rationale ?? (decision ? 'Illustrative response only. The overall label reflects the strict criteria in this preview rubric.' : 'No strict criteria are selected, so there is no overall decision.')}</p>{result?.explanation_revision && <small className="muted">Explanations refreshed from the frozen CV. Original model answers and score retained.</small>}</div></div></div></div>
            {decision && judgment.decision !== decision && <div className="comparison-mismatch"><div className="mismatch"><Info size={15} />Your overall judgement differs from the {simulated ? persistence ? 'simulated' : 'example' : 'model'} response.</div></div>}
            </div>
            <div ref={revisionBarRef} className="breakdown-bar feedback-bar"><h2>Rubric Revision</h2>
              {breakdown && <div className="segments mode-tabs" data-mode={mode} role="group" aria-label="Breakdown mode">{MODES.map(([value, label, shortcut]) => <button key={value} aria-pressed={mode === value} aria-keyshortcuts={shortcut} disabled={busy} onClick={() => selectMode(value)}>{label}<kbd aria-hidden="true">{shortcut}</kbd></button>)}</div>}
              <button type="button" className="revision-expand" aria-label={revisionExpanded ? 'Restore judgment comparison' : 'Expand rubric revision'} aria-pressed={revisionExpanded} title={revisionExpanded ? 'Restore judgment comparison' : 'Expand rubric revision'} onClick={() => setRevisionExpanded(value => !value)}>{revisionExpanded ? <Minimize2 size={16} /> : <Maximize2 size={16} />}</button></div>
            {!breakdown && <div className="mode-picker-space"><h3>Choose a feedback mode</h3><div className="segments mode-picker" role="group" aria-label="Breakdown mode">{MODES.map(([value, label, shortcut]) => <button type="button" key={value} aria-keyshortcuts={shortcut} disabled={busy} onClick={() => selectMode(value)}>{label}<kbd aria-hidden="true">{shortcut}</kbd></button>)}</div></div>}
            {breakdown && <div className="mode-transition" key={`${index}:${mode}`}>
            <Conversation key={`${index}:${mode}`} variant={mode === 'manual' ? 'chat' : 'conversation'} playDemoExchange={persistence?.run.settings.provider === 'demo_preset'} demoReplayRequest={presentationStep === 3 ? presentationFillRequest : 0} onDemoPlayingChange={onDemoPlayingChange} onDemoConcede={demoConcede} criteria={run.criteria} output={output} onCitation={showCitation} modelSourceJump={modelSourceJump?.index === index ? modelSourceJump : null} onModelSourceJump={jumpToModelSource} humanAnswers={judgment.criterion_judgments} finalJudgments={judgment.overrides} onFinalJudgment={(id, answer) => update({ overrides: { ...judgment.overrides, [id]: answer } })} discussion={discussion} busy={busy} quotes={quotes} modelQuotes={modelQuotes} onModelQuotesChange={setModelQuotes} pending={pending && !pending.thread ? pending.content : null} onClearQuote={q => setQuotes(previous => previous.filter(p => p !== q))} onSelectResumeText={() => resumeScrollRef.current?.focus({ preventScroll: true })} onSend={discuss} onFinish={finishDebate} criterionDock={criterionDock} chatActionsDock={chatActionsDock} onCriterionDetailChange={open => { setCriterionDetailOpen(open); onDemoCriterionOpen?.(open); if (open && presentationStep === 2) onPresentationFeature?.('assistant'); }} />
            </div>}
          </div>
          {breakdown && mode === 'conversation' && criterionDetailOpen ? <div className="criterion-dock" ref={setCriterionDock} aria-label="Criterion judgement and reply" /> : breakdown && mode === 'manual' ? <div className="chat-bottom-stack"><div className="screening-footer chat-screening-footer" aria-label="Assistant conversation actions"><div ref={setChatActionsDock} className="chat-actions-dock" />{discussion?.finished_at && <span className="muted">Debate finished</span>}</div></div> : <div className="screening-footer"><Button disabled={busy || index === 0} onClick={() => move(index - 1)}><ArrowLeft size={14} />Back</Button><div className="confirmation-controls" ref={confirmationRef} onKeyDown={event => { if (event.key === 'Escape' && unlockPrompt) { setUnlockPrompt(false); lockRef.current?.focus(); } }}>
            {confirmedDecision && <button type="button" ref={lockRef} className={`icon-button judgment-lock ${decisionLocked ? shakeClass : ''}`} disabled={busy} aria-label={decisionLocked ? 'Unlock confirmed judgement' : 'Lock confirmed judgement'} title={decisionLocked ? 'Unlock to change your confirmed judgement' : 'Judgement editing unlocked'} aria-expanded={unlockPrompt} onClick={() => { if (decisionLocked) setUnlockPrompt(true); else setUnlockedIndex(null); }}>{decisionLocked ? <LockKeyhole size={15} /> : <LockKeyholeOpen size={15} />}</button>}
            {unlockPrompt && <div ref={unlockDialogRef} className="judgment-unlock-prompt" role="dialog" aria-label="Change confirmed judgement"><strong>Change your confirmed judgement?</strong><div><Button disabled={busy} onClick={() => { setUnlockPrompt(false); lockRef.current?.focus(); }}>Cancel</Button><Button primary disabled={busy} onClick={() => { setUnlockedIndex(index); setUnlockPrompt(false); lockRef.current?.focus(); }}>Unlock editing</Button></div></div>}
            <div className={`judgment-confirmation ${allRubricJudgmentsReceived ? 'rubric-complete' : ''} ${showConfirmationChoices ? 'expanded' : 'collapsed'} ${showConfirmationChoices && judgment.overall_override ? 'ready' : ''}`}>{!showConfirmationChoices ? <Button primary={allRubricJudgmentsReceived} disabled={busy} onClick={() => setConfirmationOpen(true)}>Submit Recommendation</Button> : <><div className={`confirmation-pills ${decisionLocked ? shakeClass : ''}`} role="group" aria-label="Final overall judgement">{(['Exclude', 'Maybe', 'Include'] as const).map(choice => <button type="button" key={choice} className={choice.toLowerCase()} disabled={busy} aria-disabled={decisionLocked} aria-pressed={judgment.overall_override === choice} onClick={() => { if (decisionLocked) { if (choice !== judgment.overall_override) setLockShake(n => n + 1); return; } update({ overall_override: choice }); }}>{choice}</button>)}</div>{judgment.overall_override && <button type="button" className="confirmation-arrow" disabled={busy} aria-label={canFinish && last ? 'Confirm judgement and finish pilot' : `Confirm judgement and next ${t.item}`} title={canFinish && last ? 'Finish pilot' : `Next ${t.item}`} onClick={advance}>{canFinish && last ? 'Finish pilot' : `Next ${t.item}`}<ArrowRight size={16} /></button>}</>}</div></div></div>}
        </>}
      </aside>
    </>}</div>
  </>;
}
