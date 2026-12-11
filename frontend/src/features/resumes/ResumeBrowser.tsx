import { useEffect, useRef, useState } from 'react';
import { api } from '../../api';
import { Button } from '../../components/ui';
import type { FormatBatch, Resume } from '../../types';
import { Sparkles, Upload } from 'lucide-react';
import { ResumeDocument } from '../../components/ResumeDocument';
import { sourceLine, useTerms } from '../../vocabulary';
import { TrajectoryReader } from '../screening/TrajectoryReader';

// Study participants work only with their seeded sources, so import and AI formatting controls are hidden.
export function ResumeBrowser({ onExit, onCountChange, canImport = true, demoMode = false }: { onExit: () => void; onCountChange: (count: number) => void; canImport?: boolean; demoMode?: boolean }) {
  const t = useTerms();
  const papers = t.kind !== 'resume';
  const fileInput = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState('');
  const [offset, setOffset] = useState(0);
  const [resumes, setResumes] = useState<Resume[]>([]);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState<Resume | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [retry, setRetry] = useState(0);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState('');
  const [uploadMessage, setUploadMessage] = useState('');
  const [maltOpen, setMaltOpen] = useState(false);
  const [maltToken, setMaltToken] = useState('');
  const [maltConfig, setMaltConfig] = useState('default');
  const [maltSplit, setMaltSplit] = useState('public');
  const [maltOffset, setMaltOffset] = useState(0);
  const [maltCount, setMaltCount] = useState(1);
  const [formatBatch, setFormatBatch] = useState<FormatBatch | null>(null);
  const [formatBusy, setFormatBusy] = useState(false);
  const [formatError, setFormatError] = useState('');
  const [formatRefresh, setFormatRefresh] = useState(0);
  const lastFormatted = useRef<number | null>(null);
  useEffect(() => {
    let active = true;
    setLoading(true); setError('');
    api.resumes(offset, search).then(result => {
      if (active) { setResumes(result.resumes); setTotal(result.total); setSelected(previous => result.resumes.find(r => r.id === previous?.id) ?? result.resumes[0] ?? null); if (!search) onCountChange(result.total); }
    }).catch(e => { if (active) { setError(e.message); setResumes([]); setSelected(null); } }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [offset, search, retry, onCountChange]);
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    async function refresh() {
      try {
        const { batch } = await api.formatStatus();
        if (!active) return;
        if (batch && lastFormatted.current !== null && batch.completed > lastFormatted.current) setRetry(n => n + 1);
        lastFormatted.current = batch?.completed ?? null;
        setFormatBatch(batch);
        if (batch && (batch.pending || batch.running)) timer = setTimeout(refresh, 2000);
      } catch (e) { if (active) setFormatError((e as Error).message); }
    }
    void refresh();
    return () => { active = false; clearTimeout(timer); };
  }, [formatRefresh]);
  async function upload(files: FileList | null) {
    if (!files?.length) return;
    setUploading(true); setUploadError(''); setUploadMessage('');
    try {
      const result = t.kind === 'evidence' ? await api.uploadPapers(files[0]) : await api.uploadResumes(Array.from(files));
      setUploadMessage(`${result.created} ${t.kind === 'evidence' ? (result.created === 1 ? 'paper' : 'papers') : (result.created === 1 ? 'resume' : 'resumes')} imported${result.reused ? ` · ${result.reused} already imported` : ''}.`);
      setQuery(''); setSearch(''); setOffset(0); setRetry(n => n + 1);
    } catch (e) { setUploadError((e as Error).message); }
    finally { setUploading(false); if (fileInput.current) fileInput.current.value = ''; }
  }
  async function formatAll() {
    setFormatBusy(true); setFormatError('');
    try {
      const { batch } = await api.formatAllResumes();
      setFormatBatch(batch);
      lastFormatted.current = batch.completed;
      setFormatRefresh(n => n + 1);
    } catch (e) { setFormatError((e as Error).message); }
    finally { setFormatBusy(false); }
  }
  async function importMalt() {
    setUploading(true); setUploadError(''); setUploadMessage('');
    try {
      const result = await api.importMalt({ token: maltToken, config: maltConfig, split: maltSplit,
        offset: maltOffset, count: maltCount });
      setMaltToken('');
      setUploadMessage(result.already_imported ? 'These MALT rows were already imported.' :
        `${result.created} ${result.created === 1 ? 'trajectory' : 'trajectories'} imported from MALT${result.reused ? ` · ${result.reused} already in the library` : ''}.`);
      if (result.skipped.length) setUploadError(`${result.skipped.length} ${result.skipped.length === 1 ? 'row was' : 'rows were'} skipped: ${result.skipped.slice(0, 3).map(item => `row ${item.row}: ${item.error}`).join('; ')}${result.skipped.length > 3 ? `; and ${result.skipped.length - 3} more` : ''}`);
      setQuery(''); setSearch(''); setOffset(0); setRetry(n => n + 1);
    } catch (e) { setUploadError((e as Error).message); }
    finally { setUploading(false); }
  }
  const formatActive = !!formatBatch && (formatBatch.pending > 0 || formatBatch.running > 0);
  return <><div className="launch-bar"><Button onClick={onExit}>Return to rubric</Button><span className="muted">{demoMode ? `All ${t.items}` : `Imported ${t.items}`} · {total} {search ? 'matching' : ''}</span>
    <input ref={fileInput} hidden type="file" accept={t.kind === 'evidence' ? '.csv,text/csv' : '.pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document'} multiple={t.kind !== 'evidence'} onChange={e => void upload(e.target.files)} />
    {!papers && canImport && <><Button className="resume-format-button" disabled={total === 0 || formatBusy || formatActive} onClick={() => void formatAll()} title="Send every imported resume's extracted text to OpenAI for layout formatting. Replaces library text; original extraction and saved pilot snapshots remain available."><Sparkles size={16} />{formatBusy ? 'Starting…' : 'AI format all'}</Button>
    <Button className="resume-upload-button" primary disabled={uploading} onClick={() => fileInput.current?.click()}><Upload size={16} />{uploading ? 'Importing…' : 'Upload files'}</Button></>}
    {t.kind === 'evidence' && canImport && <Button primary disabled={uploading} onClick={() => fileInput.current?.click()}>{uploading ? 'Importing…' : 'Import papers (CSV)'}</Button>}
    {t.kind === 'trajectory' && canImport && <Button primary onClick={() => setMaltOpen(open => !open)}>{maltOpen ? 'Close MALT import' : 'Import from Hugging Face'}</Button>}
  </div>{t.kind === 'evidence' && canImport && <p className="public-notice">Upload a UTF-8 CSV with Title and Abstract columns; optional columns: Authors, Year, Venue, DOI. Up to 50 papers per upload, 100 per workspace, and 1 MB per file. Importing does not call AI. Abstracts are used for screening; PDF/full-text import is available through the local installation.</p>}{uploadError && <div className="error-banner" role="alert">{uploadError}</div>}{uploadMessage && <div className="import-banner" role="status">{uploadMessage}</div>}
  {maltOpen && t.kind === 'trajectory' && canImport && <form className="import-banner" onSubmit={e => { e.preventDefault(); void importMalt(); }}>
    <strong>Import MALT trajectories</strong> · <a href="https://huggingface.co/datasets/metr-evals/malt-public" target="_blank" rel="noreferrer">Accept dataset terms</a>. The app uses your local Hugging Face login, or you can enter a read token for this request only.
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'end', gap: 12, marginTop: 10 }}>
      <label style={{ display: 'grid', gap: 4 }}>Read token (optional)<input type="password" autoComplete="off" value={maltToken} onChange={e => setMaltToken(e.target.value)} placeholder="Use local login" /></label>
      <label style={{ display: 'grid', gap: 4 }}>Config<input value={maltConfig} onChange={e => setMaltConfig(e.target.value)} /></label>
      <label style={{ display: 'grid', gap: 4 }}>Split<input value={maltSplit} onChange={e => setMaltSplit(e.target.value)} /></label>
      <label style={{ display: 'grid', gap: 4 }}>Starting row<input type="number" min="0" value={maltOffset} onChange={e => setMaltOffset(Number(e.target.value))} /></label>
      <label style={{ display: 'grid', gap: 4 }}>Rows (1–100)<input type="number" min="1" max="100" value={maltCount} onChange={e => setMaltCount(Number(e.target.value))} /></label>
      <Button type="submit" disabled={uploading}>{uploading ? 'Importing…' : 'Import rows'}</Button></div>
  </form>}
  {formatError && <div className="error-banner" role="alert">{formatError}</div>}
  {formatBatch && <div className="format-banner" role="status">AI formatting: {formatBatch.completed} of {formatBatch.total} resumes complete{formatActive ? '…' : '.'} {formatBatch.failed + formatBatch.interrupted > 0 && <span>{formatBatch.failed + formatBatch.interrupted} could not be formatted; their saved text was kept. </span>}{formatActive && formatBatch.workerRunning === false && <span>Waiting for the local worker to reconnect. </span>}Original extracted text and saved pilot snapshots are retained.
    {formatBatch.errors.length > 0 && <ul>{formatBatch.errors.map((item, i) => <li key={`${item.filename}-${i}`}>{item.filename}: {item.message}</li>)}</ul>}
  </div>}
  <div className="dashboard-body">
    <main className="resume-main"><div className="resume-scroll">{loading ? <p className="loading-message" role="status">Loading {t.items}…</p> : error ? <div className="loading-message" role="alert">{error} <Button onClick={() => setRetry(n => n + 1)}>Retry</Button></div> : selected ? <article>{selected.metadata?.steps ? <TrajectoryReader title={selected.name} steps={selected.metadata.steps} /> : <>{!selected.resume_html && <h1>{selected.name}</h1>}<div className="resume-file">{sourceLine(selected)}</div><hr /><ResumeDocument html={selected.resume_html} text={selected.resume_text} /></>}</article> : <div className="empty-rubric"><h2>No {t.items} found</h2><p>{search ? (papers ? 'Try another title.' : 'Try another name.') : t.kind === 'trajectory' ? 'Import selected MALT rows from Hugging Face, or use make import-trajectories with a JSONL export.' : papers ? 'Import an Elicit CSV with make import-evidence EVIDENCE_CSV=path/to/file.csv.' : 'Upload PDF or DOCX resumes to get started.'}</p></div>}</div></main>
    <aside className="detail-panel"><div className="panel-heading">{t.Item} library</div><div className="panel-content"><form className="resume-search" onSubmit={e => { e.preventDefault(); setOffset(0); setSearch(query.trim()); }}><label htmlFor="resume-search">{t.kind === 'trajectory' ? 'Find a trajectory' : papers ? 'Find a paper' : 'Find a candidate'}</label><input id="resume-search" value={query} maxLength={200} onChange={e => setQuery(e.target.value)} /><Button type="submit">Search</Button></form>
      {!loading && resumes.map(r => <button key={r.id} className={`resume-choice ${selected?.id === r.id ? 'selected' : ''}`} onClick={() => setSelected(r)}>{r.name}<span className="muted">{sourceLine(r)}</span></button>)}
      <div className="actions"><Button disabled={loading || offset === 0} onClick={() => setOffset(n => Math.max(0, n - 20))}>Previous</Button><Button disabled={loading || offset + resumes.length >= total} onClick={() => setOffset(n => n + 20)}>Next</Button><span className="muted">{total ? offset + 1 : 0}–{Math.min(offset + resumes.length, total)} / {total}</span></div>
    </div></aside>
  </div></>;
}
