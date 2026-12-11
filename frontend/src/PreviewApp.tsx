import { useCallback, useRef, useState } from 'react';
import { Rail } from './components/ui';
import { Dashboard } from './features/dashboard/Dashboard';
import { Screening } from './features/screening/Screening';
import type { RailDestination, RailNavigationRequest } from './features/screening/Screening';
import { createRoutedPreviewRun, exampleCriteria, exampleRuns } from './fixtures/preview';
import { current } from './types';
import type { Criterion, PreviewRun, RubricAdjustment } from './types';

export default function PreviewApp() {
  const demo = new URLSearchParams(location.search).get('demo') === '1';
  const [criteria, setCriteria] = useState<Criterion[]>(() => demo ? structuredClone(exampleCriteria) : []);
  const [runs, setRuns] = useState<PreviewRun[]>(() => demo ? exampleRuns() : []);
  const [activeRun, setActiveRun] = useState<string | null>(null);
  const [railNavigation, setRailNavigation] = useState<RailNavigationRequest | null>(null);
  const railNavigationId = useRef(0);
  const [tab, setTab] = useState<'rubric' | 'runs'>('rubric');
  const [addRequest, setAddRequest] = useState(0);
  const consumeAddRequest = useCallback(() => setAddRequest(0), []);
  const run = runs.find(r => r.id === activeRun);
  const dashboard = (next: 'rubric' | 'runs') => { setRailNavigation(null); setActiveRun(null); setTab(next); };
  function applyRailNavigation(destination: RailDestination) {
    dashboard(destination === 'runs' ? 'runs' : 'rubric');
    if (destination === 'add') setAddRequest(n => n + 1);
  }
  function navigateRail(destination: RailDestination) {
    if (run) setRailNavigation({ id: ++railNavigationId.current, destination });
    else applyRailNavigation(destination);
  }
  function launch(total: number) {
    const next = createRoutedPreviewRun(criteria, total);
    setRuns(previous => [next, ...previous]); setActiveRun(next.id);
  }
  async function adjust(draft: RubricAdjustment): Promise<RubricAdjustment> {
    const baseline = run?.adjustment?.criteria ?? run!.criteria.map(c => ({ id: c.id, ...current(c) }));
    const updated = draft.criteria.map((c, i) => {
      const changed = (['name', 'instruction', 'strict'] as const).some(key => c[key] !== baseline[i][key])
        || (c.weight ?? 'medium') !== (baseline[i].weight ?? 'medium');
      if (changed && current(criteria.find(v => v.id === c.id)!).version !== c.version) throw new Error('This criterion changed since the pilot. Reopen the active rubric to reconcile your edits.');
      return { ...c, version: c.version + (changed ? 1 : 0) };
    });
    setCriteria(previous => previous.map(c => {
      const revision = updated.find(v => v.id === c.id);
      return revision && revision.version > current(c).version ? { ...c, revisions: [...c.revisions, revision] } : c;
    }));
    return { ...draft, criteria: updated, version: draft.version + 1, saved_at: new Date().toISOString() };
  }
  return <div className="app">
    <Rail onAdd={() => navigateRail('add')} onHistory={() => navigateRail('runs')} onRubric={() => navigateRail('rubric')} />
    <div className="workspace">
      {run ? <Screening key={run.id} run={run} onAdjust={adjust} onExit={() => dashboard('rubric')} navigationRequest={railNavigation} onNavigate={applyRailNavigation} onChange={updated => setRuns(previous => previous.map(r => r.id === updated.id ? updated : r))} /> : <>
        <header className="header"><span className="screen-title">Development dashboard</span><span className="subtitle">Resume screening preview</span></header>
        <Dashboard criteria={criteria} onCriteria={setCriteria} runs={runs} onLaunch={launch} onOpen={setActiveRun} tab={tab} onTab={setTab} addRequest={addRequest} onAddHandled={consumeAddRequest} />
      </>}
    </div>
  </div>;
}
