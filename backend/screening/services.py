from django.db import transaction
from django.shortcuts import get_object_or_404
from .models import Criterion, CriterionRevision


class RevisionConflict(Exception):
    pass


def validate_revision(data):
    values = {}
    for field, limit in [("name", 200), ("instruction", 20000)]:
        value = data.get(field)
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
            raise ValueError(f"{field.capitalize()} must contain 1–{limit} characters.")
        values[field] = value.strip()
    if data.get("strict") is not True:
        raise ValueError("Criteria must be strict.")
    values["strict"] = True
    weight = data.get("weight", "medium")
    if weight not in ("low", "medium", "high") or not isinstance(weight, str):
        raise ValueError("Weight must be low, medium, or high.")
    values["weight"] = weight
    return values


@transaction.atomic
def save_criterion(workspace, data, criterion_id=None):
    values = validate_revision(data)
    if criterion_id is None:
        criterion = Criterion.objects.create(workspace=workspace)
    else:
        criterion = get_object_or_404(Criterion, id=criterion_id, workspace=workspace)
        expected = data.get("expected_version")
        if type(expected) is not int or expected < 1:
            raise ValueError("The current revision number is required.")
        # Compare-and-update prevents a stale editor silently overwriting a newer revision.
        if not Criterion.objects.filter(pk=criterion.pk, version=expected).update(version=expected + 1):
            raise RevisionConflict("This criterion changed in another window. Reload the workspace before editing it again.")
        criterion.version = expected + 1
    CriterionRevision.objects.create(criterion=criterion, version=criterion.version, **values)
    return criterion
