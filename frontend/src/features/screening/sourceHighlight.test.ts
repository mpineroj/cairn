// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { clearSourceHighlight, showSourceHighlight } from './sourceHighlight';

const names = ['model-source', 'model-citation', 'reviewer-citation'] as const;
let highlights: Map<string, unknown>;
let range: Range;
beforeEach(() => {
  vi.useFakeTimers();
  highlights = new Map();
  vi.stubGlobal('CSS', { highlights });
  vi.stubGlobal('Highlight', class { constructor(..._ranges: Range[]) {} });
  vi.spyOn(performance, 'now').mockImplementation(() => Date.now());
  vi.spyOn(window, 'requestAnimationFrame').mockImplementation(callback => window.setTimeout(() => callback(performance.now()), 16));
  vi.spyOn(window, 'cancelAnimationFrame').mockImplementation(id => window.clearTimeout(id));
  const text = document.createTextNode('A quoted passage');
  range = document.createRange(); range.selectNodeContents(text);
});
afterEach(() => {
  names.forEach(clearSourceHighlight);
  window.getSelection()?.removeAllRanges();
  vi.restoreAllMocks(); vi.unstubAllGlobals(); vi.useRealTimers();
});

it.each(names)('immediately fades %s while preserving draft attachments', name => {
  const draft = {}; highlights.set('model-attachment', draft);
  showSourceHighlight(name, [range]);
  expect(highlights.has(name)).toBe(true);
  vi.advanceTimersByTime(16);
  const opacity = Number(document.documentElement.style.getPropertyValue(`--${name}-opacity`));
  expect(opacity).toBeGreaterThan(0); expect(opacity).toBeLessThan(1);
  vi.advanceTimersByTime(1484);
  expect(highlights.has(name)).toBe(true);
  expect(Number(document.documentElement.style.getPropertyValue(`--${name}-opacity`))).toBeCloseTo(.5, 1);
  vi.advanceTimersByTime(1516);
  expect(highlights.has(name)).toBe(false);
  expect(document.documentElement.style.getPropertyValue(`--${name}-opacity`)).toBe('');
  expect(highlights.get('model-attachment')).toBe(draft);
});

it('restarts on another click and ignores cleanup from the old navigation', () => {
  const oldCleanup = showSourceHighlight('model-source', [range]);
  vi.advanceTimersByTime(400);
  const cleanup = showSourceHighlight('model-source', [range]);
  oldCleanup();
  expect(highlights.has('model-source')).toBe(true);
  expect(document.documentElement.style.getPropertyValue('--model-source-opacity')).toBe('1');
  vi.advanceTimersByTime(400);
  expect(highlights.has('model-source')).toBe(true);
  cleanup();
  expect(highlights.has('model-source')).toBe(false);
  expect(vi.getTimerCount()).toBe(0);
});

it('removes the mark without animation for reduced motion', () => {
  vi.stubGlobal('matchMedia', () => ({ matches: true }));
  showSourceHighlight('reviewer-citation', [range]);
  vi.advanceTimersByTime(3000);
  expect(highlights.has('reviewer-citation')).toBe(false);
  expect(vi.getTimerCount()).toBe(0);
});
