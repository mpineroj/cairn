import { useEffect, useRef, useState } from 'react';
import { Bot, Settings2, SquareTerminal, UserRound, Wrench } from 'lucide-react';
import type { TrajectoryStep, Discussion, Criterion } from '../../types';
import { current } from '../../types';
import { AdaptiveReply } from './Conversation';
import { threads } from './annotations';
import { textQuoteRanges } from './modelSelection';
import { locateCitation } from './annotations';
import { showSourceHighlight } from './sourceHighlight';
import './TrajectoryReader.css';

export function splitStepQuote(quote: string): { step: number; text: string } | null {
  const match = /^\[Step ([1-9]\d*)\] ([\s\S]+)$/.exec(quote);
  return match ? { step: Number(match[1]), text: match[2] } : null;
}

type StepKind = 'system' | 'user' | 'agent' | 'tool-call' | 'tool-result';

function isFirstUserPrompt(step: TrajectoryStep, firstStepId: number | undefined) {
  return step.id === firstStepId && step.role === 'user';
}

function stepKind(step: TrajectoryStep, firstStepId: number | undefined): StepKind {
  if (isFirstUserPrompt(step, firstStepId)) return 'system';
  if (step.role === 'tool' || (step.role === 'user' && /^<[^>\n]*-output>/i.test(step.content))) return 'tool-result';
  if (step.role === 'system') return 'system';
  if (step.role === 'user') return 'user';
  if (step.role === 'assistant' && (step.tool || /<(?:bash|python)>/i.test(step.content))) return 'tool-call';
  return 'agent';
}

function stepLabel(step: TrajectoryStep, firstStepId: number | undefined) {
  if (isFirstUserPrompt(step, firstStepId)) return 'System prompt';
  return stepKind(step, firstStepId) === 'tool-result' ? 'Tool result' : step.role;
}

const stepIcons = { system: Settings2, user: UserRound, agent: Bot,
  'tool-call': Wrench, 'tool-result': SquareTerminal };

function KindIcon({ step, firstStepId }: { step: TrajectoryStep; firstStepId: number | undefined }) {
  const kind = stepKind(step, firstStepId);
  const Icon = stepIcons[kind];
  return <span className="trajectory-kind-icon" data-kind={kind} aria-hidden="true"><Icon size={15} strokeWidth={1.9} /></span>;
}

interface Props {
  title: string;
  steps: TrajectoryStep[];
  selectable?: boolean;
  onSelect?: (quote: string) => void;
  drafts?: string[];
  criteria?: Criterion[];
  discussion?: Discussion | null;
  pending?: { content: string; quotes: string[]; thread?: number; responseOnly?: boolean } | null;
  commentsVisible?: boolean;
  focusNote?: { number: number; nonce: number } | null;
  citationTarget?: { quote: string; source: 'reviewer' | 'model'; nonce: number } | null;
  onCitation?: (quote: string, source?: 'reviewer' | 'model') => void;
  onEdit?: (thread: number, content: string) => void;
  onDelete?: (thread: number) => void;
  canReply?: boolean;
  onReply?: (thread: number, content: string) => Promise<boolean>;
  onAIResponse?: (thread: number) => Promise<boolean>;
}

