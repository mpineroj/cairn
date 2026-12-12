import { useState } from 'react';
import { ArrowLeft, ArrowRight, Search, Shuffle } from 'lucide-react';
import { Button } from '../../components/ui';
import type { Resume } from '../../types';
import { sourceLine, useTerms } from '../../vocabulary';

interface Props {
  busy: boolean;
  remaining: number;
  first: boolean;
  step: string;
  onSearch: (description: string) => Promise<Resume[] | null>;
  onChoose: (resume: Resume) => void;
  onChooseForMe: () => void;
  onBack?: () => void;
  onContinue: () => void;
}

const SNIPPET = 60;
const snippet = (text: string) => text.length > SNIPPET ? `${text.slice(0, SNIPPET).trimEnd()}…` : text;

// Instead of the next resume in a fixed order, the reviewer describes what to read next and picks from matches.
export function EvidenceRouter({ busy, remaining, first, step, onSearch, onChoose, onChooseForMe, onBack, onContinue }: Props) {
  const t = useTerms();
  const [description, setDescription] = useState('');
  const [results, setResults] = useState<Resume[] | null>(null);
  const [searching, setSearching] = useState(false);
  async function search() {
    const query = description.trim();
    if (!query || searching) return;
    setSearching(true);
    const found = await onSearch(query);
    if (found) setResults(found);
    setSearching(false);
  }
  return <main className="router">
    <div className="router-column">
      <div className="overline">{step}</div>
      <h1>Describe the {first ? 'first' : 'next'} {t.item} you want to see</h1>
      <form className="router-form" onSubmit={e => { e.preventDefault(); void search(); }}>
        <label htmlFor="router-description">Description of the next {t.item}</label>
        <textarea id="router-description" autoFocus rows={3} maxLength={1000} disabled={busy} value={description} onChange={e => setDescription(e.target.value)}
          placeholder={t.routerExample}
          onKeyDown={e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); void search(); } }} />
        <div className="router-actions">
          <Button type="button" className="choose-for-me" disabled={busy || searching} onClick={onChooseForMe}><Shuffle size={14} />Choose for me</Button>
          <small className="muted">⌘/Ctrl + Enter</small>
          <Button primary type="submit" disabled={busy || searching || !description.trim()}><Search size={14} />{searching ? 'Searching…' : `Find ${t.items}`}</Button></div>
      </form>
      {results && <section className="router-results" aria-label={`Matching ${t.items}`}>
        <div className="router-results-head"><strong>{results.length ? `Top ${results.length} matches` : 'No matches'}</strong>
          <span className="muted">Keyword match · semantic retrieval coming later</span></div>
        {results.length ? <ol className="candidates">{results.map((p, i) => <li key={p.id}>
          <button type="button" className="candidate" disabled={busy} onClick={() => onChoose(p)} aria-label={`Screen ${p.name}`}>
            <span className="candidate-rank">{i + 1}</span>
            <span className="candidate-body">
              <span className="candidate-title">{p.name}</span>
              <span className="candidate-meta">{sourceLine(p)}</span>
              <span className="candidate-snippet">{snippet(p.resume_text)}</span>
            </span>
            <span className="candidate-action">Screen<ArrowRight size={14} /></span>
          </button>
        </li>)}</ol> : <p className="muted">No {t.items} match that description. Try different words.</p>}
      </section>}
      {(onBack || remaining > 0) && <div className="router-escape">
        {onBack && <button type="button" className="link-button" disabled={busy} onClick={onBack}><ArrowLeft size={13} />Back to the {t.item} you just judged</button>}
        {remaining > 0 && <button type="button" className="link-button" disabled={busy} onClick={onContinue}>Continue with the next unscreened {t.item} ({remaining} remaining)</button>}
      </div>}
    </div>
  </main>;
}
