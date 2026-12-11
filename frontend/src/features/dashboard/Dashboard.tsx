import { createPortal } from 'react-dom';
import { ReviewQuestion } from './ReviewQuestion';
import type { Session } from '../../types';
import { criterionCounts, runStatus } from '../../metrics';
import { useEffect, useState } from 'react';
import { ChevronDown, Library, Pencil, Play, Plus, Trash2, X } from 'lucide-react';
import { Badge, Button } from '../../components/ui';
import { ResumeCountPicker } from '../../components/ResumeCountPicker';
import { current } from '../../types';
import type { Criterion, PreviewRun, Revision } from '../../types';
import { useTerms } from '../../vocabulary';

interface Props {
  criteria: Criterion[]; onCriteria: (criteria: Criterion[]) => void;
  runs: PreviewRun[]; onLaunch: (count: number) => void; onOpen: (id: string) => void;
  tab: 'rubric' | 'runs'; onTab: (tab: 'rubric' | 'runs') => void; addRequest: number; onAddHandled: () => void;
  onRemoveCriterion?: (criterion: Criterion) => Promise<void>;
  onSaveCriterion?: (revision: Omit<Revision, 'version'>, previous?: Criterion) => Promise<Criterion>;
  sourceCount?: number; preview?: boolean; onBrowse?: () => void; launching?: boolean; demoMode?: boolean;
  questionWorkspace?: NonNullable<Session['workspace']>; onQuestionSaved?: (workspace: NonNullable<Session['workspace']>) => void;
  focusRunId?: string | null;
}
type Panel = { mode: 'draft' } | { mode: 'empty' } | { mode: 'add' } | { mode: 'history' | 'edit'; id: string } | { mode: 'run'; id: string };

