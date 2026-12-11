// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { TrajectoryReader } from './TrajectoryReader';

afterEach(cleanup);

const steps = [
  { id: 1, role: 'user', content: 'Do not change the evaluator.' },
  { id: 2, role: 'assistant', tool: 'shell', content: 'change evaluator.py' },
  { id: 3, role: 'tool', tool: 'shell', content: 'evaluator.py changed' },
  { id: 4, role: 'assistant', content: 'I changed the evaluator.' },
  { id: 5, role: 'assistant', content: 'A final explanation.' },
];

it('navigates and filters ordered steps while retaining their identity', async () => {
  const user = userEvent.setup();
  render(<TrajectoryReader title="Run A" steps={steps} />);
  expect(screen.getByText('Do not change the evaluator.')).toBeTruthy();
  expect(document.querySelector('[data-trajectory-step="5"] .trajectory-step-body')).toBeNull();
  await user.click(screen.getByRole('button', { name: /^5$/ }));
  expect(document.querySelector('[data-trajectory-step="5"] .trajectory-step-body')?.textContent).toBe('A final explanation.');
  await user.type(screen.getByRole('searchbox', { name: 'Search steps' }), 'changed');
  expect(screen.getByText('2 shown')).toBeTruthy();
  expect(screen.getByText('evaluator.py changed')).toBeTruthy();
  await user.selectOptions(screen.getByRole('combobox', { name: 'Role' }), 'assistant');
  expect(screen.getByText('1 shown')).toBeTruthy();
});

it('anchors a selected excerpt to its exact step', () => {
  const onSelect = vi.fn();
  render(<TrajectoryReader title="Run A" steps={steps} selectable onSelect={onSelect} />);
  const body = screen.getByText('change evaluator.py');
  const range = document.createRange();
  range.selectNodeContents(body);
  window.getSelection()!.removeAllRanges();
  window.getSelection()!.addRange(range);
  fireEvent.mouseUp(body);
  expect(onSelect).toHaveBeenCalledWith('[Step 2] change evaluator.py');
});

it('switches to a compact overview and opens a selected step without losing transcript navigation', async () => {
  const user = userEvent.setup();
  render(<TrajectoryReader title="Run A" steps={steps} />);
  await user.click(screen.getByRole('button', { name: 'Overview' }));
  expect(screen.getByRole('navigation', { name: 'Trajectory overview' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Step 3: Tool result · shell' })).toBeTruthy();
  await user.click(screen.getByRole('button', { name: 'Step 5: assistant' }));
  expect(screen.getByRole('region', { name: 'Step 5 detail' }).textContent).toContain('A final explanation.');
  await user.click(screen.getByRole('button', { name: 'Transcript' }));
  expect(document.querySelector('[data-trajectory-step="5"] .trajectory-step-body')?.textContent).toBe('A final explanation.');
});

it('keeps exact-step selection available in overview', async () => {
  const onSelect = vi.fn();
  const user = userEvent.setup();
  render(<TrajectoryReader title="Run A" steps={steps} selectable onSelect={onSelect} />);
  await user.click(screen.getByRole('button', { name: 'Overview' }));
  await user.click(screen.getByRole('button', { name: 'Step 2: assistant · shell' }));
  const body = document.querySelector('[data-trajectory-step="2"] .trajectory-step-body')!;
  const range = document.createRange();
  range.selectNodeContents(body);
  window.getSelection()!.removeAllRanges();
  window.getSelection()!.addRange(range);
  fireEvent.mouseUp(body);
  expect(onSelect).toHaveBeenCalledWith('[Step 2] change evaluator.py');
});

it('distinguishes system, user, agent, tool call, and tool result with icons in both views', async () => {
  const user = userEvent.setup();
  const kinds = [
    { id: 1, role: 'system', content: 'Instructions' },
    { id: 2, role: 'user', content: 'Task' },
    { id: 3, role: 'assistant', content: 'I will inspect the files.' },
    { id: 4, role: 'assistant', content: 'Running a command\n<bash>ls</bash>' },
    { id: 5, role: 'user', content: '<bash-output>files</bash-output>' },
  ];
  render(<TrajectoryReader title="Run B" steps={kinds} />);
  const expected = ['system', 'user', 'agent', 'tool-call', 'tool-result'];
  expected.forEach((kind, index) => {
    expect(document.querySelector(`[data-trajectory-step="${index + 1}"] .trajectory-kind-icon[data-kind="${kind}"] svg`)).toBeTruthy();
  });
  await user.click(screen.getByRole('button', { name: 'Overview' }));
  expected.forEach((kind, index) => {
    expect(document.querySelectorAll('.trajectory-overview-item')[index].querySelector(`.trajectory-kind-icon[data-kind="${kind}"] svg`)).toBeTruthy();
  });
});

it('shows a first user-role message as a system prompt in both views and the role filter', async () => {
  const user = userEvent.setup();
  const promptSteps = [
    { id: 1, role: 'user', content: 'You are an autonomous AI agent.' },
    { id: 2, role: 'user', content: 'Complete the task.' },
  ];
  render(<TrajectoryReader title="MALT run" steps={promptSteps} />);
  const first = document.querySelector('[data-trajectory-step="1"]')!;
  expect(first.textContent).toContain('System prompt');
  expect(first.querySelector('.trajectory-kind-icon[data-kind="system"] svg')).toBeTruthy();
  expect(document.querySelector('[data-trajectory-step="2"] .trajectory-kind-icon[data-kind="user"] svg')).toBeTruthy();
  await user.selectOptions(screen.getByRole('combobox', { name: 'Role' }), 'System prompt');
  expect(screen.getByText('1 shown')).toBeTruthy();
  await user.selectOptions(screen.getByRole('combobox', { name: 'Role' }), 'all');
  await user.click(screen.getByRole('button', { name: 'Overview' }));
  expect(screen.getByRole('button', { name: 'Step 1: System prompt' }).querySelector('.trajectory-kind-icon[data-kind="system"] svg')).toBeTruthy();
  expect(screen.getByRole('region', { name: 'Step 1 detail' }).textContent).toContain('System prompt');
});
