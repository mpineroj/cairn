// @vitest-environment jsdom
import { StrictMode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import App from './App';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
beforeEach(() => { window.history.replaceState({}, '', '/?demo=blank'); HTMLElement.prototype.scrollTo = vi.fn(); });

async function addCriterion(user: ReturnType<typeof userEvent.setup>) {
  await user.click(within(screen.getByRole('navigation')).getByRole('button', { name: 'Add criterion' }));
  await user.type(screen.getByLabelText('Name'), 'Measured outcomes');
  await user.type(screen.getByLabelText('Instruction'), 'Yes if outcomes are measured.');
  await user.click(screen.getByRole('button', { name: 'Save criterion' }));
}

// Routed pilots start empty: describe a resume and pick the first match.
async function routeTo(user: ReturnType<typeof userEvent.setup>, description: string) {
  await user.type(await screen.findByLabelText('Description of the next resume'), description);
  await user.click(screen.getByRole('button', { name: /Find resumes/ }));
  await user.click(within(await screen.findByRole('region', { name: 'Matching resumes' })).getAllByRole('button')[0]);
}

describe('Phase 1 preview workflow', () => {
  it('starts blank, saves revisions, and consumes the sidebar add request before returning from screening', async () => {
    const user = userEvent.setup();
    render(<StrictMode><App /></StrictMode>);
    expect((screen.getByRole('button', { name: 'Launch new pilot' }) as HTMLButtonElement).disabled).toBe(true);
    await addCriterion(user);
    await user.click(screen.getByRole('button', { name: 'Edit' }));
    await user.type(screen.getByLabelText('New instruction'), 'Yes only if outcomes have a baseline.');
    expect(screen.queryByRole('checkbox', { name: /Strict criterion/ })).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Save new version' }));
    expect(screen.getByText('Version 2')).toBeTruthy();
    expect(screen.getByText('Version 1')).toBeTruthy();
    expect(screen.getByText('Yes if outcomes are measured.')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Launch new pilot' }));
    await user.click(screen.getByRole('button', { name: 'Rubric dashboard' }));
    expect(screen.queryByLabelText('Name')).toBeNull();
    expect(screen.getByText('Select a criterion to see its version history and how each version performed across pilot runs.')).toBeTruthy();
    // A fresh click still opens the editor; the consumed request is not sticky.
    await user.click(within(screen.getByRole('navigation')).getByRole('button', { name: 'Add criterion' }));
    expect(screen.getByLabelText('Name')).toBeTruthy();
  });

  it('uses exclusive decision buttons, requires decision and score, and retains judgments and overrides between resumes', async () => {
    const user = userEvent.setup();
    render(<App />);
    await addCriterion(user);
    vi.spyOn(Math, 'random').mockReturnValue(0);
    await user.click(screen.getByRole('button', { name: 'Launch new pilot' }));
    // The first resume is random, so the pilot opens on a resume rather than the router.
    expect(screen.getByRole('heading', { name: 'Alex Rivera' })).toBeTruthy();
    expect(screen.queryByRole('heading', { name: /resume you want to see/ })).toBeNull();
    expect(screen.getByText('1 / 5')).toBeTruthy();
    expect(screen.queryByText('AI recommendation')).toBeNull();
    await user.type(screen.getByRole('textbox', { name: 'Comment' }), 'My independent assessment.');
    await user.click(screen.getByRole('button', { name: 'Add comment' }));

    const submit = screen.getByRole('button', { name: 'Submit judgement' }) as HTMLButtonElement;
    const overall = within(screen.getByRole('group', { name: 'Overall Judgement' }));
    expect(submit.disabled).toBe(true);
    await user.click(overall.getByRole('button', { name: 'Include' }));
    expect(submit.disabled).toBe(true);
    await user.click(overall.getByRole('button', { name: 'Maybe' }));
    expect(overall.getByRole('button', { name: 'Include' }).getAttribute('aria-pressed')).toBe('false');
    expect(overall.getByRole('button', { name: 'Maybe' }).getAttribute('aria-pressed')).toBe('true');
    await user.click(overall.getByRole('button', { name: 'Exclude' }));
    expect(overall.getByRole('button', { name: 'Maybe' }).getAttribute('aria-pressed')).toBe('false');
    const include = overall.getByRole('button', { name: 'Include' });
    include.focus();
    await user.keyboard(' ');
    expect(include.getAttribute('aria-pressed')).toBe('true');
    expect(screen.queryByText('AI recommendation')).toBeNull();
    await user.click(screen.getByRole('button', { name: '4' }));
    expect(submit.disabled).toBe(false);
    await user.click(submit);
    expect(screen.getByText('AI recommendation')).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Rubric' }));
    await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Measured outcomes' }));
    await user.click(within(screen.getByRole('group', { name: 'Final judgement for Measured outcomes' })).getByRole('button', { name: 'Fails' }));
    await user.click(screen.getByRole('button', { name: 'Confirm Judgement' }));
    if (screen.queryByRole('button', { name: 'All Criteria' })) await user.click(screen.getByRole('button', { name: 'All Criteria' }));
    await user.click(screen.getByRole('button', { name: 'Submit Recommendation' }));
    await user.click(within(screen.getByRole('group', { name: 'Final overall judgement' })).getByRole('button', { name: 'Include' }));
    await user.click(screen.getByRole('button', { name: /Confirm judgement and/ }));
    expect(screen.getByText('Resume 2 of 5')).toBeTruthy();
    await routeTo(user, 'React TypeScript');
    expect(screen.getByRole('heading', { name: 'Jordan Lee' })).toBeTruthy();
    expect(screen.queryByText('AI recommendation')).toBeNull();
    expect(screen.getByRole('group', { name: 'Overall Judgement' })).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Previous resume' }));
    expect(screen.getByRole('button', { name: 'Show comment 1: My independent assessment.' })).toBeTruthy();
    await user.click(screen.getByRole('button', { name: 'Rubric' }));
    expect(screen.getByRole('button', { name: 'Edit Fails judgement for Measured outcomes' })).toBeTruthy();
  });

  it('keeps the launched rubric unchanged when the active rubric is edited', async () => {
    const user = userEvent.setup();
    render(<App />);
    await addCriterion(user);
    await user.click(screen.getByRole('button', { name: 'Launch new pilot' }));
    await user.click(screen.getByRole('button', { name: 'Rubric dashboard' }));
    await user.click(screen.getByRole('button', { name: 'Edit criterion' }));
    await user.type(screen.getByLabelText('New instruction'), 'A revised instruction.');
    await user.click(screen.getByRole('button', { name: 'Save new version' }));
    await user.click(screen.getByRole('tab', { name: 'Pilot runs' }));
    await user.click(screen.getByRole('button', { name: 'Preview pilot 1' }));
    const snapshot = screen.getByRole('region', { name: 'Rubric used in this run' });
    expect(within(snapshot).getByText('v1')).toBeTruthy();
    expect(within(snapshot).getByText('Yes if outcomes are measured.')).toBeTruthy();
    expect(within(snapshot).queryByText(/A revised instruction/)).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Open screening' }));
    expect(within(screen.getByRole('group', { name: 'Rubric context for comment' })).getByText('Yes if outcomes are measured.')).toBeTruthy();

    await user.click(screen.getByRole('button', { name: 'Include' }));
    await user.click(screen.getByRole('button', { name: '3' }));
    await user.click(screen.getByRole('button', { name: 'Submit judgement' }));
    await user.click(screen.getByRole('button', { name: 'Rubric' }));
    await user.click(screen.getByRole('button', { name: 'Confirm Judgement for Measured outcomes' }));
    expect(screen.getByText('Yes if outcomes are measured.')).toBeTruthy();
    expect(screen.queryByText('A revised instruction.')).toBeNull();
  });
});
