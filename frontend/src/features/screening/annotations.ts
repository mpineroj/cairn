import type { DiscussionMessage } from '../../types';

export interface Mark { start: number; end: number; note: number; kind: 'objection' | 'citation' | 'draft'; quote?: string }
export type Place = { paragraph: number; start: number; end: number; endParagraph?: number } | 'title' | 'missing';

const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

// Whitespace-insensitive, like the backend check, but returns offsets in the original text.
export function locate(text: string, quote: string): [number, number] | null {
  const words = quote.split(/\s+/).filter(Boolean);
  if (!words.length) return null;
  const match = new RegExp(words.map(escape).join('\\s+')).exec(text);
  return match ? [match.index, match.index + match[0].length] : null;
}

// The formatted view may change punctuation while preserving the same words.
// Keep exact matching first; use the looser match only for substantial citations.
export function locateCitation(text: string, quote: string): [number, number] | null {
  const exact = locate(text, quote);
  if (exact) return exact;
  const words = quote.match(/[\p{L}\p{N}]+/gu) ?? [];
  if (words.length < 5) return null;
  const match = new RegExp(words.map(escape).join('[^\\p{L}\\p{N}]+'), 'u').exec(text);
  return match ? [match.index, match.index + match[0].length] : null;
}

export function place(paragraphs: string[], title: string, quote: string): Place {
  for (const [paragraph, text] of paragraphs.entries()) {
    const range = locate(text, quote);
    if (range) return { paragraph, start: range[0], end: range[1] };
  }
  const joined = paragraphs.join('\n\n');
  const range = locate(joined, quote);
  if (range) {
    let offset = 0;
    let startParagraph = -1;
    let start = 0;
    for (const [paragraph, text] of paragraphs.entries()) {
      if (startParagraph < 0 && range[0] < offset + text.length) {
        startParagraph = paragraph;
        start = range[0] - offset;
      }
      if (startParagraph >= 0 && range[1] <= offset + text.length) {
        return { paragraph: startParagraph, start, endParagraph: paragraph, end: range[1] - offset };
      }
      offset += text.length + 2;
    }
  }
  return locate(title, quote) ? 'title' : 'missing';
}

export function markInParagraph(place: Exclude<Place, string>, paragraph: number, length: number): Pick<Mark, 'start' | 'end'> | null {
  const last = place.endParagraph ?? place.paragraph;
  if (paragraph < place.paragraph || paragraph > last) return null;
  return { start: paragraph === place.paragraph ? place.start : 0, end: paragraph === last ? place.end : length };
}

// Split text at every mark boundary so overlapping marks render as nested classes.
export function segments(text: string, marks: Mark[]) {
  const cuts = [...new Set([0, text.length, ...marks.flatMap(m => [m.start, m.end])])].sort((a, b) => a - b);
  return cuts.slice(0, -1).map((start, i) => {
    const end = cuts[i + 1];
    return { start, end, text: text.slice(start, end), marks: marks.filter(m => m.start <= start && m.end >= end), endsHere: marks.filter(m => m.end === end) };
  }).filter(s => s.text);
}

// Messages grouped into numbered notes. Saved messages carry their note number; preview messages without
// one start a new note at each objection.
export function threads(messages: DiscussionMessage[]) {
  const notes = new Map<number, DiscussionMessage[]>();
  let last = 0;
  for (const m of messages) {
    const number = m.thread ?? (m.role === 'reviewer' || !last ? notes.size + 1 : last);
    notes.set(number, [...(notes.get(number) ?? []), m]);
    last = number;
  }
  return [...notes].map(([number, list]) => ({ number, messages: list }));
}
