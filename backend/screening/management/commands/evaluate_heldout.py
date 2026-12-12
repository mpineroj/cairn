"""Screen held-out studies with a frozen rubric through the app's own screening code, then score the decisions.

    uv run manage.py evaluate_heldout --rubric ../.local/experiments/Brons_2024-s0/rubrics/k2-r0/criteria.json \\
        --heldout ../.local/experiments/Brons_2024-s0/gold/heldout.csv \\
        --out ../.local/experiments/Brons_2024-s0/eval/k2-r0

Each study goes through the same path as a pilot or "Run test": the evidence prompt, the configured screening model and
settings (`run_settings("evidence")`), result validation, and strict-criterion aggregation into Include, Maybe or
Exclude. Every call is written to the study log with source "heldout_eval".

Scoring: the main result is recall of final includes (papers that ended up in the review after full text), since
title/abstract screening must keep all of them; workload is the share of studies sent on to full text (Include or
Maybe). Agreement with the abstract-stage labels is reported as secondary, and the authors' own abstract-stage
decisions are scored the same way as a reference.

The output folder holds `rubric.json` (frozen criteria and settings), `results.jsonl` (one line per study with the
full model result) and `metrics.json`. Rerunning skips studies already screened, retries failures, and rescores with
the labels currently in the held-out file; an output folder created for a different rubric or settings is refused.
"""
import csv
import hashlib
import io
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from screening import study_log
from screening.imports import elicit_records
from screening.providers import run_settings
from screening.providers.types import ProviderError

POSITIVE = {"maybe_included": {"Include", "Maybe"}, "maybe_excluded": {"Include"}}


def load_rubric(path):
    """Criteria as [{name, instruction, weight}] from a criteria.json file or a seed pack directory."""
    path = Path(path)
    if path.is_dir():
        seed = json.loads((path / "seed.json").read_text(encoding="utf-8"))
        evidence = [w for w in seed["workspaces"] if w.get("kind") == "evidence"]
        if not evidence:
            raise CommandError(f"{path}: the pack has no evidence workspace.")
        criteria = evidence[0]["criteria"]
    else:
        criteria = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(criteria, list) or not criteria:
        raise CommandError(f"{path}: expected a non-empty list of criteria.")
    for c in criteria:
        if not isinstance(c, dict) or not str(c.get("name", "")).strip() or not str(c.get("instruction", "")).strip():
            raise CommandError(f"{path}: every criterion needs a name and an instruction.")
    return criteria


def snapshot(criteria):
    """The frozen rubric in the shape runs use: strict criteria with one revision each."""
    return [{"id": str(i), "revisions": [{"version": 1, "name": c["name"].strip(), "instruction": c["instruction"].strip(),
                                         "strict": True, "weight": c.get("weight", "medium")}]}
            for i, c in enumerate(criteria, 1)]


def _label(value):
    return int(value) if value in ("0", "1") else None


def load_studies(path, text_scope="abstract"):
    """Held-out studies as run input snapshots, parsed exactly as an imported Elicit CSV, with gold labels.

    `labels` holds the final (after full text) and abstract-stage labels when the file has them; older gold files
    with a single `label` column count it as the abstract-stage label."""
    content = Path(path).read_bytes()
    studies = []
    for number, record in enumerate(elicit_records(content, require_abstract=text_scope == "abstract"), 1):
        raw = record["raw"]
        if raw.get("label") not in ("0", "1") or not raw.get("openalex_id"):
            raise CommandError(f"{path}: every row needs openalex_id and a 0/1 label.")
        labels = {"final": _label(raw.get("final_label")),
                  "abstract": _label(raw.get("abstract_label", raw["label"]))}
        text = record["abstract"] if text_scope == "abstract" else raw.get("Full Text", "").strip()
        if not text:
            raise CommandError(f"{path}: row {number} needs full text.")
        studies.append({"label": int(raw["label"]), "labels": labels, "input": {
            "id": raw["openalex_id"], "kind": "evidence", "name": record["title"], "resume_text": text,
            "resume_html": "", "filename": "", "metadata": {**record["metadata"],
                **({"text_scope": "full_text"} if text_scope == "full_text" else {})}}})
    return studies


