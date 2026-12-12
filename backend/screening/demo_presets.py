"""Scripted responses for the one-paper presentation walkthrough only.

These responses are fixtures, never model output. The run records provider=demo_preset
so saved history and test results retain that provenance.
"""
from .decisions import validate_result
from .prompts import in_resume
from .understand import reply_points


PROVIDER = "demo_preset"
PORTAL_QUOTE = "A municipal benefits office introduced an online application portal."
TIME_QUOTE = "Median processing time fell from 18 to 11 days"
ACCESS_QUOTE = "the proportion of applicants who ultimately received benefits was not reported"
COMPARISON_QUOTE = "We compared 410 applications submitted in the first three months with 390 applications from the prior paper-based period."
LIMITATION_QUOTE = "The periods differed in staffing and eligibility rules, and no comparison office was available."


def require_presentation_run(run):
    if (run.workspace.demo_session == "live" or run.workspace.kind != "evidence"
            or run.settings_snapshot.get("provider") != PROVIDER
            or run.settings_snapshot.get("target") != 1):
        raise ValueError("Scripted responses are available only for the one-paper demo walkthrough.")


def paragraph(text, *quotes):
    return {"text": text, "citations": list(quotes)}


def screen(criteria, source, revised=False):
    if source.get("filename") != "fictional-study-portal.txt":
        raise ValueError("The presentation preset requires the benefits-portal paper.")
    explanations = {
        "Empirical public outcomes": {
            "answer": "Yes",
            "overview": "Processing time improved, though the study does not report whether benefit receipt changed.",
            "detail": {
                "introduction": paragraph("The study reports an administrative outcome after the portal was introduced.", TIME_QUOTE),
                "claims": [
                    {"text": "Median processing time fell from 18 to 11 days.", "quote": TIME_QUOTE},
                    {"text": "The abstract does not report the proportion of applicants who received benefits.", "quote": ACCESS_QUOTE},
                ],
                "synthesis": paragraph("I counted processing time as a service outcome, though the effect on residents' access remains unclear.", TIME_QUOTE, ACCESS_QUOTE),
            },
        },
        "Original empirical research": {
            "answer": "Yes",
            "overview": "The study compares applications from before and after the portal was introduced.",
            "detail": {
                "introduction": paragraph("The authors analyze application data from two periods.", COMPARISON_QUOTE),
                "claims": [
                    {"text": "They compare 410 portal applications with 390 from the earlier paper-based period.", "quote": COMPARISON_QUOTE},
                    {"text": "Staffing and eligibility rules differed between periods, and there was no comparison office.", "quote": LIMITATION_QUOTE},
                ],
                "synthesis": paragraph("The comparison is empirical, but its design leaves the cause of the change uncertain.", COMPARISON_QUOTE, LIMITATION_QUOTE),
            },
        },
        "Digital public infrastructure relevance": {
            "answer": "No" if revised else "Yes",
            "overview": "The abstract describes one municipal portal; its broader infrastructure role is unclear.",
            "detail": {
                "introduction": paragraph("The study examines an online application portal introduced by a municipal benefits office.", PORTAL_QUOTE),
                "claims": [{"text": "The abstract identifies a single municipal office and its application portal.", "quote": PORTAL_QUOTE}],
                "synthesis": paragraph(
                    "The revised instruction requires a shared or broader deployment, which the abstract does not establish." if revised
                    else "I treated the public-service portal as relevant, although the original wording does not define the required scale.", PORTAL_QUOTE),
            },
        },
    }
    rows = {}
    for criterion in criteria:
        name = criterion["revisions"][-1]["name"]
        if name not in explanations:
            raise ValueError("The presentation preset requires the three scripted criteria.")
        rows[criterion["id"]] = explanations[name]
    return validate_result(criteria, {"criteria": rows, "score": 4,
        "rationale": "The portal has measured processing-time data and an original comparison. Under the "
        + ("revised scale rule, one office's portal does not establish shared digital public infrastructure."
           if revised else "original wording, the portal may satisfy DPI relevance, though its scale is unclear.")},
        resume=source, require_evidence=True)


def defend(source, criterion_names=(), message=""):
    if source.get("filename") != "fictional-study-portal.txt":
        raise ValueError("The presentation preset requires the benefits-portal paper.")
    lowered = message.lower()
    selected = set(criterion_names)
    if len(selected) == 1:
        topic = next(iter(selected))
    elif any(word in lowered for word in ("outcome", "resident", "benefit receipt", "processing", "access")):
        topic = "Empirical public outcomes"
    elif any(word in lowered for word in ("empirical", "original", "data", "causal", "comparison")):
        topic = "Original empirical research"
    elif any(word in lowered for word in ("infrastructure", "municipal", "portal", "shared")):
        topic = "Digital public infrastructure relevance"
    else:
        topic = ""
    if topic == "Digital public infrastructure relevance":
        response = paragraph("The abstract identifies one municipal benefits office and its portal; it does not establish use across agencies or a broader deployment.", PORTAL_QUOTE)
        alternative = paragraph("My initial judgment treated a local digital public service as enough, but the rubric could require shared infrastructure.", PORTAL_QUOTE)
        question = paragraph("Would you require evidence of use beyond this office?")
    elif topic == "Empirical public outcomes":
        if "i agree" in lowered and "processing" in lowered:
            response = paragraph("Agreed. Faster processing is a measured service outcome for applicants, although the abstract does not establish whether more people received benefits.", TIME_QUOTE, ACCESS_QUOTE)
            alternative = paragraph("")
            question = paragraph("")
        else:
            response = paragraph("Processing time fell from 18 to 11 days, but the abstract does not report whether applicants received benefits.", TIME_QUOTE, ACCESS_QUOTE)
            alternative = paragraph("I counted faster processing as a service outcome; you could instead require evidence of an outcome for residents.", TIME_QUOTE)
            question = paragraph("Should administrative measures count when resident access is not reported?")
    elif topic == "Original empirical research":
        response = paragraph("The study compares applications from two periods, but staffing and eligibility rules also changed and there was no comparison office.", COMPARISON_QUOTE, LIMITATION_QUOTE)
        alternative = paragraph("That is an empirical comparison, though it cannot isolate the portal's causal effect.", COMPARISON_QUOTE, LIMITATION_QUOTE)
        question = paragraph("Is an observational comparison enough for this criterion?")
    else:
        response = paragraph("The scripted demo covers questions about outcomes, the comparison, and whether this portal counts as infrastructure.")
        alternative = paragraph("")
        question = paragraph("Which of those boundaries would you like to examine?")
    reply = {"kind": "explanation" if question["text"] else "acknowledgment", "response": response, "alternative": alternative,
             "questions": [question] if question["text"] else [], "next_step": paragraph("")}
    for segment in (response, alternative, question):
        if any(not in_resume(quote, source) for quote in segment["citations"]):
            raise ValueError("A demo discussion citation does not match the frozen paper.")
    return {"points": reply_points(reply), "understand_reply": reply}
