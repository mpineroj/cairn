import { useEffect, useRef, useState } from 'react';
import { ChevronDown, Minus, Plus } from 'lucide-react';
import { Button } from './ui';
import { useTerms } from '../vocabulary';

export function ResumeCountPicker({ value, onChange, sourceCount, preview, demoMode = false }: { value: number; onChange: (n: number) => void; sourceCount: number; preview: boolean; demoMode?: boolean }) {
  const t = useTerms();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(String(value));
  const root = useRef<HTMLDivElement>(null);
  const maximum = demoMode ? 2 : preview ? 50 : Math.max(1, Math.min(50, sourceCount));
  const normalize = (text: string) => Math.max(1, Math.min(maximum, Math.trunc(Number(text)) || 1));
  useEffect(() => { setDraft(String(value)); }, [value]);
  useEffect(() => {
    if (!open) return;
    const close = (event: PointerEvent) => { if (!root.current?.contains(event.target as Node)) setOpen(false); };
    document.addEventListener('pointerdown', close);
    return () => document.removeEventListener('pointerdown', close);
  }, [open]);
  function commit(text: string) { const n = normalize(text); setDraft(String(n)); onChange(n); }
  return <div className="count-picker" ref={root} onKeyDown={e => { if (e.key === 'Escape') { setOpen(false); root.current?.querySelector('button')?.focus(); } }}>
    <Button primary aria-expanded={open} aria-label={`Number of ${t.items}`} onClick={() => { setDraft(String(value)); setOpen(!open); }}>{value}<ChevronDown size={14} /></Button>
    {open && <div className="count-popover"><label htmlFor="resume-count">Number of {t.items}</label><div className="count-stepper">
      <button className="icon-button" aria-label={`Fewer ${t.items}`} disabled={normalize(draft) <= 1} onClick={() => commit(String(normalize(draft) - 1))}><Minus size={18} /></button>
      <input id="resume-count" type="number" inputMode="numeric" min="1" max={maximum} step="1" value={draft} onChange={e => { setDraft(e.target.value); if (/^\d+$/.test(e.target.value)) onChange(normalize(e.target.value)); }} onBlur={() => commit(draft)} onKeyDown={e => { if (e.key === 'Enter') { commit(draft); setOpen(false); } }} />
      <button className="icon-button" aria-label={`More ${t.items}`} disabled={normalize(draft) >= maximum} onClick={() => commit(String(normalize(draft) + 1))}><Plus size={18} /></button>
    </div><small>{demoMode ? 'Choose one or both curated demo examples.' : preview ? 'Preview uses one repeated example resume text.' : `${sourceCount.toLocaleString()} ${t.items} available for this pilot.`}</small></div>}
  </div>;
}
