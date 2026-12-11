"""One structured JSON request to Claude or to the OpenAI screener, shared by the experiment scripts.

Claude goes through the Anthropic SDK, with credentials from the environment (e.g. ANTHROPIC_API_KEY) or else
`.local/anthropic-api-key`. OpenAI goes through the Responses API, as the app does, with the key from
OPENAI_API_KEY or `.local/openai-api-key`. No refusal fallback is enabled: an answer always comes from the model
named, and a refusal comes back as no answer.

ask_json(...) returns (answer dict or None, metadata dict).
"""
import json
import os
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCAL = ROOT / ".local"


def _key_file(name):
    path = LOCAL / name
    return path.read_text(encoding="utf-8").strip() if path.is_file() else ""


def ask_claude(model, system, user, schema, effort, max_tokens):
    import anthropic  # only needed for live runs, so the tests stay stdlib-only

    key = "" if os.environ.get("ANTHROPIC_API_KEY") else _key_file("anthropic-api-key")
    client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
    with client.messages.stream(
        model=model, max_tokens=max_tokens, system=system,
        thinking={"type": "adaptive"},
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": user}],
    ) as stream:
        response = stream.get_final_message()
    meta = {"id": response.id, "model": response.model, "stop_reason": response.stop_reason,
            "usage": {"input_tokens": response.usage.input_tokens, "output_tokens": response.usage.output_tokens}}
    if response.stop_reason == "refusal":
        details = response.stop_details
        meta["refusal"] = {"category": getattr(details, "category", None),
                           "explanation": getattr(details, "explanation", None)}
        return None, meta
    if response.stop_reason == "max_tokens":
        return None, meta
    text = next(block.text for block in response.content if block.type == "text")
    return json.loads(text), meta


def openai_key():
    key = os.environ.get("OPENAI_API_KEY", "").strip() or _key_file("openai-api-key")
    if not key:
        raise SystemExit("No OpenAI key: set OPENAI_API_KEY or run `make openai-key` in this checkout.")
    return key


def ask_openai(model, system, user, schema, effort, max_tokens, name="experiment"):
    payload = {"model": model, "instructions": system, "input": user, "store": False,
               "reasoning": {"effort": effort}, "max_output_tokens": max_tokens,
               "text": {"format": {"type": "json_schema", "name": name, "strict": True, "schema": schema}}}
    request = urllib.request.Request("https://api.openai.com/v1/responses", data=json.dumps(payload).encode(),
                                     method="POST", headers={"Authorization": f"Bearer {openai_key()}",
                                                             "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=600) as handle:
        response = json.loads(handle.read())
    usage = response.get("usage") or {}
    meta = {"id": response.get("id"), "model": response.get("model"), "status": response.get("status"),
            "usage": {k: usage.get(k) for k in ("input_tokens", "output_tokens")}}
    parts = [p for item in response.get("output") or [] if item.get("type") == "message" for p in item["content"]]
    if response.get("status") != "completed" or any(p.get("type") == "refusal" for p in parts):
        return None, meta
    return json.loads("".join(p["text"] for p in parts if p.get("type") == "output_text")), meta


def ask_json(model, system, user, schema, effort, max_tokens, name="experiment"):
    if model.startswith("claude"):
        return ask_claude(model, system, user, schema, effort, max_tokens)
    return ask_openai(model, system, user, schema, effort, max_tokens, name)
