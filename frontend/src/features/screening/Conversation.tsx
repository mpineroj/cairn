import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { MouseEvent, ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { ArrowLeft, ArrowRight, BrainCircuit, ChevronRight, Highlighter, Lightbulb, Pencil, RefreshCw, SearchCheck, Send, X } from 'lucide-react';
import { Badge, Button } from '../../components/ui';
import { answerLabel, current } from '../../types';
import { findModelQuoteSource, modelQuoteRanges, scrollToModelRange } from './modelSelection';
import { showSourceHighlight } from './sourceHighlight';
import { useTerms } from '../../vocabulary';
import { debateQuestions, demoCriteria, outcomeConcession } from '../../demoPresentation';
import type { ModelSourceJump, ModelSourceTarget } from './modelSelection';
import type { Answer, Criterion, CriterionExplanation, DebateMode, DebateOutcome, Discussion, DiscussionMessage, ModelCriterionResult, UnderstandResponse } from '../../types';

interface Props {
  variant: DebateMode | 'chat';
  criteria: Criterion[];
  output: (criterion: Criterion) => Partial<ModelCriterionResult>;
  onCitation: (quote: string, source?: 'reviewer' | 'model') => void;
  modelSourceJump?: ModelSourceJump | null;
  onModelSourceJump?: (target: ModelSourceTarget) => void;
  humanAnswers: Record<string, Answer>;
  finalJudgments: Record<string, Answer | ''>;
  onFinalJudgment: (criterionId: string, answer: Answer | '') => void;
  discussion: Discussion | null;
  busy: boolean;
  quotes: string[];
  modelQuotes?: string[];
  onModelQuotesChange?: (quotes: string[]) => void;
  pending: string | null;
  onClearQuote: (quote: string) => void;
  onSelectResumeText?: () => void;
  onSend: (content: string, criterionIds?: string[]) => Promise<boolean>;
  onFinish: (outcome: DebateOutcome) => Promise<boolean>;
  criterionDock?: HTMLDivElement | null;
  chatActionsDock?: HTMLDivElement | null;
  onCriterionDetailChange?: (open: boolean) => void;
  playDemoExchange?: boolean;
  demoReplayRequest?: number;
  onDemoPlayingChange?: (playing: boolean) => void;
  onDemoConcede?: (content: string, criterionId: string) => Promise<boolean>;
}

const OUTCOMES: { value: DebateOutcome; label: string; description: string }[] = [
  { value: 'reviewer_changed', label: 'I changed my mind', description: "The model's argument persuaded you." },
  { value: 'model_conceded', label: 'The model conceded', description: 'The model agreed the resume text contradicts its answer.' },
  { value: 'reconciled', label: 'Reconciled', description: 'You and the model reached a shared conclusion.' },
  { value: 'dissent', label: 'Dissent on record', description: 'Neither side moved. The disagreement stands.' },
];
const shortJustification = (rationale?: string) => {
  const words = rationale?.trim().split(/\s+/).filter(Boolean) ?? [];
  return words.length > 15 ? `${words.slice(0, 15).join(' ').replace(/[.,;:!?]+$/, '')}...` : rationale?.trim() || 'Not provided';
};
const MODEL_ATTACHMENT_HIGHLIGHT = 'model-attachment';
const MODEL_SOURCE_HIGHLIGHT = 'model-source';
const modelQuoteContext = (quotes: string[]) => quotes.length
  ? `Selected model response${quotes.length > 1 ? 's' : ''} (context for my question):\n${quotes.map(quote => `“${quote}”`).join('\n')}\n\nMy message:\n`
  : '';

function CitationButton({ quote, number, onCitation, onHover }: { quote: string; number: number; onCitation: (quote: string) => void; onHover?: (quote: string | null) => void }) {
  const t = useTerms();
  return <button type="button" className="criterion-citation" title={quote}
    aria-label={`Show cited ${t.source} passage ${number}: ${quote}`} onClick={() => onCitation(quote)} onMouseEnter={() => onHover?.(quote)} onMouseLeave={() => onHover?.(null)}>[{number}]</button>;
}

function CitedExplanation({ detail, onCitation }: { detail: CriterionExplanation; onCitation: (quote: string) => void }) {
  const t = useTerms();
  const allQuotes = [...detail.introduction.citations, ...detail.claims.map(claim => claim.quote), ...detail.synthesis.citations];
  const numbers = new Map([...new Set(allQuotes)].map((quote, index) => [quote, index + 1]));
  const refs = (citations: string[]) => citations.map(quote => <CitationButton key={quote} quote={quote} number={numbers.get(quote)!} onCitation={onCitation} />);
  return <div className="criterion-explanation" data-model-response aria-label={`Model explanation with ${t.source} citations`}>
    <p>{detail.introduction.text} {refs(detail.introduction.citations)}</p>
    <ul>{detail.claims.map((claim, index) => <li key={index}>{claim.text} {refs([claim.quote])}</li>)}</ul>
    <p>{detail.synthesis.text} {refs(detail.synthesis.citations)}</p>
  </div>;
}

export function AdaptiveReply({ reply, onCitation, onCitationHover }: { reply: UnderstandResponse; onCitation: (quote: string) => void; onCitationHover?: (quote: string | null) => void }) {
  const t = useTerms();
  const segments = [reply.response, reply.alternative, ...reply.questions, reply.next_step];
  const numbers = new Map([...new Set(segments.flatMap(segment => segment.citations))].map((quote, index) => [quote, index + 1]));
  const citations = (quotes: string[]) => quotes.map(quote => <CitationButton key={quote} quote={quote} number={numbers.get(quote)!} onCitation={onCitation} onHover={onCitationHover} />);
  return <div className="understand-reply" role="group" aria-label={`Model reply with ${t.source} citations`}>
    <p>{reply.response.text} {citations(reply.response.citations)}</p>
    {reply.alternative.text && <p>{reply.alternative.text} {citations(reply.alternative.citations)}</p>}
    {reply.questions.length > 0 && <div className="understand-questions"><strong data-selection-ignore>Worth asking</strong><ul>
      {reply.questions.map((question, index) => <li key={index}>{question.text} {citations(question.citations)}</li>)}
    </ul></div>}
    {reply.next_step.text && <p>{reply.next_step.text} {citations(reply.next_step.citations)}</p>}
  </div>;
}

function LegacyReply({ points, onCitation }: { points: { claim: string; quote: string }[]; onCitation: (quote: string) => void }) {
  const segment = (point: { claim: string; quote: string }) => ({ text: point.claim, citations: point.quote ? [point.quote] : [] });
  return <AdaptiveReply reply={{ kind: 'explanation', response: segment(points[0]), alternative: segment(points[2]),
    questions: [segment(points[1])], next_step: { text: '', citations: [] } }} onCitation={onCitation} />;
}

function reviewerContent(content: string) {
  // Existing saved messages encode model attachments in a labeled prefix.
  // Parse only that complete shape; keep ordinary reviewer prose untouched.
  const match = /^Selected model responses? \(context for my question\):\n([\s\S]*?)\n\nMy message:\n([\s\S]+)$/.exec(content);
  if (!match) return { text: content, snippets: [] as string[] };
  const lines = match[1].split('\n');
  if (!lines.every(line => line.startsWith('“') && line.endsWith('”') && line.length > 2)) return { text: content, snippets: [] as string[] };
  return { text: match[2], snippets: lines.map(line => line.slice(1, -1)) };
}

function modelReplyText(message: DiscussionMessage) {
  if (message.understand_reply) {
    const reply = message.understand_reply;
    return [reply.response.text, reply.alternative.text, ...reply.questions.map(question => question.text), reply.next_step.text]
      .filter(Boolean).join('\n');
  }
  if (message.points?.length === 3 && message.points.every(point => point.quote)) {
    return [message.points[0].claim, message.points[2].claim, message.points[1].claim].filter(Boolean).join('\n');
  }
  return message.content;
}

function ProgressiveModelText({ message, children }: { message: DiscussionMessage; children: ReactNode }) {
  const words = modelReplyText(message).match(/\S+\s*/g) ?? [];
  const [visible, setVisible] = useState(0);
  useEffect(() => {
    if (visible >= words.length) return;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
      setVisible(words.length);
      return;
    }
    const timeout = window.setTimeout(() => setVisible(count => Math.min(words.length, count + 1)),
      Math.max(18, Math.min(55, 2500 / Math.max(1, words.length))));
    return () => window.clearTimeout(timeout);
  }, [message.id, visible, words.length]);
  if (visible < words.length) return <p className="model-reply-typing" aria-busy="true">{words.slice(0, visible).join('')}</p>;
  return <>{children}</>;
}

