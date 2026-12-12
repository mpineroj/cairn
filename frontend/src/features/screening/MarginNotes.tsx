import { createElement, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import type { MouseEvent } from 'react';
import type { ReactNode } from 'react';
import { Pencil, Sparkles, Trash2, X } from 'lucide-react';
import { current } from '../../types';
import type { Criterion, Discussion, DiscussionMessage } from '../../types';
import { useTerms } from '../../vocabulary';
import { AdaptiveReply } from './Conversation';
import { locate, markInParagraph, place, segments, threads } from './annotations';
import type { Mark, Place } from './annotations';

interface Props {
  paragraphs: string[];
  html?: string;
  title: string;
  criteria: Criterion[];
  discussion: Discussion | null;
  pending: { content: string; quotes: string[]; criterion_ids: string[]; thread?: number; responseOnly?: boolean } | null;
  drafts: string[];
  commentsVisible: boolean;
  focusNote?: { number: number; nonce: number } | null;
  selectable: boolean;
  onSelect: (quote: string) => void;
  onClearDraft: (quote: string) => void;
  canReply?: boolean;
  onReply?: (thread: number, content: string) => Promise<boolean>;
  onDelete?: (thread: number) => void;
  onEdit?: (thread: number, content: string) => void;
  onAIResponse?: (thread: number) => Promise<boolean>;
}

type Turn = Pick<DiscussionMessage, 'role' | 'content' | 'points' | 'understand_reply' | 'quotes' | 'criterion_ids'> & { pending?: boolean };
interface Note { number: number; turns: Turn[]; anchors: Place[]; citations: { quote: string; place: Place }[]; proseMissing: boolean; awaiting: boolean }
type Point = { note: number; quote: string };
const located = (p: Place): p is Exclude<Place, string> => typeof p === 'object';
const NOTE_GAP = 10;

type Block = { tag: 'h1' | 'h2' | 'h3' | 'p' | 'li'; node: ChildNode; text: string; index: number };
type Part = Block | { tag: 'ul'; items: Block[] };

function visibleText(node: Node): string {
  if (node.nodeType === Node.TEXT_NODE) return node.textContent ?? '';
  if (!(node instanceof Element)) return '';
  if (node.tagName.toLowerCase() === 'br') return '\n';
  return Array.from(node.childNodes, visibleText).join('');
}

function formattedParts(html: string): Part[] {
  const body = new DOMParser().parseFromString(html, 'text/html').body;
  let index = 0;
  const block = (node: ChildNode, tag: Block['tag']): Block => ({ tag, node, text: visibleText(node), index: index++ });
  const parts: Part[] = [];
  for (const node of Array.from(body.childNodes)) {
    if (node instanceof Element) {
      const tag = node.tagName.toLowerCase();
      if (tag === 'ul') { parts.push({ tag: 'ul', items: Array.from(node.children).map(child => block(child, 'li')) }); continue; }
      if (tag === 'h1' || tag === 'h2' || tag === 'h3' || tag === 'p' || tag === 'li') { parts.push(block(node, tag)); continue; }
    }
    if (visibleText(node).trim()) parts.push(block(node, 'p'));
  }
  return parts;
}

// The debate lives on the resume_text: objections anchor to passages, and the model's cited passages are marked.
// Notes sit beside their first passage, stacking downward when they would overlap; unanchored notes lead.
export function AnnotatedResume({ paragraphs, html, title, criteria, discussion, pending, drafts, commentsVisible, focusNote, selectable, onSelect, onClearDraft, canReply, onReply, onDelete, onEdit, onAIResponse }: Props) {
  const terms = useTerms();
  const formatted = useMemo(() => html ? formattedParts(html) : null, [html]);
  const displayParagraphs = formatted ? formatted.flatMap(part => part.tag === 'ul' ? part.items.map(item => item.text) : [part.text]) : paragraphs;
  const [active, setActive] = useState<number | null>(null);
  // A bullet narrows the highlight to its own passage: hover previews it, click pins it.
  const [pinned, setPinned] = useState<Point | null>(null);
  const [hovered, setHovered] = useState<Point | null>(null);
  const point = hovered ?? pinned;
  const [shownDraft, setShownDraft] = useState<number | null>(null);
  const [tops, setTops] = useState<Record<number, number>>({});
  const [height, setHeight] = useState(0);
  const [, setWidth] = useState(0);
  const container = useRef<HTMLDivElement>(null);
  const hideDraft = useRef<ReturnType<typeof setTimeout>>(undefined);
  const [replying, setReplying] = useState<number | null>(null);
  const [reply, setReply] = useState('');
  const [editing, setEditing] = useState<number | null>(null);
  const [editDraft, setEditDraft] = useState('');
  const notes: Note[] = threads(discussion?.messages ?? []).map(({ number, messages }) => ({
    number, turns: messages, awaiting: false,
    anchors: messages.flatMap(m => m.role === 'reviewer' ? m.quotes ?? [] : []).map(q => place(displayParagraphs, title, q)),
    citations: messages.flatMap(m => m.role === 'model' ? m.quotes ?? [] : []).map(quote => ({ quote, place: place(displayParagraphs, title, quote) })),
    // Bulleted replies flag missing passages per point; older prose replies get one note-level warning.
    proseMissing: messages.some(m => m.role === 'model' && !m.points?.length && (m.quotes ?? []).some(q => place(displayParagraphs, title, q) === 'missing')),
  }));
  if (pending) {
    const turns: Turn[] = pending.responseOnly ? [{ role: 'model', content: 'Responding…', pending: true }]
      : [{ role: 'reviewer', content: pending.content, criterion_ids: pending.criterion_ids }, { role: 'model', content: 'Responding…', pending: true }];
    const target = notes.find(n => n.number === pending.thread);
    if (target) { target.turns = [...target.turns, ...turns]; target.awaiting = true; }
    else notes.push({ number: notes.length ? Math.max(...notes.map(n => n.number)) + 1 : 1, turns, awaiting: true,
      anchors: pending.quotes.map(q => place(displayParagraphs, title, q)), citations: [], proseMissing: false });
  }
  const draftPlaces = pending ? [] : drafts.map(q => place(displayParagraphs, title, q));
  const marks = (paragraph: number) => {
    const list: Mark[] = [];
    for (const n of commentsVisible ? notes : []) {
      for (const a of n.anchors) if (located(a)) { const range = markInParagraph(a, paragraph, displayParagraphs[paragraph].length); if (range) list.push({ ...range, note: n.number, kind: 'objection' }); }
      for (const c of n.citations) if (located(c.place)) { const range = markInParagraph(c.place, paragraph, displayParagraphs[paragraph].length); if (range) list.push({ ...range, note: n.number, kind: 'citation', quote: c.quote }); }
    }
    // Drafts use negative ids so they never collide with note numbers.
    draftPlaces.forEach((d, i) => { if (located(d)) { const range = markInParagraph(d, paragraph, displayParagraphs[paragraph].length); if (range) list.push({ ...range, note: -(i + 1), kind: 'draft' }); } });
    return list;
  };
  useLayoutEffect(() => {
    const root = container.current;
    if (!root) return;
    const origin = root.getBoundingClientRect().top;
    const desired = (n: Note) => {
      const anchors = [...root.querySelectorAll<HTMLElement>(`mark[data-anchor~="${n.number}"]`)].map(m => m.getBoundingClientRect().top - origin);
      return anchors.length ? Math.min(...anchors) : null;
    };
    const order = notes.map(n => ({ n, y: desired(n) })).sort((a, b) => (a.y ?? -1) - (b.y ?? -1) || a.n.number - b.n.number);
    const next: Record<number, number> = {};
    let bottom = 0;
    for (const { n, y } of order) {
      const top = Math.max(y ?? 0, bottom);
      next[n.number] = top;
      bottom = top + (root.querySelector<HTMLElement>(`[data-note="${n.number}"]`)?.offsetHeight ?? 0) + NOTE_GAP;
    }
    if (JSON.stringify(next) !== JSON.stringify(tops)) setTops(next);
    if (bottom !== height) setHeight(bottom);
  });
  useEffect(() => {
    if (!focusNote || !commentsVisible) return;
    setActive(focusNote.number);
    setPinned(null);
    setHovered(null);
    // Wait for the visible margin and its note positions to render before jumping.
    const frame = requestAnimationFrame(() => {
      const note = container.current?.querySelector<HTMLElement>(`[data-note="${focusNote.number}"]`);
      note?.focus({ preventScroll: true });
      note?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
    });
    return () => cancelAnimationFrame(frame);
  }, [focusNote, commentsVisible]);
  useEffect(() => {
    // Text reflows when the panel or window width changes, which moves every anchor.
    const root = container.current;
    if (!root || typeof ResizeObserver === 'undefined') return;
    const text = root.querySelector<HTMLElement>('.annotated-text');
    if (!text) return;
    const observer = new ResizeObserver(entries => setWidth(entries[0].contentRect.width));
    observer.observe(text);
    return () => observer.disconnect();
  }, []);
  function mouseUp(event: MouseEvent) {
    const target = event.target as Element;
    if (target.closest('button')) return;
    const selection = window.getSelection();
    if (!selection || selection.isCollapsed) {
      const mark = target.closest('mark[data-notes]');
      const owner = mark?.getAttribute('data-notes')?.split(' ').map(Number).find(n => n > 0);
      if (!target.closest('.note')) { setActive(owner ?? null); setPinned(null); }
      return;
    }
    selectPassage(container.current?.querySelector('.annotated-text') ?? null);
  }
  function selectPassage(root: Element | null) {
    if (!selectable || !root) return;
    const selection = window.getSelection();
    if (!selection || selection.isCollapsed) return;
    const text = selection.toString().trim();
    if (root.contains(selection.anchorNode) && root.contains(selection.focusNode) && text.length >= 3 && text.length <= 2000) {
      onSelect(text); selection.removeAllRanges();
    }
  }
  function showDraft(id: number | null) {
    clearTimeout(hideDraft.current);
    if (id === null) hideDraft.current = setTimeout(() => setShownDraft(null), 200); else setShownDraft(id);
  }
  async function sendReply(number: number) {
    const content = reply.trim();
    if (!content || !canReply) return;
    if (await onReply?.(number, content)) { setReply(''); setReplying(null); }
  }
  function jumpTo(number: number, quote?: string) {
    const marks = Array.from(container.current?.querySelectorAll<HTMLElement>('.annotated-text mark') ?? []);
    const target = marks.find(mark => mark.dataset.notes?.split(' ').includes(String(number)) &&
      (!quote || (mark.classList.contains('citation') && mark.dataset.quote === quote)));
    target?.scrollIntoView?.({ behavior: 'smooth', block: 'center' });
  }
  function renderMarkedText(text: string, blockMarks: Mark[], offset = 0): ReactNode[] {
    const local = blockMarks.filter(mark => mark.end > offset && mark.start < offset + text.length)
      .map(mark => ({ ...mark, start: Math.max(0, mark.start - offset), end: Math.min(text.length, mark.end - offset) }));
    return segments(text, local).map((s, j) => {
      if (!s.marks.length) return s.text;
      const kinds = [...new Set(s.marks.map(m => m.kind))];
      const lit = point ? s.marks.some(m => m.kind === 'citation' && m.note === point.note && m.quote === point.quote)
        : s.marks.some(m => m.note === active && m.kind !== 'draft');
      const draft = s.marks.find(m => m.kind === 'draft');
      const realEnds = s.endsHere.filter(m => blockMarks.some(original => original.note === m.note && original.kind === m.kind && original.end === offset + s.end));
      const draftEnd = realEnds.find(m => m.kind === 'draft');
      return <mark key={`${offset}-${j}`} className={`${kinds.join(' ')} ${lit ? 'lit' : ''}`}
        data-notes={s.marks.map(m => m.note).join(' ')} data-anchor={s.marks.filter(m => m.kind === 'objection').map(m => m.note).join(' ')}
        data-quote={s.marks.find(m => m.kind === 'citation')?.quote}
        data-end={realEnds.filter(m => m.note > 0).map(m => m.note).join(' ')}
        onMouseEnter={draft ? () => showDraft(draft.note) : undefined} onMouseLeave={draft ? () => showDraft(null) : undefined}
        onClick={draft ? () => showDraft(draft.note) : undefined}>
        {s.text}
        {draftEnd && shownDraft === draftEnd.note && <button type="button" className="draft-clear" aria-label="Clear selection"
          onMouseEnter={() => showDraft(draftEnd.note)} onMouseLeave={() => showDraft(null)}
          onClick={() => { onClearDraft(drafts[-draftEnd.note - 1]); setShownDraft(null); }}><X size={11} /></button>}
      </mark>;
    });
  }
  function renderBlock(block: Block): ReactNode {
    const blockMarks = marks(block.index);
    let offset = 0;
    const inline = (node: ChildNode, key: number): ReactNode => {
      if (node.nodeType === Node.TEXT_NODE) {
        const value = node.textContent ?? '';
        const start = offset;
        offset += value.length;
        return renderMarkedText(value, blockMarks, start);
      }
      if (!(node instanceof Element)) return null;
      const tag = node.tagName.toLowerCase();
      if (tag === 'br') { offset += 1; return <br key={key} />; }
      if (tag === 'strong' || tag === 'em') return createElement(tag, { key }, ...Array.from(node.childNodes, inline));
      const value = visibleText(node);
      const start = offset;
      offset += value.length;
      return renderMarkedText(value, blockMarks, start);
    };
    const children = block.node instanceof Element ? Array.from(block.node.childNodes, inline) : [inline(block.node, 0)];
    return createElement(block.tag, { key: block.index, 'data-paragraph': block.index, className: formatted ? undefined : 'prose' }, ...children);
  }
  const card = (n: Note) => <aside key={n.number} data-note={n.number} tabIndex={-1} style={{ top: tops[n.number] ?? 0 }}
    className={`note ${active === n.number ? 'active' : ''} ${n.awaiting ? 'pending' : ''}`} aria-label={`Note ${n.number}`}
    onClick={() => { setActive(active === n.number ? null : n.number); setPinned(null); jumpTo(n.number); }}>
    <div className="note-number">{n.number}</div>
    <div className="note-body">
      {!n.anchors.some(located) && <div className="note-unanchored">Not tied to a passage</div>}
      {n.turns.map((t, i) => <div key={i} className="note-turn">
        <div className="message-author">{t.role === 'reviewer' ? 'You' : 'Model'}</div>
        {!!t.criterion_ids?.length && <div className="note-rubrics">{t.criterion_ids.map(id => criteria.find(c => c.id === id)).filter((c): c is Criterion => !!c).map(c => <span className="note-rubric-chip" key={c.id} title={current(c).name} aria-label={`Criterion ${criteria.indexOf(c) + 1}: ${current(c).name}`}>Criterion {criteria.indexOf(c) + 1}</span>)}</div>}
        {t.understand_reply ? <div onClick={e => e.stopPropagation()}><AdaptiveReply reply={t.understand_reply}
          onCitation={quote => { setActive(n.number); setPinned({ note: n.number, quote }); jumpTo(n.number, quote); }}
          onCitationHover={quote => setHovered(quote ? { note: n.number, quote } : null)} /></div>
        : t.points?.length ? <ul className="note-points">{t.points.map((p, k) => {
          const target = { note: n.number, quote: p.quote };
          const missing = p.quote && place(displayParagraphs, title, p.quote) === 'missing';
          const lit = !!p.quote && point?.note === n.number && point.quote === p.quote;
          return <li key={k} className={`${p.quote ? 'cited' : ''} ${lit ? 'lit' : ''}`}
            onMouseEnter={p.quote ? () => setHovered(target) : undefined} onMouseLeave={p.quote ? () => setHovered(null) : undefined}
            onClick={e => { e.stopPropagation(); setActive(n.number); setPinned(p.quote ? lit && pinned ? null : target : null); jumpTo(n.number, p.quote || undefined); }}>
            {p.claim}{missing && <span className="point-missing"> · passage not in the {formatted ? 'formatted resume' : terms.kind === 'evidence' ? terms.source : 'resume'}</span>}
          </li>;
        })}</ul> : editing === n.number && i === 0 && t.role === 'reviewer' ? <form className="note-reply note-edit" onClick={e => e.stopPropagation()} onSubmit={e => { e.preventDefault(); const content = editDraft.trim(); if (content) { onEdit?.(n.number, content); setEditing(null); } }}>
          <label htmlFor={`edit-note-${n.number}`}>Edit comment {n.number}</label>
          <textarea id={`edit-note-${n.number}`} autoFocus maxLength={4000} value={editDraft} onChange={e => setEditDraft(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); const content = editDraft.trim(); if (content) { onEdit?.(n.number, content); setEditing(null); } } }} />
          <div className="note-reply-actions"><button type="button" className="link-button" onClick={() => setEditing(null)}>Cancel</button><button type="submit" className="button primary" disabled={!editDraft.trim()}>Save</button></div>
        </form> : <p className={t.pending ? 'muted' : ''} onClick={t.role === 'model' ? e => {
          e.stopPropagation(); setActive(n.number);
          const quote = t.quotes?.find(q => place(displayParagraphs, title, q) !== 'missing');
          if (quote) setPinned({ note: n.number, quote });
          jumpTo(n.number, quote);
        } : undefined}>{t.content}</p>}
      </div>)}
      {n.proseMissing && <div className="note-warning">Cites text that is not in the {formatted ? 'formatted resume' : terms.kind === 'evidence' ? terms.source : 'resume'}.</div>}
      {(onEdit || onDelete) && <div className="note-actions">
        {onEdit && <button type="button" className="note-action-button" aria-label={`Edit comment ${n.number}`} title="Edit comment" onClick={e => { e.stopPropagation(); setEditing(n.number); setEditDraft(n.turns.find(turn => turn.role === 'reviewer')?.content ?? ''); }}><Pencil size={14} aria-hidden="true" /></button>}
        {onDelete && <button type="button" className="note-action-button" aria-label={`Remove comment ${n.number}`} title="Remove comment" onClick={e => { e.stopPropagation(); onDelete(n.number); }}><Trash2 size={14} aria-hidden="true" /></button>}
      </div>}
      {onAIResponse && !n.awaiting && !n.turns.some(turn => turn.role === 'model') &&
        <button type="button" className="link-button note-reply-button note-second-opinion" onClick={e => { e.stopPropagation(); void onAIResponse(n.number); }}><Sparkles size={13} aria-hidden="true" />Get Second Opinion?</button>}
      {replying === n.number
        ? <form className="note-reply" onClick={e => e.stopPropagation()} onSubmit={e => { e.preventDefault(); void sendReply(n.number); }}>
          <label htmlFor={`reply-${n.number}`}>Reply to note {n.number}</label>
          <textarea id={`reply-${n.number}`} autoFocus disabled={!canReply} maxLength={4000} value={reply} onChange={e => setReply(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); void sendReply(n.number); } }} />
          <div className="note-reply-actions"><button type="button" className="link-button" onClick={() => { setReplying(null); setReply(''); }}>Cancel</button>
            <button type="submit" className="button primary" disabled={!canReply || !reply.trim()}>Send</button></div>
        </form>
        : canReply && !n.awaiting && n.turns.some(turn => turn.role === 'model') && <button type="button" className="link-button note-reply-button"
          onClick={e => { e.stopPropagation(); setReplying(n.number); setReply(''); }}>Reply</button>}
    </div>
  </aside>;
  return <><div ref={container} className={`annotated ${selectable ? 'selectable' : ''} ${notes.length ? '' : 'selection-only'} ${commentsVisible ? '' : 'comments-hidden'}${focusNote ? ' focusing-note' : ''}`} onMouseUp={mouseUp}>
    <div className={`annotated-text ${formatted ? 'resume-document' : ''}`}>
      {formatted ? formatted.map(part => part.tag === 'ul' ? <ul key={`list-${part.items[0]?.index}`}>{part.items.map(renderBlock)}</ul> : renderBlock(part))
        : paragraphs.map((text, i) => <p className="prose" data-paragraph={i} key={i}>{renderMarkedText(text, marks(i))}</p>)}
    </div>
    <div className="margin" style={{ minHeight: commentsVisible ? height : 0 }} aria-hidden={!commentsVisible} inert={!commentsVisible}>{notes.map(card)}</div>
  </div>{formatted && <details className="resume-full-text"><summary>View complete extracted text</summary><pre onMouseUp={event => selectPassage(event.currentTarget)}>{renderMarkedText(paragraphs.join('\n\n'), drafts.flatMap((quote, index) => {
    const range = locate(paragraphs.join('\n\n'), quote);
    return range ? [{ start: range[0], end: range[1], note: -(index + 1), kind: 'draft' as const }] : [];
  }))}</pre></details>}</>;
}