export function Dashboard({ criteria, onCriteria, runs, onLaunch, onOpen, tab, onTab, addRequest, onAddHandled, onSaveCriterion, onRemoveCriterion, sourceCount = 1, preview = true, onBrowse, launching = false, demoMode = false, focusRunId, questionWorkspace, onQuestionSaved }: Props) {
  const t = useTerms();
  const [panel, setPanel] = useState<Panel>({ mode: 'empty' });
  useEffect(() => { if (focusRunId && tab === 'runs' && runs.some(run => run.id === focusRunId)) setPanel({ mode: 'run', id: focusRunId }); }, [focusRunId]);
  const [draftSidebarHost, setDraftSidebarHost] = useState<HTMLDivElement | null>(null);
  const [removal, setRemoval] = useState<string | null>(null);
  const [removing, setRemoving] = useState(false);
  const [removeError, setRemoveError] = useState('');
  async function remove(criterion: Criterion) {
    setRemoving(true);
    setRemoveError('');
    try {
      if (onRemoveCriterion) await onRemoveCriterion(criterion);
      else onCriteria(criteria.filter(c => c.id !== criterion.id));
      if ('id' in panel && panel.id === criterion.id) setPanel({ mode: 'empty' });
      setRemoval(null);
    } catch (error) {
      setRemoveError((error as Error).message);
    } finally {
      setRemoving(false);
    }
  }
  const [count, setCount] = useState(demoMode ? t.kind === 'evidence' ? 1 : 2 : 5);
  useEffect(() => {
    if (demoMode) setCount(t.kind === 'evidence' ? 1 : 2);
  }, [demoMode, t.kind]);
  useEffect(() => {
    if (!demoMode && !preview && sourceCount > 0) setCount(n => Math.min(n, sourceCount));
  }, [demoMode, sourceCount, preview]);
  useEffect(() => {
    if (addRequest) {
      setPanel(current => current.mode === 'draft' ? current : { mode: 'add' });
      onAddHandled();
    }
  }, [addRequest, onAddHandled]);
  const selected = 'id' in panel ? criteria.find(c => c.id === panel.id) : undefined;
  const selectedRun = panel.mode === 'run' ? runs.find(r => r.id === panel.id) : undefined;
  const save = async (revision: Omit<Revision, 'version'>) => {
    if (onSaveCriterion) {
      const saved = await onSaveCriterion(revision, selected);
      setPanel({ mode: 'history', id: saved.id });
      return;
    }
    const id = selected?.id ?? crypto.randomUUID();
    const revised = { id, revisions: [...(selected?.revisions ?? []), { ...revision, version: selected ? current(selected).version + 1 : 1 }] };
    onCriteria(selected ? criteria.map(c => c.id === id ? revised : c) : [...criteria, revised]);
    setPanel({ mode: 'history', id });
  };
  const criterionRows = <>
    {questionWorkspace && !criteria.length && <button type="button" className="empty-criterion" aria-label="Add criterion" onClick={() => setPanel({ mode: 'add' })}>
      <Plus size={18} aria-hidden="true" /><span><strong>Add your first criterion</strong><small>Describe what a source must show to qualify.</small></span>
    </button>}
    {!questionWorkspace && !criteria.length && <div className="empty-rubric"><h2>Your rubric starts here</h2><p>Add your first criterion to define what matters for this review.</p><p className="muted">Write each instruction in your own words, then compare your judgments with the model's during a pilot.</p></div>}
    {criteria.map(c => { const r = current(c); return <div className={`criterion-row ${selected?.id === c.id ? 'selected' : ''}`} key={c.id}>
      <button className="criterion-summary" onClick={() => setPanel({ mode: 'history', id: c.id })} aria-label={`View history for ${r.name}`}>
        <strong>{r.name}</strong>
        <span className="instruction-label">Instruction <span className="muted">v{r.version}</span><span className="strict-label">{r.weight ?? 'medium'} weight</span></span>
        <span className="instruction">{r.instruction}</span>
      </button>
      <div className="criterion-actions">
        {removal === c.id ? <>
          <span>Remove from active rubric?</span>
          <div className="row-actions"><Button disabled={removing} onClick={() => void remove(c)}>Remove</Button>
            <Button disabled={removing} onClick={() => setRemoval(null)}>Cancel</Button></div>
          {removeError && <span className="error-text" role="alert">{removeError}</span>}
        </> : <div className="row-actions">
          <Button onClick={() => setPanel({ mode: 'edit', id: c.id })}><Pencil size={14} />Edit criterion</Button>
          <Button className="trash-action" disabled={removing} title="Remove criterion" aria-label={`Remove criterion: ${r.name}`}
            onClick={() => { setRemoval(c.id); setRemoveError(''); }}><Trash2 size={16} aria-hidden="true" /></Button>
        </div>}
      </div>
    </div>; })}
    {(!questionWorkspace || criteria.length > 0) && <div className="card-footer"><Button className="text-button" onClick={() => setPanel({ mode: 'add' })}><Plus size={14} />Add criterion</Button></div>}
  </>;
  return <>
    <div className="launch-bar">
      <div className="launch-control">
        <Button primary disabled={!criteria.length || launching || (!preview && sourceCount === 0)} onClick={() => onLaunch(demoMode && t.kind === 'resume' ? 2 : count)} title={!criteria.length ? 'Create a criterion first' : demoMode ? `Launch ${t.kind === 'resume' ? 2 : count} fictional demo ${t.items}` : preview ? 'Open an example screening run' : `Save a run with imported ${t.items} and the configured screening model`}><Play size={14} />{launching ? 'Launching…' : demoMode ? 'Launch demo pilot' : 'Launch new pilot'}</Button>
        {(!demoMode || t.kind !== 'resume') && <ResumeCountPicker value={count} onChange={setCount} sourceCount={sourceCount} preview={preview} demoMode={demoMode} />}
      </div>
      {onBrowse && <Button onClick={onBrowse}>Browse {sourceCount} sources</Button>}
      {demoMode && t.kind === 'trajectory' && sourceCount > 2 && <small className="muted">Demo pilots use the two fictional starter trajectories; imported runs remain in the library.</small>}
    </div>
    <div className="tab-bar"><div className="segments" role="tablist" aria-label="Dashboard view">
      <button role="tab" aria-selected={tab === 'rubric'} onClick={() => { onTab('rubric'); setPanel(current => current.mode === 'draft' ? current : { mode: 'empty' }); }}>Active rubric</button>
      <button role="tab" aria-selected={tab === 'runs'} onClick={() => { onTab('runs'); setPanel({ mode: 'empty' }); }}>Pilot runs</button>
    </div></div>
    <div className="dashboard-body">
      <main className="dashboard-main">
        {tab === 'rubric' ? <div className={questionWorkspace ? 'rubric-sections' : undefined}>
          {questionWorkspace && onQuestionSaved
            ? <ReviewQuestion key={questionWorkspace.id} workspace={questionWorkspace} hasCriteria={criteria.length > 0}
                openDraftSidebar={() => setPanel({ mode: 'draft' })}
                closeDraftSidebar={() => setPanel(current => current.mode === 'draft' ? { mode: 'empty' } : current)}
                renderDraftSidebar={sidebar => panel.mode === 'draft' && draftSidebarHost ? createPortal(sidebar, draftSidebarHost) : null}
                onSaved={onQuestionSaved} onCriteria={onCriteria}>{criterionRows}</ReviewQuestion>
            : <section className="rubric-card" aria-label="Active criteria">{criterionRows}</section>}

        </div> : <div className="runs-container">{!runs.length ? <div className="empty-rubric"><h2>No pilot runs yet</h2><p>{preview ? 'Create your rubric, then launch a preview pilot.' : 'Create your rubric, then launch a saved screening pilot.'}</p></div> : <table className="runs-table"><thead><tr><th>Timestamp</th><th>Run</th><th>Rubric</th><th>{t.Items}</th><th>Status</th></tr></thead><tbody>{runs.map((r, i) => <tr key={r.id} className={selectedRun?.id === r.id ? 'selected' : ''}>
          <td>{new Date(r.created).toLocaleDateString('en-US', { month: 'short', day: 'numeric' })}</td><td><button className="link-button" onClick={() => setPanel({ mode: 'run', id: r.id })}>{preview ? 'Preview pilot' : 'Pilot'} {runs.length - i}</button></td><td>{r.criteria.length} criteria</td><td>{r.target != null ? `${r.total} / ${r.target}` : r.total}</td><td><Badge>{runStatus(r)}</Badge></td>
        </tr>)}</tbody></table>}</div>}
      </main>
      <div className="draft-sidebar-host" ref={setDraftSidebarHost} />
      {panel.mode !== 'draft' && (panel.mode !== 'empty' || tab !== 'rubric' || !questionWorkspace || criteria.length > 0) && <aside className="detail-panel" aria-label="Criterion and run details">
        <div className="panel-heading"><span>{panel.mode === 'add' ? 'Add criterion' : panel.mode === 'edit' ? 'Edit criterion' : panel.mode === 'run' ? 'Pilot run details' : 'Criterion details'}</span>{panel.mode !== 'empty' && <button className="icon-button" aria-label="Close details" onClick={() => setPanel({ mode: 'empty' })}><X size={16} /></button>}</div>
        <div className="panel-content">
          {panel.mode === 'empty' && <><p>Select a criterion to see its version history and how each version performed across pilot runs.</p><p className="muted">Edit criterion opens the same criterion for a new instruction version.</p></>}
          {(panel.mode === 'add' || panel.mode === 'edit') && <CriterionEditor key={panel.mode + (selected?.id ?? '')} criterion={panel.mode === 'edit' ? selected : undefined} onSave={save} onCancel={() => setPanel(selected ? { mode: 'history', id: selected.id } : { mode: 'empty' })} />}
          {panel.mode === 'history' && selected && <CriterionHistory runs={runs} criterion={selected} onEdit={() => setPanel({ mode: 'edit', id: selected.id })} />}
          {selectedRun && <><h2>{preview ? 'Preview pilot' : 'Saved pilot'}</h2><div className="run-metadata"><time dateTime={selectedRun.created}>{new Date(selectedRun.created).toLocaleString('en-US', { dateStyle: 'medium', timeStyle: 'short' })}</time><span className="run-model">{preview ? 'Example data' : selectedRun.settings?.provider === 'fake' ? 'Simulated model' : selectedRun.settings?.model ?? 'Model not recorded'}</span></div><section className="run-question"><span className="overline">Review question · snapshot at launch</span><p>{selectedRun.settings?.review_question?.text || 'No review question recorded.'}</p></section><div className="run-summary"><span>{t.Items}</span><strong>{selectedRun.target != null ? `${selectedRun.total} of ${selectedRun.target}` : selectedRun.total}</strong><span>Screened</span><strong>{selectedRun.judgments.filter(j => j.submitted).length}</strong></div><section className="run-rubric" aria-label="Rubric used in this run"><div className="run-rubric-head"><Library size={15} /><strong>Rubric used in this run</strong><span className="muted">Snapshot at launch</span></div>
            {selectedRun.criteria.map(c => { const r = current(c); return <div className="run-criterion" key={c.id}><div className="run-criterion-title"><strong>{r.name}</strong><span className="strict-label">v{r.version}</span><span className="strict-label">{r.weight ?? 'medium'} weight</span></div><p>{r.instruction}</p></div>; })}</section><div className="actions"><Button primary onClick={() => onOpen(selectedRun.id)}>Open screening</Button><Button onClick={() => { onTab('rubric'); setPanel({ mode: 'empty' }); }}>Revise rubric</Button></div></>}
        </div>
      </aside>}
    </div>
  </>;
}

function CriterionEditor({ criterion, onSave, onCancel }: { criterion?: Criterion; onSave: (revision: Omit<Revision, 'version'>) => Promise<void>; onCancel: () => void }) {
  const revision = criterion ? current(criterion) : undefined;
  const [name, setName] = useState(revision?.name ?? '');
  const [instruction, setInstruction] = useState('');
  const [rename, setRename] = useState(!criterion);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  // A name-only revision retains the existing instructions.
  const effectiveInstruction = instruction.trim() || revision?.instruction || '';
  const changed = !revision || name.trim() !== revision.name || effectiveInstruction !== revision.instruction || !revision.strict;
  return <form onSubmit={async e => {
    e.preventDefault();
    if (!name.trim() || !effectiveInstruction || !changed || saving) return;
    setSaving(true); setError('');
    try { await onSave({ name: name.trim(), instruction: effectiveInstruction, strict: true, weight: revision?.weight ?? 'medium' }); }
    catch (err) { setError((err as Error).message); }
    finally { setSaving(false); }
  }}><fieldset className="editor-fields" disabled={saving}>
    <div className="label-row"><label htmlFor="criterion-name">Name</label>{criterion && <button type="button" className="link-button" onClick={() => setRename(!rename)}>{rename ? 'Lock name' : 'Edit'}</button>}</div>
    <input id="criterion-name" value={name} maxLength={200} readOnly={!rename} autoFocus={!criterion} placeholder="e.g. Empirical public outcomes" onChange={e => setName(e.target.value)} required />
    {criterion && <><label htmlFor="current-instruction">Current instruction <span className="muted">v{revision?.version}</span></label><textarea id="current-instruction" readOnly value={revision?.instruction} /></>}
    <label htmlFor="criterion-instruction">{criterion ? 'New instruction' : 'Instruction'}</label>
    <textarea id="criterion-instruction" maxLength={20000} placeholder="Describe when the criterion meets, maybe meets, or fails…" value={instruction} onChange={e => setInstruction(e.target.value)} required={!criterion} />
    {error && <p className="error-text" role="alert">{error}</p>}
    <div className="actions"><Button primary type="submit" disabled={!name.trim() || !effectiveInstruction || !changed}>{saving ? 'Saving…' : criterion ? 'Save new version' : 'Save criterion'}</Button><Button type="button" onClick={onCancel}>Cancel</Button></div>
    </fieldset>
  </form>;
}

function CriterionHistory({ criterion, onEdit, runs }: { criterion: Criterion; onEdit: () => void; runs: PreviewRun[] }) {
  const t = useTerms();
  return <><div className="history-title"><h2>{current(criterion).name}</h2><Button onClick={onEdit}><Pencil size={14} />Edit</Button></div><p className="muted">Instruction history</p>{[...criterion.revisions].reverse().map((r, i) => <details className="version" key={r.version} open={i === 0 ? true : undefined}>
    <summary><span>Version {r.version}</span>{i === 0 && <Badge>In use</Badge>}<ChevronDown size={14} /></summary>
    <div className="version-content">{r.created_at && <p className="muted">{new Date(r.created_at).toLocaleString()}</p>}<strong>{r.name}</strong><p>{r.instruction}</p><details className="performance"><summary>Performance</summary><p className="muted">{criterionCounts(runs, criterion.id, r.version).overrides} saved overrides across {criterionCounts(runs, criterion.id, r.version).reviewed} revealed comparisons using this version. Optional blind criterion judgments are saved with each {t.item}; criterion agreement is not calculated here.</p></details></div>
  </details>)}</>;
}