function ChatMessage({ message, onCitation, onModelSource, pending = false, animate = false }: { message: DiscussionMessage; onCitation: Props['onCitation']; onModelSource: (quote: string, beforeMessageId: number) => void; pending?: boolean; animate?: boolean }) {
  const t = useTerms();
  if (message.role === 'reviewer') {
    const { text, snippets } = reviewerContent(message.content);
    const attachments = [...(message.quotes ?? []).map(quote => ({ quote, source: 'cv' })),
      ...snippets.map(quote => ({ quote, source: 'model' }))];
    return <li className={`message reviewer reviewer-envelope${pending ? ' pending' : ''}`}>
      {attachments.length > 0 && <div className="sent-attachments" role="group" aria-label="Attached passages">
        {attachments.map(({ quote, source }, index) => <button type="button" key={index} className={`sent-attachment ${source}`} title={quote} aria-label={`Show attached ${source === 'cv' ? `${t.source} passage` : 'model response'}: ${quote}`} onClick={() => source === 'cv' ? onCitation(quote, 'reviewer') : onModelSource(quote, message.id)}>
          {source === 'cv' && <span className="sent-attachment-source">{t.sourceLabel}</span>}<span className="sent-attachment-text">“{quote}”</span>
        </button>)}
      </div>}
      <div className="reviewer-message-bubble"><div className="message-author">You</div><p>{text}</p></div>
    </li>;
  }
  const reply = message.understand_reply ? <AdaptiveReply reply={message.understand_reply} onCitation={onCitation} />
    : message.points?.length === 3 && message.points.every(point => point.quote) ? <LegacyReply points={message.points} onCitation={onCitation} />
    : <>{!!message.quotes?.length && <div className="message-passages">{message.quotes.map((quote, number) => <blockquote key={quote}>[{number + 1}] “{quote}”</blockquote>)}</div>}<p>{message.content}</p></>;
  return <li className="message model" data-model-response data-model-message-id={message.id}>
    <div className="message-author">Model</div>
    {animate ? <ProgressiveModelText message={message}>{reply}</ProgressiveModelText> : reply}
  </li>;
}

function CriterionDock({ dock, children }: { dock?: HTMLDivElement | null; children: ReactNode }) {
  return dock ? createPortal(children, dock) : children;
}

