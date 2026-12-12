import { useEffect, useRef, useState } from 'react';
import { Button } from '../../components/ui';
import type { WorkspaceKind } from '../../types';

const examples = {
  evidence: 'Which empirical studies tell us what happened when governments introduced digital public infrastructure?',
  resume: 'Who has experience leading empirical research projects?',
  trajectory: 'Which runs show an agent disregarding an explicit constraint?',
};

type Props = {
  kind?: WorkspaceKind;
  initial?: string;
  previous?: string;
  submitLabel: string;
  confirmChange?: boolean;
  hasCriteria?: boolean;
  existingQuestion?: string;
  onSubmit: (question: string) => Promise<void>;
  onClose: () => void;
};

export function QuestionDialog({ kind = 'resume', initial = '', previous, submitLabel, confirmChange = false, hasCriteria = false, existingQuestion, onSubmit, onClose }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  const [text, setText] = useState(initial);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return <dialog ref={ref} className="question-dialog" aria-labelledby="question-dialog-title"
    onCancel={event => { event.preventDefault(); if (!busy) onClose(); }}>
    <form onSubmit={async event => {
      event.preventDefault();
      if (!text.trim() || busy) return;
      if (confirmChange && text.trim() !== (existingQuestion ?? initial).trim() && !confirming) {
        setConfirming(true);
        return;
      }
      setBusy(true); setError('');
      try { await onSubmit(text.trim()); }
      catch (err) { setError((err as Error).message); }
      finally { setBusy(false); }
    }}>
      <h2 id="question-dialog-title">Review question</h2>
      <label htmlFor="pilot-question">What are you trying to find?</label>
      <textarea id="pilot-question" autoFocus rows={3} maxLength={4000} required disabled={busy}
        value={text} placeholder={examples[kind]} onChange={event => { setText(event.target.value); setConfirming(false); }} />
      {previous && <button type="button" className="link-button" disabled={busy} onClick={() => setText(previous)}>Use saved rubric question</button>}
      {confirming && <p className="question-change-notice" role="status">{(existingQuestion ?? initial) ? 'Saving replaces the current review question.' : 'Saving sets the review question.'} {hasCriteria && 'Your current criteria remain active. '}Saved pilots keep their original question and criteria.</p>}
      {error && <p role="alert" className="error-text">{error}</p>}
      <div className="actions"><Button type="button" disabled={busy} onClick={onClose}>Cancel</Button>
        <Button primary type="submit" disabled={!text.trim() || busy}>{busy ? 'Saving…' : confirming ? 'Replace question' : submitLabel}</Button></div>
    </form>
  </dialog>;
}
