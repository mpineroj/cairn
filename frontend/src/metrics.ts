import { current } from './types';
import type { AgreementCounts, Criterion, PreviewRun } from './types';

export function agreementText(value?: AgreementCounts) {
  return value?.compared ? `${Math.round(100 * value.matches / value.compared)}% (${value.matches}/${value.compared})` : '—';
}

export function rubricAgreement(runs: PreviewRun[], criteria: Criterion[], config?: { provider: string; model: string }) {
  const signature = (rubric: Criterion[]) => JSON.stringify(rubric.map(c => [c.id, current(c).version]).sort());
  return runs.filter(r => signature(r.criteria) === signature(criteria) &&
    r.settings?.provider === config?.provider && r.settings?.model === config?.model)
    .reduce((total, r) => ({ matches: total.matches + (r.metrics?.agreement.matches ?? 0),
      compared: total.compared + (r.metrics?.agreement.compared ?? 0) }), { matches: 0, compared: 0 });
}

export function criterionCounts(runs: PreviewRun[], id: string, version: number) {
  return runs.reduce((counts, run) => {
    const row = run.metrics?.criteria[id];
    if (row?.version === version) { counts.reviewed += row.reviewed; counts.overrides += row.overrides; }
    return counts;
  }, { reviewed: 0, overrides: 0 });
}

export function runStatus(run: PreviewRun) {
  const p = run.metrics?.progress;
  if (run.target != null && run.total < run.target) return p?.failed ? 'Needs attention' : 'In progress';
  if (!p) return run.judgments.every(j => j.submitted) ? 'Complete' : 'In progress';
  if (p.failed) return 'Needs attention';
  if (p.completed === run.total && p.submitted === run.total && p.revealed === run.total) return 'Complete';
  if (p.submitted === run.total) return p.completed === run.total ? 'Ready to review' : 'Waiting for model';
  return 'In progress';
}
