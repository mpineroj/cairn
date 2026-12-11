"""Render a self-contained HTML viewer for a review's drafted starting rubrics.

    python3 experiment/render_rubrics.py Brons_2024

Reads every rubric folder written by draft_rubric.py and writes
`.local/experiments/<review>-s<seed>/rubrics/viewer.html`. For each rubric the viewer shows, word for word,
everything the participant model received (system prompt and user message) next to the rubric it wrote. The
published criteria and the names left out are an answer key the viewer keeps hidden until asked. Each rubric has
its own link (`viewer.html#k2-r1`). Rerun after drafting new rubrics; the page is rebuilt from the files.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TEMPLATE = HERE / "viewer_template.html"


def collect(rubrics):
    """One record per rubric folder, ordered by subset size and repetition."""
    rows = []
    for draft_path in rubrics.glob("k*-r*/draft.json"):
        folder = draft_path.parent
        draft = json.loads(draft_path.read_text(encoding="utf-8"))
        criteria = json.loads((folder / "criteria.json").read_text(encoding="utf-8"))
        seed = json.loads((folder / "pack" / "seed.json").read_text(encoding="utf-8"))
        rows.append({
            "rubric": draft["rubric"], "size": draft["size"], "rep": draft["rep"],
            "sampled": draft["sampled"], "omitted": draft["omitted"], "criteria": criteria,
            "system": draft["system"], "user": draft["user"], "answer": draft["answer"], "meta": draft["meta"],
            "model": draft["model"], "effort": draft["effort"], "prompt_version": draft["prompt_version"],
            "title": draft["title"], "pack_version": seed["version"],
            "published": {name: {"include": c.get("include", ""), "exclude": c.get("exclude", "")}
                          for name, c in (draft.get("published") or {}).items()},
        })
    rows.sort(key=lambda r: (r["size"], r["rep"]))
    return rows


def render(rows, review, seed, source, template=None):
    if not rows:
        raise SystemExit(f"No rubrics found in {source}; run draft_rubric.py first.")
    data = {"review": review, "seed": seed, "title": f"{review.split('_')[0]} Rubric Viewer",
            "review_title": rows[0]["title"], "source": source, "rubrics": rows,
            "rendered": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}
    # Keep any "</script>" inside model text from closing the page's script element.
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    html = (template or TEMPLATE.read_text(encoding="utf-8"))
    return html.replace("__TITLE__", data["title"]).replace("__DATA__", payload)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("review", help="SYNERGY dataset folder name, e.g. Brons_2024")
    parser.add_argument("--seed", type=int, default=0, help="split seed of the packs (default 0)")
    args = parser.parse_args(argv)
    rubrics = ROOT / ".local" / "experiments" / f"{args.review}-s{args.seed}" / "rubrics"
    rows = collect(rubrics)
    out = rubrics / "viewer.html"
    out.write_text(render(rows, args.review, args.seed, str(rubrics.relative_to(ROOT))), encoding="utf-8")
    print(f"{out}\n  {len(rows)} rubrics")
    return 0


if __name__ == "__main__":
    sys.exit(main())
