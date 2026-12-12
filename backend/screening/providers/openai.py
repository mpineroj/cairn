"""Responses API adapter using stdlib HTTPS. No implicit retries or SDK state."""
import json
import os
import re
import socket
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from django.conf import settings
from screening.decisions import ResultValidationError, validate_result
from screening.prompts import CITED_VERSIONS, EVIDENCE_INSTRUCTIONS, EVIDENCE_PROMPT_VERSION, FULLTEXT_INSTRUCTIONS, FULLTEXT_PROMPT_VERSION, FULLTEXT_V2_PROMPT_VERSION, TRAJECTORY_INSTRUCTIONS, TRAJECTORY_PROMPT_VERSION, discussion_prompt, INSTRUCTIONS, V2_INSTRUCTIONS, V2_PROMPT_VERSION, LEGACY_INSTRUCTIONS, LEGACY_PROMPT_VERSION, PROMPT_VERSION, build_discussion_input, build_input, conversation_schema, result_schema
from screening.prompts import citation_format_instructions, citation_passages, resolve_result_citations
from .types import ProviderError, ProviderResponse
from screening import study_log

ENDPOINT = "https://api.openai.com/v1/responses"


def request_error_detail(error, key=''):
    """Expose safe request diagnostics, never the provider's arbitrary message."""
    if not isinstance(error, dict):
        return ''
    code, param = safe_id(error.get('code')), safe_id(error.get('param'))
    details = ', '.join(value for value in (code, param) if value)
    message = error.get('message', '')
    keyword = re.search(r"['\"](minLength|maxLength|minItems|maxItems|pattern|format|enum|\$ref)['\"] is not permitted", message) if isinstance(message, str) else None
    if keyword:
        details += f'; unsupported schema keyword: {keyword.group(1)}'
    if code == 'invalid_json_schema' and param == 'text.format.schema' and isinstance(message, str):
        # Schema diagnostics identify the rejected constraint. Keep these local
        # details while redacting credentials and control characters.
        diagnostic = message.replace(key, '[redacted]') if key else message
        diagnostic = re.sub(r'(?i)Bearer\s+\S+|sk-[A-Za-z0-9_-]+', '[redacted]', diagnostic)
        diagnostic = ' '.join(diagnostic.split())[:2000]
        details += f'; {diagnostic}'
    return f' Request details: {details.strip("; ")}.' if details else ''


def api_key():
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        try:
            key = (settings.LOCAL_DIR / "openai-api-key").read_text().strip()
        except FileNotFoundError:
            pass
    if not key or any(c.isspace() for c in key):
        raise ProviderError("missing_api_key", "Save an OpenAI key in Local settings, run make openai-key, or set OPENAI_API_KEY for the worker.")
    return key


def safe_id(value):
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,200}", value) else ""


def metadata(response, request_id):
    usage = response.get("usage")
    # Keep counts only, never echo arbitrary provider text or request headers.
    counts = {k: v for k, v in (usage.items() if isinstance(usage, dict) else [])
              if k in {"input_tokens", "output_tokens", "total_tokens"} and type(v) is int and v >= 0}
    for key in ("input_tokens_details", "output_tokens_details"):
        detail = usage.get(key) if isinstance(usage, dict) else None
        if isinstance(detail, dict):
            counts[key] = {k: v for k, v in detail.items() if k in {"cached_tokens", "reasoning_tokens"} and type(v) is int and v >= 0}
    return {"request_id": safe_id(request_id), "response_id": safe_id(response.get("id")),
            "model": safe_id(response.get("model")), "usage": counts}


def post(payload, config, key):
    """Send one Responses API request; return the completed response and its sanitized metadata.

    Every attempt, including rejected and interrupted ones, is written to the study log with the exact payload and raw body.
    """
    from screening.public_demo import reserve_model_call
    payload = reserve_model_call(payload)
    started = time.perf_counter()  # Separate from the monotonic clock that times the provider wait.
    trace = {}
    try:
        response, meta = _send(payload, config, key, trace)
    except ProviderError as exc:
        study_log.record_llm_call(payload, raw=scrub(trace.get("raw"), key), meta=exc.metadata, error=exc, started=started)
        raise
    except BaseException:
        study_log.record_llm_call(payload, raw=scrub(trace.get("raw"), key), interrupted=True, started=started)
        raise
    study_log.record_llm_call(payload, raw=scrub(trace.get("raw"), key), meta=meta, started=started)
    return response, meta


