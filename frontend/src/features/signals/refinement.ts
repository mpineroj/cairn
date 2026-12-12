import type { SavedRun } from '../../types';

export const defaultObjective = 'Screen resumes against the supplied rubric. Refine the rubric to better express the reviewer’s intended requirements, using the whole pilot as evidence.';
export const defaultAllowedChanges = 'Revise criterion names and wording. Preserve criterion IDs, criterion membership, strictness, and overall-decision rules. Flag proposed structural changes as questions for the reviewer.';

// Keep the complete pilot evidence; this route never calls prepareSignals or filters feedback.
// Omit display HTML and worker/progress state, which are not screening evidence.
export function buildRefinementInput(run: SavedRun, objective: string, allowedChanges: string, additionalInstructions: string) {
  return {
    input_version: 'pilot-refinement-input-v1', objective, allowed_changes: allowedChanges, additional_instructions: additionalInstructions,
    pilot: {
      id: run.id, created: run.created, total: run.total, settings: run.settings, criteria: run.criteria,
      items: run.items.map(item => ({ id: item.id, resume: {
        id: item.resume.id, name: item.resume.name, filename: item.resume.filename, resume_text: item.resume.resume_text,
      } })),
      judgments: run.judgments, results: run.results, discussions: run.discussions ?? [], adjustment: run.adjustment ?? null,
    },
  };
}
export type RefinementInput = ReturnType<typeof buildRefinementInput>;
export interface RefinementConfig {
  ready: boolean; unavailable_reason: string; signature: string; provider: string; model: string;
  instructions: string; prompt_version: string; input_version: string;
  reasoning_effort: string; max_output_tokens: number; timeout_seconds: number;
}
export interface RefinementPreview {
  instructions: string; input_text: string; prompt_version: string; refinement_signature: string; input_sha256: string;
}
export interface RefinementResult {
  status: 'completed' | 'failed'; output_text: string | null;
  input_snapshot: RefinementInput; prompt_snapshot: RefinementPreview; input_sha256: string | null;
  prompt_version: string; refinement_signature: string; provider: string; requested_model: string; model: string | null;
  request_id: string; response_id: string; usage: Record<string, unknown>; processed_at: string;
  error: { code: string; message: string; uncertain: boolean } | null;
}