// Rubric and Assistant share adaptive replies while keeping their visible histories separate.
// Margin ties second opinions to resume passages.
export function Conversation({ variant, criteria, output, onCitation, modelSourceJump, onModelSourceJump, humanAnswers, finalJudgments, onFinalJudgment, discussion, busy, quotes, modelQuotes, onModelQuotesChange, pending, onClearQuote, onSelectResumeText, onSend, onFinish, criterionDock, chatActionsDock, onCriterionDetailChange, playDemoExchange, demoReplayRequest, onDemoPlayingChange, onDemoConcede }: Props) {
  const t = useTerms();
  const [draft, setDraft] = useState('');
  const [localSourceJump, setLocalSourceJump] = useState<ModelSourceJump | null>(null);
  const sourceJump = modelSourceJump ?? localSourceJump;
  const [localModelQuotes, setLocalModelQuotes] = useState<string[]>([]);
  const [attachmentNotice, setAttachmentNotice] = useState('');
  const selectedModelQuotes = modelQuotes ?? localModelQuotes;
  const changeModelQuotes = onModelQuotesChange ?? setLocalModelQuotes;
  const modelContext = modelQuoteContext(selectedModelQuotes);
  const messageLimit = Math.max(0, 4000 - modelContext.length);
  const [selectionHint, setSelectionHint] = useState(false);
  const [selectedCriterionIds, setSelectedCriterionIds] = useState<string[]>([]);
  const [responseDrafts, setResponseDrafts] = useState<Record<string, string>>({});
  const [draftJudgment, setDraftJudgment] = useState<Answer | ''>('');
  const [choosing, setChoosing] = useState(false);
  const [outcome, setOutcome] = useState<DebateOutcome | null>(null);
  const [activeCriterion, setActiveCriterion] = useState<string | null>(null);
  const [demoReplay, setDemoReplay] = useState<{ id: string; phase: 'typing' | 'sending' | 'reply' | 'conceding' | 'conceded' | 'done' | 'error'; synthetic?: boolean; syntheticConcession?: boolean } | null>(null);
  const demoLatest = useRef({ discussion, onSend, onFinalJudgment, finalJudgments, onDemoPlayingChange, onDemoConcede });
  demoLatest.current = { discussion, onSend, onFinalJudgment, finalJudgments, onDemoPlayingChange, onDemoConcede };
  const handledDemoReplay = useRef(demoReplayRequest);
  useEffect(() => {
    if (!playDemoExchange || variant !== 'conversation' || !activeCriterion || !demoReplayRequest || demoReplayRequest === handledDemoReplay.current) { setDemoReplay(null); return; }
    handledDemoReplay.current = demoReplayRequest;
    const criterionIndex = demoCriteria.findIndex(([name]) => criteria.find(c => c.id === activeCriterion && current(c).name === name));
    if (criterionIndex < 0) return;
    const id = activeCriterion;
    const question = debateQuestions[criterionIndex];
    let cancelled = false;
    demoLatest.current.onDemoPlayingChange?.(true);
    const pause = (ms: number) => new Promise<void>(resolve => window.setTimeout(resolve, ms));
    async function play() {
      setDemoReplay({ id, phase: 'typing' });
      setDraftJudgment('');
      setResponseDrafts(previous => ({ ...previous, [id]: '' }));
      const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
      for (let n = reduced ? question.length : 0; n <= question.length; n += 2) {
        if (cancelled) return;
        setResponseDrafts(previous => ({ ...previous, [id]: question.slice(0, n) }));
        if (!reduced) await pause(35);
      }
      if (cancelled) return;
      setResponseDrafts(previous => ({ ...previous, [id]: question }));
      await pause(reduced ? 50 : 500);
      if (cancelled) return;
      setDemoReplay({ id, phase: 'sending' });
      setResponseDrafts(previous => ({ ...previous, [id]: '' }));
      const saved = demoLatest.current.discussion?.messages.some(m => m.role === 'reviewer' && m.content === question && m.criterion_ids?.includes(id));
      const synthetic = !saved && !!demoLatest.current.discussion?.finished_at;
      if (!saved) {
        if (!synthetic && !await demoLatest.current.onSend(question, [id])) {
          if (!cancelled) setDemoReplay({ id, phase: 'error' });
          if (!cancelled) demoLatest.current.onDemoPlayingChange?.(false);
          return;
        }
      }
      if (cancelled) return;
      await pause(reduced ? 50 : 600);
      if (cancelled) return;
      setDemoReplay({ id, phase: 'reply', synthetic });
      await pause(reduced ? 50 : 3500);
      if (cancelled) return;
      let syntheticConcession = false;
      if (criterionIndex === 0) {
        setDemoReplay({ id, phase: 'conceding', synthetic });
        for (let n = reduced ? outcomeConcession.length : 0; n <= outcomeConcession.length; n += 2) {
          if (cancelled) return;
          setResponseDrafts(previous => ({ ...previous, [id]: outcomeConcession.slice(0, n) }));
          if (!reduced) await pause(35);
        }
        if (cancelled) return;
        setResponseDrafts(previous => ({ ...previous, [id]: outcomeConcession }));
        await pause(reduced ? 50 : 500);
        if (cancelled) return;
        setResponseDrafts(previous => ({ ...previous, [id]: '' }));
        const concessionSaved = demoLatest.current.discussion?.messages.some(m => m.role === 'reviewer' && m.content === outcomeConcession && m.criterion_ids?.includes(id));
        syntheticConcession = !concessionSaved && !!demoLatest.current.discussion?.finished_at;
        if (!concessionSaved && !syntheticConcession && !await demoLatest.current.onDemoConcede?.(outcomeConcession, id)) {
          if (!cancelled) { setDemoReplay({ id, phase: 'error', synthetic }); demoLatest.current.onDemoPlayingChange?.(false); }
          return;
        }
        if (cancelled) return;
        setDemoReplay({ id, phase: 'conceded', synthetic, syntheticConcession });
        await pause(reduced ? 50 : 700);
        if (cancelled) return;
      }
      const answer = criterionIndex === 0 ? 'Yes' : demoLatest.current.finalJudgments[id] || (['Yes', 'Yes', 'No'] as const)[criterionIndex];
      setDraftJudgment(answer);
      demoLatest.current.onFinalJudgment(id, answer);
      setDemoReplay({ id, phase: 'done', synthetic, syntheticConcession });
      demoLatest.current.onDemoPlayingChange?.(false);
    }
    void play();
    return () => { cancelled = true; demoLatest.current.onDemoPlayingChange?.(false); };
  }, [activeCriterion, playDemoExchange, variant, demoReplayRequest]);
  const [reasonPrompt, setReasonPrompt] = useState<string | null>(null);
  const [reasonNudge, setReasonNudge] = useState<string | null>(null);
  const [marginComposerHeight, setMarginComposerHeight] = useState(0);
  const marginComposerRef = useRef<HTMLDivElement>(null);
  const criteriaRef = useRef<HTMLUListElement>(null);
  const conversationRef = useRef<HTMLDivElement>(null);
  const criterionThreadRef = useRef<HTMLOListElement>(null);
  const messages = (discussion?.messages ?? []).filter(message =>
    variant === 'chat' ? !message.criterion_ids?.length : variant !== 'conversation' || !!message.criterion_ids?.length);
  const seenMessageIds = useRef(new Set(messages.map(message => message.id)));
  const [animatedMessageIds, setAnimatedMessageIds] = useState<Set<number>>(new Set());
  useLayoutEffect(() => {
    const newlyReceived = messages.filter(message => message.role === 'model' && !seenMessageIds.current.has(message.id));
    messages.forEach(message => seenMessageIds.current.add(message.id));
    if (newlyReceived.length) setAnimatedMessageIds(previous => new Set([...previous, ...newlyReceived.map(message => message.id)]));
  }, [messages]);
  const finished = !!discussion?.finished_at;
  const recorded = OUTCOMES.find(o => o.value === discussion?.outcome);
  const chat = variant === 'chat';
  const end = useRef<HTMLLIElement>(null);
  const mounted = useRef(false);
  useEffect(() => {
    if (!mounted.current) { mounted.current = true; return; }
    end.current?.scrollIntoView?.({ block: 'nearest' });
  }, [messages.length, pending, choosing]);
  useLayoutEffect(() => {
    if (!activeCriterion) return;
    const scroller = criteriaRef.current?.closest('.comparison-scroll');
    if (scroller) scroller.scrollTop = scroller.scrollHeight - scroller.clientHeight;
  }, [activeCriterion, criterionDock, messages.length]);
  useEffect(() => { onCriterionDetailChange?.(!!activeCriterion); }, [activeCriterion, onCriterionDetailChange]);
  useEffect(() => {
    const detail = criterionThreadRef.current?.closest<HTMLElement>('.criterion-detail');
    if (activeCriterion && detail && !sourceJump) detail.scrollTop = detail.scrollHeight;
  }, [activeCriterion, messages.length, pending]);
  useEffect(() => {
    const element = marginComposerRef.current;
    if (!element) { setMarginComposerHeight(0); return; }
    const observer = new ResizeObserver(() => setMarginComposerHeight(element.getBoundingClientRect().height));
    observer.observe(element);
    return () => observer.disconnect();
  }, [variant, finished, choosing]);
  useLayoutEffect(() => {
    if (typeof CSS === 'undefined' || !('highlights' in CSS) || typeof Highlight === 'undefined') return;
    const root = conversationRef.current;
    const ranges = root ? modelQuoteRanges(root, selectedModelQuotes) : [];
    if (ranges.length) CSS.highlights.set(MODEL_ATTACHMENT_HIGHLIGHT, new Highlight(...ranges));
    else CSS.highlights.delete(MODEL_ATTACHMENT_HIGHLIGHT);
    return () => { CSS.highlights.delete(MODEL_ATTACHMENT_HIGHLIGHT); };
  }, [selectedModelQuotes, discussion, activeCriterion, choosing, output]);
  useEffect(() => {
    setReasonNudge(reasonPrompt);
    if (!reasonPrompt) return;
    const timer = window.setTimeout(() => setReasonNudge(null), 1000);
    return () => window.clearTimeout(timer);
  }, [reasonPrompt]);
  useLayoutEffect(() => {
    if (sourceJump?.criterionId && variant === 'conversation') {
      setActiveCriterion(sourceJump.criterionId);
      setDraftJudgment(finalJudgments[sourceJump.criterionId] || '');
    }
  }, [sourceJump]);
  useLayoutEffect(() => {
    if (!sourceJump || (sourceJump.criterionId && activeCriterion !== sourceJump.criterionId)) return;
    const root = conversationRef.current;
    if (!root) return;
    const response = Array.from(root.querySelectorAll<HTMLElement>('[data-model-response]')).find(element =>
      sourceJump.messageId != null ? element.dataset.modelMessageId === String(sourceJump.messageId)
        : element.closest('[data-model-criterion-id]')?.getAttribute('data-model-criterion-id') === sourceJump.criterionId);
    if (!response) return;
    const ranges = modelQuoteRanges(response, [sourceJump.quote]);
    if (!ranges.length) return;
    const clear = showSourceHighlight(MODEL_SOURCE_HIGHLIGHT, ranges);
    scrollToModelRange(ranges[0]);
    return clear;
  }, [sourceJump, activeCriterion, discussion, criterionDock, chatActionsDock]);
  function jumpToModel(quote: string, beforeMessageId: number) {
    const target = findModelQuoteSource(quote, discussion?.messages ?? [], criteria, output, beforeMessageId);
    if (!target) { setAttachmentNotice('The original model passage is no longer available in this review.'); return; }
    setAttachmentNotice('');
    if (onModelSourceJump) onModelSourceJump(target);
    else setLocalSourceJump(previous => ({ ...target, nonce: (previous?.nonce ?? 0) + 1 }));
  }
  async function send() {
    if (!draft.trim() || busy || pending !== null) return;
    const submittedDraft = draft;
    const content = modelContext + submittedDraft.trim();
    if (content.length > 4000) { setAttachmentNotice('Your message and attachments must fit within 4,000 characters.'); return; }
    setDraft('');
    if (await onSend(content, variant === 'margin' ? selectedCriterionIds : [])) {
      changeModelQuotes([]);
      setAttachmentNotice('');
      setSelectedCriterionIds([]);
    } else setDraft(current => current || submittedDraft);
  }
  async function sendCriterionResponse(id: string) {
    if (!responseDrafts[id]?.trim() || busy || pending !== null || finished) return;
    const submittedDraft = responseDrafts[id];
    const content = modelContext + submittedDraft.trim();
    if (content.length > 4000) { setAttachmentNotice('Your message and attachments must fit within 4,000 characters.'); return; }
    setResponseDrafts(previous => ({ ...previous, [id]: '' }));
    if (await onSend(content, [id])) {
      changeModelQuotes([]);
      setAttachmentNotice('');
      setReasonPrompt(previous => previous === id ? null : previous);
    } else setResponseDrafts(previous => ({ ...previous, [id]: previous[id] || submittedDraft }));
  }
  async function finish() {
    if (outcome && await onFinish(outcome)) setChoosing(false);
  }
  function preparePrompt(prompt: string) {
    const next = draft.includes(prompt) ? draft : draft.trim() ? `${draft.trim()}\n\n${prompt}` : prompt;
    if (next.length > messageLimit) { setAttachmentNotice('Remove an attachment or shorten your message to add this prompt.'); return; }
    setDraft(next);
    document.getElementById('discussion-message')?.focus();
  }
  function attachModelSelection(event: MouseEvent<HTMLDivElement>) {
    if (busy || pending !== null || finished || variant === 'margin') return;
    if ((event.target as Element).closest('textarea, input')) return;
    const selection = window.getSelection();
    if (!selection || selection.isCollapsed || !selection.rangeCount) return;
    const responseOf = (node: Node | null) => (node instanceof Element ? node : node?.parentElement)?.closest('[data-model-response]');
    const start = responseOf(selection.anchorNode);
    if (!start || !event.currentTarget.contains(start) || start !== responseOf(selection.focusNode)) return;
    const fragment = document.createElement('div');
    fragment.append(selection.getRangeAt(0).cloneContents());
    fragment.querySelectorAll('button, .message-author, [data-selection-ignore]').forEach(element => element.remove());
    fragment.querySelectorAll('p, li, section').forEach(element => element.append(' '));
    const text = fragment.textContent?.replace(/\s+/g, ' ').trim() ?? '';
    if (text.length < 3) return;
    const next = selectedModelQuotes.includes(text) ? selectedModelQuotes : [...selectedModelQuotes, text];
    const message = chat ? draft : responseDrafts[activeCriterion ?? ''] ?? '';
    if (text.length > 2000 || next.length > 5 || modelQuoteContext(next).length + message.length > 4000) {
      setAttachmentNotice('Select a shorter passage or remove an attachment. Up to five snippets can fit with your message.');
      return;
    }
    changeModelQuotes(next);
    setAttachmentNotice('');
    selection.removeAllRanges();
    document.getElementById(chat ? 'discussion-message' : `criterion-response-${activeCriterion}`)?.focus({ preventScroll: true });
  }
  const compactStarters = messages.length > 0 || pending !== null;
  const understandStarters = <div className={`understand-starters${compactStarters ? ' compact' : ''}`} aria-label={`Ways to explore this ${t.item}`}>
    <p className="understand-starters-heading">Start with the {t.source}</p>
    <div className="understand-starter-grid">
      <button type="button" onClick={() => { setSelectionHint(true); onSelectResumeText?.(); }}><span className="understand-starter-top"><span className="understand-starter-icon"><Highlighter size={19} /></span><ArrowRight size={16} /></span><strong>Select and highlight text</strong><small>Mark {t.aSource} passage to attach it to your question.</small></button>
      <button type="button" onClick={() => preparePrompt(quotes.length ? `Explain what the selected passage shows about this ${t.subject}, and what it does not establish. Cite the ${t.source}.` : `Explain the main evidence behind the model’s recommendation. Cite specific ${t.source} passages.`)}><span className="understand-starter-top"><span className="understand-starter-icon"><Lightbulb size={19} /></span><ArrowRight size={16} /></span><strong>Ask for an explanation</strong><small>Unpack the evidence behind a judgment.</small></button>
      <button type="button" onClick={() => preparePrompt(`Offer a reasonable different interpretation of this evidence. Where might my first reading be too strong or too narrow? Cite the ${t.source}.`)}><span className="understand-starter-top"><span className="understand-starter-icon"><RefreshCw size={19} /></span><ArrowRight size={16} /></span><strong>Hear another perspective</strong><small>Explore a plausible reading you may have missed.</small></button>
      <button type="button" onClick={() => preparePrompt(`What evidence would most change this assessment, and what is currently missing from the ${t.source}? Cite the passages that inform your answer.`)}><span className="understand-starter-top"><span className="understand-starter-icon"><SearchCheck size={19} /></span><ArrowRight size={16} /></span><strong>Find what is missing</strong><small>Identify the evidence that would clarify the decision.</small></button>
    </div>
    {selectionHint && !quotes.length && <p className="understand-selection-hint" role="status">Highlight text in the {t.source} on the left. The selected passage will appear above your message box.</p>}
  </div>;
  const attachmentPlaceholder = !finished && !quotes.length && !selectedModelQuotes.length
    ? <div className="attachment-placeholder" role="note" aria-label="Attach highlighted text"><Highlighter size={13} aria-hidden="true" /><span>Highlight {t.source} text or a model response to include it in your reply.</span></div> : null;
  const selectedPassages = quotes.length ? <div className="objected-passage" role="group" aria-label={`Selected ${t.item} passages`}>
    <span className="message-author">Selected passage{quotes.length === 1 ? '' : 's'}</span>
    <ul>{quotes.map(q => <li key={q}>“{q}”<button type="button" className="passage-clear" disabled={busy} aria-label={`Clear selected passage: ${q}`} title="Clear selected passage" onClick={() => onClearQuote(q)}><X size={13} aria-hidden="true" /></button></li>)}</ul>
  </div> : null;
  const selectedModelPassages = <>
    {selectedModelQuotes.length > 0 && <div className="objected-passage model-response-attachment" role="group" aria-label="Selected model responses">
      <span className="message-author">Selected model response{selectedModelQuotes.length > 1 ? 's' : ''}</span>
      <ul>{selectedModelQuotes.map(quote => <li key={quote}><span>“{quote}”</span><button type="button" className="passage-clear" disabled={busy} aria-label={`Remove model snippet: ${quote}`} title="Remove model snippet" onClick={() => { changeModelQuotes(selectedModelQuotes.filter(selected => selected !== quote)); setAttachmentNotice(''); }}><X size={13} aria-hidden="true" /></button></li>)}</ul>
    </div>}
    {attachmentNotice && <p className="model-attachment-notice" role="status">{attachmentNotice}</p>}
  </>;
  const criteriaList = <ul ref={criteriaRef} className={`compact-criteria${activeCriterion ? ' detail-open' : ''}`} style={variant === 'margin' ? { scrollMarginTop: marginComposerHeight } : undefined} aria-label={variant === 'margin' ? 'Rubrics to add as context' : 'Judgments by criterion'}>
      {criteria.filter(c => !activeCriterion || c.id === activeCriterion).map(c => { const o = output(c); const expanded = activeCriterion === c.id; const confirmed = demoReplay?.id === c.id && demoReplay.phase !== 'done' ? '' : finalJudgments[c.id];
        const criterionMessages = messages.filter((message, index) => {
          if (!(message.criterion_ids?.includes(c.id) || message.role === 'model' && !message.criterion_ids?.length && messages[index - 1]?.criterion_ids?.includes(c.id))) return false;
          if (demoReplay?.id !== c.id) return true;
          if (message.role === 'reviewer' && message.content === outcomeConcession) return demoReplay.phase === 'conceded' || demoReplay.phase === 'done';
          const demoIndex = demoCriteria.findIndex(([name]) => current(c).name === name);
          const scripted = message.role === 'reviewer' ? message.content === debateQuestions[demoIndex] : messages[index - 1]?.content === debateQuestions[demoIndex];
          if (!scripted) return true;
          if (demoReplay.phase === 'typing') return false;
          return message.role !== 'model' || ['reply', 'conceding', 'conceded', 'done'].includes(demoReplay.phase);
        });
        if (variant === 'margin') return <li key={c.id}><button type="button" className="margin-rubric-option" aria-pressed={selectedCriterionIds.includes(c.id)} disabled={busy || pending !== null || finished} onClick={() => setSelectedCriterionIds(previous => previous.includes(c.id) ? previous.filter(id => id !== c.id) : [...previous, c.id])}>
          <span><strong>{current(c).name}</strong><span className="rubric-definition">{current(c).instruction}</span></span>
        </button></li>;
        const toggleCriterion = () => { setReasonPrompt(null); if (expanded) setActiveCriterion(null); else { setDraftJudgment(confirmed || ''); setActiveCriterion(c.id); } };
        const expandButton = !expanded && confirmed ? <>
          <small className="criterion-confirmed-label">Confirmed Judgement</small>
          <span className="criterion-confirmed">
          <span className={`criterion-submitted-value ${confirmed.toLowerCase()}`}>{answerLabel(confirmed)}</span>
          <button type="button" className="criterion-edit-icon" aria-label={`Edit ${answerLabel(confirmed)} judgement for ${current(c).name}`} aria-expanded={false} aria-controls={`criterion-detail-${c.id}`} onClick={toggleCriterion}><Pencil size={13} aria-hidden="true" /></button>
          </span>
        </> : <button type="button" className="criterion-expand" aria-label={expanded ? 'All Criteria' : `Confirm Judgement for ${current(c).name}`} aria-expanded={expanded} aria-controls={`criterion-detail-${c.id}`} onClick={toggleCriterion}>{expanded ? <><ArrowLeft size={14} />All Criteria</> : <>Confirm Judgement<ChevronRight size={15} /></>}</button>;
        return <li key={c.id} className={confirmed ? 'criterion-submitted' : undefined}>
        <div className="criterion-pinned">
        <div className="criterion-review"><div className="criterion-review-heading"><strong className="compact-criterion-title">{current(c).name}</strong>{expanded && expandButton}</div>
        {expanded ? <p className="criterion-definition">{current(c).instruction}</p> : <div className="compact-criterion-summary">
        <div className="criterion-judgment"><small>Your judgment</small>{humanAnswers[c.id] ? <Badge>{answerLabel(humanAnswers[c.id])}</Badge> : <span className="muted">Not recorded</span>}</div>
        <div className="criterion-ai-row"><div className="criterion-judgment"><small>AI judgment</small><Badge>{answerLabel(o.answer) || 'Not set'}</Badge></div>
          <div className="criterion-justification"><p className="ai-justification"><BrainCircuit size={13} role="img" aria-label="AI justification" />{o.overview || shortJustification(o.rationale)}</p>
            <div className="criterion-action">{expandButton}</div></div></div>
        </div>}</div>
        </div>
        {expanded && <div id={`criterion-detail-${c.id}`} className="criterion-detail" data-model-criterion-id={c.id}>
          {o.detail ? <CitedExplanation detail={o.detail} onCitation={onCitation} />
            : <div className="criterion-legacy-detail"><small>Cited detail was not recorded for this screening.</small><p data-model-response>{o.rationale || 'No model explanation was recorded.'}</p></div>}
          {(criterionMessages.length > 0 || pending || demoReplay?.id === c.id && demoReplay.synthetic) && <ol ref={criterionThreadRef} className="messages criterion-thread" aria-label={`Conversation for ${current(c).name}`}>
              {criterionMessages.map(message => <ChatMessage key={message.id} message={message} onCitation={onCitation} onModelSource={jumpToModel} animate={animatedMessageIds.has(message.id) || (demoReplay?.id === c.id && demoReplay.phase === 'reply' && message.role === 'model' && message.content !== '')} />)}
            {demoReplay?.id === c.id && demoReplay.synthetic && (() => {
              const i = demoCriteria.findIndex(([name]) => current(c).name === name);
              const examples = [
                { text: 'Processing time fell from 18 to 11 days. I counted faster processing as a service outcome, though the abstract does not report whether applicants received benefits.', quotes: ['Median processing time fell from 18 to 11 days', 'the proportion of applicants who ultimately received benefits was not reported'] },
                { text: 'The study compares applications from two periods, but staffing and eligibility rules also changed and there was no comparison office.', quotes: ['We compared 410 applications submitted in the first three months with 390 applications from the prior paper-based period.', 'The periods differed in staffing and eligibility rules, and no comparison office was available.'] },
                { text: 'The abstract identifies one municipal benefits office and its portal; it does not establish use across agencies or a broader deployment.', quotes: ['A municipal benefits office introduced an online application portal.'] },
              ];
              const example = examples[i];
              return <><ChatMessage message={{ id: -2, role: 'reviewer', content: debateQuestions[i] }} onCitation={onCitation} onModelSource={jumpToModel} />
                <ChatMessage message={{ id: -3, role: 'model', content: example.text, quotes: example.quotes }} onCitation={onCitation} onModelSource={jumpToModel} animate={demoReplay.phase === 'reply'} /></>;
            })()}
            {demoReplay?.id === c.id && demoReplay.syntheticConcession && <ChatMessage message={{ id: -4, role: 'reviewer', content: outcomeConcession }} onCitation={onCitation} onModelSource={jumpToModel} />}
            {pending && <><ChatMessage message={{ id: -1, role: 'reviewer', content: pending, quotes }} onCitation={onCitation} onModelSource={jumpToModel} pending />
              <li className="message model pending" role="status"><div className="message-author">Model</div><p>Responding…</p></li></>}
          </ol>}
          <CriterionDock dock={criterionDock}><div className="criterion-detail-actions">
            {demoReplay?.id === c.id && demoReplay.phase === 'error' && <p className="error-text" role="status">The example exchange could not be started.</p>}
            <div className="criterion-controls">
              <div className={`criterion-judgments-island${confirmed ? ' submitted' : ''}`} aria-label="Criterion judgments">
                <div className="criterion-judgment"><small>Your judgment</small>{humanAnswers[c.id] ? <Badge>{answerLabel(humanAnswers[c.id])}</Badge> : <span className="muted">Not recorded</span>}</div>
                <div className="criterion-judgment"><small>AI judgment</small><Badge>{answerLabel(o.answer) || 'Not set'}</Badge></div>
              </div>
              <div className="criterion-final-action">
              <div className="criterion-final" role="group" aria-label={`Final judgement for ${current(c).name}`}>
                <div className="confirmation-pills">{([['Fails', 'No', 'exclude'], ['Maybe', 'Maybe', 'maybe'], ['Meets', 'Yes', 'include']] as const).map(([label, answer, className]) =>
                  <button type="button" key={answer} className={className} aria-pressed={draftJudgment === answer} disabled={busy} onClick={() => { setDraftJudgment(answer); setReasonPrompt(null); }}>{label}</button>)}</div>
              </div>
              <Button primary={confirmed !== draftJudgment} type="button" disabled={busy || !draftJudgment || confirmed === draftJudgment} onClick={() => {
                const differs = !finished && (Boolean(humanAnswers[c.id] && draftJudgment !== humanAnswers[c.id]) || Boolean(o.answer && draftJudgment !== o.answer));
                onFinalJudgment(c.id, draftJudgment);
                if (differs) setReasonPrompt(c.id);
                else { setReasonPrompt(null); setActiveCriterion(null); }
              }}>{confirmed && confirmed === draftJudgment ? 'Confirmed' : 'Confirm Judgement'}</Button>
              </div>
            </div>
            <form className="criterion-response" onSubmit={e => { e.preventDefault(); void sendCriterionResponse(c.id); }}>
              <div className="criterion-chatbox">{attachmentPlaceholder}{selectedPassages}{selectedModelPassages}<textarea id={`criterion-response-${c.id}`} aria-label={`Response to ${current(c).name}`} className={reasonNudge === c.id ? 'reason-nudge' : undefined} onAnimationEnd={() => setReasonNudge(null)} disabled={busy || (finished && !playDemoExchange)} readOnly={demoReplay?.id === c.id && demoReplay.phase !== 'done' || finished} maxLength={messageLimit} placeholder={reasonPrompt === c.id ? 'Tell the system why you changed your mind...' : 'Follow up or push back...'} value={responseDrafts[c.id] ?? ''} onChange={e => setResponseDrafts(previous => ({ ...previous, [c.id]: e.target.value }))} onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void sendCriterionResponse(c.id); } }} />
                <small className="criterion-send-shortcut">Enter to send · Shift+Enter for new line</small>
                <button type="submit" aria-label="Send response" disabled={busy || finished || pending !== null || !responseDrafts[c.id]?.trim()}><Send size={15} /></button></div>
            </form>
          </div></CriterionDock>
        </div>}
      </li>; })}
    </ul>;
  const messageField = <><label htmlFor="discussion-message">Message to the model</label>
    <textarea id="discussion-message" rows={chat ? 1 : undefined} disabled={busy} maxLength={messageLimit} value={draft} placeholder={variant === 'margin' ? 'Challenge the overall decision or a specific criterion...' : 'Challenge the overall decision or get help understanding the text...'}
      onChange={e => setDraft(e.target.value)} onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); void send(); } }} /></>;
  const composer = <form className={`composer${chat ? ' chat-composer' : ''}`} onSubmit={e => { e.preventDefault(); void send(); }}>
    {chat && attachmentPlaceholder}
    {chat ? selectedPassages : quotes.length ? <div className="objected-passage"><span className="message-author">Objecting to</span>
      <ul>{quotes.map(q => <li key={q}>“{q}”<button type="button" className="link-button" disabled={busy} onClick={() => onClearQuote(q)}>Clear</button></li>)}</ul></div>
      : <p className="objected-passage none">No passage selected. This objection will not be tied to the {t.text}.</p>}
    {selectedModelPassages}
    {variant === 'margin' && selectedCriterionIds.length > 0 && <p className="selected-rubric-context">Rubric context: {criteria.filter(c => selectedCriterionIds.includes(c.id)).map(c => current(c).name).join(', ')}</p>}
    {chat ? <div className="chat-compose-row">
      <div className="chat-message-field criterion-chatbox">{messageField}
        <small className="criterion-send-shortcut">Enter to send · Shift+Enter for new line</small>
        <button type="submit" aria-label="Send message" title="Send message" disabled={busy || pending !== null || !draft.trim()}><Send size={15} /></button>
      </div>
    </div> : <>{messageField}<div className="composer-actions">
      <Button type="button" disabled={busy || pending !== null || !messages.length} onClick={() => setChoosing(true)}>Finish debate</Button>
      <span className="send-group"><small className="muted">Enter to send · Shift+Enter for new line</small><Button primary type="submit" disabled={busy || !draft.trim()}>{pending !== null ? 'Sending…' : 'Send'}<Send size={14} /></Button></span>
    </div></>}
  </form>;
  const showStarters = chat && !finished && !choosing;
  return <div ref={conversationRef} className={`conversation-mode${variant === 'margin' ? ' margin-mode' : ''}`} onMouseUp={attachModelSelection}>
    {variant === 'margin' && !finished && !choosing && <div className="margin-composer"><p className="muted">Your comments are on the {t.item}. Use Get Second Opinion? on a comment to ask the model about that specific note.</p><Button type="button" disabled={busy || pending !== null || !messages.length} onClick={() => setChoosing(true)}>Finish debate</Button></div>}
    {variant === 'conversation' && criteriaList}
    {(chat || (variant === 'margin' && (finished || choosing))) && <section className={`conversation${showStarters ? ' with-starters' : ''}`} aria-label="Debate with the model">
      {showStarters && understandStarters}
      {chat && (messages.length > 0 || pending) && <ol className="messages">
        {messages.map(message => <ChatMessage key={message.id} message={message} onCitation={onCitation} onModelSource={jumpToModel} animate={animatedMessageIds.has(message.id)} />)}
        {pending && <><ChatMessage message={{ id: -1, role: 'reviewer', content: pending, quotes }} onCitation={onCitation} onModelSource={jumpToModel} pending />
          <li className="message model pending" role="status"><div className="message-author">Model</div><p className="muted">Responding…</p></li></>}
        <li ref={end} className="message-end" aria-hidden="true" />
      </ol>}
      {finished ? <p className="muted debate-summary">Debate finished: {recorded?.label ?? 'no outcome recorded'}.</p>
        : choosing ? <form className="outcome-form" onSubmit={e => { e.preventDefault(); void finish(); }}>
          <fieldset disabled={busy}><legend>How did the debate end?</legend>
            {OUTCOMES.map(o => <label key={o.value} className={`outcome-option ${outcome === o.value ? 'selected' : ''}`}>
              <input type="radio" name="debate-outcome" value={o.value} checked={outcome === o.value} onChange={() => setOutcome(o.value)} />
              <span><strong>{o.label}</strong><small>{o.description}</small></span>
            </label>)}
          </fieldset>
          {chat ? <CriterionDock dock={chatActionsDock}><div className="composer-actions chat-footer-actions"><Button type="button" disabled={busy} onClick={() => setChoosing(false)}>Keep debating</Button><Button primary type="button" disabled={busy || !outcome} onClick={() => void finish()}>Record outcome</Button></div></CriterionDock>
            : <div className="composer-actions"><Button type="button" disabled={busy} onClick={() => setChoosing(false)}>Keep debating</Button><Button primary type="submit" disabled={busy || !outcome}>Record outcome</Button></div>}
        </form>
        : chat ? <CriterionDock dock={chatActionsDock}>{composer}</CriterionDock> : null}
    </section>}
  </div>;
}
