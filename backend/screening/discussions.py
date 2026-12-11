"""Post-reveal conversations grounded in the frozen CV and the reviewer's evolving interpretation."""
from django.db import transaction
from django.utils import timezone
from . import fake_provider
from .decisions import text_field
from .models import MODES, OUTCOMES, Discussion, DiscussionMessage, HumanJudgment
from .prompts import discussion_prompt, in_resume
from .providers import openai
from .services import RevisionConflict
from .study_log import llm_context
from .understand import reply_points, reply_text

MESSAGE_LIMIT = 4000
MAX_MESSAGES = 40
MAX_PASSAGES = 10


def revealed_result(item):
    judgment = HumanJudgment.objects.filter(run_resume=item).first()
    attempts = list(item.attempts.all())
    latest = attempts[-1] if attempts else None
    if not judgment or not judgment.revealed_at or not latest or latest.status != "completed" or not latest.result:
        raise RevisionConflict("Submit your independent judgment and reveal the model result before starting a discussion.")
    return latest.result


def history(discussion):
    # Conversation debates are one linear exchange; only margin debates number their notes for the model.
    margin = discussion.mode == "margin"
    initial_count = len(getattr(discussion.run_resume.judgment, "initial_comments", [])) if margin else 0
    return [{"role": m.role, "content": m.content, "quotes": m.quotes, "criterion_ids": m.criterion_ids,
             "points": m.points, "understand_reply": m.understand_reply, "created_at": m.created_at.isoformat(),
             "thread": m.thread if margin else None,
             **({"initial": True} if margin and m.role == "reviewer" and m.position < initial_count else {})}
            for m in discussion.messages.all()]


def review_context_for(item, discussion, criterion_ids):
    """Same-resume context with original/current human views and separately labeled threads."""
    human = item.judgment
    current_criteria = {**human.criterion_judgments, **{key: value for key, value in human.overrides.items() if value}}
    margin = item.discussions.filter(mode="margin").first()
    related = history(discussion)
    selected = set(criterion_ids)
    return {
        "human_judgment": {
            "initial": {"recommendation": human.decision, "score": human.score,
                        "criterion_judgments": human.criterion_judgments, "comments": human.initial_comments,
                        "notes": human.notes, "submitted_at": human.submitted_at.isoformat()},
            "current": {"recommendation": human.overall_override or human.decision,
                        "criterion_judgments": current_criteria, "feedback": human.feedback,
                        "updated_at": human.overrides_updated_at.isoformat() if human.overrides_updated_at else None},
        },
        "rubric_conversations": [message for message in related if message["criterion_ids"] and not selected.intersection(message["criterion_ids"])],
        "understand_conversation": [message for message in related if not message["criterion_ids"]] if selected else [],
        "second_opinion_threads": history(margin) if margin else [],
        "provenance": "Related conversations concern only this resume in this pilot. Initial comments precede model reveal; repeated copies are not independent evidence. Current judgments contain the latest saved revisions, not a complete edit history.",
    }


