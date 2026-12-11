import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, FlaskConical, RotateCcw } from 'lucide-react';
import { Button } from '../../components/ui';
import { answerLabel, current } from '../../types';
import type { Answer, Decision, SavedRun } from '../../types';
import { adjustmentDraft } from '../screening/RubricAdjustment';
import { buildClassifierInput, categories, prepareSignals } from './prepare';
import type { TextSignal } from './prepare';
import { sampleRun, scenarios } from './fixtures';
import { api } from '../../api';
import { inputKey } from './classifier';
import type { ClassifierConfig, ClassificationAttempt, ClassificationResult, ClassifierPreview } from './classifier';
import DirectRefinement from './DirectRefinement';
import './signals.css';

const sourceNames = { note: 'Reviewer note', criterion_feedback: 'Criterion feedback', conversation: 'Conversation message', margin: 'Margin comment' };

export default function SignalLab() {
  const runId = new URLSearchParams(location.search).get('run');
  return runId ? <SavedPilotSignals runId={runId} /> : <SignalLabScreen />;
}

function SavedPilotSignals({ runId }: { runId: string }) {
  const [run, setRun] = useState<SavedRun | null>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let cancelled = false;
    void api.session().then(() => api.run(runId)).then(next => {
      if (!cancelled) setRun(next);
    }).catch((reason: Error) => { if (!cancelled) setError(reason.message); });
    return () => { cancelled = true; };
  }, [runId]);
  if (error) return <main className="signal-lab access-screen"><div className="access-card"><h1>Signal testing</h1><p role="alert">Could not load this pilot: {error}</p><a className="button" href="/">Workspace</a></div></main>;
  if (!run) return <div className="access-screen" role="status">Loading saved pilot for signal testing…</div>;
  return <SignalLabScreen initialRun={run} />;
}

