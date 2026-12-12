import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ArrowLeft, Check, Highlighter, Pencil, Sparkles, X } from 'lucide-react';
import { Button } from '../../components/ui';
import { api } from '../../api';
import { current } from '../../types';
import type { CriterionWeight, Discussion, PreviewRun, Revision, RubricAdjustment as Adjustment, SavedRun } from '../../types';
import { buildRefinementInput, defaultAllowedChanges, defaultObjective } from '../signals/refinement';
import { criterionSuggestion } from './optimization';
import { RubricTesting } from './RubricTesting';
import { useTerms } from '../../vocabulary';

interface OptimizationAttempt { key: string; status: 'running' | 'completed' | 'failed'; outputText?: string; instruction?: string; error?: string; uncertain?: boolean }

function forCriterion(attempt: OptimizationAttempt | null, criterionId: string): OptimizationAttempt | undefined {
  if (!attempt) return undefined;
  if (attempt.status !== 'completed' || !attempt.outputText) return attempt;
  const instruction = criterionSuggestion(attempt.outputText, criterionId);
  return instruction ? { ...attempt, instruction }
    : { ...attempt, status: 'failed', error: 'The proposal did not contain a complete instruction for this criterion. No changes were applied.' };
}

export function adjustmentDraft(run: PreviewRun, saved?: SavedRun, discussions: Record<string, Discussion> = {}): Adjustment {
  if (run.adjustment) return structuredClone(run.adjustment);
  return {
    version: 0,
    criteria: run.criteria.map(c => ({ id: c.id, ...current(c), strict: true, weight: current(c).weight ?? 'medium' })),
    reflection: '',
    resumes: run.judgments.map((j, i) => ({
      id: saved?.items[i].id ?? String(i), notes: j.notes, feedback: { ...j.feedback },
      messages: Object.fromEntries((['conversation', 'margin'] as const).flatMap(mode =>
        (saved?.discussions?.[i]?.[mode] ?? discussions[`${i}:${mode}`])?.messages
          .filter(m => m.role === 'reviewer').map(m => [`${mode}:${m.id}`, m.content]) ??
          (mode === 'margin' && !saved ? (j.initial_comments ?? []).map((comment, n) => [`margin:preview-${n + 1}`, comment.content]) : []))),
    })),
  };
}

