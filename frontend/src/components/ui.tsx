import { Clock, Library, LogOut, Plus, Settings } from 'lucide-react';
import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { useTerms } from '../vocabulary';

export function Button({ children, primary, className = '', ...props }: ButtonHTMLAttributes<HTMLButtonElement> & { primary?: boolean }) {
  return <button {...props} className={`button ${primary ? 'primary' : ''} ${className}`}>{children}</button>;
}
export function Badge({ children }: { children: ReactNode }) {
  return <span className={`badge ${String(children).toLowerCase()}`}>{children}</span>;
}
export function Rail({ onAdd, onHistory, onRubric, onBrowse, onSettings, onSignOut, disabled = false }: { onAdd: () => void; onHistory: () => void; onRubric: () => void; onBrowse?: () => void; onSettings?: () => void; onSignOut?: () => void; disabled?: boolean }) {
  const t = useTerms();
  return <nav className="rail" aria-label="Workspace navigation">
    <button className="brand" disabled={disabled} onClick={onRubric} aria-label="Rubric dashboard" title="Rubric dashboard">
      <svg viewBox="0 0 32 32" fill="none" aria-hidden="true" focusable="false">
        <path d="M7.5 9h15M7.5 15h15M7.5 21h6" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" />
        <path d="m17 21 3 3 5-6" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </button>
    <button className="rail-button" disabled={disabled} onClick={onAdd} aria-label="Add criterion"><Plus /></button>
    <button className="rail-button" disabled={disabled} onClick={onHistory} aria-label="Pilot run history"><Clock /></button>
    {onBrowse && <button className="rail-button" disabled={disabled} onClick={onBrowse} title={`Browse imported ${t.items}`} aria-label={`Browse ${t.items}`}><Library /></button>}
    {(onSettings || onSignOut) && <div className="rail-bottom">
      {onSettings && <button className="rail-button" onClick={onSettings} aria-label="Local settings" title="Local settings"><Settings /></button>}
      {onSignOut && <button className="rail-button" onClick={onSignOut} aria-label="Sign out" title="Sign out"><LogOut /></button>}
    </div>}
  </nav>;
}
