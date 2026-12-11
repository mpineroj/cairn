// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { api } from '../../api';
import { sampleRun } from '../signals/fixtures';
import type { RubricTest } from '../../types';
import { RubricTesting } from './RubricTesting';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('starts only on click and shows the overall and criterion outputs for every pilot resume', async () => {
  const user = userEvent.setup();
  const run = sampleRun('overlap');
  run.total = 2;
  run.items.push({ ...run.items[0], id: 'sample-item-2', resume: { ...run.items[0].resume, id: 'sample-resume-2', name: 'Alex Rivera' } });
  run.judgments[0].overrides.deployment = 'No';
  run.judgments.push({ ...structuredClone(run.judgments[0]), overall_override: 'Exclude', overrides: {} });
  run.results.push({ status: 'completed', provider: 'fake', result: {
    decision: 'Maybe', score: 3, rationale: 'Original pilot reason 2',
    criteria: { deployment: { answer: 'Maybe', rationale: 'Original criterion reason 2' } },
  } });
  run.results[0]!.result!.criteria.deployment.overview = 'Original summary';
  const result: RubricTest = {
    id: 'test-1', created: '', settings: run.settings, criteria: run.criteria,
    items: run.items.map((item, position) => ({ id: item.id, name: item.resume.name, position, status: 'completed' as const,
      result: { decision: position ? 'Exclude' : 'Maybe', score: position ? 2 : 4,
        rationale: `Overall reason ${position + 1}`, criteria: { deployment: { answer: position ? 'No' : 'Yes',
          overview: `Revised summary ${position + 1}`, rationale: `Criterion reason ${position + 1}`,
          detail: { introduction: { text: 'Detailed explanation', citations: ['Quoted resume text'] }, claims: [{ text: 'The study measured adoption.', quote: 'Adoption was measured across sites.' }],
            synthesis: { text: 'Detailed synthesis', citations: [] } } } } },
      error: null, attempt: 1 })),
  };
  vi.spyOn(api, 'rubricTest').mockResolvedValue({ test: null });
  const start = vi.spyOn(api, 'startRubricTest').mockResolvedValue({ test: result });
  const { container } = render(<RubricTesting run={run} saved={run} onBack={vi.fn()} onFinish={vi.fn()} />);
  expect(start).not.toHaveBeenCalled();
  await user.click(await screen.findByRole('button', { name: 'Run test on all 2 resumes' }));
  expect(start).toHaveBeenCalledTimes(1);
  expect(screen.getByRole('heading', { name: 'Jamie Parker' })).toBeTruthy();
  expect(screen.getByRole('heading', { name: 'Alex Rivera' })).toBeTruthy();
  expect(screen.getByText('Overall reason 1')).toBeTruthy();
  expect(screen.getByText('Overall reason 2')).toBeTruthy();
  expect(screen.getByText('2 of 2 complete')).toBeTruthy();
  expect(screen.getAllByText('Production Python experience')).toHaveLength(2);
  expect(screen.queryByText(/resumes from this pilot/)).toBeNull();
  const cards = container.querySelectorAll<HTMLElement>('.adjustment-test-item');
  expect(cards[0].classList.contains('judgment-flipped')).toBe(true);
  expect(cards[1].classList.contains('new-agreement')).toBe(true);
  expect(within(cards[1]).getByText('Judgment changed')).toBeTruthy();
  expect(within(cards[1]).getByText('New agreement')).toBeTruthy();
  expect(within(cards[0]).getByText('Not aligned')).toBeTruthy();
  expect(within(cards[1]).getByText('Aligned')).toBeTruthy();
  expect(within(cards[0]).getByText('Final reviewer: Exclude')).toBeTruthy();
  expect(cards[0].querySelector('.adjustment-test-overall .adjustment-alignment')?.textContent).toContain('Not aligned');
  expect(Array.from(cards[0].querySelectorAll('.adjustment-test-overall > div'), cell => cell.querySelector('strong')?.textContent)).toEqual(['Overall LLM judgment', 'Evidence score', 'Human alignment']);
  expect(cards[0].querySelector('.adjustment-test-item-heading .adjustment-test-status')).toBeNull();
  expect(cards[0].querySelector('.adjustment-test-overall .adjustment-test-status')?.textContent).toBe('Maybe');
  expect(screen.queryByRole('button', { name: 'Review' })).toBeNull();
  await user.click(within(cards[0]).getByRole('button', { name: 'Compare with pilot' }));
  expect(cards[0].classList.contains('comparing')).toBe(true);
  expect(cards[1].classList.contains('comparing')).toBe(false);
  expect(screen.getByRole('heading', { name: 'Model outputs under the revised rubric' })).toBeTruthy();
  expect(screen.queryByText('Original pilot reason 2')).toBeNull();
  expect(within(cards[0]).getByText('Pilot')).toBeTruthy();
  expect(within(cards[0]).getByText('Revised')).toBeTruthy();
  expect(within(cards[0]).getByLabelText('Final human judgment: Fails')).toBeTruthy();
  expect(Array.from(cards[0].querySelector('.adjustment-compare-answers')!.children, element => element.getAttribute('aria-label'))).toEqual([
    'Final human judgment: Fails',
    'Original pilot LLM judgment: Meets',
    'then',
    'Revised rubric LLM judgment: Meets',
  ]);
  expect(within(cards[0]).getByText('Differs from revised rubric')).toBeTruthy();
  expect(cards[0].querySelectorAll('.adjustment-compare-overview .adjustment-compare-side')).toHaveLength(3);
  expect(within(cards[0]).getByLabelText('Original pilot LLM judgment')).toBeTruthy();
  expect(within(cards[0]).getByLabelText('Revised rubric LLM judgment')).toBeTruthy();
  expect(Array.from(cards[0].querySelector('.adjustment-compare-overview')!.children, element => element.getAttribute('aria-label'))).toEqual([
    'Final human judgment and alignment with the revised rubric',
    'Original pilot LLM judgment compared with revised rubric LLM judgment',
  ]);
  expect(Array.from(cards[0].querySelector('.adjustment-compare-models')!.children, element => element.getAttribute('aria-label'))).toEqual([
    'Original pilot LLM judgment',
    'then',
    'Revised rubric LLM judgment',
  ]);
  expect(cards[0].querySelector('.adjustment-compare-overview > .adjustment-compare-side.human.divergent')?.textContent).toContain('Exclude');
  expect(cards[0].querySelector('.adjustment-compare-side.human .adjustment-compare-human-decision')?.textContent).toBe('Exclude');
  expect(container.querySelector('.adjustment-compare-criterion[open]')).toBeNull();
  await user.click(within(cards[0]).getByText('Production Python experience'));
  expect(cards[0].querySelector('.adjustment-compare-criterion[open]')).not.toBeNull();
  expect(screen.getByText('Python work is mentioned.')).toBeTruthy();
  expect(screen.getByText('Original summary')).toBeTruthy();
  expect(screen.getByText('Revised summary 1')).toBeTruthy();
  expect(screen.getByText('Overall reason 1')).toBeTruthy();
  expect(cards[0].querySelector('blockquote')).toBeNull();
  await user.click(within(cards[0]).getByRole('button', { name: 'Hide comparison' }));
  expect(screen.queryByText('Python work is mentioned.')).toBeNull();
  await user.click(within(cards[0]).getByText('Production Python experience'));
  expect(screen.getAllByText('Quoted resume text')).toHaveLength(2);
  const claim = within(cards[0]).getByText('The study measured adoption.').closest('details')!;
  expect(claim.hasAttribute('open')).toBe(false);
  await user.click(within(claim).getByText('The study measured adoption.'));
  expect(claim.hasAttribute('open')).toBe(true);
  expect(within(claim).getByText('Adoption was measured across sites.')).toBeTruthy();
  await user.click(within(claim).getByText('The study measured adoption.'));
  expect(claim.hasAttribute('open')).toBe(false);
  await user.click(within(cards[1]).getByRole('button', { name: 'Compare with pilot' }));
  expect(within(cards[1]).getByLabelText('Final human judgment: Maybe')).toBeTruthy();
  expect(cards[1].querySelector('.adjustment-compare-side.human.aligned')?.textContent).toContain('Aligned with revised rubric');
});
