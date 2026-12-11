"""Draft frozen starting rubrics: sample criterion names from a review and let the participant model define them.

    uv run --no-project --with anthropic python experiment/draft_rubric.py Brons_2024

The published eligibility criteria are split into named criteria (numbered "(1) Name: text" lists, matched
between the inclusion and exclusion parts by number), or given by hand with --names. For each subset size in
--sizes and each repetition up to --reps, a draw seeded by review, size and repetition picks that many names.
The participant model sees only the review title and those names, and writes a definition for each from its own
judgment. The result is frozen: an existing rubric folder is never redrafted.

Each rubric also gets a seed pack built with the converter, with the same split and study order as the base
pack for `--seed`, so every condition starts from the same rubric and the same papers.

    .local/experiments/<review>-s<seed>/rubrics/k<size>-r<rep>/
      criteria.json   [{name, instruction, weight}], also usable with synergy_to_seed.py --criteria
      draft.json      sampled and omitted names, published text per criterion, prompt, model, answer, usage
      pack/ gold/ manifest.json   converter output using these criteria
    .local/experiments/<review>-s<seed>/rubrics/index.json   one line per rubric
"""
import argparse
import importlib.util
import itertools
import json
import random
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def _load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


converter = _load("synergy_to_seed")
recall = _load("recall_check")
llm = _load("llm")

PROMPT_VERSION = "draft-v1"
DEFAULT_MODEL = "claude-opus-5-5"
WEIGHT = "medium"

INSTRUCTIONS = """You are a researcher about to screen titles and abstracts for a systematic review you are running.
Before you start, you write down the eligibility criteria so that a screening assistant can apply them consistently.

You have already chosen the names of the criteria. For each one, write its definition: what a study must show to
meet it, and what fails it. Write each definition as an instruction to a screener who sees only a study's title
and abstract, in one short paragraph. Base the definitions on your own judgment about what this review needs.
Do not try to recall any published review with this title; define the criteria as you would for your own review.
Return the criteria in the order given, with the names exactly as given."""

SCHEMA = {
    "type": "object",
    "properties": {"criteria": {"type": "array", "items": {
        "type": "object", "properties": {"name": {"type": "string"}, "definition": {"type": "string"}},
        "required": ["name", "definition"], "additionalProperties": False}}},
    "required": ["criteria"],
    "additionalProperties": False,
}

ITEM = re.compile(r"\((\d+)\)\s*([^:;()]{1,80}(?:\([^)]{1,20}\)[^:;()]{0,60})?):\s*")


def _items(section):
    found = list(ITEM.finditer(section))
    items = {}
    for match, following in zip(found, found[1:] + [None]):
        text = section[match.end():following.start() if following else len(section)]
        text = re.sub(r"[;,.\s]*(and|or)?\s*$", "", text.strip()).strip()
        items[int(match.group(1))] = (match.group(2).strip(), text)
    return items


def parse_criteria(text):
    """[{name, include, exclude}] from numbered criteria; [] when the text isn't in that form."""
    parts = re.split(r"(?i)\bstudies were excluded\b|\bexclusion criteria\b", text or "", maxsplit=1)
    include = _items(parts[0])
    exclude = _items(parts[1]) if len(parts) > 1 else {}
    return [{"name": name, "include": body, "exclude": exclude.get(number, ("", ""))[1]}
            for number, (name, body) in sorted(include.items())]


def sample(names, size, rep, review):
    """Subset number `rep` of `size` names, in their original order.

    All subsets of that size are shuffled once, seeded by review and size, so repetitions are distinct until every
    subset has been used, and the same review, size and rep always give the same subset."""
    if not 1 <= size <= len(names):
        raise SystemExit(f"Subset size {size} must be between 1 and {len(names)}.")
    subsets = list(itertools.combinations(range(len(names)), size))
    random.Random(f"{review}:{size}").shuffle(subsets)
    return [names[i] for i in subsets[rep % len(subsets)]]


def prompt_text(title, names):
    listed = "\n".join(f"{i}. {name}" for i, name in enumerate(names, 1))
    return f'Review title: "{title}"\n\nCriteria:\n{listed}'


def to_criteria(answer, names):
    """Pack criteria in the sampled order; raises ValueError if the model renamed, dropped or added one."""
    drafted = {c["name"].strip().lower(): c["definition"].strip() for c in answer.get("criteria") or []}
    if set(drafted) != {n.lower() for n in names} or any(not drafted[n.lower()] for n in names):
        raise ValueError(f"Drafted names {sorted(drafted)} do not match the sampled names {names}.")
    return [{"name": n, "instruction": drafted[n.lower()], "weight": WEIGHT} for n in names]


