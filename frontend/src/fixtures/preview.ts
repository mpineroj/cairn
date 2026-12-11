// Fictional resumes for the development preview; no imported applicant data.
import { current, emptyJudgment } from '../types';
import type { Answer, Criterion, Resume, PreviewRun } from '../types';

const descriptions = [
  ['Technical experience', 'Yes if the resume documents hands-on software work. Maybe if experience is limited to coursework or unclear. No if unsupported.'],
  ['Collaboration', 'Yes if the resume gives a concrete example of work with others. Maybe if teamwork is merely claimed. No if undocumented.'],
  ['Communication', 'Yes if the resume documents writing, presenting, teaching, or explaining work. Maybe if claimed without an example. No if undocumented.'],
];
export const exampleCriteria: Criterion[] = descriptions.map(([name, instruction], index) => ({
  id: `example-${index}`, revisions: Array.from({ length: [3, 2, 4][index] }, (_, v) => ({
    version: v + 1, name, strict: true,
    instruction: v === [2, 1, 3][index] ? instruction : `Earlier example instruction: assess ${name.toLowerCase()} using the resume.`,
  })),
}));
export function createRoutedPreviewRun(criteria: Criterion[], target: number): PreviewRun {
  return { ...createPreviewRun(criteria, 1), target, resumes: [randomExampleCandidate(new Set())!] };
}
export function createPreviewRun(criteria: Criterion[], total: number): PreviewRun {
  return { id: crypto.randomUUID(), created: new Date().toISOString(), criteria: structuredClone(criteria),
    total, judgments: Array.from({ length: total }, emptyJudgment) };
}
export const resume = { name: 'Alex Rivera', filename: 'alex-rivera.pdf', resume_text: [
  'Software engineer. Built and maintained a Python service used by a regional public health team.',
  'Worked with product and support colleagues. Wrote onboarding guides and presented a reliability review.',
] };
export function exampleAnswer(criterion: Criterion): Answer {
  return criterion.id === 'example-1' ? 'Maybe' : criterion.id.startsWith('example-') ? 'Yes' : 'Maybe';
}
export function exampleRationale(criterion: Criterion): string {
  if (criterion.id === 'example-0') return 'The resume documents building and maintaining a Python service.';
  if (criterion.id === 'example-1') return 'Cross-team work is described, but the individual contribution is unclear.';
  if (criterion.id === 'example-2') return 'The resume documents writing guides and presenting a review.';
  return 'Placeholder response for a user-created criterion. No model evaluated these instructions.';
}
export function exampleDecision(criteria: Criterion[]) {
  const answers = criteria.filter(c => current(c).strict).map(exampleAnswer);
  if (!answers.length) return null;
  return answers.includes('No') ? 'Exclude' : answers.includes('Maybe') ? 'Maybe' : 'Include';
}
export function exampleRuns(): PreviewRun[] {
  return ['2026-09-12T14:30:00Z', '2026-09-04T10:15:00Z', '2026-09-01T16:00:00Z', '2026-08-28T09:45:00Z'].map((created, i) => {
    const run = createPreviewRun(exampleCriteria, 5);
    run.created = created;
    run.judgments = run.judgments.map((j, n) => ({ ...j, submitted: i > 0 || n < 2, decision: 'Maybe', score: 3 }));
    return run;
  });
}
const candidate = (id: number, name: string, resume_text: string): Resume =>
  ({ id: `example-candidate-${id}`, name, filename: `${name.toLowerCase().replaceAll(' ', '-')}.pdf`, resume_text });
export const exampleCandidates: Resume[] = [
  candidate(1, 'Alex Rivera', 'Built and maintained Python services. Wrote onboarding guides and presented a reliability review.'),
  candidate(2, 'Jordan Lee', 'Developed React interfaces and TypeScript APIs. Partnered with designers and ran user interviews.'),
  candidate(3, 'Sam Patel', 'Analyzed operational data with SQL and Python. Documented findings for stakeholders.'),
  candidate(4, 'Taylor Morgan', 'Led an engineering team. Improved release processes and mentored developers.'),
  candidate(5, 'Casey Nguyen', 'Built accessible web applications and automated regression tests.'),
  candidate(6, 'Avery Kim', 'Maintained cloud infrastructure, incident playbooks, and monitoring.'),
  candidate(7, 'Riley Chen', 'Completed software engineering coursework and a team capstone project.'),
  candidate(8, 'Morgan Diaz', 'Wrote technical documentation and supported integrations using Python APIs.'),
];
export function rankExampleCandidates(description: string, exclude: Set<string>) {
  const words = new Set(description.toLowerCase().match(/[a-z0-9]{3,}/g) ?? []);
  const score = (r: Resume) => [...words].reduce((n, w) => n + (r.resume_text.toLowerCase().includes(w) ? 1 : 0), 0);
  return exampleCandidates.filter(r => !exclude.has(r.id)).map(r => ({ r, s: score(r) })).filter(x => x.s > 0)
    .sort((a, b) => b.s - a.s).slice(0, 5).map(x => x.r);
}
export function randomExampleCandidate(exclude: Set<string>) {
  const open = exampleCandidates.filter(r => !exclude.has(r.id));
  return open.length ? open[Math.floor(Math.random() * open.length)] : null;
}
