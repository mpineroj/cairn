"""Descriptive counts from original judgments and already-released results."""
from .decisions import DECISIONS


def run_metrics(run, items):
    progress = dict(submitted=0, revealed=0, completed=0, pending=0, running=0, failed=0)
    agreement = dict(matches=0, compared=0)
    criteria = {c["id"]: dict(version=c["revisions"][-1]["version"], reviewed=0, overrides=0)
                for c in run.rubric_snapshot}
    for item in items:
        judgment = getattr(item, "judgment", None)
        attempts = list(item.attempts.all())
        attempt = attempts[-1] if attempts else None
        status = attempt.status if attempt else "pending"
        progress["failed" if status in {"failed", "interrupted"} else status] += 1
        if judgment:
            progress["submitted"] += 1
        if not (judgment and judgment.revealed_at and attempt and status == "completed" and attempt.result):
            continue
        progress["revealed"] += 1
        decision = attempt.result.get("decision")
        if decision in DECISIONS:
            agreement["compared"] += 1
            agreement["matches"] += judgment.decision == decision
        for cid, counts in criteria.items():
            if cid in attempt.result.get("criteria", {}):
                counts["reviewed"] += 1
                counts["overrides"] += bool(judgment.overrides.get(cid))
    return {"agreement": agreement, "progress": progress, "criteria": criteria}
