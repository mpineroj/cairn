type SourceHighlight = 'model-source' | 'model-citation' | 'reviewer-citation';
const active = new Map<SourceHighlight, () => void>();
const FADE_DURATION = 3000;

export function clearSourceHighlight(name: SourceHighlight) {
  active.get(name)?.();
}

// Navigation marks start fading on the first frame after appearing.
// Draft attachment highlights use a separate registry entry and stay visible.
export function showSourceHighlight(name: SourceHighlight, ranges: Range[]) {
  clearSourceHighlight(name);
  const property = `--${name}-opacity`;
  const style = document.documentElement.style;
  const custom = typeof CSS !== 'undefined' && 'highlights' in CSS && typeof Highlight !== 'undefined';
  let selection: Selection | null = null;
  if (custom) {
    style.setProperty(property, '1');
    CSS.highlights.set(name, new Highlight(...ranges));
  } else {
    selection = window.getSelection();
    selection?.removeAllRanges();
    const range = ranges[0].cloneRange();
    const last = ranges[ranges.length - 1];
    range.setEnd(last.endContainer, last.endOffset);
    selection?.addRange(range);
  }
  const selectedRange = selection?.rangeCount ? selection.getRangeAt(0) : null;
  let frame = 0;
  let timer = 0;
  const clear = () => {
    window.clearTimeout(timer);
    window.cancelAnimationFrame(frame);
    if (custom) {
      CSS.highlights.delete(name);
      style.removeProperty(property);
    } else if (selectedRange && selection?.rangeCount && selection.getRangeAt(0) === selectedRange) {
      selection.removeAllRanges();
    }
    active.delete(name);
  };
  active.set(name, clear);
  if (!custom || window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) {
    timer = window.setTimeout(clear, FADE_DURATION);
  } else {
    const start = performance.now();
    const fade = (now: number) => {
      const opacity = Math.max(0, 1 - (now - start) / FADE_DURATION);
      style.setProperty(property, String(opacity));
      if (opacity > 0) frame = window.requestAnimationFrame(fade);
      else clear();
    };
    frame = window.requestAnimationFrame(fade);
  }
  return () => { if (active.get(name) === clear) clear(); };
}
