import { useEffect, useRef, useState } from 'react';
import { api } from '../api';
import type { LocalSettingsStatus } from '../types';
import { Button } from './ui';

export function LocalSettings({ onClose, onDemoChanged, demoSwitchDisabled = false, workspace, onWorkspaceReset }: { onClose: () => void; onDemoChanged?: () => void; demoSwitchDisabled?: boolean; workspace?: { id: string; name: string }; onWorkspaceReset?: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [status, setStatus] = useState<LocalSettingsStatus | null>(null);
  const [key, setKey] = useState('');
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [confirmReset, setConfirmReset] = useState(false);
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    const element = dialog.current!;
    element.showModal();
    let active = true;
    api.settings().then(next => { if (active) { setStatus(next); setEditing(!next.apiKeyConfigured); } })
      .catch((e: Error) => { if (active) setError(e.message); });
    return () => { active = false; element.close(); previous?.focus(); };
  }, []);
  return <dialog ref={dialog} className="local-settings access-card" aria-labelledby="settings-title" onCancel={e => { e.preventDefault(); if (!busy) onClose(); }}>
    <h1 id="settings-title">Local settings</h1>
    <h2>OpenAI API key</h2>
    <p className="muted">Saved privately on this laptop. The saved key is never shown again.</p>
    {error && <p role="alert" className="error-text">{error}</p>}
    {!status && !error && <p role="status">Loading settings…</p>}
    {status && <>
      <p role="status">{saved ? 'Key saved.' : status.apiKeyConfigured ? 'Key configured.' : 'No key saved yet.'}</p>
      {editing ? <form onSubmit={async e => {
        e.preventDefault(); if (busy) return; setBusy(true); setError('');
        try { setStatus(await api.saveKey(key)); setKey(''); setEditing(false); setSaved(true); }
        catch (err) { setError((err as Error).message); }
        finally { setBusy(false); }
      }}>
        <label htmlFor="openai-key">{status.apiKeyConfigured ? 'New API key' : 'API key'}</label>
        <input id="openai-key" type="password" autoComplete="off" spellCheck={false} maxLength={1024} value={key} onChange={e => setKey(e.target.value)} required disabled={busy} />
        <p className="muted settings-hint">Saving does not make an API call or check the key with OpenAI.</p>
        <div className="actions"><Button primary type="submit" disabled={busy || !key.trim()}>{busy ? 'Saving…' : 'Save key'}</Button>
          <Button type="button" disabled={busy} onClick={() => { setKey(''); if (status.apiKeyConfigured) { setEditing(false); setError(''); } else onClose(); }}>Cancel</Button></div>
      </form> : <Button onClick={() => { setKey(''); setEditing(true); setSaved(false); }}>Replace key</Button>}
      <h2>Demo</h2>
      <label className="demo-toggle"><input type="checkbox" role="switch" checked={status.demoEnabled} disabled={busy || demoSwitchDisabled}
        onChange={async e => {
          setBusy(true); setError('');
          try { setStatus(await api.setDemoMode(e.target.checked)); onDemoChanged?.(); }
          catch (err) { setError((err as Error).message); }
          finally { setBusy(false); }
        }} /> Demo</label>
      <p className="muted">Opens a blank paper rubric with two fictional pilot sources. Your full paper library stays browseable. Turning Demo off returns to your regular workspaces; turning it on again starts fresh. The guided one-paper presentation uses preset responses; other pilots use the configured model.</p>
      {demoSwitchDisabled && <p className="muted">Return to the dashboard before switching Demo.</p>}
      {workspace && onWorkspaceReset && <section className="settings-reset">
        <h2>Reset current workspace</h2>
        <p className="muted">Clear the review question and active criteria in {workspace.name}. Saved pilots and sources stay available.</p>
        {confirmReset ? <div>
          <p>Start a new review in this workspace?</p>
          <div className="actions"><Button type="button" disabled={busy} onClick={() => setConfirmReset(false)}>Cancel</Button>
            <Button primary type="button" disabled={busy} onClick={async () => {
              setBusy(true); setError('');
              try { await api.resetWorkspace(workspace.id); onWorkspaceReset(); }
              catch (err) { setError((err as Error).message); }
              finally { setBusy(false); }
            }}>{busy ? 'Resetting…' : 'Reset workspace'}</Button></div>
        </div> : <Button type="button" disabled={busy || demoSwitchDisabled} onClick={() => setConfirmReset(true)}>Reset workspace…</Button>}
        {demoSwitchDisabled && <p className="muted">Return to the dashboard before resetting.</p>}
      </section>}
    </>}
    <div className="actions"><Button disabled={busy} onClick={onClose}>Close</Button></div>
  </dialog>;
}
