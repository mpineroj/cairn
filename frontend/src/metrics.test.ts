import { expect, it } from 'vitest';
import { agreementText, criterionCounts, rubricAgreement, runStatus } from './metrics';
import type { PreviewRun } from './types';

const config = { provider: 'openai', model: 'chosen-model' };
const run: PreviewRun = { id: 'run', created: '', total: 2, judgments: [], settings: config,
  criteria: [{ id: 'c', revisions: [{ version: 1, name: 'Outcomes', instruction: 'Measure', strict: true }] }],
  metrics: { agreement: { matches: 1, compared: 2 }, progress: { submitted: 2, completed: 2, revealed: 2, pending: 0, running: 0, failed: 0 },
    criteria: { c: { version: 1, overrides: 1, reviewed: 2 } } } };

it('separates missing observations from actual zero agreement', () => {
  expect(agreementText({ matches: 0, compared: 0 })).toBe('—');
  expect(agreementText({ matches: 0, compared: 2 })).toBe('0% (0/2)');
  expect(agreementText(run.metrics!.agreement)).toBe('50% (1/2)');
});
it('only pools matching rubric versions and provider/model for dashboard agreement', () => {
  const changed = structuredClone(run); changed.criteria[0].revisions[0].version = 2;
  expect(rubricAgreement([run, changed, { ...run, settings: { ...config, model: 'other' } },
    { ...run, settings: { provider: 'fake', model: config.model } }], run.criteria, config)).toEqual({ matches: 1, compared: 2 });
  expect(criterionCounts([run], 'c', 2)).toEqual({ reviewed: 0, overrides: 0 });
});
it('does not call a submitted run complete while model work or review remains', () => {
  const withProgress = (patch: object) => ({ ...run, metrics: { ...run.metrics!, progress: { ...run.metrics!.progress, ...patch } } });
  expect(runStatus(run)).toBe('Complete');
  expect(runStatus(withProgress({ completed: 1, pending: 1 }))).toBe('Waiting for model');
  expect(runStatus(withProgress({ revealed: 1 }))).toBe('Ready to review');
  expect(runStatus(withProgress({ completed: 1, failed: 1 }))).toBe('Needs attention');
});