def send_message(item, mode, data):
    if data.get("demo_concession") is True:
        return save_demo_concession(item, mode, data)
    respond_to_thread = data.get("respond_to_thread")
    responding = respond_to_thread is not None
    if responding and (mode != "margin" or type(respond_to_thread) is not int or respond_to_thread < 1 or
                       any(key in data for key in ("content", "quotes", "criterion_ids", "thread"))):
        raise ValueError("Choose an existing Dispute comment for an AI response.")
    content = "" if responding else text_field(data.get("content"), "Message", limit=MESSAGE_LIMIT, required=True).strip()
    quotes, thread = data.get("quotes", []), data.get("thread")
    criterion_ids = data.get("criterion_ids", [])
    if mode == "conversation" and thread is not None:
        raise ValueError("Replies to numbered notes belong to margin debates.")
    if thread is not None and (type(thread) is not int or quotes):
        raise ValueError("A reply continues an existing note and cannot add passages.")
    if not isinstance(quotes, list) or len(quotes) > MAX_PASSAGES:
        raise ValueError(f"Select at most {MAX_PASSAGES} passages for one objection.")
    quotes = [text_field(q, "Passage", limit=2000, required=True).strip() for q in quotes]
    if any(not in_resume(q, item.input_snapshot) for q in quotes):
        raise ValueError("Objected passages must be selected from this resume text.")
    valid_criterion_ids = {criterion["id"] for criterion in item.run.rubric_snapshot}
    if (not isinstance(criterion_ids, list) or len(criterion_ids) > len(valid_criterion_ids) or
            any(type(criterion_id) is not str or criterion_id not in valid_criterion_ids for criterion_id in criterion_ids) or
            len(set(criterion_ids)) != len(criterion_ids)):
        raise ValueError("Select rubrics from this run without duplicates.")
    review_context = None
    with transaction.atomic():
        result = revealed_result(item)
        version = discussion_prompt(mode, item.input_snapshot)[0]
        discussion, _ = Discussion.objects.get_or_create(run_resume=item, mode=mode, defaults={"prompt_version": version})
        if discussion.finished_at:
            raise RevisionConflict("This debate is finished. Its conversation and outcome are saved.")
        threads = set(discussion.messages.values_list("thread", flat=True))
        if responding:
            thread_messages = list(discussion.messages.filter(thread=respond_to_thread))
            if not thread_messages or any(message.role == "model" for message in thread_messages):
                raise ValueError("This comment already has an AI response or does not exist.")
            messages = history(discussion)
            if len(messages) >= MAX_MESSAGES:
                raise ValueError(f"A debate is limited to {MAX_MESSAGES} messages. Finish it to record the outcome.")
            # Send the selected comment alone, so the model answers that specific note.
            model_context = [message for message in messages if message["thread"] == respond_to_thread]
            position = len(messages)
            thread = respond_to_thread
        else:
            model_context = None
            if thread is not None and thread not in threads:
                raise ValueError("Reply to an existing note.")
            thread = thread or max(threads, default=0) + 1
            messages = history(discussion) + [{"role": "reviewer", "content": content, "quotes": quotes,
                                               "criterion_ids": criterion_ids, "thread": thread if mode == "margin" else None}]
            if len(messages) >= MAX_MESSAGES:
                raise ValueError(f"A debate is limited to {MAX_MESSAGES} messages. Finish it to record the outcome.")
            if mode == "conversation":
                # Keep each view's primary exchange separate and send related exchanges
                # as labeled context, without duplicating the current thread.
                model_context = [message for message in messages if
                                 (bool(message["criterion_ids"]) and bool(criterion_ids) and
                                  bool(set(message["criterion_ids"]) & set(criterion_ids))) or
                                 (not message["criterion_ids"] and not criterion_ids)]
                review_context = review_context_for(item, discussion, criterion_ids)
            else:
                model_context = messages
            position = len(messages) - 1
    # The provider call happens outside any transaction so a slow reply never holds the SQLite write lock.
    config = item.run.settings_snapshot
    if config["provider"] == "fake":
        output, meta = fake_provider.defend(result, model_context, item.input_snapshot, mode), {}
    elif config["provider"] == "demo_preset":
        from .demo_presets import defend, require_presentation_run
        require_presentation_run(item.run)
        selected_ids = thread_messages[-1].criterion_ids if responding else criterion_ids
        selected_names = [criterion["revisions"][-1]["name"] for criterion in item.run.rubric_snapshot
                          if criterion["id"] in selected_ids]
        reviewer_message = content if not responding else thread_messages[-1].content
        output, meta = defend(item.input_snapshot, selected_names, reviewer_message), {}
    else:
        with llm_context(f"discussion:{mode}", run_resume=item, discussion=discussion.pk, thread=thread):
            response = openai.defend(item.run.rubric_snapshot, item.input_snapshot, result, model_context, config, openai.api_key(), mode,
                                     **({"review_context": review_context} if review_context is not None else {}))
        output, meta = response.result, vars(response)
    understand_reply = output.get("understand_reply", {}) if isinstance(output, dict) else {}
    output = output.get("points", output.get("content")) if isinstance(output, dict) else output
    if understand_reply:
        points, reply = reply_points(understand_reply), reply_text(understand_reply)
        cited = list(dict.fromkeys(point["quote"] for point in points if point["quote"]))
    else:
        points = output
        labels = ("Reading", "Question", "Alternative interpretation")
        reply = "\n".join(f'{label}: {point["claim"]}' for label, point in zip(labels, points))
        cited = list(dict.fromkeys(point["quote"] for point in points))
    with transaction.atomic():
        discussion = Discussion.objects.select_for_update().get(pk=discussion.pk)
        if discussion.finished_at or discussion.messages.count() != position:
            raise RevisionConflict("This discussion changed in another window. Reopen the run before continuing it.")
        if responding and discussion.messages.filter(thread=thread, role="model").exists():
            raise RevisionConflict("This comment already received an AI response. Reopen the run.")
        if not responding:
            DiscussionMessage.objects.create(discussion=discussion, position=position, role="reviewer", content=content,
                                              quotes=quotes, criterion_ids=criterion_ids, thread=thread)
        DiscussionMessage.objects.create(discussion=discussion, position=position + (0 if responding else 1), role="model", content=reply, quotes=cited, points=points,
            criterion_ids=criterion_ids, thread=thread, prompt_version=version, understand_reply=understand_reply,
            response_id=meta.get("response_id", ""), response_model=meta.get("model", ""), usage=meta.get("usage", {}))


