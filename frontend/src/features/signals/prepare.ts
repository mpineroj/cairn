import type { Answer, Decision, Discussion, SavedRun } from '../../types';

export const categories = [
  ['rubric_clarification', 'Rubric clarification'],
  ['resume_specific_reasoning', 'Resume-specific reasoning'],
  ['unresolved_uncertainty', 'Unresolved uncertainty'],
] as const;

type Target<T> = { initial: T | null; final: T | null; target: T | null; provenance: 'final' | 'initial_fallback' | 'unrecorded' };
function target<T extends string>(initial: T | '', final: T | '' | undefined): Target<T> {
  return { initial: initial || null, final: final || null, target: final || initial || null,
    provenance: final ? 'final' : initial ? 'initial_fallback' : 'unrecorded' };
}

export interface TextSignal {
  id: string;
  run_id: string;
  item_id: string;
  resume_id: string;
  source_type: 'note' | 'criterion_feedback' | 'conversation' | 'margin';
  source_record: string;
  criterion_id: string | null;
  author: 'reviewer';
  original_text: string;
  latest_saved_text: string | null;
  text: string;
  source_version: { kind: 'original' | 'final_review'; review_version: number | null; saved_at: string | null };
  context: { thread: number | null; outcome: Discussion['outcome']; original_conversation: Discussion['messages']; selected_text: string[]; selected_text_source: string | null };
  classification: { status: 'not_run' | 'skipped_empty'; labels: null; confidence: null; eligible: null };
}

/** Pure preparation over the existing saved-run contract. No inference or persistence.
 * This same adapter supplies the visible context and classifier input.
 */
export function prepareSignals(run: SavedRun) {
  const records: TextSignal[] = [];
  const seen = new Set<string>();
  const resumes = run.items.map((item, index) => {
    const judgment = run.judgments[index];
    const review = run.adjustment?.resumes.find(p => p.id === item.id);
    const overall = target<Decision>(judgment.submitted ? judgment.decision : '', judgment.overall_override);
    const criteria = run.criteria.map(c => ({ criterion_id: c.id,
      ...target<Answer>(judgment.submitted ? judgment.criterion_judgments[c.id] ?? '' : '', judgment.overrides[c.id]) }));
    function add(source_type: TextSignal['source_type'], source_record: string, original: string, edited: string | undefined,
      criterion_id: string | null = null, context: TextSignal['context'] = { thread: null, outcome: null, original_conversation: [], selected_text: [], selected_text_source: null }) {
      const id = `${run.id}:${item.id}:${source_record}`;
      if (seen.has(id)) return;
      seen.add(id);
      // An explicitly saved empty string wins over original text too.
      const usesReview = edited !== undefined;
      const text = usesReview ? edited : original;
      records.push({ id, run_id: run.id, item_id: item.id, resume_id: item.resume.id, source_type, source_record,
        criterion_id, author: 'reviewer', original_text: original, latest_saved_text: edited ?? null, text,
        source_version: { kind: usesReview ? 'final_review' : 'original', review_version: usesReview ? run.adjustment!.version : null,
          saved_at: usesReview ? run.adjustment!.saved_at ?? null : null },
        context: structuredClone(context), classification: { status: text.trim() ? 'not_run' : 'skipped_empty', labels: null, confidence: null, eligible: null } });
    }
    add('note', 'judgment:notes', judgment.notes, review?.notes);
    for (const c of run.criteria) {
      // This one field may explain an override or contain standalone criterion feedback.
      add('criterion_feedback', `judgment:feedback:${c.id}`, judgment.feedback[c.id] ?? '', review?.feedback[c.id], c.id);
    }
    for (const mode of ['conversation', 'margin'] as const) {
      const discussion = run.discussions?.[index]?.[mode];
      if (!discussion) continue;
      for (const message of discussion.messages.filter(m => m.role === 'reviewer')) {
        const thread = mode === 'margin' ? message.thread ?? 1 : null;
        const conversation = discussion.messages.filter(m => thread === null || (m.thread ?? 1) === thread);
        const highlights = thread === null ? message.quotes ?? [] : conversation.filter(m => m.role === 'reviewer').flatMap(m => m.quotes ?? []);
        add(mode, `${mode}:${message.id}`, message.content, review?.messages[`${mode}:${message.id}`], null,
          { thread, outcome: discussion.outcome, original_conversation: conversation,
            selected_text: [...new Set(highlights)], selected_text_source: highlights.length ? 'saved resume text' : null });
      }
    }
    return { item_id: item.id, resume: structuredClone(item.resume), reviewer_targets: { overall, criteria },
      original_model_assessment: structuredClone(run.results[index] ?? null) };
  });
  return { schema_version: 'signal-preparation-v1', run_id: run.id, rubric_snapshot: structuredClone(run.criteria), resumes, records };
}


/** Explicit inference boundary: targets, historical versions, and supporting context stay separate. */
export function buildClassifierInput(prepared: ReturnType<typeof prepareSignals>, signal: TextSignal) {
  const resume = prepared.resumes.find(s => s.item_id === signal.item_id)!;
  const isMessage = signal.source_type === 'conversation' || signal.source_type === 'margin';
  const highlightMessages = signal.source_type === 'margin'
    ? signal.context.original_conversation.filter(m => m.role === 'reviewer')
    : signal.context.original_conversation.filter(m => `${signal.source_type}:${m.id}` === signal.source_record);
  return {
    input_version: 'resume-signal-input-v1',
    target: {
      id: signal.id, run_id: signal.run_id, item_id: signal.item_id, resume_id: signal.resume_id,
      source_record: signal.source_record, source_type: signal.source_type, author: signal.author,
      message_id: isMessage ? Number(signal.source_record.split(':')[1]) : null,
      criterion_id: signal.criterion_id, source_version: signal.source_version,
      version_label: signal.source_version.kind === 'final_review' ? 'Final-review version of the reviewer feedback to classify' : 'Original reviewer feedback to classify',
      text: signal.text, original_text: signal.original_text,
    },
    context: {
      full_resume_passage: { resume_text: resume.resume.resume_text },
      reviewer_highlighted_text: highlightMessages.flatMap(m => (m.quotes ?? []).map(text => ({ message_id: m.id, text, source: 'resume text' }))),
      rubric_snapshot: prepared.rubric_snapshot,
      reviewer_judgments: resume.reviewer_targets,
      original_model_assessment: resume.original_model_assessment,
      original_conversation: signal.context.original_conversation,
      thread: signal.context.thread, debate_outcome: signal.context.outcome,
    },
  };
}