function SignalLabScreen({ initialRun }: { initialRun?: SavedRun }) {
  const realPilot = !!initialRun;
  const [mode, setMode] = useState<'classification' | 'refinement'>('classification');
  const [refinementOpened, setRefinementOpened] = useState(false);
  const [scenario, setScenario] = useState('overlap');
  const [run, setRun] = useState(() => initialRun ?? sampleRun('overlap'));
  const [selected, setSelected] = useState(() => initialRun ? Math.max(0, prepareSignals(initialRun).records.findIndex(r => r.text.trim())) : 0);
  const [generation, setGeneration] = useState(0);
  const [config, setConfig] = useState<ClassifierConfig | null>(null);
  const [configError, setConfigError] = useState('');
  const [configLoading, setConfigLoading] = useState(true);
  const [attempts, setAttempts] = useState<Record<string, ClassificationAttempt[]>>({});
  const [running, setRunning] = useState<string | null>(null);
  const busy = useRef(false);
  const epoch = useRef(0);
  const [dirtyFeedback, setDirtyFeedback] = useState(false);
  async function refreshConfig() {
    setConfigLoading(true); setConfigError('');
    try { await api.session(); setConfig(await api.signalConfig()); }
    catch (error) { setConfig(null); setConfigError((error as Error).message); }
    finally { setConfigLoading(false); }
  }
  useEffect(() => { void refreshConfig(); }, []);
  const prepared = useMemo(() => prepareSignals(run), [run]);
  const signal = prepared.records[selected] ?? prepared.records[0];
  const resumeIndex = run.items.findIndex(item => item.id === signal.item_id);
  const resume = prepared.resumes[resumeIndex];
  const visibleRecords = prepared.records.map((record, index) => ({ record, index })).filter(({ record }) => record.item_id === signal.item_id);
  const input = useMemo(() => buildClassifierInput(prepared, signal), [prepared, signal]);
  const [preview, setPreview] = useState<{ key: string; prompt: ClassifierPreview } | null>(null);
  const [previewError, setPreviewError] = useState('');
  const key = config ? inputKey(input, config) : '';
  useEffect(() => {
    let cancelled = false;
    setPreviewError('');
    if (config) void api.previewSignal(input, config.signature).then(prompt => {
      if (!cancelled) setPreview({ key, prompt });
    }).catch((error: Error) => { if (!cancelled) setPreviewError(error.message); });
    return () => { cancelled = true; };
  }, [input, config, key]);
  const currentPreview = preview?.key === key ? preview.prompt : null;
  const history = attempts[signal.id] ?? [];
  const last = history.at(-1);
  const stale = !!last && last.inputKey !== key;
  const result = last?.result;
  const empty = signal.classification.status === 'skipped_empty';
  const status = empty ? 'Skipped · empty' : running === signal.id ? 'Classifying…' : stale ? 'Needs reclassification' : result?.status === 'completed' ? 'Completed' : result?.status === 'failed' ? 'Failed' : 'Not run';
  async function classify() {
    if (busy.current || !config?.ready || configLoading || empty || dirtyFeedback || !currentPreview) return;
    busy.current = true; setRunning(signal.id);
    const startedEpoch = epoch.current;
    const capturedInput = structuredClone(input);
    let classified: ClassificationResult;
    try { classified = await api.classifySignal(capturedInput, config.signature); }
    catch (error) {
      classified = { status: 'failed', probability_yes: null, labels: null, eligible: null,
        threshold: config.threshold, probability_kind: 'model_estimated_p_yes', prompt_version: config.prompt_version,
        classifier_signature: config.signature, input_sha256: null, input_snapshot: capturedInput, prompt_snapshot: currentPreview,
        provider: config.provider, requested_model: config.model, model: null, request_id: '', response_id: '', usage: {},
        processed_at: new Date().toISOString(), error: { code: 'request_failed', message: (error as Error).message, uncertain: true } };
    }
    if (epoch.current === startedEpoch) setAttempts(previous => ({ ...previous, [signal.id]: [...previous[signal.id] ?? [], { inputKey: key, result: classified }] }));
    busy.current = false; setRunning(null);
  }
  const dataset = { ...prepared, records: prepared.records.map(record => {
    const prior = attempts[record.id]?.at(-1);
    const changed = !!prior && (!config || prior.inputKey !== inputKey(buildClassifierInput(prepared, record), config));
    return { ...record, classification: record.classification.status === 'skipped_empty' ? record.classification
      : changed ? { status: 'stale', probability_yes: null, labels: null, eligible: null }
      : prior?.result ?? record.classification,
      classification_attempts: (attempts[record.id] ?? []).map(a => a.result) };
  }) };

  const judgment = run.judgments[resumeIndex];
  const criterion = run.criteria[0];
  function update(edit: (draft: SavedRun) => void) { setRun(previous => { const draft = structuredClone(previous); edit(draft); return draft; }); }
  function load(id: string) { setScenario(id); setRun(sampleRun(id)); setSelected(0); setGeneration(v => v + 1); setAttempts({}); setDirtyFeedback(false); epoch.current += 1; }
  function editOriginal(text: string) {
    update(draft => {
      if (signal.source_type === 'note') draft.judgments[0].notes = text;
      else if (signal.source_type === 'criterion_feedback') draft.judgments[0].feedback[signal.criterion_id!] = text;
      else draft.discussions![0]![signal.source_type]!.messages.find(m => `${signal.source_type}:${m.id}` === signal.source_record)!.content = text;
    });
  }
  function saveCopy(text: string) {
    update(draft => {
      const review = adjustmentDraft(draft, draft);
      const resume = review.resumes[0];
      if (signal.source_type === 'note') resume.notes = text;
      else if (signal.source_type === 'criterion_feedback') resume.feedback[signal.criterion_id!] = text;
      else resume.messages[signal.source_record] = text;
      review.version += 1;
      review.saved_at = new Date().toISOString();
      draft.adjustment = review;
    });
  }
  return <main className="signal-lab">
    <header className="signal-header"><div className="signal-heading"><FlaskConical size={21} /><div><h1>Signal testing</h1><span className="muted">{realPilot ? `Saved pilot · ${run.total} ${run.total === 1 ? 'resume' : 'resumes'}` : 'Development only · fictional pilot data'}</span></div></div><a className="button" href="/"><ArrowLeft size={14} />Workspace</a></header>
    <div className="signal-mode-bar"><div className="signal-mode-toggle" role="group" aria-label="Signal testing mode"><button aria-pressed={mode === 'classification'} onClick={() => setMode('classification')}>Feedback classification</button><button aria-pressed={mode === 'refinement'} onClick={() => { setRefinementOpened(true); setMode('refinement'); }}>Direct rubric refinement</button></div><p>{mode === 'classification' ? 'Classify one feedback unit into three categories.' : 'Send the whole pilot to propose a revised rubric in one pass.'}</p></div>
    {realPilot ? <div className="signal-toolbar"><div><label htmlFor="signal-resume">Resume</label><select id="signal-resume" value={signal.item_id} onChange={e => {
      const next = prepared.records.findIndex(record => record.item_id === e.target.value && record.text.trim());
      setSelected(next >= 0 ? next : prepared.records.findIndex(record => record.item_id === e.target.value));
      setDirtyFeedback(false);
    }}>{run.items.map((item, index) => <option key={item.id} value={item.id}>{index + 1}. {item.resume.name}</option>)}</select></div><p>Read-only view of saved pilot data. Edits still open in the review tab are not included.</p></div>
      : <div className="signal-toolbar"><div><label htmlFor="signal-scenario">Sample scenario</label><select id="signal-scenario" value={scenario} onChange={e => load(e.target.value)}>{scenarios.map(s => <option key={s.id} value={s.id}>{s.title}</option>)}</select></div><p>{scenarios.find(s => s.id === scenario)!.detail}</p><Button onClick={() => load(scenario)}><RotateCcw size={14} />Reset sample</Button></div>}
    <div className="signal-columns">
      <section className="signal-column" aria-label={realPilot ? 'Saved pilot' : 'Mock final pilot'}>
        <div className="signal-section-title"><span className="signal-step">1</span><div><h2>{realPilot ? 'Saved pilot' : 'Mock final pilot'}</h2><span className="muted">{realPilot ? 'Original resume, reviewer judgments, and model assessment' : 'Edit sample evidence and reviewer judgments'}</span></div></div>
        <article className="signal-card"><span className="overline">Resume {resumeIndex + 1} of {run.items.length} · {realPilot ? 'saved pilot' : 'completed sample'}</span><h3>{run.items[resumeIndex].resume.name}</h3>
          {realPilot ? <><details><summary>Full resume passage & rubric</summary><p>{run.items[resumeIndex].resume.resume_text}</p>{run.criteria.map(c => <p className="signal-rubric" key={c.id}><strong>{current(c).name}</strong><br />{current(c).instruction}</p>)}</details>
            <div className="signal-fields"><div><small>Initial overall judgment</small><strong>{judgment.decision || 'Unrecorded'}</strong></div><div><small>Final overall judgment</small><strong>{judgment.overall_override || 'Unrecorded'}</strong></div>{run.criteria.map(c => <div key={c.id}><small>{current(c).name} · initial / override</small><strong>{answerLabel(judgment.criterion_judgments[c.id]) || 'Unrecorded'} / {answerLabel(judgment.overrides[c.id]) || 'Unrecorded'}</strong></div>)}</div>
            <p className="signal-hint">Original model: {run.results[resumeIndex]?.result?.decision ?? 'Unavailable'} overall</p></>
          : <><details><summary>Resume & rubric</summary><label htmlFor="sample-resume-text">Sample resume text</label><textarea id="sample-resume-text" value={run.items[0].resume.resume_text} onChange={e => update(d => { d.items[0].resume.resume_text = e.target.value; })} /><p className="signal-rubric"><strong>{current(criterion).name}</strong><br />{current(criterion).instruction}</p></details>
          <div className="signal-fields"><Choice label="Initial overall judgment" value={judgment.decision} options={['Include', 'Maybe', 'Exclude']} onChange={v => update(d => { d.judgments[0].decision = v as Decision | ''; })} />
          <Choice label="Final overall judgment" value={judgment.overall_override ?? ''} options={['Include', 'Maybe', 'Exclude']} onChange={v => update(d => { d.judgments[0].overall_override = v as Decision | ''; })} />
          <Choice label="Initial criterion judgment" value={judgment.criterion_judgments[criterion.id] ?? ''} options={['Yes', 'Maybe', 'No']} onChange={v => update(d => { if (v) d.judgments[0].criterion_judgments[criterion.id] = v as Answer; else delete d.judgments[0].criterion_judgments[criterion.id]; })} />
          <Choice label="Criterion override" value={judgment.overrides[criterion.id] ?? ''} options={['Yes', 'Maybe', 'No']} onChange={v => update(d => { d.judgments[0].overrides[criterion.id] = v as Answer | ''; })} /></div>
          <p className="signal-hint">Original model: {run.results[0]!.result!.decision} overall · {answerLabel(run.results[0]!.result!.criteria[criterion.id].answer)} for deployment</p></>}
        </article>
        <div className="signal-card"><h3>Notes & feedback</h3><div className="signal-source-list" role="group" aria-label="Feedback units">{visibleRecords.map(({ record: r, index: i }) => <button key={r.id} aria-pressed={i === selected} onClick={() => { setSelected(i); setDirtyFeedback(false); }}><span>{sourceNames[r.source_type]}{r.criterion_id ? ` · ${current(run.criteria.find(c => c.id === r.criterion_id)!).name}` : ''}{r.context.thread !== null ? ` · thread ${r.context.thread}` : ''}{r.source_type === 'conversation' ? ` · ${r.source_record.split(':')[1]}` : ''}</span><small>{r.classification.status === 'skipped_empty' ? '[EMPTY]' : r.source_version.kind === 'final_review' ? 'Saved copy' : 'Original'}</small></button>)}</div>
          {!realPilot && <FeedbackEditor key={`${generation}:${signal.id}`} signal={signal} onOriginal={editOriginal} onSave={saveCopy} onDirty={setDirtyFeedback} />}
          {!realPilot && (signal.source_type === 'conversation' || signal.source_type === 'margin') && <details><summary>Edit original thread context</summary>{signal.context.original_conversation.map(message => <label key={message.id}>{message.role === 'model' ? 'Model' : 'Reviewer'} · message {message.id}<textarea aria-label={`Original ${message.role} message ${message.id}`} value={message.content} onChange={e => update(d => { d.discussions![0]![signal.source_type as 'conversation' | 'margin']!.messages.find(m => m.id === message.id)!.content = e.target.value; })} /></label>)}</details>}
        </div>
      </section>
      <section className="signal-column signal-output" aria-label="Prepared input preview" hidden={mode !== 'classification'}>
        <div className="signal-section-title"><span className="signal-step">2</span><div><h2>Prepared input</h2><span className="muted">Live preview · exact classification context</span></div></div>
        <div className="signal-card"><h3>Structured targets</h3><div className="signal-targets"><div><span>Overall</span><strong>{resume.reviewer_targets.overall.target ?? 'Unrecorded'}</strong><small>{provenance(resume.reviewer_targets.overall.provenance)}</small></div>{resume.reviewer_targets.criteria.map(target => <div key={target.criterion_id}><span>{current(run.criteria.find(c => c.id === target.criterion_id)!).name}</span><strong>{target.target ?? 'Unrecorded'}</strong><small>{provenance(target.provenance)}</small></div>)}</div><p className="signal-hint">Judgments pass through directly. Textual eligibility does not filter these targets.</p></div>
        <div className="signal-card"><div className="signal-card-heading"><h3>{sourceNames[signal.source_type]}</h3><span className="signal-tag">{status}</span></div>
          <p className="signal-hint">Reviewer · {signal.source_version.kind === 'final_review' ? `saved review v${signal.source_version.review_version}` : 'original version'}{signal.criterion_id ? ` · explicit criterion: ${signal.criterion_id}` : ' · no explicit criterion link'}</p>
          <div className="signal-text" aria-label="Text selected for classification">{signal.text.trim() ? signal.text : <em>[EMPTY] — no model request needed.</em>}</div>
          <details><summary>Source versions & identifiers</summary><dl><dt>Source</dt><dd>{signal.id}</dd><dt>Original text</dt><dd>{signal.original_text.trim() ? signal.original_text : '[EMPTY]'}</dd><dt>Latest saved copy</dt><dd>{signal.latest_saved_text === null ? 'None' : signal.latest_saved_text.trim() ? signal.latest_saved_text : '[EMPTY]'}</dd></dl></details>
          {signal.context.selected_text.length > 0 && <div className="signal-context"><strong>Reviewer-highlighted text</strong>{signal.context.selected_text.map((quote, i) => <blockquote key={i}>{quote}</blockquote>)}</div>}
          {signal.context.original_conversation.length > 0 && <div className="signal-context"><strong>Original conversation context</strong><p className="signal-hint">{signal.context.thread === null ? 'Conversation' : `Margin thread ${signal.context.thread}`} · outcome: {signal.context.outcome ?? 'unrecorded'}. Speaker roles are preserved.</p>{signal.context.original_conversation.map((m, i) => <div className={`signal-message ${m.role}`} key={`${m.id}:${i}`}><small>{m.role === 'model' ? 'Model · context only' : 'Reviewer'} · message {m.id}</small><p>{m.content}</p></div>)}</div>}
          <details open><summary>Full resume passage</summary><h3>{resume.resume.name}</h3><p>{resume.resume.resume_text}</p></details>
          <details><summary>Source data & provenance (JSON)</summary><pre>{JSON.stringify({ rubric: prepared.rubric_snapshot, ...resume }, null, 2)}</pre></details>
        </div>
        <details className="signal-card"><summary>Exact classifier instructions & input</summary>
          <p className="signal-hint">{config?.prompt_version ?? 'Loading prompt…'} · {empty ? 'preview only; [EMPTY] marks feedback with no text, so no model request is sent.' : 'exact request text, formatted on the server. Previewing does not call the model.'}</p>
          <h3>Classifier instructions</h3><pre className="signal-prompt" aria-label="Classifier instructions">{currentPreview?.instructions ?? config?.instructions ?? configError}</pre>
          <h3>Evidence supplied to the classifier</h3>
          {previewError ? <p role="alert" className="error-text">{previewError}</p> : <pre className="signal-prompt" aria-label="Classifier evidence">{currentPreview?.input_text ?? 'Preparing readable input…'}</pre>}
        </details>
        <div className="signal-card" aria-label="Classification output"><div className="signal-card-heading"><h3>Classification output</h3><span className="signal-tag">{status}</span></div>
          <p className="signal-hint">{configLoading ? 'Loading classifier settings…' : config ? `${config.provider} · ${config.model}` : 'Classifier unavailable'}</p>
          {(configError || config?.unavailable_reason) && <p role="alert" className="error-text">{configError || config?.unavailable_reason}</p>}
          <table className="signal-results"><thead><tr><th>Category</th><th>Yes / No</th><th>Model-estimated P(yes)</th></tr></thead><tbody>{categories.map(([id, label]) => <tr key={id}><td>{label}</td><td>{!empty && !stale && result?.status === 'completed' ? result.labels![id] ? 'Yes' : 'No' : '—'}</td><td>{!empty && !stale && result?.status === 'completed' ? String(result.probability_yes![id]) : '—'}</td></tr>)}</tbody></table>
          <div className="signal-eligibility"><strong>Eligibility (OR)</strong><span>{empty ? 'Not applicable · empty text' : stale ? 'Not determined · input changed' : result?.status === 'completed' ? result.eligible ? 'Eligible' : 'Excluded' : 'Not determined'}</span></div>
          <p className="signal-hint">Yes at P(yes) ≥ 0.5. These estimates have not been calibrated on your feedback. Each click sends the selected feedback and its displayed context in one billed request.</p>
          {stale && <p role="status">Text, context, source version, or classifier settings changed. Previous results are retained below.</p>}
          {!stale && result?.error && <p role="alert" className="error-text">{result.error.message}{result.error.uncertain && ' The provider may have processed the request; retrying may incur another charge.'}</p>}
          {dirtyFeedback && <p role="status">Save the final-review edit before classification.</p>}
          <div className="signal-actions"><Button primary disabled={!!running || configLoading || !config?.ready || empty || dirtyFeedback || !currentPreview} onClick={() => void classify()}>{running === signal.id ? 'Classifying…' : 'Run classification'}</Button><Button disabled={!!running || configLoading} onClick={() => void refreshConfig()}>Reload classifier settings</Button></div>
          {result && <p className="signal-hint">Last attempt: {result.processed_at} · {result.model || result.requested_model} · {result.prompt_version}</p>}
          {history.length > 0 && <details><summary>Saved attempts & exact inputs · {history.length}</summary><pre>{JSON.stringify(history.map(a => a.result), null, 2)}</pre></details>}
        </div>
        <details className="signal-card"><summary>Prepared dataset JSON · {prepared.records.length} feedback units</summary><pre>{JSON.stringify(dataset, null, 2)}</pre></details>
      </section>
      {refinementOpened && <section className="signal-column signal-output" aria-label="Direct refinement experiment" hidden={mode !== 'refinement'}><DirectRefinement run={run} dirtyFeedback={dirtyFeedback} /></section>}
    </div>
    <footer className="signal-footer">{realPilot ? 'This page reads the saved pilot. Experiment results stay in this tab and reset on refresh. Model requests run only on click; the saved pilot remains unchanged.' : 'Sample edits and results stay in this tab and reset on refresh. Changing scenarios resets sample edits and classification results. Model requests run only on click; saved pilots remain unchanged.'}</footer>
  </main>;
}

