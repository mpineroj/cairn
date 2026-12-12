// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { renderHook } from '@testing-library/react';
import { clip, configureTracking, flush, setTrackingContext, track, trackingForTests, useTrackChange } from './tracking';
import type { TrackedEvent } from './tracking';

let sent: TrackedEvent[][];
let result: 'sent' | 'retry' | 'drop';
beforeEach(() => {
  trackingForTests.reset();
  sent = []; result = 'sent';
  trackingForTests.setSend(async (_page, events) => { sent.push(events); return result; });
});
afterEach(() => { trackingForTests.reset(); trackingForTests.setSend(); vi.useRealTimers(); });

it('records nothing until study logging is enabled for the session', async () => {
  track('item.viewed');
  await flush();
  expect(sent).toEqual([]);
  configureTracking(true, 'token');
  setTrackingContext('run-1', 'item-1');
  track('item.viewed', { position: 0 });
  await flush();
  expect(sent[0].map(e => e.type)).toEqual(['page.opened', 'item.viewed']);
  expect(sent[0][1]).toMatchObject({ seq: 1, run: 'run-1', item: 'item-1', data: { position: 0 } });
});

it('retries a failed delivery in order and drops a rejected one', async () => {
  configureTracking(true);
  result = 'retry';
  await flush();
  track('panel.comparison');
  expect(trackingForTests.queued().map(e => e.type)).toEqual(['page.opened', 'panel.comparison']);
  result = 'drop';
  await flush();
  expect(trackingForTests.queued()).toEqual([]);
  configureTracking(false);
  track('after.sign_out');
  expect(trackingForTests.queued()).toEqual([]);
});

it('shortens long text so one event stays small', () => {
  const long = 'x'.repeat(1500);
  expect(clip({ text: long, list: [long] })).toEqual({ text: `${'x'.repeat(1000)}…[1500 chars]`, list: [`${'x'.repeat(1000)}…[1500 chars]`] });
});

it('records changes after the first render, and typed values after a pause', () => {
  vi.useFakeTimers();
  configureTracking(true);
  const { rerender } = renderHook(({ open, text }) => {
    useTrackChange('panel.rubric_scoring', open, () => ({ open }));
    useTrackChange('comment.draft', text, () => ({ text }), { debounceMs: 1000 });
  }, { initialProps: { open: false, text: '' } });
  rerender({ open: true, text: 'Out' });
  rerender({ open: true, text: 'Outcomes are unclear' });
  vi.advanceTimersByTime(1000);
  const events = trackingForTests.queued().slice(1).map(e => [e.type, e.data]);
  expect(events).toEqual([['panel.rubric_scoring', { open: true }], ['comment.draft', { text: 'Outcomes are unclear' }]]);
});

it('does not record an unchanged value when React mounts a component twice in development', () => {
  configureTracking(true);
  const { unmount } = renderHook(() => useTrackChange('panel.comparison', false, () => ({ open: false })), { reactStrictMode: true });
  unmount();
  expect(trackingForTests.queued().map(e => e.type)).toEqual(['page.opened']);
});