export function RubricAdjustment({ run, saved, presentationStep, onPresentationFeature, draft, onChange, onBack, onSave, onFinish }: {
  run: PreviewRun; saved?: SavedRun; presentationStep?: number; onPresentationFeature?: (feature: 'testing') => void; draft: Adjustment; onChange: (draft: Adjustment) => void;
  onBack: () => void; onSave: (draft: Adjustment) => Promise<Adjustment>; onFinish: () => void;
}) {
  const t = useTerms();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [stage, setStage] = useState<'refinement' | 'testing'>(presentationStep === 5 ? 'testing' : 'refinement');
  const [savedSnapshot, setSavedSnapshot] = useState(draft.version ? JSON.stringify(draft) : '');
  const initialDraft = useRef(draft);
  const [optimizationIndex, setOptimizationIndex] = useState<number | null>(null);
  const [optimizationAttempt, setOptimizationAttempt] = useState<OptimizationAttempt | null>(null);
  const optimizationBusy = useRef(false);
  const [aiBases, setAiBases] = useState<Record<string, string>>({});
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus(); }, [stage]);
  const savedAndCurrent = draft.version > 0 && JSON.stringify(draft) === savedSnapshot;
  function openTesting() { setStage('testing'); onPresentationFeature?.('testing'); }
  function updateCriterion(index: number, patch: Partial<Adjustment['criteria'][number]>) {
    onChange({ ...draft, criteria: draft.criteria.map((criterion, i) => i === index ? { ...criterion, ...patch } : criterion) });
  }
  async function generateOptimization() {
    if (!saved || optimizationBusy.current) return;
    optimizationBusy.current = true;
    const captured = structuredClone(draft);
    const key = JSON.stringify(captured);
    let requestStarted = false;
    setOptimizationAttempt({ key, status: 'running' });
    try {
      await api.session();
      const config = await api.refinementConfig();
      if (!config.ready) throw new Error(config.unavailable_reason || 'Direct refinement is unavailable.');
      const objective = t.kind === 'trajectory'
        ? 'Screen ordered agent trajectories against the supplied behavior rubric. Refine the rubric to better express the reviewer’s intended requirements, using the whole pilot as evidence.'
        : defaultObjective;
      const base = buildRefinementInput(saved, objective, defaultAllowedChanges, captured.reflection ?? '');
      const input = { ...base, pilot: { ...base.pilot, adjustment: captured } };
      requestStarted = true;
      const result = await api.refineRubric(input, config.signature);
      if (result.status !== 'completed' || !result.output_text) {
        setOptimizationAttempt({ key, status: 'failed', error: result.error?.message || 'The optimizer returned no proposal.', uncertain: result.error?.uncertain });
      } else {
        setOptimizationAttempt({ key, status: 'completed', outputText: result.output_text });
      }
    } catch (error) {
      setOptimizationAttempt({ key, status: 'failed', error: (error as Error).message, uncertain: requestStarted });
    } finally { optimizationBusy.current = false; }
  }
  function toggleOptimization(index: number) {
    if (optimizationIndex === index) { setOptimizationIndex(null); return; }
    if (optimizationBusy.current) return;
    setOptimizationIndex(index);
    if (saved && optimizationAttempt?.key !== JSON.stringify(draft)) void generateOptimization();
  }
  async function saveCriterion(index: number) {
    if (busy) return;
    setBusy(true); setError('');
    try {
      const baseline: Adjustment = savedSnapshot ? JSON.parse(savedSnapshot) : initialDraft.current;
      const next = await onSave({ ...baseline, criteria: baseline.criteria.map((criterion, i) => i === index ? draft.criteria[i] : criterion) });
      setSavedSnapshot(JSON.stringify(next));
      setAiBases(previous => { const updated = { ...previous }; delete updated[draft.criteria[index].id]; return updated; });
      onChange({ ...next, criteria: next.criteria.map((criterion, i) => i === index ? criterion : { ...draft.criteria[i], version: criterion.version }), reflection: draft.reflection });
    } catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }
  return <>
    <header className="header"><span className="screen-title">Pilot review</span><span className="subtitle">{run.total} {run.total === 1 ? t.item : t.items}</span></header>
    <div className="adjustment-form">
      <div className="adjustment-intro"><div className="overline">Reflect & refine</div><h1 ref={heading} tabIndex={-1}>{stage === 'refinement' ? 'Prompt refinement' : 'Testing'}</h1></div>
      <div className="adjustment-stage-menu">
        <div id="adjustment-stage-list" className="adjustment-stage-list" role="group" aria-label="Pilot review stages">
          <button type="button" className={stage === 'refinement' ? 'active' : ''} aria-current={stage === 'refinement' ? 'step' : undefined} onClick={() => setStage('refinement')}>
            <span className="adjustment-step-number">1</span><span><strong>Prompt refinement</strong><small>Edit criteria · Final reflection</small></span>
          </button>
          <button type="button" className={stage === 'testing' ? 'active' : ''} aria-current={stage === 'testing' ? 'step' : undefined}
            disabled={!savedAndCurrent} title={!savedAndCurrent ? 'Save prompt refinement to continue' : undefined} onClick={openTesting}>
            <span className="adjustment-step-number">2</span><span><strong>Testing</strong><small>{savedAndCurrent ? 'Review model outputs' : 'Save prompt refinement first'}</small></span>
          </button>
        </div>
      </div>
      {error && <div className="error-banner" role="alert">{error} Your edits are still here.</div>}
      {stage === 'refinement' ? <form className="adjustment-stage-content" onSubmit={async e => {
        e.preventDefault(); if (busy) return; setBusy(true); setError('');
        try {
          const savedDraft = await onSave(draft);
          setSavedSnapshot(JSON.stringify(savedDraft));
          setAiBases({});
        } catch (err) { setError((err as Error).message); }
        finally { setBusy(false); }
      }}>
        <div className="adjustment-columns">
          <section className="adjustment-rubric" aria-label="Manual feedback">
            <div className="adjustment-section-heading"><span className="overline">Prompt refinement</span><h2>Refine criteria</h2></div>
            {draft.criteria.map((criterion, i) => <AdjustmentCriterion key={criterion.id} criterion={criterion} original={current(run.criteria[i])}
              latest={savedSnapshot ? (JSON.parse(savedSnapshot) as Adjustment).criteria[i] : current(run.criteria[i])} busy={busy}
              aiBase={aiBases[criterion.id]} optimizationOpen={optimizationIndex === i} optimizationAttempt={forCriterion(optimizationAttempt, criterion.id)}
              optimizationStale={!!optimizationAttempt && optimizationAttempt.key !== JSON.stringify(draft)} liveOptimization={!!saved}
              onChange={patch => updateCriterion(i, patch)}
              onApplyInstruction={instruction => { setAiBases(previous => ({ ...previous, [criterion.id]: criterion.instruction })); updateCriterion(i, { instruction }); setOptimizationIndex(null); }}
              onOptimize={() => toggleOptimization(i)} onRegenerate={() => void generateOptimization()} onCloseOptimization={() => setOptimizationIndex(null)}
              onSaveVersion={() => void saveCriterion(i)} />)}
          </section>
          <aside className="adjustment-reflection-drawer" aria-label="Final reflection">
            <span className="overline">Prompt optimization input</span>
            <h2>Final thoughts & reflection</h2>
            <label htmlFor="adjustment-reflection">Your reflection</label>
            <textarea id="adjustment-reflection" rows={12} maxLength={20000} disabled={busy} value={draft.reflection ?? ''}
              placeholder="What did this pilot reveal about the rubric? Describe unclear thresholds, missing evidence, or changes you want an optimizer to consider."
              onChange={e => onChange({ ...draft, reflection: e.target.value })} />
          </aside>
        </div>
        <footer className="adjustment-footer"><Button type="button" disabled={busy} onClick={onBack}><ArrowLeft size={14} />Back to pilot</Button><Button type="submit" disabled={busy || savedAndCurrent}><Check size={15} />{busy ? 'Saving…' : savedAndCurrent ? 'Saved' : 'Save prompt refinement'}</Button><Button primary type="button" disabled={!savedAndCurrent || busy} onClick={openTesting}>Continue to testing</Button></footer>
      </form> : <RubricTesting run={run} saved={saved} onBack={() => setStage('refinement')} onFinish={onFinish} />}
    </div>
  </>;
}

