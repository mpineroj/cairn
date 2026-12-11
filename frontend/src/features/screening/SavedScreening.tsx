import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import type { Criterion, Judgment, SavedRun } from '../../types';
import { track } from '../../tracking';
import { Screening } from './Screening';
import type { RailDestination, RailNavigationRequest } from './Screening';

// Draft judgment fields recorded in the study log before they are saved. Choices are recorded at once;
// typed text is recorded after a pause so one event holds the finished phrase rather than every keystroke.
const CHOICE_FIELDS = ['decision', 'score', 'criterion_judgments', 'overrides', 'overall_override'] as const;
const TEXT_FIELDS = ['notes', 'feedback', 'initial_comments'] as const;
const TEXT_PAUSE_MS = 1200;

function useJudgmentEditLog(run: SavedRun) {
  const latestRun = useRef(run);
  latestRun.current = run;
  const pending = useRef<Record<number, { changes: Record<string, unknown>; timer: ReturnType<typeof setTimeout> }>>({});
  const emit = useCallback((index: number, changes: Record<string, unknown>, kind: 'choice' | 'text') => {
    const judgment = latestRun.current.judgments[index];
    track('judgment.edited', { position: index, item: latestRun.current.items[index]?.id ?? null, kind,
      submitted: !!judgment?.submitted, revealed: !!judgment?.revealed_at, changes });
  }, []);
  const flushText = useCallback((index: number) => {
    const entry = pending.current[index];
    if (!entry) return;
    clearTimeout(entry.timer);
    delete pending.current[index];
    emit(index, entry.changes, 'text');
  }, [emit]);
  useEffect(() => () => { Object.keys(pending.current).forEach(i => flushText(Number(i))); }, [flushText]);
  return useCallback((previous: Judgment[], next: Judgment[]) => {
    next.forEach((judgment, index) => {
      const before = previous[index];
      if (!before) return;
      const changed = <K extends keyof Judgment>(fields: readonly K[]) =>
        Object.fromEntries(fields.filter(key => JSON.stringify(judgment[key]) !== JSON.stringify(before[key])).map(key => [key, judgment[key]]));
      const choices = changed(CHOICE_FIELDS);
      if (Object.keys(choices).length) emit(index, choices, 'choice');
      const text = changed(TEXT_FIELDS);
      if (!Object.keys(text).length) return;
      const entry = pending.current[index];
      if (entry) clearTimeout(entry.timer);
      pending.current[index] = { changes: { ...entry?.changes, ...text }, timer: setTimeout(() => flushText(index), TEXT_PAUSE_MS) };
    });
  }, [emit, flushText]);
}

