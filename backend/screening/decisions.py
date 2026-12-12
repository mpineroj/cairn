"""Provider-independent result validation and strict-criterion aggregation."""

ANSWERS = {"Yes", "Maybe", "No"}
DECISIONS = {"Include", "Maybe", "Exclude"}


class ResultValidationError(ValueError):
    """A locally generated validation message safe to save with a failed attempt."""


def aggregate(criteria, answers):
    expected = {c["id"] for c in criteria}
    if not isinstance(answers, dict) or set(answers) != expected:
        raise ResultValidationError("Answers must cover exactly the frozen rubric.")
    if any(not isinstance(answer, str) or answer not in ANSWERS for answer in answers.values()):
        raise ResultValidationError("Every criterion needs a valid Yes, Maybe, or No answer.")
    strict = [answers[c["id"]] for c in criteria if c["revisions"][-1]["strict"]]
    if not strict:
        return None
    return "Exclude" if "No" in strict else "Maybe" if "Maybe" in strict else "Include"


def text_field(value, label, limit=20000, required=False):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ResultValidationError(f"{label} must be text of at most {limit} characters" + (" and cannot be blank." if required else "."))
    return value


def validate_result(criteria, result, resume=None, require_evidence=False):
    if not isinstance(result, dict) or set(result) != {"criteria", "score", "rationale"}:
        raise ResultValidationError("Invalid model result fields.")
    rows = result["criteria"]
    if not isinstance(rows, dict) or set(rows) != {c["id"] for c in criteria}:
        raise ResultValidationError("Model result must cover exactly the frozen rubric.")
    answers, normalized_rows = {}, {}
    for key, row in rows.items():
        if not isinstance(row, dict):
            raise ResultValidationError("Each result needs a valid criterion answer.")
        answers[key] = row.get("answer")
        if set(row) == {"answer", "rationale"} and not require_evidence:
            text_field(row["rationale"], "Criterion rationale", required=True)
            normalized_rows[key] = row
        elif set(row) == {"answer", "overview", "detail"}:
            if resume is None:
                raise ResultValidationError("The frozen resume is needed to validate citations.")
            overview = text_field(row["overview"], "Criterion overview", limit=300, required=True).strip()
            detail = row["detail"]
            if not isinstance(detail, dict) or set(detail) != {"introduction", "claims", "synthesis"}:
                raise ResultValidationError("Each detailed explanation needs an introduction, claims, and synthesis.")
            from .prompts import in_resume

            def cited_paragraph(value, label):
                if not isinstance(value, dict) or set(value) != {"text", "citations"}:
                    raise ResultValidationError(f"{label} needs text and citations.")
                text = text_field(value["text"], label, limit=3000, required=True).strip()
                quotes = value["citations"]
                if not isinstance(quotes, list) or not 1 <= len(quotes) <= 3:
                    raise ResultValidationError(f"{label} needs one to three resume citations.")
                for quote in quotes:
                    text_field(quote, "Citation", limit=500, required=True)
                    if not in_resume(quote, resume):
                        raise ResultValidationError("A cited passage does not match the frozen resume text.")
                return {"text": text, "citations": quotes}

            introduction = cited_paragraph(detail["introduction"], "Introduction")
            synthesis = cited_paragraph(detail["synthesis"], "Synthesis")
            claims = detail["claims"]
            if not isinstance(claims, list) or not 1 <= len(claims) <= 5:
                raise ResultValidationError("Each detailed explanation needs one to five cited claims.")
            for claim in claims:
                if not isinstance(claim, dict) or set(claim) != {"text", "quote"}:
                    raise ResultValidationError("Each claim needs text and a citation.")
                text_field(claim["text"], "Claim", limit=2000, required=True)
                text_field(claim["quote"], "Citation", limit=500, required=True)
                if not in_resume(claim["quote"], resume):
                    raise ResultValidationError("A cited passage does not match the frozen resume text.")
            rationale = " ".join([introduction["text"], *(claim["text"].strip() for claim in claims), synthesis["text"]])
            text_field(rationale, "Criterion rationale", required=True)
            normalized_rows[key] = {**row, "overview": overview, "detail": {"introduction": introduction, "claims": claims, "synthesis": synthesis}, "rationale": rationale}
        else:
            raise ResultValidationError("Each result needs a supported criterion explanation.")
    if type(result["score"]) is not int or not 1 <= result["score"] <= 5:
        raise ResultValidationError("Model score must be an integer from 1 to 5.")
    text_field(result["rationale"], "Overall rationale", required=True)
    return {**result, "criteria": normalized_rows, "decision": aggregate(criteria, answers)}
