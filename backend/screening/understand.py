"""Validate and serialize the shared Rubric/Understand reply forms with exact CV citations."""
from .decisions import text_field
from .prompts import in_resume


def validate_reply(reply, resume):
    if not isinstance(reply, dict) or set(reply) != {"kind", "response", "alternative", "questions", "next_step"}:
        raise ValueError("A research-partner reply needs its response kind and segments.")
    if reply["kind"] not in ("explanation", "acknowledgment"):
        raise ValueError("Unknown research-partner response kind.")

    def segment(value, required=False):
        if not isinstance(value, dict) or set(value) != {"text", "citations"}:
            raise ValueError("Each segment needs text and citations.")
        text = text_field(value["text"], "Response", limit=1400, required=required).strip()
        citations = value["citations"]
        if not isinstance(citations, list) or len(citations) > 3:
            raise ValueError("Use up to three CV citations per segment.")
        quotes = [text_field(quote, "Citation", limit=2000, required=True).strip() for quote in citations]
        if any(not in_resume(quote, resume) for quote in quotes) or (not text and quotes):
            raise ValueError("Citations must support nonempty text and match the CV.")
        return {"text": text, "citations": list(dict.fromkeys(quotes))}

    response = segment(reply["response"], True)
    alternative = segment(reply["alternative"])
    next_step = segment(reply["next_step"])
    if not isinstance(reply["questions"], list) or len(reply["questions"]) > 3:
        raise ValueError("Use up to three useful questions or clarifications.")
    questions = [segment(question, True) for question in reply["questions"]]
    if reply["kind"] == "explanation":
        if not response["citations"] or (alternative["text"] and not alternative["citations"]) or not questions or next_step["text"]:
            raise ValueError("An explanation needs cited reasoning, then useful questions.")
    elif alternative["text"] or (questions and next_step["text"]):
        raise ValueError("An acknowledgment may add clarifications or a next-step invitation, not both.")
    return {"kind": reply["kind"], "response": response, "alternative": alternative, "questions": questions, "next_step": next_step}


def segments(reply):
    return [reply["response"], reply["alternative"], *reply["questions"], reply["next_step"]]


def reply_points(reply):
    # Keep legacy consumers usable; the full structured reply preserves multiple citations.
    return [{"claim": segment["text"], "quote": quote}
            for segment in segments(reply) if segment["text"]
            for quote in segment["citations"] or [""]]


def reply_text(reply):
    paragraphs = [reply["response"]["text"], reply["alternative"]["text"]]
    if reply["questions"]:
        paragraphs.append("Worth asking:\n" + "\n".join(f"- {question['text']}" for question in reply["questions"]))
    paragraphs.append(reply["next_step"]["text"])
    return "\n\n".join(paragraph for paragraph in paragraphs if paragraph)
