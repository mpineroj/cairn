// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { api } from '../api';
import { LocalSettings } from './LocalSettings';

vi.mock('../api', () => ({ api: { settings: vi.fn(), saveKey: vi.fn(), setDemoMode: vi.fn(), resetWorkspace: vi.fn() } }));
afterEach(cleanup);
beforeEach(() => {
  vi.resetAllMocks();
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', ''); };
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); };
});
const status = { apiKeyConfigured: true, provider: 'openai', model: 'gpt-6-sol', demoEnabled: false };

it('switches demo mode and refreshes the workspace', async () => {
  vi.mocked(api.settings).mockResolvedValue(status);
  vi.mocked(api.setDemoMode).mockResolvedValue({ ...status, demoEnabled: true });
  const changed = vi.fn();
  const user = userEvent.setup();
  render(<LocalSettings onClose={vi.fn()} onDemoChanged={changed} />);
  const toggle = await screen.findByRole('switch', { name: 'Demo' });
  expect((toggle as HTMLInputElement).checked).toBe(false);
  await user.click(toggle);
  expect(api.setDemoMode).toHaveBeenCalledWith(true);
  expect(changed).toHaveBeenCalledOnce();
});

it('saves a masked key, clears it, and starts replacement with an empty input', async () => {
  vi.mocked(api.settings).mockResolvedValue({ ...status, apiKeyConfigured: false });
  vi.mocked(api.saveKey).mockResolvedValue(status);
  const user = userEvent.setup();
  render(<LocalSettings onClose={vi.fn()} />);
  const input = await screen.findByLabelText('API key') as HTMLInputElement;
  expect(input.type).toBe('password');
  await user.type(input, 'sk-test-only-secret');
  await user.click(screen.getByRole('button', { name: 'Save key' }));
  expect(api.saveKey).toHaveBeenCalledWith('sk-test-only-secret');
  await screen.findByText('Key saved.');
  expect(screen.queryByLabelText('API key')).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Replace key' }));
  expect((screen.getByLabelText('New API key') as HTMLInputElement).value).toBe('');
  await user.type(screen.getByLabelText('New API key'), 'sk-abandoned-secret');
  await user.click(screen.getByRole('button', { name: 'Cancel' }));
  await user.click(screen.getByRole('button', { name: 'Replace key' }));
  expect((screen.getByLabelText('New API key') as HTMLInputElement).value).toBe('');
  expect(localStorage.length).toBe(0);
  expect(sessionStorage.length).toBe(0);
});

it('keeps failed saves visible without reporting success', async () => {
  vi.mocked(api.settings).mockResolvedValue(status);
  vi.mocked(api.saveKey).mockRejectedValue(new Error('Could not access the local key file.'));
  const user = userEvent.setup();
  render(<LocalSettings onClose={vi.fn()} />);
  await user.click(await screen.findByRole('button', { name: 'Replace key' }));
  await user.type(screen.getByLabelText('New API key'), 'sk-test-only-secret');
  await user.click(screen.getByRole('button', { name: 'Save key' }));
  expect((await screen.findByRole('alert')).textContent).toContain('Could not access');
  expect(screen.queryByText('Key saved.')).toBeNull();
});

it('does not present key editing if settings access is denied', async () => {
  vi.mocked(api.settings).mockRejectedValue(new Error('Local owner only.'));
  const close = vi.fn();
  const user = userEvent.setup();
  render(<LocalSettings onClose={close} />);
  await screen.findByRole('alert');
  expect(screen.queryByRole('button', { name: 'Save key' })).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Close' }));
  expect(close).toHaveBeenCalledOnce();
});


it('confirms reset for the selected workspace before starting it', async () => {
  vi.mocked(api.settings).mockResolvedValue(status);
  vi.mocked(api.resetWorkspace).mockResolvedValue({ workspace: { id: 'paper', name: 'Papers' } });
  const reset = vi.fn();
  const user = userEvent.setup();
  render(<LocalSettings onClose={vi.fn()} workspace={{ id: 'paper', name: 'Papers' }} onWorkspaceReset={reset} />);
  await user.click(await screen.findByRole('button', { name: 'Reset workspace…' }));
  expect(screen.getByText(/Saved pilots and sources stay available/)).toBeTruthy();
  expect(api.resetWorkspace).not.toHaveBeenCalled();
  await user.click(screen.getByRole('button', { name: 'Reset workspace' }));
  expect(api.resetWorkspace).toHaveBeenCalledWith('paper');
  expect(reset).toHaveBeenCalledOnce();
});