export function SavedScreening({ initialRun, presentationStep, presentationFillRequest, onDemoCriterionOpen, onDemoPlayingChange, onPresentationFeature, onSaved, onExit, onRubric, navigationRequest, onNavigate }: { initialRun: SavedRun; presentationStep?: number; presentationFillRequest?: number; onDemoCriterionOpen?: (open: boolean) => void; onDemoPlayingChange?: (playing: boolean) => void; onPresentationFeature?: (feature: 'assistant' | 'refinement' | 'testing') => void; onSaved: (run: SavedRun) => void; onExit: () => void; onRubric?: (criteria: Criterion[]) => void; navigationRequest?: RailNavigationRequest | null; onNavigate?: (destination: RailDestination) => void }) {
  const [run, setRun] = useState(initialRun);
  const [pollError, setPollError] = useState('');
  const logEdits = useJudgmentEditLog(run);
  const committed = useRef(initialRun.judgments);
  const accept = useCallback((next: SavedRun, savedIndex?: number) => {
    const previousCommitted = committed.current;
    committed.current = next.judgments;
    setRun(previous => ({ ...next, judgments: next.judgments.map((j, i) => {
      const draft = previous.judgments[i];
      if (!draft) return j;
      if (!j.submitted) return draft;
      if (draft.submitted && i !== savedIndex) {
        const fields = ['overrides', 'feedback', 'overall_override'] as const;
        const changed = (key: typeof fields[number]) => JSON.stringify(draft[key]) !== JSON.stringify(previousCommitted[i]?.[key]);
        // Keep unsaved edits, while accepting server updates for untouched fields.
        return { ...j, ...Object.fromEntries(fields.map(key => [key, changed(key) ? draft[key] : j[key]])),
          override_version: fields.some(changed) ? draft.override_version : j.override_version };
      }
      return j;
    }) }));
    onSaved(next);
  }, [onSaved]);
  const previousInitialRun = useRef(initialRun);
  useEffect(() => {
    if (previousInitialRun.current === initialRun) return;
    previousInitialRun.current = initialRun;
    accept(initialRun, 0);
  }, [initialRun, accept]);
  const refresh = useCallback(async () => { accept(await api.run(initialRun.id)); setPollError(''); }, [accept, initialRun.id]);
  const dirty = run.judgments.some((j, i) => {
    const saved = committed.current[i];
    return ['decision', 'score', 'notes', 'initial_comments', 'criterion_judgments', 'overrides', 'feedback', 'overall_override'].some(key => JSON.stringify(j[key as keyof typeof j]) !== JSON.stringify(saved[key as keyof typeof saved]));
  });
  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = ''; };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);
  const pending = run.results.some(r => r?.status === 'pending') || run.items.some(item =>
    item.formatting?.status === 'pending' || item.formatting?.status === 'running');
  useEffect(() => {
    if (!pending) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const next = await api.run(initialRun.id);
        if (!cancelled) { accept(next); setPollError(''); }
      } catch (e) { if (!cancelled) setPollError((e as Error).message); }
      if (!cancelled) timer = setTimeout(poll, 3000);
    }
    timer = setTimeout(poll, 3000);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [pending, initialRun.id, accept]);
  return <>
    {pollError && <div className="error-banner" role="alert">{pollError} Checking again shortly.</div>}
    <Screening run={run} presentationStep={presentationStep} presentationFillRequest={presentationFillRequest} onDemoCriterionOpen={onDemoCriterionOpen} onDemoPlayingChange={onDemoPlayingChange} onPresentationFeature={onPresentationFeature} onExit={onExit} navigationRequest={navigationRequest} onNavigate={onNavigate} onChange={next => { logEdits(run.judgments, next.judgments); setRun(previous => ({ ...previous, judgments: next.judgments })); }}
      persistence={{ run, refresh, confirmedJudgments: committed.current,
        adjust: async draft => { const next = await api.saveAdjustment(run, draft); accept(next); onRubric?.(next.workspaceCriteria); return next.adjustment!; },
        submit: async (index, judgment) => { accept(await api.submitJudgment(run, index, judgment), index); },
        retryFormatting: async index => { accept(await api.retryResumeFormatting(run, index)); },
        retryResume: async index => { accept(await api.retryResume(run, index)); },
        save: async (index, judgment) => { accept(await api.saveOverrides(run, index, judgment), index); },
        // Discussion changes leave unsaved override drafts on every resume untouched.
        discuss: async (index, mode, content, quotes, thread, criterionIds) => { accept(await api.sendDiscussionMessage(run, index, mode, content, quotes, thread, criterionIds)); },
        demoConcede: async (index, content, criterionId) => { accept(await api.saveDemoConcession(run, index, content, criterionId)); },
        respondToComment: async (index, thread) => { accept(await api.respondToComment(run, index, thread)); },
        finish: async (index, mode, outcome) => { accept(await api.finishDiscussion(run, index, mode, outcome)); },
        candidates: async description => (await api.candidates(run, description)).resumes,
        choose: async resume => { const next = await api.addResume(run, resume.id); accept(next); return next.index; },
        chooseRandom: async () => { const next = await api.addRandomResume(run); accept(next); return next.index; },
      }} />
  </>;
}