def fingerprint(criteria, config):
    content = json.dumps({"criteria": criteria, "settings": config}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(content.encode()).hexdigest()


def binary(counts):
    tp, fp, fn, tn = counts["tp"], counts["fp"], counts["fn"], counts["tn"]
    n = tp + fp + fn + tn
    recall = tp / (tp + fn) if tp + fn else None
    precision = tp / (tp + fp) if tp + fp else None
    specificity = tn / (tn + fp) if tn + fp else None
    observed = (tp + tn) / n if n else None
    expected = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / (n * n) if n else None
    kappa = (observed - expected) / (1 - expected) if n and expected != 1 else None
    # Work saved over sampling at the recall this decision rule reaches: (TN + FN)/N − (1 − recall).
    wss = (tn + fn) / n - (1 - recall) if n and recall is not None else None
    rounded = {k: (round(v, 4) if v is not None else None) for k, v in
               {"recall": recall, "precision": precision, "specificity": specificity, "kappa": kappa, "wss": wss}.items()}
    return {**counts, **rounded}


def score_stage(done, stage):
    """Agreement with one stage's labels. A Maybe goes on to full text, so `maybe_included` is the main rule."""
    labeled = [r for r in done if r["labels"].get(stage) is not None]
    if not labeled:
        return None
    table = {str(label): {d: sum(1 for r in labeled if r["labels"][stage] == label and r["decision"] == d)
                          for d in ("Include", "Maybe", "Exclude")} for label in (1, 0)}
    rules = {}
    for name, positive in POSITIVE.items():
        counts = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
        for r in labeled:
            predicted = r["decision"] in positive
            counts[("t" if predicted == bool(r["labels"][stage]) else "f") + ("p" if predicted else "n")] += 1
        rules[name] = binary(counts)
    return {"studies": len(labeled), "included": sum(r["labels"][stage] for r in labeled),
            "decisions_by_label": table, **rules}


def score(rows):
    """Recall of final includes is the main result: screening must keep every paper that ends up in the review.
    Workload is the share of studies sent on to full text. Agreement with abstract-stage labels is secondary."""
    done = [r for r in rows if r.get("decision")]
    sent = sum(1 for r in done if r["decision"] in POSITIVE["maybe_included"])
    return {"studies": len(rows), "screened": len(done), "failed": len(rows) - len(done),
            "sent_to_full_text": sent, "workload": round(sent / len(done), 4) if done else None,
            "final": score_stage(done, "final"), "abstract": score_stage(done, "abstract")}


def authors_reference(studies):
    """What the authors' own title/abstract screening did on these studies, scored against their final labels."""
    rows = [{"decision": "Include" if s["labels"]["abstract"] == 1 else "Exclude", "labels": s["labels"]}
            for s in studies if s["labels"]["abstract"] is not None]
    return score(rows)


class Command(BaseCommand):
    help = "Screen held-out studies with a frozen rubric through the app's screening code and score the decisions."

    def add_arguments(self, parser):
        parser.add_argument("--rubric", required=True, help="criteria.json or a seed pack directory")
        parser.add_argument("--heldout", required=True, help="held-out CSV written by synergy_to_seed.py")
        parser.add_argument("--out", required=True, help="output folder for this rubric's evaluation")
        parser.add_argument("--workers", type=int, default=6, help="parallel screening calls (default 6)")
        parser.add_argument("--limit", type=int, help="screen only the first N studies (for a smoke test)")
        parser.add_argument("--text-scope", choices=("abstract", "full_text"), default="abstract",
                            help="Use the abstract or a Full Text column, with a distinct prompt")

    def handle(self, *args, rubric, heldout, out, workers, limit, text_scope, **options):
        criteria = snapshot(load_rubric(rubric))
        studies = load_studies(heldout, text_scope)
        studies = studies[:limit] if limit else studies
        try:
            config = run_settings("evidence", text_scope)
        except ValueError as exc:
            raise CommandError(str(exc)) from None
        out = Path(out)
        out.mkdir(parents=True, exist_ok=True)
        frozen = {"rubric_source": str(rubric), "heldout": str(heldout), "criteria": criteria, "settings": config,
                  "fingerprint": fingerprint(criteria, {**config, **({"heldout_sha256": hashlib.sha256(Path(heldout).read_bytes()).hexdigest()}
                                                         if text_scope == "full_text" else {})})}
        saved = out / "rubric.json"
        if saved.exists() and json.loads(saved.read_text(encoding="utf-8"))["fingerprint"] != frozen["fingerprint"]:
            raise CommandError(f"{out} holds an evaluation of a different rubric or settings; choose another --out.")
        saved.write_text(json.dumps(frozen, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

        results_path = out / "results.jsonl"
        previous = {}
        if results_path.exists():
            for line in results_path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                previous[row["study"]] = row
        todo = [s for s in studies if not (previous.get(s["input"]["id"]) or {}).get("decision")]
        self.stdout.write(f"{len(studies)} studies; {len(studies) - len(todo)} already screened; screening {len(todo)} "
                          f"with {config['model']} ({config['prompt']}).")
        key = None
        if config["provider"] == "openai":
            from screening.providers.openai import api_key
            try:
                key = api_key()
            except ProviderError as exc:
                raise CommandError(str(exc)) from None

        def run_one(study):
            try:
                with study_log.llm_context("heldout_eval", rubric=frozen["fingerprint"][:12], study=study["input"]["id"]):
                    if config["provider"] == "fake":
                        from screening.fake_provider import screen as fake_screen
                        result, meta = fake_screen(criteria, study["input"]), {}
                    else:
                        from screening.providers import openai
                        response = openai.screen(criteria, study["input"], config, key)
                        result = response.result
                        meta = {"request_id": response.request_id, "response_id": response.response_id,
                                "model": response.model, "usage": response.usage}
                return {"study": study["input"]["id"], "label": study["label"], "decision": result["decision"],
                        "answers": {c["revisions"][0]["name"]: result["criteria"][c["id"]]["answer"] for c in criteria},
                        "score": result.get("score"), "meta": meta, "result": result}
            except ProviderError as exc:
                return {"study": study["input"]["id"], "label": study["label"], "decision": None,
                        "error": {"code": exc.code, "message": str(exc)}}
            finally:
                connection.close()

        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = [pool.submit(run_one, s) for s in todo]
            for number, future in enumerate(as_completed(futures), 1):
                row = future.result()
                previous[row["study"]] = row
                if number % 10 == 0 or number == len(futures):
                    self.stdout.write(f"  {number}/{len(futures)} screened")

        # Labels always come from the current held-out file, so a rerun rescores saved decisions without new calls.
        by_id = {s["input"]["id"]: s for s in studies}
        rows = []
        for study_id in by_id:
            if study_id in previous:
                row = previous[study_id]
                row["label"], row["labels"] = by_id[study_id]["label"], by_id[study_id]["labels"]
                rows.append(row)
        buffer = io.StringIO()
        for row in rows:
            buffer.write(json.dumps(row, ensure_ascii=False) + "\n")
        results_path.write_text(buffer.getvalue(), encoding="utf-8")
        metrics = {"rubric_source": str(rubric), "model": config.get("model"), "prompt": config.get("prompt"),
                   "text_scope": text_scope,
                   "fingerprint": frozen["fingerprint"], **score(rows), "authors": authors_reference(studies)}
        if text_scope == "full_text":
            metrics["retained_for_review"] = metrics["sent_to_full_text"]
        usage = [r.get("meta", {}).get("usage") or {} for r in rows if r.get("decision")]
        metrics["usage"] = {k: sum(u.get(k, 0) or 0 for u in usage) for k in ("input_tokens", "output_tokens")}
        (out / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
        final = (metrics["final"] or {}).get("maybe_included") or {}
        workload_label = "retained for review" if text_scope == "full_text" else "sent to full text"
        self.stdout.write(f"{out}\n  screened {metrics['screened']}/{metrics['studies']} ({metrics['failed']} failed); "
                          f"final includes kept: recall {final.get('recall')}; {workload_label}: "
                          f"{metrics['sent_to_full_text']} ({metrics['workload']})")
