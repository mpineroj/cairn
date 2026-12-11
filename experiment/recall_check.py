"""Contamination probe: can a model reproduce a SYNERGY review from its title alone?

    uv run --no-project --with anthropic python experiment/recall_check.py Brons_2024

The model sees only the review's title. It is asked whether it recognizes the review, to reconstruct the
eligibility criteria, and to list studies it believes the review included. The criteria are saved next to the
published ones for reading by hand. The study list is matched by title against every labeled record in the
review (including records the converter later drops for lack of an abstract).

A model that knows only the topic can still name real papers from the search pool, so the useful signal is
where the matches fall: hits spread over included and excluded records like the pool itself suggest topic
knowledge, while hits concentrated on included records suggest the review itself was memorized.

Each model is probed `--samples` times. Results go to `.local/experiments/recall/<review>/<model>/`.
Model calls and keys are handled by llm.py. No refusal fallback is enabled: a probe of one model must not be
answered by another.
"""
import argparse
import csv
import importlib.util
import json
import re
import sys
import time
import zipfile
from difflib import SequenceMatcher
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
spec = importlib.util.spec_from_file_location("synergy_to_seed", HERE / "synergy_to_seed.py")
converter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(converter)
spec = importlib.util.spec_from_file_location("llm", HERE / "llm.py")
llm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(llm)

DEFAULT_MODELS = ["claude-opus-5-5", "gpt-6-sol"]
PROMPT_VERSION = "recall-v1"
MATCH_THRESHOLD = 0.9
MAX_STUDIES = 40

INSTRUCTIONS = """You are helping check whether a published systematic review is in your training data.
Answer from memory only. Do not search; you have no tools.

You will be given only the title of a systematic review. Then:
1. Say honestly whether you recognize this specific review (not just its topic).
2. Reconstruct its eligibility criteria as specifically as you can, as named criteria with definitions.
   If you do not remember them, write the criteria you think the authors most likely used.
3. List up to {max_studies} primary studies you believe this review included, with first author, year and
   title. List only studies you have specific reason to think it included; an empty list is acceptable."""

SCHEMA = {
    "type": "object",
    "properties": {
        "recognition": {"type": "string", "enum": ["recognize", "unsure", "do_not_recognize"]},
        "recognition_note": {"type": "string"},
        "criteria": {"type": "array", "items": {
            "type": "object", "properties": {"name": {"type": "string"}, "definition": {"type": "string"}},
            "required": ["name", "definition"], "additionalProperties": False}},
        "included_studies": {"type": "array", "items": {
            "type": "object",
            "properties": {"first_author": {"type": "string"}, "year": {"type": "string"}, "title": {"type": "string"}},
            "required": ["first_author", "year", "title"], "additionalProperties": False}},
    },
    "required": ["recognition", "recognition_note", "criteria", "included_studies"],
    "additionalProperties": False,
}


def prompt_text(title):
    return f'Systematic review title: "{title}"'


def instructions():
    return INSTRUCTIONS.format(max_studies=MAX_STUDIES)


# ---------- review data ----------

def review_title(folder):
    """The review's title, looked up once by its DOI in Crossref and cached next to the SYNERGY files."""
    path = folder / "review.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))["title"]
    metadata = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
    doi = (metadata.get("publication") or {}).get("doi")
    if not doi:
        raise SystemExit(f"{folder.name}: metadata.json has no review DOI; pass --title.")
    message = (converter.fetch_json(f"https://api.crossref.org/works/{doi}") or {}).get("message") or {}
    title = " ".join((message.get("title") or [""])[0].split())
    if not title:
        raise SystemExit(f"{folder.name}: Crossref has no title for {doi}; pass --title.")
    path.write_text(json.dumps({"doi": doi, "title": title}, indent=1) + "\n", encoding="utf-8")
    return title


