import { lazy, Suspense } from 'react';
import PreviewApp from './PreviewApp';
import { WorkspaceApp } from './WorkspaceApp';

const SignalLab = import.meta.env.DEV ? lazy(() => import('./features/signals/SignalLab')) : null;

export default function App() {
  if (SignalLab && new URLSearchParams(location.search).get('dev') === 'signals') return <Suspense fallback={<div className="access-screen">Loading signal testing…</div>}><SignalLab /></Suspense>;
  // Public builds always use the persisted workflow, even if a preview query is supplied.
  const mode = new URLSearchParams(location.search).get('demo');
  return import.meta.env.VITE_PUBLIC_SANDBOX !== '1' && (mode === '1' || mode === 'blank') ? <PreviewApp /> : <WorkspaceApp />;
}