function AdjustmentCriterion({ criterion, original, latest, busy, aiBase, optimizationOpen, optimizationAttempt, optimizationStale, liveOptimization, onChange, onApplyInstruction, onOptimize, onRegenerate, onCloseOptimization, onSaveVersion }: {
  criterion: Adjustment['criteria'][number]; original: Revision; latest: Revision; busy: boolean; aiBase?: string;
  optimizationAttempt?: OptimizationAttempt; optimizationStale: boolean; liveOptimization: boolean;
  optimizationOpen: boolean; onChange: (patch: Partial<Adjustment['criteria'][number]>) => void;
  onApplyInstruction: (instruction: string) => void;
  onOptimize: () => void; onRegenerate: () => void; onCloseOptimization: () => void; onSaveVersion: () => void;
}) {
  const [editingName, setEditingName] = useState(false);
  const [showOriginal, setShowOriginal] = useState(false);
  const [hoveredWeight, setHoveredWeight] = useState<CriterionWeight | null>(null);
  const weights: CriterionWeight[] = ['low', 'medium', 'high'];
  const displayedWeight = hoveredWeight ?? criterion.weight ?? 'medium';
  const displayedVersion = showOriginal ? original : latest;
  const changed = criterion.name !== latest.name || criterion.instruction !== latest.instruction || criterion.weight !== latest.weight || criterion.strict !== latest.strict;
  useEffect(() => setShowOriginal(false), [latest.version]);
  const instructionRef = useRef<HTMLTextAreaElement>(null);
  useLayoutEffect(() => {
    const textarea = instructionRef.current;
    if (!textarea) return;
    const resize = () => {
      textarea.style.height = 'auto';
      textarea.style.height = `${Math.max(190, textarea.scrollHeight)}px`;
    };
    resize();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(resize);
    if (textarea.parentElement) observer.observe(textarea.parentElement);
    return () => observer.disconnect();
  }, [criterion.instruction]);
  return <fieldset disabled={busy} className={`adjustment-card adjustment-criterion${optimizationOpen ? ' optimization-open' : ''}`}>
    <div className="adjustment-criterion-original" role="region" aria-label={`${showOriginal ? 'Pilot original' : 'Latest saved'} criterion: ${displayedVersion.name}`}>
      <div className="adjustment-version-heading"><span className="overline">{showOriginal ? 'Pilot original' : `Latest version · v${latest.version}`}</span>
        <div className="adjustment-version-toggle" role="group" aria-label="Criterion version">
          <button type="button" aria-label="View latest" aria-pressed={!showOriginal} onClick={() => setShowOriginal(false)}>Latest</button>
          <button type="button" aria-label="View original" aria-pressed={showOriginal} onClick={() => setShowOriginal(true)}>Original</button>
        </div></div>
      <h3>{displayedVersion.name}</h3>
      <p>{displayedVersion.instruction}</p>
      <div className="adjustment-original-meta"><span>Weight: {displayedVersion.weight ?? 'medium'}</span></div>
    </div>
    <div className="adjustment-criterion-edit">
      <span className="overline">Refined criterion</span>
      <div className="adjustment-refined-name">
        {editingName ? <input id={`review-name-${criterion.id}`} aria-label="Criterion name" autoFocus required maxLength={200} value={criterion.name}
          onChange={e => onChange({ name: e.target.value })} onBlur={() => { if (criterion.name.trim()) setEditingName(false); }}
          onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); if (criterion.name.trim()) setEditingName(false); } }} />
          : <><h3>{criterion.name}</h3><button type="button" className="adjustment-name-edit" aria-label={`Edit criterion name: ${criterion.name}`} onClick={() => setEditingName(true)}><Pencil size={15} /></button></>}
      </div>
      <label htmlFor={`review-instruction-${criterion.id}`}>Instruction</label>
      <div className={`adjustment-instruction-editor${aiBase !== undefined && aiBase !== criterion.instruction ? ' has-ai-changes' : ''}`}>
        {aiBase !== undefined && aiBase !== criterion.instruction && <div className="adjustment-instruction-highlight" aria-hidden="true">{highlightChangedText(aiBase, criterion.instruction)}</div>}
        <textarea ref={instructionRef} id={`review-instruction-${criterion.id}`} required rows={8} maxLength={20000} value={criterion.instruction} onChange={e => onChange({ instruction: e.target.value })} />
      </div>
      <div className="adjustment-criterion-toolbar">
        <div className="adjustment-weight-control" role="group" aria-label={`Weight for ${criterion.name}`}>
          <span>Weight</span>
          <div className="adjustment-weight-options" onMouseLeave={() => setHoveredWeight(null)}>{weights.map(weight =>
            <button key={weight} type="button" aria-label={`${weight[0].toUpperCase() + weight.slice(1)} weight`} title={`${weight[0].toUpperCase() + weight.slice(1)} weight`}
              aria-pressed={(criterion.weight ?? 'medium') === weight} data-filled={displayedWeight === weight}
              onMouseEnter={() => setHoveredWeight(weight)} onFocus={() => setHoveredWeight(weight)} onBlur={() => setHoveredWeight(null)}
              onClick={() => onChange({ weight })}>{weight === 'medium' ? 'Med' : weight[0].toUpperCase() + weight.slice(1)}</button>)}</div>
        </div>
        <div className="adjustment-criterion-actions">
          <Button type="button" disabled={busy} aria-expanded={optimizationOpen} onClick={onOptimize}>{optimizationOpen ? 'Hide suggestion' : <><Sparkles size={15} />{liveOptimization ? 'Generate suggestion' : 'View AI preview'}</>}</Button>
          <Button type="button" primary disabled={busy || !changed} onClick={onSaveVersion}><Check size={15} />{busy ? 'Saving…' : 'Save version'}</Button>
        </div>
      </div>
    </div>
    <div className="adjustment-criterion-preview">
      {optimizationOpen && <OptimizationPreview criterion={criterion} attempt={optimizationAttempt} stale={optimizationStale}
        live={liveOptimization} onRegenerate={onRegenerate} onClose={onCloseOptimization} onApply={onApplyInstruction} />}
    </div>
  </fieldset>;
}

