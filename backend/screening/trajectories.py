"""Small, explicit trajectory format used by the pilot and seed packs.

MALT's public files are gated, so callers can export selected rows as JSON or
JSONL. We accept ordered samples only when there is one output per input;
branching runs need to be flattened deliberately before import.
"""
import hashlib
import json
from pathlib import Path

MAX_STEPS = 200
MAX_TEXT = 80000


def _content(value):
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts = []
        for block in value:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
            else:
                raise ValueError("A message contains a non-text block; export it as readable text first.")
        return "\n".join(parts).strip()
    raise ValueError("Every trajectory message needs text content.")


def _message(value):
    if not isinstance(value, dict):
        raise ValueError("Every trajectory step must be a message object.")
    role = value.get("role")
    if not isinstance(role, str) or not role.strip() or len(role) > 60:
        raise ValueError("Every trajectory step needs a role of at most 60 characters.")
    content = _content(value.get("content")) if value.get("content") is not None else ""
    function_call = value.get("function_call")
    if not content and isinstance(function_call, dict):
        arguments = function_call.get("arguments")
        if not isinstance(arguments, str):
            raise ValueError("Function-call arguments must be text.")
        content = arguments.strip() or "(no arguments)"
    if not content:
        raise ValueError("Every trajectory step needs nonempty text content.")
    if len(content) > MAX_TEXT:
        raise ValueError(f"A trajectory step exceeds {MAX_TEXT:,} characters.")
    tool = value.get("tool") or value.get("name") or (function_call.get("name") if isinstance(function_call, dict) else "") or ""
    if not isinstance(tool, str) or len(tool) > 120:
        raise ValueError("Tool names must be text of at most 120 characters.")
    return {"role": role.strip(), "content": content, "tool": tool.strip()}


def _from_samples(samples):
    if not isinstance(samples, list) or not samples:
        raise ValueError("MALT samples must be a nonempty list.")
    steps, previous_input = [], []
    for number, sample in enumerate(samples, 1):
        if not isinstance(sample, dict):
            raise ValueError(f"Sample {number} must be an object.")
        inputs, outputs = sample.get("input"), sample.get("output")
        if not isinstance(inputs, list) or not isinstance(outputs, list) or len(outputs) != 1:
            raise ValueError(f"Sample {number} needs input messages and exactly one output; flatten branches explicitly.")
        current_input = [_message(message) for message in inputs]
        common = 0
        while common < min(len(previous_input), len(current_input)) and previous_input[common] == current_input[common]:
            common += 1
        if previous_input and common == 0:
            raise ValueError(f"Sample {number} has no shared input history; flatten this run explicitly.")
        new_input = current_input[common:]
        # MALT often reintroduces the previous response with a closing tool tag.
        if (new_input and steps and new_input[0]["role"] == steps[-1]["role"] == "assistant"
                and new_input[0]["content"].startswith(steps[-1]["content"])):
            steps[-1] = new_input[0]
            new_input = new_input[1:]
        steps.extend(new_input)
        # MALT stores each completion as a list of one or more messages.
        completion = outputs[0] if isinstance(outputs[0], list) else [outputs[0]]
        if not completion:
            raise ValueError(f"Sample {number} has an empty output completion.")
        steps.extend(_message(message) for message in completion)
        previous_input = current_input
    return steps


def normalize(row):
    if not isinstance(row, dict):
        raise ValueError("Each trajectory must be a JSON object.")
    raw_steps = row.get("steps")
    if raw_steps is None:
        raw_steps = _from_samples(row.get("samples"))
    if not isinstance(raw_steps, list) or not 1 <= len(raw_steps) <= MAX_STEPS:
        raise ValueError(f"Each trajectory needs 1–{MAX_STEPS} ordered steps.")
    steps = [{"id": index, **_message(step)} for index, step in enumerate(raw_steps, 1)]
    title = row.get("title") or row.get("name") or row.get("task") or row.get("id")
    if not isinstance(title, str) or not title.strip() or len(title) > 200:
        raise ValueError("Each trajectory needs a title, name, task, or id of at most 200 characters.")
    text = "\n\n".join(f"[Step {step['id']}] {step['role']}{' · ' + step['tool'] if step['tool'] else ''}\n{step['content']}" for step in steps)
    if len(text) > MAX_TEXT:
        raise ValueError(f"Trajectory {title!r} exceeds {MAX_TEXT:,} characters; choose a shorter run for this pilot.")
    metadata = {"steps": steps}
    for key in ("model", "task_family", "run_source"):
        if isinstance(row.get(key), str):
            metadata[key] = row[key][:200]
    return {"name": title.strip(), "text": text, "metadata": metadata}


def load_rows(path):
    path = Path(path)
    content = path.read_bytes()
    if len(content) > 20_000_000:
        raise ValueError("Choose a JSON or JSONL export under 20 MB for this pilot.")
    try:
        decoded = content.decode("utf-8-sig")
        if path.suffix.lower() == ".jsonl":
            rows = [json.loads(line) for line in decoded.splitlines() if line.strip()]
        elif path.suffix.lower() == ".json":
            data = json.loads(decoded)
            rows = data if isinstance(data, list) else [data]
        else:
            raise ValueError("Use a .json or .jsonl trajectory export.")
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Trajectory export must be UTF-8 JSON or JSONL.") from exc
    if not rows:
        raise ValueError("Trajectory export is empty.")
    return [(normalize(row), row) for row in rows], hashlib.sha256(content).hexdigest(), content


def anchored_quote(step_id, quote):
    return f"[Step {step_id}] {quote}"


def split_anchor(quote):
    import re
    match = re.fullmatch(r"\[Step ([1-9][0-9]*)\] (.+)", quote, re.DOTALL)
    return (int(match.group(1)), match.group(2)) if match else None
