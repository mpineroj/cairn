"""Summarize held-out evaluations of every rubric of a review into one table.

    python3 experiment/eval_summary.py Brons_2024          # summarize existing evaluations
    python3 experiment/eval_summary.py Brons_2024 --run    # evaluate every rubric first, then summarize

Reads `.local/experiments/<review>-s<seed>/eval/*/metrics.json` (written by `manage.py evaluate_heldout`), prints a
table, and writes `eval/summary.json`. The main result is recall of final includes (papers in the review after full
text) with the workload it costs: the share of studies sent on to full text, where a Maybe counts as sent. Agreement
with the authors' abstract-stage labels is secondary. The first row is the authors' own abstract-stage screening,
scored the same way.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def order(name):
    """published first, then k<size>-r<rep> in order, then anything else by name."""
    if name == "published":
        return (0, 0, 0, name)
    if name.startswith("k") and "-r" in name:
        size, rep = name[1:].split("-r", 1)
        if size.isdigit() and rep.isdigit():
            return (1, int(size), int(rep), name)
    return (2, 0, 0, name)


def flatten(name, m):
    final = (m.get("final") or {}).get("maybe_included") or {}
    abstract = (m.get("abstract") or {}).get("maybe_included") or {}
    return {"rubric": name, "screened": m["screened"], "failed": m["failed"],
            "final_included": (m.get("final") or {}).get("included"),
            "final_kept": final.get("tp"), "final_recall": final.get("recall"), "final_precision": final.get("precision"),
            "sent": m["sent_to_full_text"], "workload": m["workload"],
            "abstract_recall": abstract.get("recall"), "abstract_precision": abstract.get("precision"),
            "abstract_kappa": abstract.get("kappa"), "usage": m.get("usage", {})}


def collect(folder):
    rows, reference = [], None
    for path in folder.glob("*/metrics.json"):
        m = json.loads(path.read_text(encoding="utf-8"))
        rows.append(flatten(path.parent.name, m))
        if reference is None and m.get("authors"):
            reference = flatten("authors", {**m["authors"], "usage": {}})
    rows.sort(key=lambda r: order(r["rubric"]))
    return ([reference] if reference else []) + rows


def fmt(value):
    return "  –  " if value is None else f"{value:5.2f}"


def table(rows):
    lines = ["rubric        final kept  recall  prec | to full text | abstract: recall  prec  kappa",
             "-" * 86]
    for r in rows:
        kept = f"{r['final_kept']}/{r['final_included']}" if r["final_included"] is not None else "–"
        lines.append(f"{r['rubric']:<12} {kept:>7}    {fmt(r['final_recall'])} {fmt(r['final_precision'])} |"
                     f"  {r['sent']:>3} ({fmt(r['workload'])}) |          {fmt(r['abstract_recall'])}"
                     f" {fmt(r['abstract_precision'])} {fmt(r['abstract_kappa'])}"
                     + (f"   ({r['failed']} failed)" if r["failed"] else ""))
    return "\n".join(lines)


def rubric_names(rubrics):
    names = [p.parent.name for p in rubrics.glob("*/criteria.json")]
    return sorted((n for n in names if order(n)[0] < 2), key=order)


def evaluate(base, workers):
    """Run `manage.py evaluate_heldout` for every rubric; reruns skip studies already screened and rescore."""
    for name in rubric_names(base / "rubrics"):
        subprocess.run(["uv", "run", "manage.py", "evaluate_heldout",
                        "--rubric", str(base / "rubrics" / name / "criteria.json"),
                        "--heldout", str(base / "gold" / "heldout.csv"),
                        "--out", str(base / "eval" / name), "--workers", str(workers)],
                       cwd=ROOT / "backend", check=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("review")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--run", action="store_true", help="evaluate every rubric first (published and k*-r*)")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args(argv)
    base = ROOT / ".local" / "experiments" / f"{args.review}-s{args.seed}"
    if args.run:
        evaluate(base, args.workers)
    folder = base / "eval"
    rows = collect(folder)
    if not rows:
        raise SystemExit(f"No evaluations in {folder}; run make experiment-eval first.")
    (folder / "summary.json").write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    print(table(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