def scrub(raw, key):
    """Remove the API key and anything shaped like one from a body before it is stored."""
    if not raw:
        return raw
    if key:
        raw = raw.replace(key.encode(), b"[redacted]")
    return re.sub(rb"sk-[A-Za-z0-9_-]{8,}", b"[redacted]", raw)


def _send(payload, config, key, trace):
    request = Request(ENDPOINT, data=json.dumps(payload).encode(), method="POST",
                      headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    started = time.monotonic()
    request_id = ""
    try:
        with urlopen(request, timeout=config["timeout_seconds"]) as response:
            request_id = response.headers.get("x-request-id", "")
            raw = response.read(4 * 1024 * 1024 + 1)
            trace["raw"] = raw
    except HTTPError as exc:
        code = ""
        error = {}
        try:
            trace["raw"] = exc.read(65536)
            error = json.loads(trace["raw"]).get("error", {})
            code = error.get("code") if isinstance(error, dict) else ""
        except (ValueError, AttributeError):
            pass
        billing = {"organization_spend_limit_exceeded", "project_spend_limit_exceeded", "organization_usage_limit_exceeded", "credit_balance_exhausted", "insufficient_quota"}
        if isinstance(code, str) and code in billing:
            label, message = code, "OpenAI billing or spending limit reached. Resolve it in the platform before explicitly retrying."
        elif exc.code in {401, 403}:
            label, message = "authentication", "OpenAI rejected authentication or project access. Check the worker API key and model permissions."
        elif exc.code == 429:
            label, message = "rate_limit", "OpenAI rate limit reached. Wait before explicitly retrying."
        else:
            label, message = f"http_{exc.code}", f"OpenAI returned HTTP {exc.code}. Check model configuration or provider availability before retrying."
            if exc.code == 400:
                message += request_error_detail(error, key)
        raise ProviderError(label, message, uncertain=exc.code >= 500,
                            metadata={"request_id": safe_id(exc.headers.get("x-request-id", ""))}) from None
    except (TimeoutError, URLError, OSError) as exc:
        reason = exc.reason if isinstance(exc, URLError) else exc
        meta = {"request_id": safe_id(request_id)}
        # These connection-establishment failures occur before sending HTTP data.
        # Never echo exception prose: it can contain credentials or proxy URLs.
        if not request_id and isinstance(reason, ssl.SSLCertVerificationError):
            raise ProviderError("tls_verification", "Python could not verify OpenAI's HTTPS certificate. Check the local CA certificates or HTTPS proxy. No request was sent.", metadata=meta) from None
        if not request_id and isinstance(reason, socket.gaierror):
            raise ProviderError("dns_failure", "The app could not resolve api.openai.com. Check the network or DNS connection. No request was sent.", metadata=meta) from None
        if not request_id and isinstance(reason, ConnectionRefusedError):
            raise ProviderError("connection_refused", "The connection to OpenAI was refused. Check the network or proxy connection. No request was sent.", metadata=meta) from None
        elapsed = max(0, time.monotonic() - started)
        if isinstance(reason, TimeoutError):
            raise ProviderError("connection_timeout", f"OpenAI timed out after {elapsed:.1f} seconds (configured wait: {config['timeout_seconds']} seconds). The response was not received; check provider activity before retrying.", uncertain=True, metadata=meta) from None
        raise ProviderError("connection_uncertain", f"The connection to OpenAI was interrupted after {elapsed:.1f} seconds. The response was not received; check provider activity before retrying.", uncertain=True, metadata=meta) from None
    if len(raw) > 4 * 1024 * 1024:
        raise ProviderError("response_too_large", "OpenAI response exceeded the local response-size limit.", metadata={"request_id": safe_id(request_id)})
    try:
        response = json.loads(raw)
        if not isinstance(response, dict):
            raise ValueError()
    except (ValueError, UnicodeDecodeError):
        raise ProviderError("invalid_response", "OpenAI returned an unreadable response.", metadata={"request_id": safe_id(request_id)}) from None
    meta = metadata(response, request_id)
    if response.get("status") != "completed":
        raise ProviderError("incomplete_response", "OpenAI did not complete the response. Check the output token limit before retrying.", metadata=meta)
    return response, meta


def output_text(response, meta, refusal):
    blocks = [part for item in response["output"] if item.get("type") == "message" for part in item["content"]]
    if any(part.get("type") == "refusal" for part in blocks):
        raise ProviderError("refusal", refusal, metadata=meta)
    return "".join(part["text"] for part in blocks if part.get("type") == "output_text")


def screen(criteria, resume, config, key):
    version = config.get("prompt")
    if version not in {EVIDENCE_PROMPT_VERSION, FULLTEXT_PROMPT_VERSION, FULLTEXT_V2_PROMPT_VERSION, TRAJECTORY_PROMPT_VERSION, PROMPT_VERSION, V2_PROMPT_VERSION, LEGACY_PROMPT_VERSION} or config.get("aggregation") != "strict-v1":
        raise ProviderError("unsupported_snapshot", "This worker cannot execute the saved prompt or aggregation version.")
    numbered = version in CITED_VERSIONS and bool(citation_passages(resume, version))
    instructions = {EVIDENCE_PROMPT_VERSION: EVIDENCE_INSTRUCTIONS, FULLTEXT_PROMPT_VERSION: FULLTEXT_INSTRUCTIONS, FULLTEXT_V2_PROMPT_VERSION: FULLTEXT_INSTRUCTIONS, TRAJECTORY_PROMPT_VERSION: TRAJECTORY_INSTRUCTIONS,
                    PROMPT_VERSION: INSTRUCTIONS, V2_PROMPT_VERSION: V2_INSTRUCTIONS,
                    LEGACY_PROMPT_VERSION: LEGACY_INSTRUCTIONS}[version]
    if numbered:
        instructions += '\n' + citation_format_instructions(version)
    payload = {"model": config["model"], "instructions": instructions,
               "input": build_input(criteria, resume, numbered_citations=numbered, version=version), "store": False,
               "reasoning": {"effort": config["reasoning_effort"]},
               "max_output_tokens": config["max_output_tokens"],
               "text": {"format": {"type": "json_schema", "name": "resume_screening", "strict": True, "schema": result_schema(criteria, version, resume)}}}
    response, meta = post(payload, config, key)
    try:
        text = output_text(response, meta, "The model declined this screening request. No screening decision was recorded.")
        supplied = json.loads(text)
        if numbered:
            supplied = resolve_result_citations(supplied, resume, version)
        result = validate_result(criteria, supplied, resume, require_evidence=version in CITED_VERSIONS)
    except ResultValidationError as exc:
        # These messages are generated locally and contain no provider prose.
        raise ProviderError("invalid_output", f"The completed response failed validation: {exc} No model decision was recorded.", metadata=meta) from None
    except (KeyError, TypeError, AttributeError, ValueError):
        raise ProviderError("invalid_output", "The response did not match the frozen rubric or required result format.", metadata=meta) from None
    return ProviderResponse(result=result, **meta)


def defend(criteria, resume, result, messages, config, key, mode, review_context=None):
    """One evidence-grounded response using the run's frozen model settings."""
    payload = {"model": config["model"], "instructions": discussion_prompt(mode, resume)[1],
               "input": build_discussion_input(criteria, resume, result, messages, mode, review_context=review_context), "store": False,
               "reasoning": {"effort": config["reasoning_effort"]},
               "max_output_tokens": config["max_output_tokens"]}
    payload["text"] = {"format": {"type": "json_schema", "name": "research_partner" if mode == "conversation" else "second_opinion",
                                  "strict": True, "schema": conversation_schema() if mode == "conversation" else conversation_schema(max_questions=1)}}
    response, meta = post(payload, config, key)
    try:
        text = output_text(response, meta, "The model declined to reply. No message was recorded.")
        from screening.understand import validate_reply, reply_points
        reply = validate_reply(json.loads(text), resume)
    except (KeyError, TypeError, AttributeError, ValueError):
        raise ProviderError("invalid_output", "The model returned an empty or unreadable reply.", metadata=meta) from None
    return ProviderResponse(result={"points": reply_points(reply), "understand_reply": reply}, **meta)
