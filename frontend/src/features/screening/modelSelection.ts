import { locate } from './annotations';
import type { Criterion, DiscussionMessage, ModelCriterionResult } from '../../types';

// Map text to DOM ranges without including citation links or UI labels.
export function textQuoteRanges(root: Element, quotes: string[], matcher = locate): Range[] {
  const ranges: Range[] = [];
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const parts: { node: Node; start: number; end: number }[] = [];
  let text = '';
  let previousBlock: Element | null = null;
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const parent = node.parentElement;
    if (!parent || parent.closest('button, .message-author, [data-selection-ignore]')) continue;
    const block = parent.closest('p, li, blockquote, section, h1, h2, h3, pre');
    if (parts.length && block !== previousBlock) text += '\n';
    const start = text.length;
    text += node.textContent ?? '';
    parts.push({ node, start, end: text.length });
    previousBlock = block;
  }
  for (const quote of quotes) {
    const match = matcher(text, quote);
    if (!match) continue;
    for (const part of parts) {
      const start = Math.max(part.start, match[0]);
      const end = Math.min(part.end, match[1]);
      if (start >= end) continue;
      const range = document.createRange();
      range.setStart(part.node, start - part.start);
      range.setEnd(part.node, end - part.start);
      ranges.push(range);
    }
  }
  return ranges;
}

// Rebuild attached highlights after input focus, React updates, and view switches.
export function modelQuoteRanges(root: Element, quotes: string[]): Range[] {
  const responses = root.matches('[data-model-response]') ? [root] : root.querySelectorAll('[data-model-response]');
  return Array.from(responses).flatMap(response => textQuoteRanges(response, quotes));
}

export interface ModelSourceTarget { quote: string; criterionId: string | null; messageId?: number }
export interface ModelSourceJump extends ModelSourceTarget { nonce: number }

// Saved attachments predate source ids. Resolve their exact text against earlier
// model turns first, then the initial criterion explanations.
export function findModelQuoteSource(quote: string, messages: DiscussionMessage[],
  criteria: Criterion[], output: (criterion: Criterion) => Partial<ModelCriterionResult>, beforeMessageId?: number): ModelSourceTarget | null {
  const before = messages.findIndex(message => message.id === beforeMessageId);
  for (let index = (before < 0 ? messages.length : before) - 1; index >= 0; index--) {
    const message = messages[index];
    if (message.role !== 'model') continue;
    const reply = message.understand_reply;
    const text = reply ? [reply.response, reply.alternative, ...reply.questions, reply.next_step].map(segment => segment.text).join(' ')
      : message.points?.length === 3 && message.points.every(point => point.quote)
        ? [message.points[0], message.points[2], message.points[1]].map(point => point.claim).join(' ')
        : [...(message.quotes ?? []).map((passage, n) => `[${n + 1}] “${passage}”`), message.content].join(' ');
    if (locate(text, quote)) return { quote, messageId: message.id,
      criterionId: message.criterion_ids?.[0] ?? (messages[index - 1]?.role === 'reviewer' ? messages[index - 1].criterion_ids?.[0] : null) ?? null };
  }
  for (const criterion of criteria) {
    const row = output(criterion);
    const text = row.detail ? [row.detail.introduction.text, ...row.detail.claims.map(claim => claim.text), row.detail.synthesis.text].join(' ') : row.rationale ?? '';
    if (locate(text, quote)) return { quote, criterionId: criterion.id };
  }
  return null;
}

export function scrollToModelRange(range: Range) {
  const element = range.startContainer.parentElement;
  if (!element) return;
  const rect = range.getBoundingClientRect?.();
  let scroll = element.parentElement;
  while (scroll) {
    if (/(auto|scroll)/.test(getComputedStyle(scroll).overflowY) && scroll.scrollHeight > scroll.clientHeight) break;
    scroll = scroll.parentElement;
  }
  const behavior = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth';
  if (scroll && rect?.height) {
    const viewport = scroll.getBoundingClientRect();
    let top = Math.max(0, viewport.top);
    let bottom = Math.min(window.innerHeight, viewport.bottom);
    // The conversation can be clipped by the comparison pane above its fixed dock.
    for (let ancestor = scroll.parentElement; ancestor; ancestor = ancestor.parentElement) {
      if (!/(auto|scroll|hidden|clip)/.test(getComputedStyle(ancestor).overflowY)) continue;
      const bounds = ancestor.getBoundingClientRect();
      top = Math.max(top, bounds.top);
      bottom = Math.min(bottom, bounds.bottom);
    }
    scroll.scrollTo({ top: scroll.scrollTop + rect.top - top - Math.max(0, (bottom - top - rect.height) / 2), behavior });
  } else element.scrollIntoView?.({ block: 'center', behavior });
}