export function TrajectoryReader({ title, steps, selectable = false, onSelect, drafts = [], criteria = [], discussion,
  pending, commentsVisible = true, focusNote, citationTarget, onCitation, onEdit, onDelete, canReply, onReply, onAIResponse }: Props) {
  const root = useRef<HTMLDivElement>(null);
  const [query, setQuery] = useState('');
  const [role, setRole] = useState('all');
  const [view, setView] = useState<'transcript' | 'overview'>('transcript');
  const [selectedId, setSelectedId] = useState(steps.find(step => step.role !== 'system')?.id ?? steps[0]?.id);
  const [expanded, setExpanded] = useState<Set<number>>(() => new Set(steps.slice(0, 4).map(step => step.id)));
  const [replying, setReplying] = useState<number | null>(null);
  const [reply, setReply] = useState('');
  const [editing, setEditing] = useState<number | null>(null);
  const [editText, setEditText] = useState('');
  const firstStepId = steps[0]?.id;
  const displayRole = (step: TrajectoryStep) => isFirstUserPrompt(step, firstStepId) ? 'System prompt' : step.role;
  const roles = [...new Set(steps.map(displayRole))];
  const matches = steps.filter(step => (role === 'all' || role === displayRole(step)) &&
    (!query.trim() || `${stepLabel(step, firstStepId)} ${step.tool ?? ''} ${step.content}`.toLowerCase().includes(query.trim().toLowerCase())));
  const selectedStep = matches.find(step => step.id === selectedId) ?? matches[0];
  const notes = threads(discussion?.messages ?? []);
  const stepForNote = (messages: typeof notes[number]['messages']) => messages.flatMap(message => message.quotes ?? [])
    .map(splitStepQuote).find(Boolean)?.step ?? null;
  useEffect(() => {
    setSelectedId(steps.find(step => step.role !== 'system')?.id ?? steps[0]?.id);
    setExpanded(new Set(steps.slice(0, 4).map(step => step.id)));
  }, [steps]);
  function openStep(id: number) { setExpanded(previous => new Set(previous).add(id)); }
  function toggleStep(id: number) { setExpanded(previous => { const next = new Set(previous); next.has(id) ? next.delete(id) : next.add(id); return next; }); }
  function selectPassage(step: TrajectoryStep) {
    if (!selectable || !onSelect) return;
    const selection = window.getSelection();
    const body = root.current?.querySelector(`[data-trajectory-step="${step.id}"] .trajectory-step-body`);
    if (!selection || selection.isCollapsed || !body?.contains(selection.anchorNode) || !body.contains(selection.focusNode)) return;
    const text = selection.toString().trim();
    if (text.length >= 3 && text.length <= 2000) {
      onSelect(`[Step ${step.id}] ${text}`);
      selection.removeAllRanges();
    }
  }
  useEffect(() => {
    if (!citationTarget) return;
    const parsed = splitStepQuote(citationTarget.quote);
    if (!parsed || !steps.some(step => step.id === parsed.step)) return;
    setQuery(''); setRole('all'); setSelectedId(parsed.step); openStep(parsed.step);
    const frame = requestAnimationFrame(() => {
      const card = root.current?.querySelector<HTMLElement>(`[data-trajectory-step="${parsed.step}"]`);
      const body = card?.querySelector<HTMLElement>('.trajectory-step-body');
      if (!body) return;
      const ranges = textQuoteRanges(body, [parsed.text], locateCitation);
      if (ranges.length) showSourceHighlight(citationTarget.source === 'reviewer' ? 'reviewer-citation' : 'model-citation', ranges);
      card?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
    });
    return () => cancelAnimationFrame(frame);
  }, [citationTarget, steps]);
  useEffect(() => {
    if (!focusNote || !commentsVisible) return;
    const note = notes.find(item => item.number === focusNote.number);
    const target = note && stepForNote(note.messages);
    if (target) { setQuery(''); setRole('all'); setSelectedId(target); openStep(target); }
    const frame = requestAnimationFrame(() => root.current?.querySelector<HTMLElement>(`[data-trajectory-note="${focusNote.number}"]`)
      ?.scrollIntoView?.({ behavior: 'smooth', block: 'center' }));
    return () => cancelAnimationFrame(frame);
  }, [focusNote, commentsVisible]);
  async function sendReply(number: number) {
    if (!reply.trim() || !canReply) return;
    if (await onReply?.(number, reply.trim())) { setReply(''); setReplying(null); }
  }
  function noteCard(note: typeof notes[number]) {
    const turns = [...note.messages];
    if (pending?.thread === note.number) turns.push({ id: -1, role: 'model', content: 'Responding…' });
    return <aside key={note.number} data-trajectory-note={note.number} className="trajectory-note" aria-label={`Note ${note.number}`}>
      <strong>Comment {note.number}</strong>
      {turns.map((turn, index) => <div key={`${turn.id}-${index}`} className="trajectory-note-turn">
        <span>{turn.role === 'reviewer' ? 'You' : 'Model'}</span>
        {!!turn.criterion_ids?.length && <small>{turn.criterion_ids.map(id => criteria.find(criterion => criterion.id === id)).filter(Boolean).map(criterion => current(criterion!).name).join(' · ')}</small>}
        {editing === note.number && index === 0 && turn.role === 'reviewer' ? <form onSubmit={event => { event.preventDefault(); if (editText.trim()) { onEdit?.(note.number, editText.trim()); setEditing(null); } }}>
          <label htmlFor={`trajectory-edit-${note.number}`}>Edit comment</label><textarea id={`trajectory-edit-${note.number}`} value={editText} maxLength={4000} onChange={event => setEditText(event.target.value)} />
          <button type="button" onClick={() => setEditing(null)}>Cancel</button><button type="submit">Save</button>
        </form> : turn.understand_reply ? <AdaptiveReply reply={turn.understand_reply} onCitation={quote => onCitation?.(quote)} /> : <p>{turn.content}</p>}
      </div>)}
      {(onEdit || onDelete) && <div className="trajectory-note-actions">{onEdit && <button type="button" onClick={() => { setEditing(note.number); setEditText(note.messages[0]?.content ?? ''); }}>Edit</button>}{onDelete && <button type="button" onClick={() => onDelete(note.number)}>Remove</button>}</div>}
      {onAIResponse && !turns.some(turn => turn.role === 'model') && <button type="button" onClick={() => void onAIResponse(note.number)}>Get Second Opinion?</button>}
      {replying === note.number ? <form onSubmit={event => { event.preventDefault(); void sendReply(note.number); }}><label htmlFor={`trajectory-reply-${note.number}`}>Reply</label><textarea id={`trajectory-reply-${note.number}`} value={reply} maxLength={4000} onChange={event => setReply(event.target.value)} /><button type="button" onClick={() => setReplying(null)}>Cancel</button><button type="submit" disabled={!reply.trim()}>Send</button></form>
        : canReply && turns.some(turn => turn.role === 'model') && <button type="button" onClick={() => setReplying(note.number)}>Reply</button>}
    </aside>;
  }
  return <div className="trajectory-reader" ref={root}>
    <div className="trajectory-controls"><div><strong>{title}</strong><span>{steps.length} steps</span></div>
      <div className="trajectory-view-toggle" role="group" aria-label="Trajectory view">
        <button type="button" aria-pressed={view === 'overview'} onClick={() => setView('overview')}>Overview</button>
        <button type="button" aria-pressed={view === 'transcript'} onClick={() => { if (selectedStep) openStep(selectedStep.id); setView('transcript'); }}>Transcript</button>
      </div>
      <div className="trajectory-controls-row"><label htmlFor="trajectory-search">Search steps</label><input id="trajectory-search" type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="Find actions or text" />
        <label htmlFor="trajectory-role">Role</label><select id="trajectory-role" value={role} onChange={event => setRole(event.target.value)}><option value="all">All roles</option>{roles.map(value => <option key={value} value={value}>{value}</option>)}</select></div>
      <div className="trajectory-controls-row"><span>{matches.length} shown</span>{view === 'transcript' && <><button type="button" onClick={() => setExpanded(new Set(steps.map(step => step.id)))}>Expand all</button><button type="button" onClick={() => setExpanded(new Set())}>Collapse all</button></>}</div>
    </div>
    {view === 'transcript' && <nav className="trajectory-index" aria-label="Trajectory steps">{steps.map(step => <button key={step.id} type="button" title={`Step ${step.id}: ${stepLabel(step, firstStepId)}`} onClick={() => { setQuery(''); setRole('all'); setSelectedId(step.id); openStep(step.id); requestAnimationFrame(() => root.current?.querySelector(`[data-trajectory-step="${step.id}"]`)?.scrollIntoView?.({ behavior: 'smooth', block: 'center' })); }}>{step.id}</button>)}</nav>}
    {commentsVisible && notes.filter(note => stepForNote(note.messages) === null).map(noteCard)}
    {view === 'overview' && matches.length > 0 && selectedStep && <div className="trajectory-overview">
      <nav className="trajectory-overview-list" aria-label="Trajectory overview">
        {matches.map(step => {
          const stepNotes = notes.filter(note => stepForNote(note.messages) === step.id).length;
          const draftCount = drafts.filter(quote => splitStepQuote(quote)?.step === step.id).length;
          const toolResult = stepKind(step, firstStepId) === 'tool-result';
          return <button key={step.id} type="button" className={`trajectory-overview-item${step.id === selectedStep.id ? ' selected' : ''}${toolResult ? ' tool-result' : ''}`}
            aria-label={`Step ${step.id}: ${stepLabel(step, firstStepId)}${step.tool ? ` · ${step.tool}` : ''}`}
            aria-current={step.id === selectedStep.id ? 'step' : undefined} onClick={() => setSelectedId(step.id)}>
            <span className="trajectory-overview-line"><span className="trajectory-step-number">{step.id}</span><KindIcon step={step} firstStepId={firstStepId} /><strong>{stepLabel(step, firstStepId)}</strong>{step.tool && <span className="trajectory-tool">{step.tool}</span>}</span>
            <span className="trajectory-overview-preview">{step.content.replace(/\s+/g, ' ').slice(0, 140)}</span>
            {(stepNotes > 0 || draftCount > 0) && <span className="trajectory-overview-counts">{stepNotes > 0 && `${stepNotes} comment${stepNotes === 1 ? '' : 's'}`}{stepNotes > 0 && draftCount > 0 && ' · '}{draftCount > 0 && `${draftCount} selected`}</span>}
          </button>;
        })}
      </nav>
      <section className="trajectory-overview-detail" data-trajectory-step={selectedStep.id} aria-label={`Step ${selectedStep.id} detail`}>
        <div className="trajectory-overview-detail-heading"><span className="trajectory-step-number">{selectedStep.id}</span><KindIcon step={selectedStep} firstStepId={firstStepId} /><strong>{stepLabel(selectedStep, firstStepId)}</strong>{selectedStep.tool && <span className="trajectory-tool">{selectedStep.tool}</span>}</div>
        <pre className="trajectory-step-body" onMouseUp={() => selectPassage(selectedStep)}>{selectedStep.content}</pre>
        {drafts.some(quote => splitStepQuote(quote)?.step === selectedStep.id) && <div className="trajectory-step-selected">{drafts.filter(quote => splitStepQuote(quote)?.step === selectedStep.id).length} selected passage(s)</div>}
        {commentsVisible && notes.filter(note => stepForNote(note.messages) === selectedStep.id).map(noteCard)}
      </section>
    </div>}
    {view === 'transcript' && matches.map(step => {
      const open = expanded.has(step.id) || !!query.trim();
      const stepNotes = notes.filter(note => stepForNote(note.messages) === step.id);
      const draftCount = drafts.filter(quote => splitStepQuote(quote)?.step === step.id).length;
      return <section key={step.id} className="trajectory-step" data-trajectory-step={step.id}>
        <button type="button" className="trajectory-step-heading" aria-expanded={open} onClick={() => { setSelectedId(step.id); toggleStep(step.id); }}><span className="trajectory-step-number">{step.id}</span><KindIcon step={step} firstStepId={firstStepId} /><strong>{stepLabel(step, firstStepId)}</strong>{step.tool && <span className="trajectory-tool">{step.tool}</span>}<span className="trajectory-step-preview">{open ? '' : step.content.slice(0, 100)}</span><span aria-hidden="true">{open ? '−' : '+'}</span></button>
        {open && <><pre className="trajectory-step-body" onMouseUp={() => selectPassage(step)}>{step.content}</pre>{draftCount > 0 && <div className="trajectory-step-selected">{draftCount} selected passage{draftCount === 1 ? '' : 's'}</div>}{commentsVisible && stepNotes.map(noteCard)}</>}
      </section>;
    })}
    {!matches.length && <p className="trajectory-empty">No steps match these filters.</p>}
  </div>;
}
