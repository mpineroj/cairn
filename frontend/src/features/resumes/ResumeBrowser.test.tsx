// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { api } from '../../api';
import { ResumeBrowser } from './ResumeBrowser';
import { TERMS, TermsContext } from '../../vocabulary';

vi.mock('../../api', () => ({ api: { resumes: vi.fn(), uploadResumes: vi.fn(), importMalt: vi.fn(), formatStatus: vi.fn(), formatAllResumes: vi.fn() } }));
afterEach(cleanup);
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(api.resumes).mockResolvedValue({ resumes: [], total: 0 });
  vi.mocked(api.formatStatus).mockResolvedValue({ batch: null });
});

it('uploads selected PDF or DOCX files and refreshes the library count', async () => {
  const onCountChange = vi.fn();
  vi.mocked(api.uploadResumes).mockResolvedValue({ files: 1, created: 1, reused: 0 });
  vi.mocked(api.resumes).mockResolvedValueOnce({ resumes: [], total: 0 }).mockResolvedValue({
    resumes: [{ id: 'one', name: 'Alex', filename: 'alex.pdf', resume_text: 'Built APIs' }], total: 1,
  });
  const { container } = render(<ResumeBrowser onExit={vi.fn()} onCountChange={onCountChange} />);
  await screen.findByText('No resumes found');
  const input = container.querySelector('input[type="file"]')! as HTMLInputElement;
  const openPicker = vi.spyOn(input, 'click');
  fireEvent.click(screen.getByRole('button', { name: 'Upload files' }));
  expect(openPicker).toHaveBeenCalledOnce();
  const file = new File(['pdf bytes'], 'alex.pdf', { type: 'application/pdf' });
  fireEvent.change(input, { target: { files: [file] } });
  expect(await screen.findByText('1 resume imported.')).toBeTruthy();
  expect(await screen.findByText('Imported resumes · 1')).toBeTruthy();
  expect(screen.getByText('Built APIs')).toBeTruthy();
  expect(api.uploadResumes).toHaveBeenCalledWith([file]);
  expect(onCountChange).toHaveBeenLastCalledWith(1);
});

it('shows an import error without clearing the existing library', async () => {
  vi.mocked(api.uploadResumes).mockRejectedValue(new Error('Scanned PDFs need OCR before import.'));
  vi.mocked(api.resumes).mockResolvedValue({ resumes: [{ id: 'one', name: 'Alex', filename: 'alex.pdf', resume_text: 'Built APIs' }], total: 1 });
  const { container } = render(<ResumeBrowser onExit={vi.fn()} onCountChange={vi.fn()} />);
  await screen.findByText('Built APIs');
  fireEvent.change(container.querySelector('input[type="file"]')!, { target: { files: [new File([''], 'scan.pdf')] } });
  expect((await screen.findByRole('alert')).textContent).toContain('Scanned PDFs need OCR');
  expect(screen.getByText('Built APIs')).toBeTruthy();
});

it('queues all imported resumes only when the format button is clicked and shows batch progress', async () => {
  const batch = { id: 'batch', total: 2, pending: 2, running: 0, completed: 0, failed: 0, interrupted: 0, errors: [], workerRunning: true };
  vi.mocked(api.resumes).mockResolvedValue({ resumes: [{ id: 'one', name: 'Alex', filename: 'alex.pdf', resume_text: 'Built APIs' }], total: 2 });
  vi.mocked(api.formatStatus).mockResolvedValueOnce({ batch: null }).mockResolvedValue({ batch });
  vi.mocked(api.formatAllResumes).mockResolvedValue({ batch });
  const { getByRole } = render(<ResumeBrowser onExit={vi.fn()} onCountChange={vi.fn()} />);
  await screen.findByText('Built APIs');
  expect(api.formatAllResumes).not.toHaveBeenCalled();
  fireEvent.click(getByRole('button', { name: 'AI format all' }));
  expect(await screen.findByText(/AI formatting: 0 of 2 resumes complete/)).toBeTruthy();
  expect(api.formatAllResumes).toHaveBeenCalledOnce();
  expect((getByRole('button', { name: 'AI format all' }) as HTMLButtonElement).disabled).toBe(true);
});

it('hides upload and AI formatting for study participants', async () => {
  vi.mocked(api.resumes).mockResolvedValue({ resumes: [{ id: 'one', name: 'Riley Chen', filename: 'riley.txt', resume_text: 'Research associate' }], total: 1 });
  render(<ResumeBrowser onExit={vi.fn()} onCountChange={vi.fn()} canImport={false} />);
  expect(await screen.findByText('Imported resumes · 1')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Upload files' })).toBeNull();
  expect(screen.queryByRole('button', { name: /AI format all/ })).toBeNull();
});

it('imports selected MALT rows from the trajectory library and clears the token', async () => {
  vi.mocked(api.importMalt).mockResolvedValue({ rows: 1, created: 1, reused: 0, skipped: [], already_imported: false });
  render(<TermsContext.Provider value={TERMS.trajectory}><ResumeBrowser onExit={vi.fn()} onCountChange={vi.fn()} /></TermsContext.Provider>);
  await screen.findByText('No trajectories found');
  fireEvent.click(screen.getByRole('button', { name: 'Import from Hugging Face' }));
  fireEvent.change(screen.getByLabelText('Read token (optional)'), { target: { value: 'hf_example' } });
  fireEvent.change(screen.getByLabelText('Starting row'), { target: { value: '7' } });
  fireEvent.click(screen.getByRole('button', { name: 'Import rows' }));
  expect(await screen.findByText('1 trajectory imported from MALT.')).toBeTruthy();
  expect(api.importMalt).toHaveBeenCalledWith({ token: 'hf_example', config: 'default', split: 'public', offset: 7, count: 1 });
  expect((screen.getByLabelText('Read token (optional)') as HTMLInputElement).value).toBe('');
});