function highlightChangedText(before: string, after: string) {
  let start = 0;
  while (start < before.length && start < after.length && before[start] === after[start]) start++;
  let end = 0;
  while (end < before.length - start && end < after.length - start && before[before.length - 1 - end] === after[after.length - 1 - end]) end++;
  return <>{after.slice(0, start)}<span className="adjustment-ai-text">{after.slice(start, after.length - end)}</span>{end ? after.slice(after.length - end) : ''}</>;
}

function OptimizationPreview({ criterion, attempt, stale, live, onRegenerate, onClose, onApply }: {
  criterion: Adjustment['criteria'][number]; attempt?: OptimizationAttempt; stale: boolean; live: boolean;
  onRegenerate: () => void; onClose: () => void; onApply: (instruction: string) => void;
}) {
  const [sentenceSelect, setSentenceSelect] = useState(false);
  const [selectedSentences, setSelectedSentences] = useState<number[]>([]);
  const [visibleChars, setVisibleChars] = useState(0);
  const sampleGuidance = `The criterion is met when the ${useTerms().item} provides specific supporting evidence; missing or ambiguous evidence does not establish it.`;
  const fullText = live ? attempt?.instruction ?? '' : `${criterion.instruction.trim()}\n\n${sampleGuidance}`;
  const sentences = live ? fullText.split(/(?<=[.!?])\s+/).filter(Boolean)
    : [criterion.instruction.trim(), sampleGuidance].flatMap(part => part.split(/(?<=[.!?])\s+/).filter(Boolean));
  const ready = !live || attempt?.status === 'completed' && !stale;
  useEffect(() => {
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      setVisibleChars(fullText.length);
      return;
    }
    setVisibleChars(0);
    const started = Date.now();
    const duration = Math.min(1300, Math.max(500, fullText.length * 2.5));
    const timer = window.setInterval(() => {
      const next = Math.min(fullText.length, Math.ceil((Date.now() - started) / duration * fullText.length));
      setVisibleChars(next);
      if (next === fullText.length) window.clearInterval(timer);
    }, 20);
    return () => window.clearInterval(timer);
  }, [fullText]);
  return <div className="adjustment-optimization-panel" role="region" aria-label={`AI optimization preview for ${criterion.name}`}>
    <div className="adjustment-optimization-heading"><span className="overline">AI Optimization</span><Button type="button" onClick={onClose} aria-label="Close AI optimization"><X size={16} /></Button></div>
    {live && attempt?.status === 'running' && <p className="muted" role="status">Generating a suggestion from the full pilot…</p>}
    {live && !attempt && <p className="muted" role="status">Preparing direct refinement…</p>}
    {live && stale && attempt?.status !== 'running' && <p className="muted" role="status">The draft changed since this suggestion was generated. Generate again to use the current draft.</p>}
    {live && attempt?.status === 'failed' && <p className="error-text" role="alert">{attempt.error}{attempt.uncertain && ' The provider may have processed this request; retrying may incur another charge.'}</p>}
    {live && (attempt?.status === 'failed' || stale) && <Button type="button" onClick={onRegenerate}>Generate again</Button>}
    {ready && <div className="adjustment-optimization-suggestion">
      <span className="overline">Suggested criterion</span>
      <div className={sentenceSelect ? 'adjustment-optimization-sentences selectable' : 'adjustment-optimization-sentences'} aria-busy={!sentenceSelect && visibleChars < fullText.length}>
        {sentences.map((sentence, i) => {
          if (sentenceSelect) return <button key={i} type="button" className={selectedSentences.includes(i) ? 'selected' : ''} aria-pressed={selectedSentences.includes(i)}
            onClick={() => setSelectedSentences(previous => previous.includes(i) ? previous.filter(value => value !== i) : [...previous, i])}>{criterion.instruction.includes(sentence) ? sentence : <span className="adjustment-ai-text">{sentence}</span>}</button>;
          return null;
        })}
        {!sentenceSelect && <p>{highlightChangedText(criterion.instruction, fullText.slice(0, visibleChars))}</p>}
      </div>
    </div>}
    {ready && <div className="adjustment-optimization-actions">
      {!sentenceSelect && <Button type="button" primary onClick={() => onApply(fullText)}>Apply</Button>}
      <Button type="button" aria-pressed={sentenceSelect} onClick={() => { setSentenceSelect(value => !value); setSelectedSentences([]); }}><Highlighter size={15} />Select text</Button>
      {sentenceSelect && <Button type="button" primary disabled={selectedSentences.length === 0} onClick={() => {
        const existing = criterion.instruction.trim();
        const additions = sentences.filter((sentence, i) => selectedSentences.includes(i) && !existing.includes(sentence)).join(' ');
        onApply(additions ? `${existing}${existing ? '\n\n' : ''}${additions}` : existing);
      }}>Apply selection</Button>}
      {sentenceSelect && <Button type="button" className="adjustment-selection-exit" aria-label="Exit text selection" title="Exit text selection"
        onClick={() => { setSentenceSelect(false); setSelectedSentences([]); }}><X size={15} /></Button>}
    </div>}
    {sentenceSelect && <p className="muted">Select one or more sentences, then choose Apply selection to add them to the refined criterion.</p>}
  </div>;
}