@transaction.atomic
def save_demo_concession(item, mode, data):
    from .demo_presets import require_presentation_run
    require_presentation_run(item.run)
    expected = "I overlooked faster processing as an outcome for people using the service. I agree it counts, so this criterion is met."
    criteria = [c for c in item.run.rubric_snapshot if c["revisions"][-1]["name"] == "Empirical public outcomes"]
    if mode != "conversation" or len(criteria) != 1 or data.get("content") != expected or data.get("criterion_ids") != [criteria[0]["id"]]:
        raise ValueError("This scripted concession is only available for the outcomes demo.")
    revealed_result(item)
    discussion = Discussion.objects.select_for_update().filter(run_resume=item, mode=mode).first()
    if not discussion:
        raise ValueError("Play the outcomes exchange before the scripted concession.")
    if discussion.finished_at:
        raise RevisionConflict("This debate is finished. Its conversation and outcome are saved.")
    messages = list(discussion.messages.all())
    if any(m.role == "reviewer" and m.content == expected and criteria[0]["id"] in m.criterion_ids for m in messages):
        return
    question = "Processing time improved, but do we know whether residents actually received benefits?"
    first = next((m for m in messages if m.role == "reviewer" and m.content == question and criteria[0]["id"] in m.criterion_ids), None)
    if not first or not any(m.role == "model" and m.thread == first.thread for m in messages):
        raise ValueError("Play the outcomes exchange before the scripted concession.")
    if len(messages) >= MAX_MESSAGES:
        raise ValueError(f"A debate is limited to {MAX_MESSAGES} messages.")
    DiscussionMessage.objects.create(discussion=discussion, position=len(messages), role="reviewer", content=expected,
                                     quotes=[], criterion_ids=[criteria[0]["id"]], thread=first.thread)


@transaction.atomic
def finish(item, mode, data):
    revealed_result(item)
    outcome = data.get("outcome")
    if not isinstance(outcome, str) or outcome not in {value for value, _ in OUTCOMES}:
        raise ValueError("Choose how the debate ended.")
    discussion = Discussion.objects.filter(run_resume=item, mode=mode).first()
    if not discussion or not discussion.messages.exists():
        raise ValueError("Send at least one message before finishing the debate.")
    if discussion.finished_at:
        if discussion.outcome == outcome:
            return  # A retry after a lost response is harmless.
        raise RevisionConflict("This debate is already finished with a different outcome.")
    discussion.finished_at, discussion.outcome = timezone.now(), outcome
    discussion.save(update_fields=["finished_at", "outcome"])


def serialize_discussions(item):
    saved = {d.mode: d for d in item.discussions.all()}
    return {mode: serialize_discussion(saved.get(mode)) for mode, _ in MODES}


def serialize_discussion(discussion):
    if not discussion:
        return None
    initial_count = len(getattr(discussion.run_resume.judgment, "initial_comments", [])) if discussion.mode == "margin" else 0
    return {"finished_at": discussion.finished_at.isoformat() if discussion.finished_at else None, "outcome": discussion.outcome or None,
            "messages": [{"id": m.pk, "role": m.role, "content": m.content, "quotes": m.quotes, "criterion_ids": m.criterion_ids,
                          "points": m.points, "understand_reply": m.understand_reply or None, "thread": m.thread, "created_at": m.created_at.isoformat(),
                          "phase": "initial" if m.role == "reviewer" and m.position < initial_count else "discussion"}
                         for m in discussion.messages.all()]}