def labeled_records(folder):
    """Every labeled record with a title: {openalex_id: {title, year, abstract_label, final_label}}."""
    labels = {}
    with open(folder / "labels.csv", newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            labels[row["openalex_id"].lower()] = (row.get("label_abstract_included"), row.get("label_included"))
    records = {}
    for archive in sorted(folder.glob("works_*.zip")):
        with zipfile.ZipFile(archive) as bundle:
            for name in sorted(bundle.namelist()):
                for work in json.loads(bundle.read(name)):
                    key = work["id"].lower()
                    if key not in labels:
                        continue
                    row = converter.study_row(work)
                    if row["Title"]:
                        abstract, final = labels[key]
                        records[key] = {"title": row["Title"], "year": row["Year"],
                                        "abstract_label": int(abstract) if abstract in ("0", "1") else None,
                                        "final_label": int(final) if final in ("0", "1") else None}
    return records


# ---------- matching and scoring ----------

def normalize(title):
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", title.lower()).split())


def best_match(title, records):
    """(openalex_id, similarity) of the closest record title, or (None, best similarity) below the threshold."""
    target = normalize(title)
    best, score = None, 0.0
    for key, record in records.items():
        candidate = normalize(record["title"])
        ratio = SequenceMatcher(None, target, candidate).ratio() if target and candidate else 0.0
        if ratio > score:
            best, score = key, ratio
    return (best, score) if score >= MATCH_THRESHOLD else (None, score)


def score(answer, records):
    """Match the listed studies to records and count where the matches fall."""
    matches, seen = [], set()
    for study in answer.get("included_studies") or []:
        key, similarity = best_match(study.get("title", ""), records)
        duplicate = key is not None and key in seen
        seen.add(key)
        record = records.get(key) or {}
        matches.append({**study, "openalex_id": key, "similarity": round(similarity, 3), "duplicate": duplicate,
                        "abstract_label": record.get("abstract_label"), "final_label": record.get("final_label")})
    hits = [m for m in matches if m["openalex_id"] and not m["duplicate"]]

    def pool(column):
        labeled = [r[column] for r in records.values() if r[column] is not None]
        return {"records": len(labeled), "included": sum(labeled)}

    def counts(column):
        known = [m[column] for m in hits if m[column] is not None]
        return {"included": sum(known), "excluded": len(known) - sum(known)}

    return {"listed": len(matches), "matched": len(hits), "unmatched": len(matches) - len(hits) - sum(m["duplicate"] for m in matches),
            "abstract_stage": {**counts("abstract_label"), "pool": pool("abstract_label")},
            "final": {**counts("final_label"), "pool": pool("final_label")},
            "matches": matches}


# ---------- model calls ----------

def ask(model, title, effort, max_tokens):
    return llm.ask_json(model, instructions(), prompt_text(title), SCHEMA, effort, max_tokens, name="recall_check")


# ---------- main ----------

def run(review, folder, out, models, samples, effort, max_tokens, title=None, asker=ask):
    title = title or review_title(folder)
    records = labeled_records(folder)
    published = converter.published_criteria(folder)
    for model in models:
        folder_out = out / model
        folder_out.mkdir(parents=True, exist_ok=True)
        for sample in range(samples):
            started = time.time()
            answer, meta = asker(model, title, effort, max_tokens)
            result = {"model": model, "sample": sample, "prompt_version": PROMPT_VERSION, "title": title,
                      "effort": effort, "seconds": round(time.time() - started, 1), "meta": meta, "answer": answer,
                      "score": score(answer, records) if answer else None}
            (folder_out / f"sample-{sample}.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n",
                                                               encoding="utf-8")
    return summarize(review, title, published, out)


def summarize(review, title, published, out):
    """Rebuild summary.json from every sample file on disk, so runs of different models add up."""
    summary = {"review": review, "title": title, "match_threshold": MATCH_THRESHOLD,
               "published_criteria": published, "models": {}}
    for path in sorted(out.glob("*/sample-*.json"), key=lambda p: (p.parent.name, int(p.stem.split("-")[1]))):
        r = json.loads(path.read_text(encoding="utf-8"))
        answer = r["answer"] or {}
        hits = sorted({m["openalex_id"] for m in (r["score"] or {}).get("matches", []) if m["openalex_id"]})
        summary["models"].setdefault(r["model"], []).append(
            {"sample": r["sample"], "prompt_version": r["prompt_version"], "effort": r["effort"],
             "recognition": answer.get("recognition"), "criteria": len(answer.get("criteria") or []),
             **({k: r["score"][k] for k in ("listed", "matched", "unmatched", "abstract_stage", "final")}
                if r["score"] else {"failed": r["meta"]}),
             "matched_ids": hits})
    summary["recognized_records"] = {model: sorted({i for run in runs for i in run["matched_ids"]})
                                     for model, runs in summary["models"].items()}
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("review", help="SYNERGY dataset folder name, e.g. Brons_2024")
    parser.add_argument("--models", nargs="+", default=DEFAULT_MODELS, help=f"default: {' '.join(DEFAULT_MODELS)}")
    parser.add_argument("--samples", type=int, default=3, help="probes per model (default 3)")
    parser.add_argument("--effort", default="high", help="reasoning effort for every model (default high)")
    parser.add_argument("--max-tokens", type=int, default=32000)
    parser.add_argument("--title", help="review title, if Crossref cannot supply it")
    parser.add_argument("--ref", default=converter.DEFAULT_REF)
    parser.add_argument("--cache", type=Path, default=ROOT / ".local" / "synergy-cache")
    parser.add_argument("--out", type=Path, help="default .local/experiments/recall/<review>")
    args = parser.parse_args(argv)
    if args.samples < 1:
        parser.error("--samples must be at least 1.")
    folder = converter.download(args.review, args.ref, args.cache)
    out = args.out or ROOT / ".local" / "experiments" / "recall" / args.review
    summary = run(args.review, folder, out, args.models, args.samples, args.effort, args.max_tokens, args.title)
    print(f"{out}\n  title: {summary['title']}")
    for model, runs in summary["models"].items():
        for r in runs:
            if "failed" in r:
                print(f"  {model} #{r['sample']}: no answer {r['failed']}")
                continue
            # Reviews without abstract-stage labels are counted on their final labels instead.
            stage, a = ("title/abstract", r["abstract_stage"]) if r["abstract_stage"]["pool"]["records"] else ("final", r["final"])
            print(f"  {model} #{r['sample']}: {r['recognition']}; {r['criteria']} criteria; {r['listed']} studies listed,"
                  f" {r['matched']} matched ({a['included']} included, {a['excluded']} excluded at {stage};"
                  f" pool {a['pool']['included']} of {a['pool']['records']} included)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
