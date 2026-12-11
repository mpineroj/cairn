"""Small provider boundary. Additional providers can implement the same contract."""
from django.conf import settings
from screening.fake_provider import require_fake_provider
from screening.prompts import EVIDENCE_PROMPT_VERSION, FULLTEXT_V2_PROMPT_VERSION, TRAJECTORY_PROMPT_VERSION, PROMPT_VERSION


def run_settings(kind="resume", text_scope="abstract"):
    if text_scope not in ("abstract", "full_text") or (text_scope == "full_text" and kind != "evidence"):
        raise ValueError("Full text is supported only in evidence workspaces.")
    provider = settings.SCREENING_PROVIDER
    if provider == "fake":
        require_fake_provider()
        config = {"provider": "fake", "model": "deterministic-v1", "prompt": "simulation-v1"}
    elif provider == "openai":
        model = settings.SCREENING_MODEL.strip()
        effort = settings.SCREENING_REASONING_EFFORT
        try:
            tokens, timeout = int(settings.SCREENING_MAX_OUTPUT_TOKENS), int(settings.SCREENING_TIMEOUT_SECONDS)
        except (ValueError, TypeError):
            raise ValueError("Output token limit and timeout must be integers.")
        if not model or len(model) > 200 or effort not in {"none", "low", "medium", "high", "xhigh", "max"}:
            raise ValueError("Check the configured model and reasoning effort.")
        if not 256 <= tokens <= 128000 or not 1 <= timeout <= 600:
            raise ValueError("Output tokens must be 256–128000; timeout must be 1–600 seconds.")
        config = {"provider": provider, "model": model, "prompt": {"evidence": FULLTEXT_V2_PROMPT_VERSION if text_scope == "full_text" else EVIDENCE_PROMPT_VERSION,
                  "trajectory": TRAJECTORY_PROMPT_VERSION}.get(kind, PROMPT_VERSION),
                  "reasoning_effort": effort, "max_output_tokens": tokens, "timeout_seconds": timeout}
    else:
        raise ValueError("This build supports openai or fake. Other provider adapters are not implemented yet.")
    return {**config, "aggregation": "strict-v1", "evidence": {"evidence": "study-record",
            "trajectory": "ordered-steps"}.get(kind, "resume-text"),
            "resume_order": "source_key-id", "score_scale": "1-5"}
