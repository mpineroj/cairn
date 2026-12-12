import type { SavedRun } from '../../types';

export const scenarios = [
  { id: 'overlap', title: 'Overlapping categories', detail: 'A note combines interpretation, resume reasoning, and an unanswered question.' },
  { id: 'irrelevant', title: 'Administrative note', detail: 'A nonempty note that may contain no eligible feedback.' },
  { id: 'endorsement', title: 'Contextual endorsement', detail: 'A short reviewer reply refers to a model-proposed definition.' },
  { id: 'edited', title: 'Edited feedback', detail: 'A saved final-review copy supersedes the original note.' },
  { id: 'margin', title: 'Margin discussion', detail: 'Two separate threads with selected resume text passages and explicit speaker roles.' },
  { id: 'empty', title: 'Empty feedback', detail: 'Structured judgments pass through even when there is no text to classify.' },
];

export function sampleRun(scenario: string): SavedRun {
  const run: SavedRun = {
    id: `sample-pilot-${scenario}`, created: '2026-10-23T14:00:00Z', total: 1,
    settings: { provider: 'fake', model: 'sample-only' },
    criteria: [{ id: 'deployment', revisions: [{ version: 1, name: 'Production Python experience', instruction: 'Yes when the resume documents use of Python in a production project.', strict: true }] }],
    items: [{ id: 'sample-item-1', resume: { id: 'sample-resume-1', name: 'Jamie Parker', filename: 'jamie-parker.pdf',
      resume_text: 'Python developer. Completed a team capstone using Python. The resume does not say whether the code was deployed to production.',
    } }],
    judgments: [{ submitted: true, decision: 'Maybe', overall_override: 'Exclude', score: 3,
      notes: '', criterion_judgments: { deployment: 'Maybe' }, overrides: {}, feedback: {} }],
    results: [{ status: 'completed', provider: 'fake', result: { decision: 'Include', score: 4,
      rationale: 'Python work is mentioned.', criteria: { deployment: { answer: 'Yes', rationale: 'A Python project is listed.' } } } }],
    discussions: [{ conversation: null, margin: null }],
  };
  const j = run.judgments[0];
  if (scenario === 'overlap') j.notes = 'The resume mentions Python, but I cannot tell whether the candidate used it in production. We should require a concrete production example.';
  if (scenario === 'irrelevant') { j.notes = 'Read this on Tuesday. Remember to rename the downloaded PDF.'; j.overall_override = ''; }
  if (scenario === 'edited') {
    j.notes = 'Not clear whether this was production work.';
    run.adjustment = { version: 1, saved_at: '2026-10-23T15:00:00Z', criteria: [{ id: 'deployment', ...run.criteria[0].revisions[0] }],
      resumes: [{ id: run.items[0].id, notes: 'The listed project appears to be coursework, not production work.', feedback: {}, messages: {} }] };
  }
  if (scenario === 'endorsement') run.discussions![0]!.conversation = { finished_at: '2026-10-23T15:00:00Z', outcome: 'reconciled', messages: [
    { id: 1, role: 'reviewer', content: 'Does a capstone count as production experience?' },
    { id: 2, role: 'model', content: 'The criterion could require production use rather than coursework.' },
    { id: 3, role: 'reviewer', content: 'Yes, use that definition.' },
  ] };
  if (scenario === 'margin') run.discussions![0]!.margin = { finished_at: '2026-10-23T15:00:00Z', outcome: 'dissent', messages: [
    { id: 4, role: 'reviewer', thread: 1, content: 'This does not establish production use.', quotes: ['Completed a team capstone using Python.'] },
    { id: 5, role: 'model', thread: 1, content: 'The project could still support the original assessment.' },
    { id: 7, role: 'reviewer', thread: 1, content: 'But was this used in production?' },
    { id: 6, role: 'reviewer', thread: 2, content: 'What did the candidate build?', quotes: ['Completed a team capstone'] },
  ] };
  return run;
}
