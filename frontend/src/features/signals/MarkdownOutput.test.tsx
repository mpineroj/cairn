// @vitest-environment jsdom
import { afterEach, expect, it } from 'vitest';
import { cleanup, render, screen, within } from '@testing-library/react';
import MarkdownOutput from './MarkdownOutput';

afterEach(cleanup);

it('renders rubric headings, emphasis, lists, and GFM tables as readable HTML', () => {
  render(<MarkdownOutput text={'# Proposed rubric\n\nUse **Yes**, *Maybe*, or `No`.\n\n| Criterion | Instruction |\n|---|---|\n| Teaching | Credit documented mentoring. |\n\n## Questions\n\n1. What outcomes count?\n2. Is a broader result required?'} />);
  expect(screen.getByRole('heading', { name: 'Proposed rubric', level: 1 })).toBeTruthy();
  expect(screen.getByText('Yes').tagName).toBe('STRONG');
  expect(screen.getByText('Maybe').tagName).toBe('EM');
  expect(screen.getByText('No').tagName).toBe('CODE');
  expect(within(screen.getByRole('table')).getByRole('cell', { name: 'Teaching' })).toBeTruthy();
  expect(screen.getAllByRole('listitem')).toHaveLength(2);
});

it('does not execute HTML, unsafe links, or load model-supplied images', () => {
  const { container } = render(<MarkdownOutput text={'<script>alert(1)</script>\n\n<img src=x onerror="alert(1)">\n\n[unsafe](javascript:alert%281%29)\n\n![image](https://example.com/tracker.png)\n\n**Still readable**'} />);
  expect(container.querySelector('script, img')).toBeNull();
  expect(screen.getByText('unsafe').getAttribute('href')).not.toContain('javascript:');
  expect(screen.getByText('Still readable')).toBeTruthy();
});
