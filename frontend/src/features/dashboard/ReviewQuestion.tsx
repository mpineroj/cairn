import { useRef, useState, type ReactNode } from 'react';
import { Check, Pencil, Sparkles, Trash2 } from 'lucide-react';
import { QuestionDialog } from './QuestionDialog';
import { api } from '../../api';
import type { CriteriaProposal } from '../../api';
import { Button } from '../../components/ui';
import type { Criterion, Session } from '../../types';

type Props = { workspace: NonNullable<Session['workspace']>; hasCriteria: boolean; children?: ReactNode;
  openDraftSidebar?: () => void; closeDraftSidebar?: () => void;
  renderDraftSidebar?: (sidebar: ReactNode) => ReactNode;
  onSaved: (workspace: NonNullable<Session['workspace']>) => void; onCriteria: (criteria: Criterion[]) => void };

export function ReviewQuestion({ workspace, hasCriteria, onSaved, onCriteria, children, openDraftSidebar, closeDraftSidebar, renderDraftSidebar = sidebar => sidebar }: Props) {
  const question = workspace.review_question ?? '';
  const [editing, setEditing] = useState(!question);
  const [questionChanged, setQuestionChanged] = useState(false);
  const [useOwnCriteria, setUseOwnCriteria] = useState(false);
  const [proposal, setProposal] = useState<CriteriaProposal | null>(null);
  const [dismissedNotes, setDismissedNotes] = useState<number[]>([]);
  const [rows, setRows] = useState<CriteriaProposal['criteria']>([]);
  const [editIndex, setEditIndex] = useState<number | null>(null);
  function showSidebar(index: number | null) {
    setEditIndex(index); openDraftSidebar?.();
  }
  function hideSidebar() {
    setEditIndex(null); closeDraftSidebar?.();
  }
  function clearDraft() {
    setProposal(null); setRows([]); setDismissedNotes([]); hideSidebar();
  }
  async function generateDraft(version: number) {
    const result = await api.draftCriteria(version);
    setProposal(result); setRows(result.criteria); setDismissedNotes([]); showSidebar(null);
  }
  const editedRow = editIndex === null ? undefined : rows[editIndex];
  const [busy, setBusy] = useState('');
  const busyRef = useRef(false);
  const [error, setError] = useState('');
  async function action(label: string, work: () => Promise<void>) {
    if (busyRef.current) return;
    busyRef.current = true; setBusy(label); setError('');
    try { await work(); } catch (e) { setError((e as Error).message); }
    finally { busyRef.current = false; setBusy(''); }
  }

  return <><section className="review-question" aria-label="Review question">
    <div className="review-question-heading"><h2>Review question</h2>{question && <button type="button" className="question-edit" disabled={!!busy} aria-label="Edit question" onClick={() => setEditing(true)}><Pencil size={14} />Edit</button>}</div>
    {question ? <p className="saved-question">{question}</p> : <Button onClick={() => setEditing(true)}>Enter review question</Button>}
    {editing && <QuestionDialog kind={workspace.kind} initial={question} confirmChange={!!question} hasCriteria={hasCriteria} submitLabel="Save question" onClose={() => setEditing(false)}
      onSubmit={async text => {
        const saved = await api.saveQuestion(text, workspace.question_version ?? 0);
        if (text !== question) { setQuestionChanged(hasCriteria); setUseOwnCriteria(false); }
        onSaved(saved); setEditing(false); clearDraft();
        // Saving a question never spends AI usage; drafting is an explicit action.
      }} />}
    {question && !editing && !useOwnCriteria && (!hasCriteria || questionChanged || !!proposal) && <div className="question-draft-entry">
      <Button primary={!proposal} title="Generate an editable proposal with AI" disabled={!!busy} onClick={() => void action('Drafting criteria…', async () => {
        await generateDraft(workspace.question_version ?? 0);
      })}><Sparkles size={14} />{busy === 'Drafting criteria…' ? busy : proposal ? 'Generate another draft' : 'Draft criteria from this question'}</Button>
    </div>}
    {error && <p className="error-text" role="alert">{error}</p>}
  </section>
    <section className="rubric-card" aria-label="Active criteria">
    {proposal ? <form className="criteria-proposal" aria-label="Proposed criteria" onSubmit={e => { e.preventDefault(); void action('Saving criteria…', async () => {
      const result = await api.acceptCriteria(proposal.id, rows); onCriteria(result.criteria); setQuestionChanged(false); clearDraft();
    }); }}>
      <div className="proposal-heading"><h3>Draft criteria</h3><p>Each criterion you keep is required for inclusion. Using this draft replaces the active criteria.</p></div>
      <fieldset disabled={!!busy}>{rows.map((row, index) => <div className="criterion-row draft-criterion-row" key={index}>
        <div className="criterion-summary">
          <strong>{row.name}</strong>
          <span className="instruction-label">Instruction</span><span className="instruction">{row.instruction}</span>
        </div>
        <div className="row-actions">
          <Button type="button" aria-label={`Edit criterion ${index + 1}`} onClick={() => showSidebar(index)}><Pencil size={14} />Edit</Button>
          <Button type="button" className="trash-action" title="Remove criterion" aria-label={`Remove criterion ${index + 1}`}
            onClick={() => { setRows(all => all.filter((_, i) => i !== index)); setEditIndex(current => current === null || current === index ? null : current > index ? current - 1 : current); }}><Trash2 size={16} aria-hidden="true" /></Button>
        </div>
      </div>)}</fieldset>
      {!rows.length && <p className="draft-empty">No criteria left in this draft. Generate another draft or choose “I’ll use my own” to add a criterion yourself.</p>}
      <div className="card-footer row-actions"><Button primary type="submit" disabled={!!busy || !rows.length || rows.some(r => !r.name.trim() || !r.instruction.trim())}>{busy === 'Saving criteria…' ? busy : 'Use these criteria'}</Button><Button type="button" disabled={!!busy} onClick={() => { clearDraft(); setUseOwnCriteria(true); setQuestionChanged(false); setError(''); }}>I’ll use my own</Button></div>
    </form> : children}
    </section>
    {proposal && renderDraftSidebar(
      <aside className="detail-panel" aria-label="Draft criterion details">
        <div className="panel-heading"><span>{editedRow ? 'Edit draft criterion' : 'Scope notes'}</span></div>
        <div className="panel-content">
          {editedRow && editIndex !== null && <fieldset className="editor-fields draft-sidebar-fields" disabled={!!busy}>
            <label htmlFor="draft-name">Name</label>
            <input key={editIndex} id="draft-name" aria-label={`Criterion ${editIndex + 1}`} autoFocus maxLength={200} value={editedRow.name}
              onChange={e => setRows(all => all.map((r, i) => i === editIndex ? { ...r, name: e.target.value } : r))} />
            <label htmlFor="draft-instruction">Instruction</label>
            <textarea id="draft-instruction" aria-label={`Draft instruction ${editIndex + 1}`} maxLength={20000} value={editedRow.instruction}
              onChange={e => setRows(all => all.map((r, i) => i === editIndex ? { ...r, instruction: e.target.value } : r))} />
            <div className="actions"><Button disabled={!editedRow.name.trim() || !editedRow.instruction.trim()} onClick={() => showSidebar(null)}>Done</Button></div>
          </fieldset>}
          <section className="draft-scope-note" aria-label="Generated scope notes">
            {editedRow && <h3>Scope notes</h3>}
            {proposal.scope_notes.map((note, index) => !dismissedNotes.includes(index) && <div className="scope-note-card" key={index}>
              <p>{note}</p>
              <button type="button" className="scope-note-dismiss" title="Dismiss scope note" aria-label={`Dismiss scope note ${index + 1}`}
                onClick={() => setDismissedNotes(previous => [...previous, index])}><Check size={16} aria-hidden="true" /></button>
            </div>)}
            {proposal.scope_notes.length === 0 && <p>The generator supplied no scope notes for this draft.</p>}
            {proposal.scope_notes.length > 0 && dismissedNotes.length === proposal.scope_notes.length && <p className="muted">All scope notes dismissed.</p>}
          </section>
        </div>
      </aside>
    )}
  </>;
}
