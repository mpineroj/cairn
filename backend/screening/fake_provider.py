"""Deterministic development output; never evidence or a real model call."""
from hashlib import sha256
from django.conf import settings
from .decisions import validate_result
from .prompts import displayed_text


def require_fake_provider():
    if not settings.DEBUG or not settings.FAKE_PROVIDER_ENABLED:
        raise ValueError("Simulated screening is disabled. Phase 3 runs are for local development only.")


def screen(criteria, resume):
    require_fake_provider()
    rows = {}
    for c in criteria:
        digest = sha256((resume["id"] + c["id"]).encode()).digest()
        rows[c["id"]] = {
            "answer": ["Yes", "Maybe", "No"][digest[0] % 3],
            "rationale": "Simulated answer for testing the workflow. The resume was not evaluated.",
        }
    return validate_result(criteria, {
        "criteria": rows, "score": 3,
        "rationale": "Simulated response; no model was called. The overall decision follows the frozen strict criteria.",
    })


def defend(result, messages, resume, mode):
    require_fake_provider()
    if resume.get("kind") == "trajectory":
        from .trajectories import anchored_quote
        first = resume["metadata"]["steps"][0]
        quote = anchored_quote(first["id"], " ".join(first["content"].split()[:6]))
    else:
        quote = " ".join(displayed_text(resume).split()[:6])
    from .understand import reply_points
    # A deterministic UI fixture; intent routing in real runs is done by the model.
    acknowledgment = messages and messages[-1]["content"].lower().strip().startswith(("thanks", "yes", "i mean", "that's right"))
    def segment(text, citations=None):
        return {"text": text, "citations": citations or []}
    # Second opinions are the shorter form: no alternative reading.
    alternative = segment("") if acknowledgment or mode == "margin" else segment("Another reading may be possible; this preview does not assess the resume.", [quote])
    reply = {"kind": "acknowledgment" if acknowledgment else "explanation",
             "response": segment("Understood. This is a simulated acknowledgment; no model was called." if acknowledgment else "Simulated explanation; no model was called. The saved assessment can be examined against this passage.", [] if acknowledgment else [quote]),
             "alternative": alternative,
             "questions": [] if acknowledgment else [segment("What in this passage shapes your interpretation?", [quote])],
             "next_step": segment("")}
    return {"points": reply_points(reply), "understand_reply": reply}
