// @vitest-environment jsdom
import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { locateCitation } from './annotations';
import { AnnotatedResume } from './MarginNotes';

it('finds a cited CV passage when formatting changes commas to semicolons', () => {
  const formatted = 'Member: British Society for Plant Pathology; JIC Annual Science Meeting Committee; Biological Safety Committee; EDI Committee.';
  const citation = 'Member: British Society for Plant Pathology, JIC Annual Science Meeting Committee, Biological Safety Committee, EDI Committee';
  const range = locateCitation(formatted, citation);
  expect(range).not.toBeNull();
  expect(formatted.slice(...range!)).toBe(formatted.slice(0, -1));
});

it('does not use loose matching for short ambiguous citations', () => {
  expect(locateCitation('Research; funding', 'Research, funding')).toBeNull();
});

it('keeps the original CV text available when the compact view changes wording', () => {
  render(<AnnotatedResume paragraphs={['Current group: Supervision and mentoring of four postdoctoral researchers.']}
    html="<p>Current group: Supervises and mentors four postdoctoral researchers.</p>"
    title="Candidate" criteria={[]} discussion={null} pending={null} drafts={[]} commentsVisible={false}
    selectable={false} onSelect={() => {}} onClearDraft={() => {}} />);
  expect(screen.getByText('Current group: Supervises and mentors four postdoctoral researchers.')).toBeTruthy();
  expect(screen.getByText('Current group: Supervision and mentoring of four postdoctoral researchers.')).toBeTruthy();
  expect(screen.getByText('View complete extracted text')).toBeTruthy();
});
