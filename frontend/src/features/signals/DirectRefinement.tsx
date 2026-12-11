import { useEffect, useMemo, useRef, useState } from 'react';
import { api } from '../../api';
import { Button } from '../../components/ui';
import type { SavedRun } from '../../types';
import { buildRefinementInput, defaultAllowedChanges, defaultObjective } from './refinement';
import type { RefinementConfig, RefinementPreview, RefinementResult } from './refinement';
import MarkdownOutput from './MarkdownOutput';

export default function DirectRefinement({ run, dirtyFeedback }: { run: SavedRun; dirtyFeedback: boolean }) {
  const [objective, setObjective] = useState(defaultObjective);
  const [allowed, setAllowed] = useState(defaultAllowedChanges);
  const [instructions, setInstructions] = useState('');
  const [config, setConfig] = useState<RefinementConfig | null>(null);
  const [configLoading, setConfigLoading] = useState(true);
  const [configError, setConfigError] = useState('');
  const [preview, setPreview] = useState<{ key: string; value: RefinementPreview } | null>(null);
  const [previewError, setPreviewError] = useState('');
  const [attempts, setAttempts] = useState<{ key: string; result: RefinementResult }[]>([]);
  const [running, setRunning] = useState(false);
  const busy = useRef(false);
  const input = useMemo(() => buildRefinementInput(run, objective, allowed, instructions), [run, objective, allowed, instructions]);
  const key = JSON.stringify([config?.signature, input]);
  const currentPreview = preview?.key === key ? preview.value : null;
  const last = attempts.at(-1);
  const stale = !!last && last.key !== key;
  const status = running ? 'Refining…' : stale ? 'Needs rerun' : last?.result.status === 'completed' ? 'Completed' : last ? 'Failed' : 'Not run';

  async function refreshConfig() {
    setConfigLoading(true); setConfigError('');
    try { await api.session(); setConfig(await api.refinementConfig()); }
    catch (error) { setConfig(null); setConfigError((error as Error).message); }
    finally { setConfigLoading(false); }
  }
  useEffect(() => { void refreshConfig(); }, []);
  useEffect(() => {
    let cancelled = false;
    setPreviewError('');
    const timer = setTimeout(() => {
      if (config) void api.previewRefinement(input, config.signature).then(value => {
        if (!cancelled) setPreview({ key, value });
      }).catch((error: Error) => { if (!cancelled) setPreviewError(error.message); });
    }, 250);
    return () => { cancelled = true; clearTimeout(timer); };
  }, [input, key, config]);

  async function refine() {
    if (busy.current || !config?.ready || configLoading || !currentPreview || dirtyFeedback) return;
    busy.current = true; setRunning(true);
    const captured = structuredClone(input);
    let result: RefinementResult;
    try { result = await api.refineRubric(captured, config.signature); }
    catch (error) {
      result = { status: 'failed', output_text: null, input_snapshot: captured, prompt_snapshot: currentPreview,
        input_sha256: currentPreview.input_sha256, prompt_version: config.prompt_version, refinement_signature: config.signature,
        provider: config.provider, requested_model: config.model, model: null, request_id: '', response_id: '', usage: {},
        processed_at: new Date().toISOString(), error: { code: 'request_failed', message: (error as Error).message, uncertain: true } };
    }
    setAttempts(previous => [...previous, { key, result }]);
    busy.current = false; setRunning(false);
  }
  function exportAttempts() {
    const url = URL.createObjectURL(new Blob([JSON.stringify({ version: 'direct-refinement-experiment-v1', attempts: attempts.map(a => a.result) }, null, 2)], { type: 'application/json' }));
    const link = document.createElement('a');
    link.href = url; link.download = 'rubric-refinement-experiment.json'; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
  return <>
    <div className="signal-section-title"><span className="signal-step">2</span><div><h2>Direct rubric refinement</h2><span className="muted">Whole pilot · no eligibility filtering</span></div></div>
    <div className="signal-card">
      <h3>Experiment instructions</h3>
      <p>Includes all {run.items.length} {run.items.length === 1 ? 'resume' : 'resumes'}, rubric history, initial and latest judgments, notes, annotations, and full conversations in this loaded pilot. Selecting a feedback unit on the left does not narrow this input.</p>
      <label htmlFor="refinement-objective">Screening objective</label><textarea id="refinement-objective" value={objective} onChange={e => setObjective(e.target.value)} />
      <label htmlFor="refinement-allowed">Allowed rubric changes</label><textarea id="refinement-allowed" value={allowed} onChange={e => setAllowed(e.target.value)} />
      <label htmlFor="refinement-instructions">Additional refinement instructions</label><textarea id="refinement-instructions" placeholder="[EMPTY]" value={instructions} onChange={e => setInstructions(e.target.value)} />
      <p className="signal-hint">Uses latest saved feedback copies and retains originals. Intermediate judgment edits and earlier model attempts are not available in this view.</p>
    </div>
    <details className="signal-card" open>
      <summary>Exact refinement instructions & full pilot input</summary>
      <p className="signal-hint">{config?.prompt_version ?? 'Loading prompt…'} · Previewing does not call the model. Empty inputs appear as [EMPTY].</p>
      <h3>Refinement instructions</h3><pre className="signal-prompt" aria-label="Refinement instructions">{currentPreview?.instructions ?? config?.instructions ?? configError}</pre>
      <h3>Full pilot evidence</h3>
      {previewError ? <p role="alert" className="error-text">{previewError}</p> : <pre className="signal-prompt" aria-label="Full pilot evidence">{currentPreview?.input_text ?? 'Preparing readable full-pilot input…'}</pre>}
    </details>
    <div className="signal-card" aria-label="Direct refinement output">
      <div className="signal-card-heading"><h3>Proposed rubric & explanation</h3><span className="signal-tag">{status}</span></div>
      <p className="signal-hint">{configLoading ? 'Loading refinement settings…' : config ? `${config.provider} · ${config.model} · ${config.max_output_tokens} output tokens · ${config.timeout_seconds}s timeout` : 'Refinement unavailable'}</p>
      {(configError || config?.unavailable_reason) && <p role="alert" className="error-text">{configError || config?.unavailable_reason}</p>}
      <p className="signal-hint">Each run sends the whole displayed pilot in one billed request. The proposal does not modify your saved rubric or pilot. Results stay in this tab until refresh; export them to keep the experiment.</p>
      {dirtyFeedback && <p role="status">Save the final-review edit before running refinement.</p>}
      <div className="signal-actions"><Button primary disabled={running || configLoading || !config?.ready || !currentPreview || dirtyFeedback} onClick={() => void refine()}>{running ? 'Refining…' : 'Run direct refinement'}</Button><Button disabled={running || configLoading} onClick={() => void refreshConfig()}>Reload refinement settings</Button><Button disabled={!attempts.length} onClick={exportAttempts}>Export refinement attempts</Button></div>
      {stale && <p role="status">Pilot data, instructions, or settings changed. The previous attempt is retained below and needs a rerun.</p>}
      {last?.result.error && <p role="alert" className="error-text">{last.result.error.message}{last.result.error.uncertain && ' The provider may have processed this request; another run may incur another charge.'}</p>}
      {last?.result.output_text && <><p className="signal-hint">{stale ? 'Previous proposal — does not reflect the current input.' : 'Latest proposal — review before using.'}</p><MarkdownOutput text={last.result.output_text} /><details><summary>Original Markdown</summary><pre>{last.result.output_text}</pre></details></>}
      {last && <p className="signal-hint">Last attempt: {last.result.processed_at} · {last.result.model || last.result.requested_model} · {last.result.prompt_version}</p>}
      {attempts.length > 0 && <details><summary>Refinement attempts & exact inputs · {attempts.length}</summary><pre>{JSON.stringify(attempts.map(a => a.result), null, 2)}</pre></details>}
    </div>
  </>;
}
