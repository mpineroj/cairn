import { api } from './api';
import { adjustmentDraft } from './features/screening/RubricAdjustment';
import { current } from './types';
import type { Criterion, Judgment, SavedRun } from './types';

export const demoSteps: { title: string; subtitle: string; failure?: string }[] = [
  { title: 'Draft criteria', subtitle: 'Name each criterion; define it separately.' },
  { title: 'Human input first', subtitle: 'Judge before seeing the model.' },
  { title: 'Compare judgements', subtitle: 'Find the disagreement by criterion.', failure: 'Failure 1' },
  { title: 'Grounded Debate', subtitle: 'Ask what the paper actually supports.', failure: 'Failure 2' },
  { title: 'Rubric Refinement', subtitle: 'Make the DPI threshold explicit.' },
  { title: 'Regression test', subtitle: 'Original · revised · reviewer.', failure: 'Failure 3' },
];

export const demoCriteria = [
  ['Empirical public outcomes', 'The study reports measured outcomes for people using a digital public infrastructure system.'],
  ['Original empirical research', 'The study uses data to evaluate a digital public service.'],
  ['Digital public infrastructure relevance', 'The study examines a digital public infrastructure system used for public services.'],
] as const;

const initialComment = 'I am not sure one municipal benefits portal counts as digital public infrastructure. I would expect a shared system or broader deployment, and the abstract does not establish that.';
export const debateQuestions = [
  'Processing time improved, but do we know whether residents actually received benefits?',
  'Does this before-and-after comparison establish that the portal caused the change?',
  'What evidence shows that this municipal portal is shared infrastructure or deployed beyond one office?',
] as const;
export const outcomeConcession = 'I overlooked faster processing as an outcome for people using the service. I agree it counts, so this criterion is met.';
const revisedInstruction = 'The study examines digital infrastructure used to deliver public services across agencies or a broader population. A portal operated solely by one municipal office does not meet this criterion unless the study shows shared infrastructure or broader deployment.';
const reflection = 'The benefits-portal paper exposed an unclear scale threshold. I initially marked DPI relevance Maybe, then decided that a portal operated by one municipal office is not enough without evidence of shared infrastructure or broader deployment. I revised that criterion and will check the effect on this saved paper.';

function criterion(run: SavedRun, name: string) {
  const found = run.criteria.find(item => current(item).name === name);
  if (!found) throw new Error(`The walkthrough needs the “${name}” criterion. Reset Demo to start a blank rubric.`);
  return found.id;
}

async function fillFinalHumanJudgment(run: SavedRun): Promise<SavedRun> {
  const judgment = run.judgments[0];
  const finalOverrides: Judgment['overrides'] = {
    [criterion(run, demoCriteria[0][0])]: 'Yes',
    [criterion(run, demoCriteria[1][0])]: 'Yes',
    [criterion(run, demoCriteria[2][0])]: 'No',
  };
  if (judgment.overall_override === 'Exclude'
      && Object.entries(finalOverrides).every(([id, answer]) => judgment.overrides[id] === answer)) return run;
  return api.saveOverrides(run, 0, { ...judgment, overall_override: 'Exclude', overrides: { ...judgment.overrides, ...finalOverrides } });
}

export function filledDemoJudgment(run: SavedRun): Judgment {
  const ids = demoCriteria.map(([name]) => criterion(run, name));
  return { ...run.judgments[0], decision: 'Maybe', score: 3,
    criterion_judgments: { [ids[0]]: 'No', [ids[1]]: 'Yes', [ids[2]]: 'Maybe' },
    initial_comments: [{ content: initialComment, quotes: [], criterion_ids: [ids[2]] }] };
}

export async function fillDemoStage(step: number, input: { run: SavedRun | null }): Promise<{ run: SavedRun | null; criteria?: Criterion[] }> {
  if (step === 0) {
    let criteria = (await api.criteria()).criteria;
    for (const [name, instruction] of demoCriteria) {
      const existing = criteria.find(item => current(item).name === name);
      if (existing && current(existing).instruction === instruction) continue;
      const saved = await api.saveCriterion({ name, instruction, strict: true, weight: 'medium' }, existing);
      criteria = existing ? criteria.map(item => item.id === saved.id ? saved : item) : [...criteria, saved];
    }
    if (criteria.length !== 3) throw new Error('The scripted pilot needs exactly three criteria. Reset Demo to start again.');
    return { run: null, criteria };
  }
  let run = input.run;
  if (!run) throw new Error('Open the one-paper demo pilot before filling this stage.');
  if (run.settings.provider !== 'demo_preset') throw new Error('This walkthrough needs its preset pilot. Reset Demo, fill the rubric, then launch one paper.');
  if (step === 3) {
    run = await api.run(run.id);
  } else if (step === 4) {
    run = await api.run(run.id);
    const dpiId = criterion(run, demoCriteria[2][0]);
    if (!run.adjustment || run.adjustment.criteria.find(item => item.id === dpiId)?.instruction !== revisedInstruction || run.adjustment.reflection !== reflection) {
      const draft = adjustmentDraft(run, run);
      const adjusted = await api.saveAdjustment(run, { ...draft,
        criteria: draft.criteria.map(item => item.id === dpiId ? { ...item, instruction: revisedInstruction } : item), reflection });
      run = adjusted;
    }
  } else if (step === 5) {
    run = await fillFinalHumanJudgment(await api.run(run.id));
    await api.startRubricTest(run);
  }
  return { run };
}
