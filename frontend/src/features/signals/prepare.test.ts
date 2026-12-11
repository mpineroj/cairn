import { describe, expect, it } from 'vitest';
import { sampleRun } from './fixtures';
import { buildClassifierInput, prepareSignals } from './prepare';

describe('signal preparation', () => {
  it('uses final judgments and explicit overrides, otherwise initial targets including Maybe', () => {
    const run = sampleRun('overlap');
    let targets = prepareSignals(run).resumes[0].reviewer_targets;
    expect(targets.overall).toEqual({ initial: 'Maybe', final: 'Exclude', target: 'Exclude', provenance: 'final' });
    expect(targets.criteria[0]).toMatchObject({ target: 'Maybe', provenance: 'initial_fallback' });
    run.judgments[0].overrides.deployment = 'No';
    run.judgments[0].overall_override = '';
    targets = prepareSignals(run).resumes[0].reviewer_targets;
    expect(targets.overall).toMatchObject({ target: 'Maybe', provenance: 'initial_fallback' });
    expect(targets.criteria[0]).toMatchObject({ initial: 'Maybe', final: 'No', target: 'No', provenance: 'final' });
    run.judgments[0].decision = '';
    delete run.judgments[0].criterion_judgments.deployment;
    run.judgments[0].overrides.deployment = '';
    targets = prepareSignals(run).resumes[0].reviewer_targets;
    expect(targets.overall).toMatchObject({ target: null, provenance: 'unrecorded' });
    expect(targets.criteria[0]).toMatchObject({ target: null, provenance: 'unrecorded' });
  });
  it('selects the saved copy, including an intentionally empty copy, without mutating input', () => {
    const run = sampleRun('edited');
    const original = structuredClone(run);
    const result = prepareSignals(run);
    expect(result.records[0].text).toBe(run.adjustment!.resumes[0].notes);
    expect(result.records[0].original_text).toBe(run.judgments[0].notes);
    expect(result.records[0].source_version).toMatchObject({ kind: 'final_review', review_version: 1 });
    result.resumes[0].resume.name = 'Changed output';
    expect(run).toEqual(original);
    run.adjustment!.resumes[0].notes = '  ';
    expect(prepareSignals(run).records[0]).toMatchObject({ text: '  ', classification: { status: 'skipped_empty', labels: null, eligible: null } });
  });
  it('classifies only reviewer contributions and retains model replies as original context', () => {
    const result = prepareSignals(sampleRun('endorsement'));
    const messages = result.records.filter(r => r.source_type === 'conversation');
    expect(messages).toHaveLength(2);
    expect(messages[1]).toMatchObject({ text: 'Yes, use that definition.', author: 'reviewer', criterion_id: null });
    expect(messages[1].context.original_conversation.map(m => m.role)).toEqual(['reviewer', 'model', 'reviewer']);
    expect(messages[1].classification).toMatchObject({ status: 'not_run', labels: null, confidence: null, eligible: null });
  });
  it('preserves selected text and keeps margin threads separate', () => {
    const records = prepareSignals(sampleRun('margin')).records.filter(r => r.source_type === 'margin');
    expect(records[0].context.original_conversation.map(m => m.id)).toEqual([4, 5, 7]);
    expect(records[2].context.original_conversation.map(m => m.id)).toEqual([6]);
    expect(records[0].context.selected_text).toEqual(['Completed a team capstone using Python.']);
    expect(records[0].context.outcome).toBe('dissent');
  });
  it('deduplicates repeated source IDs while retaining similar text from different sources', () => {
    const run = sampleRun('endorsement');
    const messages = run.discussions![0]!.conversation!.messages;
    messages.push(structuredClone(messages[2]));
    run.judgments[0].notes = messages[2].content;
    const records = prepareSignals(run).records;
    expect(records.filter(r => r.text === messages[2].content)).toHaveLength(2);
    expect(new Set(records.map(r => r.id)).size).toBe(records.length);
  });
});

it('always sends the full passage and repeats reviewer highlights for margin replies', () => {
  const run = sampleRun('margin');
  const prepared = prepareSignals(run);
  const reply = prepared.records.find(r => r.source_record === 'margin:7')!;
  const input = buildClassifierInput(prepared, reply);
  expect(input.context.full_resume_passage).toEqual({ resume_text: run.items[0].resume.resume_text });
  expect(input.context.reviewer_highlighted_text).toEqual([{ message_id: 4, text: 'Completed a team capstone using Python.', source: 'resume text' }]);
  expect(input.target.message_id).toBe(7);
  expect(input.target.criterion_id).toBeNull();
  expect(input.context.original_conversation.map(m => m.id)).toEqual([4, 5, 7]);
});
it('distinguishes an edited target from the unchanged original transcript', () => {
  const run = sampleRun('endorsement');
  run.adjustment = { version: 2, criteria: [], resumes: [{ id: run.items[0].id, notes: '', feedback: {}, messages: { 'conversation:3': 'I no longer endorse that definition.' } }] };
  const prepared = prepareSignals(run);
  const input = buildClassifierInput(prepared, prepared.records.find(r => r.source_record === 'conversation:3')!);
  expect(input.target.text).toBe('I no longer endorse that definition.');
  expect(input.target.original_text).toBe('Yes, use that definition.');
  expect(input.context.original_conversation.at(-1)!.content).toBe('Yes, use that definition.');
  expect(input.target.version_label).toContain('Final-review version');
});