function provenance(value: string) { return value === 'final' ? 'Final reviewer judgment' : value === 'initial_fallback' ? 'Initial judgment · fallback' : 'No reviewer judgment recorded'; }
function Choice({ label, value, options, onChange }: { label: string; value: string; options: string[]; onChange: (value: string) => void }) {
  return <label>{label}<select value={value} onChange={e => onChange(e.target.value)}><option value="">Unrecorded</option>{options.map(option => <option key={option} value={option}>{option === 'Yes' || option === 'No' ? answerLabel(option) : option}</option>)}</select></label>;
}
function FeedbackEditor({ signal, onOriginal, onSave, onDirty }: { signal: TextSignal; onOriginal: (text: string) => void; onSave: (text: string) => void; onDirty: (dirty: boolean) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const value = draft ?? signal.text;
  const dirty = draft !== null && value !== signal.text;
  useEffect(() => { onDirty(dirty); }, [dirty, onDirty]);
  return <div className="signal-editor"><label htmlFor="signal-original">Original sample text</label><textarea id="signal-original" value={signal.original_text} onChange={e => onOriginal(e.target.value)} />
    <label htmlFor="signal-edit">Final-review edit</label><textarea id="signal-edit" value={value} onChange={e => setDraft(e.target.value)} />
    <div className="signal-save"><Button onClick={() => { onSave(value); setDraft(null); }} primary disabled={!dirty && signal.latest_saved_text !== null}>Save sample copy</Button><small role="status">{dirty ? 'Unsaved edit · preview still uses saved text' : signal.latest_saved_text !== null ? 'Saved copy selected for preparation' : 'Original selected until a copy is saved'}</small></div>
  </div>;
}
