// @vitest-environment jsdom
import { expect, it, vi } from 'vitest';
import { modelQuoteRanges, textQuoteRanges, scrollToModelRange } from './modelSelection';
import { locateCitation } from './annotations';

it('maps attached text across paragraphs and inline formatting without highlighting citations or labels', () => {
  const root = document.createElement('div');
  root.innerHTML = '<div data-model-response><span class="message-author">Model</span><p>The <em>research</em> is documented. <button>[1]</button></p><strong data-selection-ignore>Worth asking</strong><ul><li>Who led the work? <button>[2]</button></li></ul></div><p>Reviewer wording</p>';
  const ranges = modelQuoteRanges(root, ['research is documented. Who led the work?']);
  expect(ranges.map(range => range.toString()).join('')).toBe('research is documented. Who led the work?');
  expect(ranges.every(range => !range.startContainer.parentElement?.closest('button'))).toBe(true);
  expect(modelQuoteRanges(root, ['Reviewer wording', 'Worth asking', '[1]'])).toEqual([]);
  expect(modelQuoteRanges(root, [])).toEqual([]);
});

it('resolves the nearest earlier source rather than a later model reply, and can find initial explanations', async () => {
  const { findModelQuoteSource } = await import('./modelSelection');
  const messages = [
    { id: 1, role: 'model' as const, content: 'A documented research project.', criterion_ids: ['c'] },
    { id: 2, role: 'reviewer' as const, content: 'Question about the project.' },
    { id: 3, role: 'model' as const, content: 'A documented research project.' },
  ];
  expect(findModelQuoteSource('documented research', messages, [], () => ({}), 2)).toEqual({ quote: 'documented research', messageId: 1, criterionId: 'c' });
  expect(findModelQuoteSource('documented research', messages, [], () => ({}))).toEqual({ quote: 'documented research', messageId: 3, criterionId: null });
  const criteria = [{ id: 'c', revisions: [{ version: 1, name: 'Research', instruction: 'Assess research', strict: true }] }];
  expect(findModelQuoteSource('Initial explanation', [], criteria, () => ({ rationale: 'Initial explanation of research.' }))).toEqual({ quote: 'Initial explanation', criterionId: 'c' });
  expect(findModelQuoteSource('Missing excerpt', messages, criteria, () => ({}))).toBeNull();
});

it('finds a CV excerpt across paragraphs and preserves matching after punctuation changes', () => {
  const root = document.createElement('div');
  root.innerHTML = '<p>Led <strong>field research</strong>.</p><p>Member: Science Committee; Safety Committee.</p>';
  const ranges = textQuoteRanges(root, ['field research. Member: Science Committee, Safety Committee.'], locateCitation);
  expect(ranges.map(range => range.toString()).join('')).toBe('field research.Member: Science Committee; Safety Committee');
});

it('centers a model source inside the visible part of a nested conversation pane', () => {
  const outer = document.createElement('div');
  const scroll = document.createElement('div');
  const paragraph = document.createElement('p');
  paragraph.textContent = 'Quoted source';
  scroll.append(paragraph); outer.append(scroll); document.body.append(outer);
  outer.style.overflowY = 'hidden'; scroll.style.overflowY = 'auto';
  Object.defineProperties(scroll, { clientHeight: { value: 300 }, scrollHeight: { value: 900 } });
  outer.getBoundingClientRect = () => new DOMRect(0, 0, 500, 200);
  scroll.getBoundingClientRect = () => new DOMRect(0, 100, 500, 300);
  scroll.scrollTo = vi.fn();
  const range = document.createRange(); range.selectNodeContents(paragraph.firstChild!);
  range.getBoundingClientRect = () => new DOMRect(0, 350, 200, 20);
  scrollToModelRange(range);
  expect(scroll.scrollTo).toHaveBeenCalledWith({ top: 210, behavior: 'smooth' });
  outer.remove();
});
