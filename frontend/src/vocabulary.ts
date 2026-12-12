import { createContext, useContext } from 'react';
import type { Resume, WorkspaceKind } from './types';

// Words for the screened document in each workspace kind. Resume wording is the default,
// so the UI preview and anything outside a saved evidence workspace read as before.
export interface Terms {
  kind: WorkspaceKind;
  item: string; items: string; Item: string; Items: string;
  source: string; aSource: string; sourceLabel: string; subject: string; text: string;
  pilot: string; routerExample: string;
}

export const TERMS: Record<WorkspaceKind, Terms> = {
  resume: {
    kind: 'resume', item: 'resume', items: 'resumes', Item: 'Resume', Items: 'Resumes',
    source: 'CV', aSource: 'a CV', sourceLabel: 'CV', subject: 'candidate', text: 'resume text',
    pilot: 'Resume screening pilot', routerExample: 'e.g. Candidates with Python API experience and concrete team projects',
  },
  evidence: {
    kind: 'evidence', item: 'paper', items: 'papers', Item: 'Paper', Items: 'Papers',
    source: 'abstract', aSource: 'an abstract', sourceLabel: 'Abstract', subject: 'study', text: 'abstract',
    pilot: 'Evidence screening pilot', routerExample: 'e.g. Studies measuring exclusion after a digital ID rollout',
  },
  trajectory: {
    kind: 'trajectory', item: 'trajectory', items: 'trajectories', Item: 'Trajectory', Items: 'Trajectories',
    source: 'trajectory', aSource: 'a trajectory', sourceLabel: 'Trajectory', subject: 'agent', text: 'trajectory steps',
    pilot: 'Trajectory screening pilot', routerExample: 'e.g. Runs that changed an evaluator after being told not to',
  },
};

export const FULLTEXT_TERMS: Terms = {
  ...TERMS.evidence, source: 'full text', aSource: 'a full text', sourceLabel: 'Full text', text: 'full text',
};

export const TermsContext = createContext<Terms>(TERMS.resume);
export const useTerms = () => useContext(TermsContext);

// The line under a document's title: authors, venue, and year for a paper; the file name for a resume.
export function sourceLine(resume: Pick<Resume, 'filename' | 'metadata'> | undefined) {
  const metadata = resume?.metadata;
  if (metadata?.steps) return [metadata.model, metadata.task_family, `${metadata.steps.length} steps`].filter(Boolean).join(' · ');
  const study = [metadata?.authors, metadata?.venue, metadata?.year].filter(Boolean).join(' · ');
  return study || resume?.filename || '';
}
