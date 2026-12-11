// Study interaction log: moments that never reach a saving endpoint (viewing a source, opening a panel,
// changing a draft judgment before submitting). Events are batched to /api/events/ and are a no-op until
// the signed-in session enables study logging, so the UI preview and tests never send anything.
import { useEffect, useRef } from 'react';

export interface TrackedEvent { type: string; at: string; seq: number; run: string | null; item: string | null; data: Record<string, unknown> }
type Send = (pageId: string, events: TrackedEvent[], keepalive: boolean) => Promise<'sent' | 'retry' | 'drop'>;

const FLUSH_SIZE = 50;
const FLUSH_MS = 10_000;
const MAX_QUEUE = 1000;
const MAX_TEXT = 1000;
const KEEPALIVE_BATCH = 40; // Keepalive requests are limited to about 64 KB.

export const pageId = typeof crypto !== 'undefined' && 'randomUUID' in crypto ? crypto.randomUUID() : `page-${Date.now()}-${Math.random().toString(36).slice(2)}`;
let enabled = false;
let csrfToken = '';
let seq = 0;
let queue: TrackedEvent[] = [];
let context: { run: string | null; item: string | null } = { run: null, item: null };
let timer: ReturnType<typeof setTimeout> | undefined;
let flushing = false;
let listening = false;

const defaultSend: Send = async (page, events, keepalive) => {
  try {
    const response = await fetch('/api/events/', { method: 'POST', credentials: 'same-origin', keepalive,
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken }, body: JSON.stringify({ page_id: page, events }) });
    // Server errors and lost connections are retried; rejected requests (signed out, bad data) are dropped.
    return response.ok ? 'sent' : response.status >= 500 ? 'retry' : 'drop';
  } catch { return 'retry'; }
};
let send: Send = defaultSend;

/** Turn tracking on for a signed-in session that has study logging enabled; off discards anything queued. */
export function configureTracking(on: boolean, token = '') {
  csrfToken = token;
  if (on && !enabled) {
    enabled = true;
    listen();
    track('page.opened', { path: location.pathname, width: window.innerWidth, height: window.innerHeight });
  } else if (!on) {
    enabled = false;
    queue = [];
    clearTimeout(timer);
  }
}

export function setTrackingContext(run: string | null, item: string | null) { context = { run, item }; }

/** Shorten long text so one event stays small; full text that matters is saved by the saving endpoints. */
export function clip(value: unknown, depth = 0): unknown {
  if (typeof value === 'string') return value.length > MAX_TEXT ? `${value.slice(0, MAX_TEXT)}…[${value.length} chars]` : value;
  if (depth > 4) return '[nested]';
  if (Array.isArray(value)) return value.slice(0, 50).map(v => clip(v, depth + 1));
  if (value && typeof value === 'object') return Object.fromEntries(Object.entries(value).map(([k, v]) => [k, clip(v, depth + 1)]));
  return value;
}

export function track(type: string, data: Record<string, unknown> = {}) {
  if (!enabled) return;
  queue.push({ type, at: new Date().toISOString(), seq: seq++, run: context.run, item: context.item, data: clip(data) as Record<string, unknown> });
  if (queue.length > MAX_QUEUE) queue = queue.slice(-MAX_QUEUE);
  if (queue.length >= FLUSH_SIZE) void flush();
  else if (timer === undefined) timer = setTimeout(() => { timer = undefined; void flush(); }, FLUSH_MS);
}

export async function flush(keepalive = false) {
  if (flushing || !queue.length) return;
  flushing = true;
  clearTimeout(timer); timer = undefined;
  const batch = queue.splice(0, keepalive ? KEEPALIVE_BATCH : 200);
  try {
    if (await send(pageId, batch, keepalive) === 'retry') queue = [...batch, ...queue].slice(-MAX_QUEUE);
  } finally { flushing = false; }
  if (queue.length && !keepalive) timer = setTimeout(() => { timer = undefined; void flush(); }, FLUSH_MS);
}

function listen() {
  if (listening) return;
  listening = true;
  document.addEventListener('visibilitychange', () => {
    track(document.visibilityState === 'hidden' ? 'page.hidden' : 'page.visible');
    if (document.visibilityState === 'hidden') void flush(true);
  });
  window.addEventListener('pagehide', () => { track('page.closed'); void flush(true); });
}

/**
 * Record a value whenever it changes. The first render is recorded only with `initial`; `debounceMs` waits for a
 * pause (for typing) and then records the latest value.
 */
export function useTrackChange(type: string, value: unknown, data: () => Record<string, unknown>, options: { initial?: boolean; debounceMs?: number } = {}) {
  const key = JSON.stringify(value) ?? 'undefined';
  // Compare with the last recorded value rather than counting renders, so React's development-mode double
  // mount never records an unchanged value.
  const recorded = useRef<string | null>(options.initial ? null : key);
  const latest = useRef(data);
  latest.current = data;
  useEffect(() => {
    if (recorded.current === key) return;
    recorded.current = key;
    if (!options.debounceMs) { track(type, latest.current()); return; }
    const pending = setTimeout(() => track(type, latest.current()), options.debounceMs);
    return () => clearTimeout(pending);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
}

/** Test hooks: replace the transport and inspect or reset state. */
export const trackingForTests = {
  setSend(next?: Send) { send = next ?? defaultSend; },
  queued: () => queue,
  reset() { enabled = false; queue = []; seq = 0; context = { run: null, item: null }; clearTimeout(timer); timer = undefined; flushing = false; },
};
