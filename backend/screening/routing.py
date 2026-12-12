"""Evidence routing: find the next resume from a reviewer's description.

Placeholder ranking by keyword overlap. Semantic (vector) retrieval replaces `rank` later; callers only
depend on it returning the best resumes first.
"""
import re

WORD = re.compile(r"[a-z0-9]+")
STOP = {"the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "about", "into", "their", "resume", "resumes", "want", "see", "next", "which", "how", "what", "where", "when", "using", "use"}
LIMIT = 5


def terms(text):
    return {w for w in WORD.findall(text.lower()) if len(w) > 2 and w not in STOP}


def rank(query, resumes, limit=LIMIT):
    wanted = terms(query)
    scored = []
    for resume in resumes:
        # Match resume content; candidate names do not indicate qualifications.
        score = len(wanted & terms(resume.resume_text))
        if score:
            scored.append((score, resume.source_key, resume))
    scored.sort(key=lambda s: (-s[0], s[1]))
    return [resume for _, _, resume in scored[:limit]]