def draft(review, folder, base, published, names, size, rep, model, effort, max_tokens, title, seed, label,
          heldout, asker=llm.ask_json):
    out = base / "rubrics" / f"k{size}-r{rep}"
    if (out / "criteria.json").exists():
        return json.loads((out / "draft.json").read_text(encoding="utf-8")), False
    sampled = sample(names, size, rep, review)
    user = prompt_text(title, sampled)
    answer, meta = asker(model, INSTRUCTIONS, user, SCHEMA, effort, max_tokens)
    if answer is None:
        raise SystemExit(f"k{size}-r{rep}: {model} gave no answer ({meta}).")
    criteria = to_criteria(answer, sampled)
    record = {"review": review, "rubric": out.name, "size": size, "rep": rep, "sampled": sampled,
              "omitted": [n for n in names if n not in sampled], "prompt_version": PROMPT_VERSION,
              "model": model, "effort": effort, "title": title, "system": INSTRUCTIONS, "user": user,
              "meta": meta, "answer": answer, "published": {c["name"]: c for c in published}}
    build_pack(review, folder, out, label, heldout, seed, criteria, size, rep)
    (out / "criteria.json").write_text(json.dumps(criteria, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "draft.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return record, True


def build_pack(review, folder, out, label, heldout, seed, criteria, size, rep):
    """The converter's pack for these criteria; the version names the rubric, e.g. synergy-Brons_2024-abstract-s0-k2r0."""
    for name in ("pack", "gold"):
        for path in sorted((out / name).glob("*")) if (out / name).is_dir() else []:
            path.unlink()
    (out / "manifest.json").unlink(missing_ok=True)
    converter.build(review, folder, out, label, heldout, seed, criteria, version_suffix=f"-k{size}r{rep}")


def published_rubric(published):
    """The authors' criteria as pack criteria, one per named criterion: the upper-bound condition."""
    def instruction(c):
        parts = ([f"Include: {c['include']}."] if c["include"] else []) + ([f"Exclude: {c['exclude']}."] if c["exclude"] else [])
        return " ".join(parts)

    return [{"name": c["name"], "instruction": instruction(c), "weight": WEIGHT} for c in published]


def load_criteria(review, folder, path=None):
    """Named published criteria: a hand mapping in experiment/criteria/<review>.json when one exists (or --criteria-file),
    otherwise parsed from the numbered published text."""
    path = path or HERE / "criteria" / f"{review}.json"
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        return [{"name": c["name"], "include": c.get("include", ""), "exclude": c.get("exclude", "")}
                for c in data["criteria"]]
    return parse_criteria(converter.published_criteria(folder))


def write_published(review, folder, base, published, seed, label, heldout):
    out = base / "rubrics" / "published"
    out.mkdir(parents=True, exist_ok=True)
    criteria = published_rubric(published)
    for name in ("pack", "gold"):
        for path in sorted((out / name).glob("*")) if (out / name).is_dir() else []:
            path.unlink()
    (out / "manifest.json").unlink(missing_ok=True)
    converter.build(review, folder, out, label, heldout, seed, criteria, version_suffix="-pub")
    (out / "criteria.json").write_text(json.dumps(criteria, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return out


def write_index(base):
    rows = []
    for path in sorted((base / "rubrics").glob("k*-r*/draft.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        rows.append({k: record[k] for k in ("rubric", "size", "rep", "sampled", "omitted", "model", "prompt_version")})
    rows.sort(key=lambda r: (r["size"], r["rep"]))
    (base / "rubrics" / "index.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("review", help="SYNERGY dataset folder name, e.g. Brons_2024")
    parser.add_argument("--sizes", type=int, nargs="+", default=[2, 3, 4], help="subset sizes (default 2 3 4)")
    parser.add_argument("--reps", type=int, default=3, help="draws per size (default 3)")
    parser.add_argument("--names", nargs="+", help="criterion names, when the published text can't be parsed")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"participant model (default {DEFAULT_MODEL})")
    parser.add_argument("--effort", default="high")
    parser.add_argument("--max-tokens", type=int, default=16000)
    parser.add_argument("--seed", type=int, default=0, help="split seed of the pack (default 0)")
    parser.add_argument("--label", choices=converter.LABEL_COLUMNS, default="abstract")
    parser.add_argument("--heldout", type=float, default=0.3)
    parser.add_argument("--title", help="review title, if Crossref cannot supply it")
    parser.add_argument("--ref", default=converter.DEFAULT_REF)
    parser.add_argument("--cache", type=Path, default=ROOT / ".local" / "synergy-cache")
    parser.add_argument("--published", action="store_true",
                        help="only write rubrics/published/: the authors' criteria split by name (no model call)")
    parser.add_argument("--criteria-file", type=Path,
                        help="hand mapping of the published criteria (default experiment/criteria/<review>.json if present)")
    args = parser.parse_args(argv)
    folder = converter.download(args.review, args.ref, args.cache)
    published = load_criteria(args.review, folder, args.criteria_file)
    if args.published:
        if not published:
            raise SystemExit(f"{args.review}: could not split the published criteria into named criteria.")
        base = ROOT / ".local" / "experiments" / f"{args.review}-s{args.seed}"
        print(write_published(args.review, folder, base, published, args.seed, args.label, args.heldout))
        return 0
    names = args.names or [c["name"] for c in published]
    if len(names) < 2:
        raise SystemExit(f"{args.review}: could not split the published criteria into names; pass --names.")
    title = args.title or recall.review_title(folder)
    base = ROOT / ".local" / "experiments" / f"{args.review}-s{args.seed}"
    print(f"{base / 'rubrics'}\n  criteria: {'; '.join(names)}")
    for size in args.sizes:
        for rep in range(args.reps):
            record, new = draft(args.review, folder, base, published, names, size, rep, args.model, args.effort,
                                args.max_tokens, title, args.seed, args.label, args.heldout)
            print(f"  {record['rubric']}: {'drafted' if new else 'kept'}; sampled {record['sampled']}")
    write_index(base)
    return 0


if __name__ == "__main__":
    sys.exit(main())
