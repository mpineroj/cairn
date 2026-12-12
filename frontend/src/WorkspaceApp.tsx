import { useCallback, useEffect, useRef, useState } from 'react';
import { X } from 'lucide-react';
import { api } from './api';
import { Button, Rail } from './components/ui';
import { LocalSettings } from './components/LocalSettings';
import { Dashboard } from './features/dashboard/Dashboard';
import { ResumeBrowser } from './features/resumes/ResumeBrowser';
import { SavedScreening } from './features/screening/SavedScreening';
import type { RailDestination, RailNavigationRequest } from './features/screening/Screening';
import type { Criterion, PreviewRun, Revision, SavedRun, Session, WorkspaceKind } from './types';
import { FULLTEXT_TERMS, TERMS, TermsContext } from './vocabulary';
import { configureTracking, flush, setTrackingContext, useTrackChange } from './tracking';
import { fillDemoStage, demoSteps } from './demoPresentation';

export function WorkspaceApp() {
  const [session, setSession] = useState<Session | null>(null);
  const workspaceId = useRef<string | undefined>(undefined);
  workspaceId.current = session?.workspace?.id;
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [criteria, setCriteria] = useState<Criterion[]>([]);
  const [sourceCount, setSourceCount] = useState(0);
  const [runs, setRuns] = useState<PreviewRun[]>([]);
  const [activeRun, setActiveRun] = useState<SavedRun | null>(null);
  const [railNavigation, setRailNavigation] = useState<RailNavigationRequest | null>(null);
  const railNavigationId = useRef(0);
  const [launching, setLaunching] = useState(false);
  const [opening, setOpening] = useState(false);
  const launchRequest = useRef<{ count: number; question: string; id: string } | null>(null);
  const launchBusy = useRef(false);
  const navigation = useRef(0);
  const savedRun = useCallback((next: SavedRun) => {
    setRuns(previous => previous.some(r => r.id === next.id) ? previous.map(r => r.id === next.id ? next : r) : [next, ...previous]);
  }, []);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [historyError, setHistoryError] = useState('');
  const [view, setView] = useState<'dashboard' | 'resumes'>('dashboard');
  const [tab, setTab] = useState<'rubric' | 'runs'>('rubric');
  const [addRequest, setAddRequest] = useState(0);
  const [presentationStep, setPresentationStep] = useState(0);
  const [dismissedOverlay, setDismissedOverlay] = useState<string | null>(null);
  const [presentationBusy, setPresentationBusy] = useState(false);
  const [presentationFilled, setPresentationFilled] = useState(false);
  const [presentationFillRequest, setPresentationFillRequest] = useState(0);
  const [demoCriterionOpen, setDemoCriterionOpen] = useState(false);
  const [demoPlaying, setDemoPlaying] = useState(false);
  const [presentationRenderVersion, setPresentationRenderVersion] = useState(0);
  const [presentationError, setPresentationError] = useState('');
  const [historyFocusRun, setHistoryFocusRun] = useState<string | null>(null);
  const presentationBusyRef = useRef(false);
  const consumeAddRequest = useCallback(() => setAddRequest(0), []);
  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const next = await api.session(); setSession(next);
      if (next.user) {
        const [rubric, corpus, history] = await Promise.all([api.criteria(), api.resumes(0, '', 1), api.runs()]);
        setCriteria(rubric.criteria); setSourceCount(corpus.total); setRuns(history.runs);
      } else { setCriteria([]); setSourceCount(0); setRuns([]); }
    } catch (e) { setError((e as Error).message); }
    finally { setLoading(false); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  // Fictional starter data alone does not enable the scripted presentation controls.
  const presentationEnabled = !!session?.demoEnabled && session.workspace?.kind === 'evidence';
  const outsideGuidedPilot = presentationEnabled && !!activeRun && activeRun.settings.provider !== 'demo_preset';
  const presentationKey = session?.workspace?.id ? `demo-presentation:${session.workspace.id}` : '';
  useEffect(() => {
    if (!presentationEnabled || !presentationKey) { setPresentationStep(0); return; }
    const saved = sessionStorage.getItem(presentationKey);
    if (!saved) { setPresentationStep(0); return; }
    try {
      const state = JSON.parse(saved) as { step: number; runId?: string };
      if (state.step < 0 || state.step > 6) return;
      setPresentationStep(state.step);
      if (state.runId) void api.run(state.runId).then(next => { savedRun(next); setActiveRun(next); })
        .catch(() => { sessionStorage.removeItem(presentationKey); setPresentationStep(0); });
    } catch { sessionStorage.removeItem(presentationKey); }
  }, [presentationEnabled, presentationKey, savedRun]);
  function setPresentation(step: number, runId?: string) {
    setDismissedOverlay(null);
    setPresentationStep(step);
    setPresentationFilled(false); setPresentationFillRequest(0); setPresentationError('');
    if (presentationKey) sessionStorage.setItem(presentationKey, JSON.stringify({ step, runId }));
  }
  async function fillPresentation() {
    if (presentationBusyRef.current || !presentationEnabled || presentationStep > 5) return;
    if (presentationStep === 3) { if (demoCriterionOpen && !demoPlaying) setPresentationFillRequest(n => n + 1); return; }
    presentationBusyRef.current = true; setPresentationBusy(true); setPresentationError('');
    try {
      if (presentationStep === 1 || presentationStep === 2) {
        if (!activeRun) throw new Error('Open the guided pilot first.');
        setPresentationFillRequest(n => n + 1);
      } else {
        const next = await fillDemoStage(presentationStep, { run: activeRun });
        if (next.criteria) setCriteria(next.criteria);
        if (next.run) { savedRun(next.run); setActiveRun(next.run); if (presentationStep >= 4) setPresentationRenderVersion(n => n + 1); }
      }
      setPresentationFilled(true);
    } catch (e) { setPresentationError((e as Error).message); }
    finally { presentationBusyRef.current = false; setPresentationBusy(false); }
  }
  function onPilotSaved(next: SavedRun) {
    savedRun(next);
    if (presentationEnabled && presentationStep === 1 && next.judgments[0]?.submitted) {
      setActiveRun(next); setPresentation(2, next.id);
    }
  }
  function onPresentationFeature(feature: 'assistant' | 'refinement' | 'testing') {
    if (!activeRun || !presentationEnabled) return;
    if (feature === 'assistant' && presentationStep === 2) setPresentation(3, activeRun.id);
    if (feature === 'refinement' && presentationStep === 3) setPresentation(4, activeRun.id);
    if (feature === 'testing' && presentationStep === 4 && activeRun.adjustment) setPresentation(5, activeRun.id);
  }
  function exitPilot() {
    const finishedId = activeRun?.id;
    const finishedPresentation = presentationEnabled && presentationStep === 5;
    dashboard('runs');
    if (finishedPresentation && finishedId) { setPresentation(6); setHistoryFocusRun(finishedId); }
  }
  useEffect(() => { configureTracking(!!session?.user && !!session.studyLogging, session?.csrfToken); }, [session]);
  useEffect(() => { if (!activeRun) setTrackingContext(null, null); }, [activeRun]);
  useTrackChange('navigation.view', [activeRun ? 'pilot' : view, tab, activeRun?.id ?? null, session?.workspace?.kind ?? null], () => ({
    view: activeRun ? 'pilot' : view, tab, run: activeRun?.id ?? null, workspace: session?.workspace?.kind ?? null }), { initial: true });
  useEffect(() => {
    if (!session?.user || activeRun) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    async function refreshHistory() {
      try { const next = await api.runs(); if (!cancelled) { setRuns(next.runs); setHistoryError(''); } }
      catch { if (!cancelled) setHistoryError('Run status could not refresh. Retrying shortly.'); }
      if (!cancelled) timer = setTimeout(refreshHistory, 3000);
    }
    void refreshHistory();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [session?.user, activeRun]);
  async function save(revision: Omit<Revision, 'version'>, previous?: Criterion) {
    const saved = await api.saveCriterion(revision, previous);
    setCriteria(all => previous ? all.map(c => c.id === saved.id ? saved : c) : [...all, saved]);
    return saved;
  }
  async function signOut() {
    try { await flush(); setSession(await api.logout()); setCriteria([]); setRuns([]); setActiveRun(null); setView('dashboard'); setAddRequest(0); }
    catch (e) { setError((e as Error).message); }
  }
  function dashboard(next: 'rubric' | 'runs') { navigation.current++; setRailNavigation(null); setOpening(false); setActiveRun(null); setHistoryFocusRun(null); setView('dashboard'); setTab(next); }
  async function launch(count: number, question: string) {
    if (launchBusy.current) return;
    launchBusy.current = true; setLaunching(true); setError('');
    const nav = ++navigation.current;
    if (!launchRequest.current || launchRequest.current.count !== count || launchRequest.current.question !== question) launchRequest.current = { count, question, id: crypto.randomUUID() };
    try {
      const guidedLaunch = presentationEnabled && presentationStep === 0 && count === 1;
      const next = await api.createRun(count, launchRequest.current.id, guidedLaunch, { text: question, workspace_id: session!.workspace!.id, expected_version: session!.workspace!.question_version ?? 0 });
      savedRun(next); launchRequest.current = null;
      const frozen = next.settings.review_question;
      if (frozen) setSession(previous => previous?.workspace ? { ...previous, workspace: {
        ...previous.workspace, review_question: frozen.text, question_version: frozen.version,
      } } : previous);
      if (navigation.current === nav) { setActiveRun(next); if (guidedLaunch) setPresentation(1, next.id); }
    } catch (e) { if (navigation.current === nav) setError((e as Error).message); }
    finally { launchBusy.current = false; setLaunching(false); }
  }
  async function openRun(id: string) {
    const nav = ++navigation.current; setError(''); setOpening(true);
    try { const next = await api.run(id); if (navigation.current === nav) { savedRun(next); setActiveRun(next); } }
    catch (e) { if (navigation.current === nav) setError((e as Error).message); }
    finally { if (navigation.current === nav) setOpening(false); }
  }
  function browse() { navigation.current++; setRailNavigation(null); setOpening(false); setActiveRun(null); setView('resumes'); }
  function applyRailNavigation(destination: RailDestination) {
    if (destination === 'browse') browse();
    else { dashboard(destination === 'runs' ? 'runs' : 'rubric'); if (destination === 'add') setAddRequest(n => n + 1); }
  }
  function navigateRail(destination: RailDestination) {
    if (activeRun) setRailNavigation({ id: ++railNavigationId.current, destination });
    else applyRailNavigation(destination);
  }
  async function selectWorkspace(kind: WorkspaceKind) {
    if (kind === session?.workspace?.kind || launchBusy.current) return;
    setError('');
    try {
      await api.selectWorkspace(kind);
      navigation.current++; launchRequest.current = null;
      setActiveRun(null); setOpening(false); setView('dashboard'); setTab('rubric'); setAddRequest(0);
      await load();
    } catch (e) { setError((e as Error).message); }
  }
  if (loading) return <div className="access-screen" role="status">Loading workspace…</div>;
  if (!session?.user && error) return <main className="access-screen"><div className="access-card"><h1>Screening workspace</h1><p role="alert" className="error-text">{error}</p><Button onClick={load}>Retry connection</Button></div></main>;
  if (!session?.user) return <Login session={session} error={error} onRetry={load} onLogin={load} />;
  return <TermsContext.Provider value={session.workspace?.kind === 'evidence' && session.workspace.text_scope === 'full_text' ? FULLTEXT_TERMS : TERMS[session.workspace?.kind ?? 'resume']}><div className={`app${presentationEnabled && presentationStep < 6 ? ' has-demo-controls' : ''}`}><Rail onAdd={() => navigateRail('add')} onHistory={() => navigateRail('runs')} onRubric={() => navigateRail('rubric')} onBrowse={() => navigateRail('browse')} onSettings={session.canManageSettings ? () => setSettingsOpen(true) : undefined} onSignOut={!session.autoLogin ? () => void signOut() : undefined} />
    <div className="workspace">{!activeRun && <header className="header"><span className="screen-title">{session.demoEnabled ? 'Demo dashboard' : session.publicSandbox ? 'Cairn' : session.participant ? 'Dashboard' : 'Development dashboard'}</span><WorkspaceSwitch session={session} disabled={launching || opening} onSelect={kind => void selectWorkspace(kind)} /></header>}
      {session.publicSandbox && !activeRun && <div className="public-notice">Start with your review question and criteria. Browse two fictional paper abstracts or import your own.</div>}
      {opening && <div className="loading-message" role="status">Opening pilot…</div>}
      {historyError && !activeRun && <div className="error-banner" role="status">{historyError}</div>}
      {error && <div className="error-banner" role="alert">{error} <Button onClick={load}>Reload workspace</Button></div>}
      {activeRun ? <SavedScreening key={`${activeRun.id}:${presentationRenderVersion}`} initialRun={activeRun} presentationStep={presentationEnabled ? presentationStep : undefined} presentationFillRequest={presentationFillRequest} onDemoCriterionOpen={setDemoCriterionOpen} onDemoPlayingChange={setDemoPlaying} onPresentationFeature={onPresentationFeature} onRubric={setCriteria} onSaved={onPilotSaved} onExit={exitPilot} navigationRequest={railNavigation} onNavigate={applyRailNavigation} /> : view === 'resumes' ? <ResumeBrowser onExit={() => dashboard('rubric')} onCountChange={setSourceCount} canImport={!!session.publicSandbox || !session.participant} demoMode={session.demoEnabled} /> : <Dashboard questionWorkspace={session.workspace ?? undefined} onQuestionSaved={workspace => setSession(previous => previous?.workspace?.id === workspace.id ? { ...previous, workspace } : previous)} criteria={criteria} onCriteria={next => { if (workspaceId.current === session.workspace?.id) setCriteria(next); }} onRemoveCriterion={async criterion => {
        const id = session.workspace!.id;
        await api.removeCriterion(id, criterion);
        if (workspaceId.current === id) setCriteria(all => all.filter(c => c.id !== criterion.id));
      }} onSaveCriterion={save} runs={runs} onLaunch={count => void launch(count, session.workspace?.review_question ?? '')} launching={launching} onOpen={openRun} tab={tab} onTab={setTab} addRequest={addRequest} onAddHandled={consumeAddRequest} sourceCount={sourceCount} preview={false} onBrowse={browse} demoMode={session.demoEnabled} focusRunId={historyFocusRun} />}
    </div>
    {presentationEnabled && presentationStep < 6 && !outsideGuidedPilot && <>
      {dismissedOverlay !== `step-${presentationStep}` && <aside className="demo-presentation-overlay" aria-label={`Demo step ${presentationStep}`}>
        <button type="button" className="demo-overlay-close" aria-label="Close step overlay" onClick={() => setDismissedOverlay(`step-${presentationStep}`)}><X size={15} /></button>
        <span className="demo-presentation-number">STEP {presentationStep}</span>
        <strong>{demoSteps[presentationStep].title}</strong>
        <span className="demo-presentation-subtitle">{demoSteps[presentationStep].subtitle}</span>
        {demoSteps[presentationStep].failure && <span className="demo-presentation-failure">↺ {demoSteps[presentationStep].failure}</span>}
      </aside>}
      <div className="demo-presentation-controls">
        <Button primary disabled={presentationBusy || presentationFilled || launching || opening || (presentationStep === 3 && (!demoCriterionOpen || demoPlaying))} onClick={() => void fillPresentation()}>
          {presentationStep === 3 ? demoPlaying ? 'Playing example…' : 'Play example exchange' : presentationBusy ? 'Filling stage…' : presentationFilled ? 'Stage ready · continue in app' : ['Fill rubric', 'Fill human judgment', 'Show comparison', '', 'Fill rubric revision', 'Run revised test'][presentationStep]}
        </Button>
        {presentationError && <div className="demo-presentation-error" role="alert">{presentationError}</div>}
      </div>
    </>}
    {outsideGuidedPilot && presentationStep < 6 && <>
      {dismissedOverlay !== 'walkthrough' && <aside className="demo-presentation-overlay" aria-label="One-paper walkthrough">
        <button type="button" className="demo-overlay-close" aria-label="Close step overlay" onClick={() => setDismissedOverlay('walkthrough')}><X size={15} /></button>
        <span className="demo-presentation-number">DEMO WALKTHROUGH</span>
        <strong>Use one paper</strong>
        <span className="demo-presentation-subtitle">Return to the rubric and launch a one-paper pilot.</span>
      </aside>}
      <div className="demo-presentation-controls"><Button primary onClick={() => navigateRail('rubric')}>Return to rubric</Button></div>
    </>}
    {settingsOpen && session.canManageSettings && <LocalSettings onClose={() => setSettingsOpen(false)} workspace={session.workspace ?? undefined}
      onWorkspaceReset={() => {
        if (presentationKey) sessionStorage.removeItem(presentationKey);
        setPresentationStep(0); setDismissedOverlay(null); setPresentationFilled(false); setPresentationFillRequest(0);
        setSettingsOpen(false); dashboard('rubric'); void load();
      }} demoSwitchDisabled={!!activeRun || launching || opening} onDemoChanged={() => { setSettingsOpen(false); dashboard('rubric'); void load(); }} />}
  </div></TermsContext.Provider>;
}

// Each workspace kind keeps its own library, rubric, and pilots; switching reloads the dashboard.
function WorkspaceSwitch({ session, disabled, onSelect }: { session: Session; disabled: boolean; onSelect: (kind: WorkspaceKind) => void }) {
  if (session.demoEnabled) return null;
  const workspaces = session.workspaces ?? [];
  const current = session.workspace?.kind ?? 'resume';
  if (workspaces.length < 2) return <span className="subtitle">{session.workspace?.name}</span>;
  return <div className="segments workspace-switch" role="group" aria-label="Workspace">{workspaces.map(w =>
    <button type="button" key={w.kind} title={w.name} aria-pressed={w.kind === current} disabled={disabled} onClick={() => onSelect(w.kind)}>{TERMS[w.kind].Items}</button>)}</div>;
}

function Login({ session, error: serverError, onRetry, onLogin }: { session: Session | null; error: string; onRetry: () => Promise<void>; onLogin: () => Promise<void> }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const fields = <>
    <label htmlFor="username">Username</label><input id="username" autoComplete="username" value={username} onChange={e => setUsername(e.target.value)} required />
    <label htmlFor="password">Password</label><input id="password" type="password" autoComplete="current-password" value={password} onChange={e => setPassword(e.target.value)} required />
    <div className="actions"><Button primary type="submit" disabled={busy || !!serverError}>{busy ? 'Signing in…' : 'Sign in'}</Button>{!session?.publicSandbox && <a href="/?demo=1">Open UI preview</a>}</div>
  </>;
  return <main className="access-screen"><form className="access-card" onSubmit={async e => {
    e.preventDefault(); setBusy(true); setError('');
    try { await api.login(username, password); setPassword(''); await onLogin(); }
    catch (err) { setError((err as Error).message); }
    finally { setBusy(false); }
  }}><h1>{session?.publicSandbox ? 'Cairn' : 'Screening workspace'}</h1>
    <p className="muted">{session?.publicSandbox ? 'Explore and refine your screening judgment.' : 'Sign in to your local development workspace.'}</p>
    {session?.guestAccess && <>
      <p>Start with your own question and criteria. Try example papers or import your own.</p>
      <p className="muted">Use non-sensitive material. AI features send selected text to OpenAI.</p>
      <details><summary>About this demo</summary><p>Up to {session.aiCallLimit} AI requests per workspace, subject to the shared allowance. Work is saved on this server; access stays in this browser until you sign out or clear cookies. Example papers are fictional.</p></details>
      <Button primary type="button" disabled={busy} onClick={async () => {
        setBusy(true); setError('');
        try { await api.startGuest(); await onLogin(); }
        catch (err) { setError((err as Error).message); }
        finally { setBusy(false); }
      }}>{busy ? 'Opening workspace…' : 'Try Cairn'}</Button>
    </>}
    {(serverError || error) && <p role="alert" className="error-text">{error || serverError}</p>}
    {serverError && <Button type="button" onClick={onRetry}>Retry connection</Button>}
    {session?.guestAccess ? <details className="access-code"><summary>Have an access code?</summary>{fields}</details> : fields}
  </form></main>;
}
