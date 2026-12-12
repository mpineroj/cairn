import type { buildClassifierInput, categories } from './prepare';
export type Category = typeof categories[number][0];
export type ClassifierInput = ReturnType<typeof buildClassifierInput>;
export interface ClassifierConfig {
  ready: boolean; unavailable_reason: string; signature: string;
  provider: string; model: string; prompt_version: string; input_version: string;
  instructions: string; output_schema: unknown; threshold: number;
  reasoning_effort: string; max_output_tokens: number; timeout_seconds: number;
  probability_kind: 'model_estimated_p_yes';
}
export interface ClassifierPreview {
  instructions: string; input_text: string; prompt_version: string; classifier_signature: string; input_sha256: string;
}
export interface ClassificationResult {
  status: 'completed' | 'failed' | 'skipped_empty';
  probability_yes: Record<Category, number> | null;
  labels: Record<Category, boolean> | null;
  eligible: boolean | null;
  threshold: number;
  probability_kind: 'model_estimated_p_yes';
  prompt_version: string; classifier_signature: string;
  input_sha256: string | null; input_snapshot: ClassifierInput; prompt_snapshot: ClassifierPreview;
  provider: string; requested_model: string; model: string | null;
  request_id: string; response_id: string; usage: Record<string, unknown>;
  processed_at: string;
  error: { code: string; message: string; uncertain: boolean } | null;
}
export interface ClassificationAttempt { inputKey: string; result: ClassificationResult }
export function inputKey(input: ClassifierInput, config: ClassifierConfig) {
  return JSON.stringify([config.signature, input]);
}
