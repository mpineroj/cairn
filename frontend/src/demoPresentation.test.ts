import { afterEach, expect, it, vi } from 'vitest';
import { api } from './api';
import { demoCriteria, fillDemoStage } from './demoPresentation';
import { sampleRun } from './features/signals/fixtures';

afterEach(() => vi.restoreAllMocks());

it('keeps the discussion open and fills final judgments for the regression test', async () => {
  let run = sampleRun('overlap');
  run.settings.provider = 'demo_preset';
  run.criteria = demoCriteria.map(([name, instruction], index) => ({
    id: `criterion-${index}`, revisions: [{ version: 1, name, instruction, strict: true }],
  }));
  run.judgments[0].overrides = {};
  vi.spyOn(api, 'run').mockImplementation(async () => run);
  const send = vi.spyOn(api, 'sendDiscussionMessage');
  const finish = vi.spyOn(api, 'finishDiscussion');
  const save = vi.spyOn(api, 'saveOverrides').mockImplementation(async (_run, _index, judgment) => {
    run = { ...run, judgments: [judgment] }; return run;
  });
  await fillDemoStage(3, { run });
  expect(send).not.toHaveBeenCalled();
  expect(finish).not.toHaveBeenCalled();
  expect(save).not.toHaveBeenCalled();
  const test = vi.spyOn(api, 'startRubricTest').mockResolvedValue({ test: {
    id: 'test', created: '', criteria: run.criteria, settings: run.settings, items: [],
  } });
  await fillDemoStage(5, { run });
  expect(run.judgments[0].overrides).toEqual({ 'criterion-0': 'Yes', 'criterion-1': 'Yes', 'criterion-2': 'No' });
  expect(test).toHaveBeenCalledOnce();
});
